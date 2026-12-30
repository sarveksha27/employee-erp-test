# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Current Financial Year (1 April - 31 March) vendor payment history.

Shown on Approved Vendor Purchase Orders so the Finance Clerk can see every completed
payment made to the same vendor in the active Financial Year, across all POs and companies.

Amount semantics for an ERPNext "Pay" Payment Entry:
- ``base_paid_amount_after_tax`` is the net amount paid to the vendor when a withholding tax
  is present; older entries fall back to ``paid_amount``.
- Rows in the ``deductions`` table (excluding exchange gain/loss) and tax rows marked
  "Deduct" (TDS / withholding) settle additional vendor liability without being paid out.
- gross = net + deductions.

Deduction rows and tax rows are stored in company currency; they are converted to the
payment currency with the entry's ``source_exchange_rate`` when the two differ.
"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from sarveksha_erp.payment_tracking.events.payment_entry_events import get_linked_vendor_purchase_orders

FY_START_MONTH = 4  # April

ALLOWED_ROLES = {"Accounts Clerk", "Accounts Manager", "Accounts User", "System Manager"}

REALTIME_EVENT = "sarveksha_vendor_fy_payment_history"


def get_financial_year_bounds(date=None):
    """Return (start_date, end_date, label) of the 1 April - 31 March FY containing ``date``."""
    d = getdate(date or nowdate())
    start_year = d.year if d.month >= FY_START_MONTH else d.year - 1
    start = getdate(f"{start_year}-04-01")
    end = getdate(f"{start_year + 1}-03-31")
    label = f"FY {start_year}-{str(start_year + 1)[-2:]}"
    return start, end, label


def _check_access(user=None):
    user = user or frappe.session.user
    if user == "Administrator":
        return
    if not ALLOWED_ROLES.intersection(frappe.get_roles(user)):
        frappe.throw(
            _("Only Finance users can view vendor payment history."),
            frappe.PermissionError,
        )


@frappe.whitelist()
def get_vendor_fy_payment_history(vendor, po_name=None, as_of=None, reference_date=None):
    """Completed payments to ``vendor`` in the Financial Year containing ``as_of`` (default today).

    The vendor includes every Supplier record sharing its PAN / GSTIN. Besides the payment
    rows, the result carries the vendor's FY Purchase Orders (base vs gross value, advance,
    TDS, instalments, due dates, paid and remaining balance) and the FY TDS threshold position.
    """
    from sarveksha_erp.payment_tracking.tds_engine import get_linked_suppliers

    _check_access()
    if not vendor:
        frappe.throw(_("Vendor is required."), frappe.ValidationError)

    as_of = as_of or reference_date
    from_date, to_date, label = get_financial_year_bounds(as_of)
    suppliers, identity = get_linked_suppliers(vendor)

    after_tax_column = (
        ", base_paid_amount_after_tax"
        if frappe.db.has_column("Payment Entry", "base_paid_amount_after_tax")
        else ""
    )
    entries = frappe.db.sql(
        f"""
		SELECT name, party, posting_date, reference_no, mode_of_payment, company, paid_amount{after_tax_column},
			paid_from_account_currency, source_exchange_rate, remarks
		FROM `tabPayment Entry`
		WHERE docstatus = 1
			AND payment_type = 'Pay'
			AND party_type = 'Supplier'
			AND party IN %(suppliers)s
			AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		ORDER BY posting_date ASC, name ASC
		""",
        {"suppliers": tuple(suppliers), "from_date": from_date, "to_date": to_date},
        as_dict=True,
    )

    names = [e.name for e in entries]
    deductions_by_entry = _get_base_deductions(names)
    po_refs_by_entry = {
        name: sorted(get_linked_vendor_purchase_orders(frappe.get_doc("Payment Entry", name)))
        for name in names
    }
    company_currency = _get_company_currencies({e.company for e in entries})

    rows, totals = build_history_rows(
        entries, deductions_by_entry, po_refs_by_entry, company_currency, po_name
    )
    split = _get_deduction_split(names)
    entry_by_name = {e.name: e for e in entries}
    for row in rows:
        e = entry_by_name.get(row["voucher_reference"]) or {}
        tds_base = flt(split.get(row["voucher_reference"], {}).get("tds"))
        rate = flt(e.get("source_exchange_rate")) or 1.0
        converted = bool(company_currency.get(row["company"])) and row["currency"] != company_currency.get(row["company"])
        row["tds_amount"] = flt(tds_base / rate if converted else tds_base, 2)
        row["other_deduction_amount"] = flt(row["deduction_amount"] - row["tds_amount"], 2)
        row["mode_of_payment"] = e.get("mode_of_payment") or ""
        row["party"] = e.get("party") or ""
    for t in totals:
        cur_rows = [r for r in rows if r["currency"] == t["currency"]]
        t["tds_amount"] = flt(sum(r["tds_amount"] for r in cur_rows), 2)
        t["other_deduction_amount"] = flt(sum(r["other_deduction_amount"] for r in cur_rows), 2)

    purchase_orders = get_vendor_fy_po_rows(suppliers, from_date, to_date, current_po=po_name)

    return {
        "financial_year_label": label,
        "from_date": str(from_date),
        "to_date": str(to_date),
        "vendor": vendor,
        "pan": identity.get("pan") or "",
        "linked_suppliers": suppliers,
        "rows": rows,
        "totals_by_currency": totals,
        "purchase_orders": purchase_orders,
        "po_totals_by_currency": summarize_po_rows(purchase_orders),
        "tds_position": _tds_position_summary(vendor, purchase_orders),
    }


def build_history_rows(entries, deductions_by_entry, po_refs_by_entry, company_currency, current_po=None):
    """Pure helper: turn Payment Entry records into history rows and per-currency totals.

    ``deductions_by_entry`` maps entry name to the deduction total in company currency.
    ``company_currency`` maps company name to its default currency.
    """
    rows = []
    totals = OrderedDict()

    for e in entries:
        currency = e.get("paid_from_account_currency") or company_currency.get(e.get("company")) or ""
        rate = flt(e.get("source_exchange_rate")) or 1.0
        raw_base_net_after_tax = e.get("base_paid_amount_after_tax")
        net = (
            flt(flt(raw_base_net_after_tax) / rate, 2)
            if raw_base_net_after_tax is not None
            else flt(e.get("paid_amount"), 2)
        )
        base_deduction = flt(deductions_by_entry.get(e.get("name")))
        if company_currency.get(e.get("company")) and currency != company_currency.get(e.get("company")):
            deduction = flt(base_deduction / rate, 2)
        else:
            deduction = flt(base_deduction, 2)
        gross = flt(net + deduction, 2)
        po_refs = po_refs_by_entry.get(e.get("name")) or []

        rows.append(
            {
                "payment_date": str(e.get("posting_date")),
                "voucher_reference": e.get("name"),
                "bank_reference": e.get("reference_no") or "",
                "po_reference": ", ".join(po_refs),
                "company": e.get("company"),
                "currency": currency,
                "gross_amount": gross,
                "deduction_amount": deduction,
                "net_paid_amount": net,
                "is_current_po": bool(current_po and current_po in po_refs),
            }
        )

        t = totals.setdefault(
            currency,
            {
                "currency": currency,
                "gross_amount": 0.0,
                "deduction_amount": 0.0,
                "net_paid_amount": 0.0,
                "count": 0,
            },
        )
        t["gross_amount"] = flt(t["gross_amount"] + gross, 2)
        t["deduction_amount"] = flt(t["deduction_amount"] + deduction, 2)
        t["net_paid_amount"] = flt(t["net_paid_amount"] + net, 2)
        t["count"] += 1

    total_list = []
    for t in totals.values():
        t["cumulative_fy_total"] = t["net_paid_amount"]
        total_list.append(t)
    return rows, total_list


def _get_base_deductions(entry_names):
    """Deduction rows (non exchange gain/loss) + "Deduct" tax rows, in company currency, per entry."""
    result = {}
    if not entry_names:
        return result

    for r in frappe.db.sql(
        """
		SELECT parent, SUM(amount) AS amt
		FROM `tabPayment Entry Deduction`
		WHERE parenttype = 'Payment Entry' AND parent IN %(names)s AND IFNULL(is_exchange_gain_loss, 0) = 0
		GROUP BY parent
		""",
        {"names": entry_names},
        as_dict=True,
    ):
        result[r.parent] = flt(result.get(r.parent)) + flt(r.amt)

    for r in frappe.db.sql(
        """
		SELECT parent, SUM(base_tax_amount) AS amt
		FROM `tabAdvance Taxes and Charges`
		WHERE parenttype = 'Payment Entry' AND parent IN %(names)s AND add_deduct_tax = 'Deduct'
		GROUP BY parent
		""",
        {"names": entry_names},
        as_dict=True,
    ):
        result[r.parent] = flt(result.get(r.parent)) + flt(r.amt)

    return result


def _get_company_currencies(companies):
    companies = [c for c in companies if c]
    if not companies:
        return {}
    return dict(
        frappe.get_all(
            "Company",
            filters={"name": ["in", companies]},
            fields=["name", "default_currency"],
            as_list=True,
        )
    )


def publish_vendor_history_refresh(doc, method=None):
    """Payment Entry on_submit / on_cancel: tell open PO forms of this vendor to reload the history."""
    if doc.get("party_type") != "Supplier" or doc.get("payment_type") != "Pay" or not doc.get("party"):
        return
    frappe.publish_realtime(REALTIME_EVENT, {"vendor": doc.party}, after_commit=True)


# ---------------------------------------------------------------------------
# PO-level history (shared with the Vendor PO Payment Report)
# ---------------------------------------------------------------------------


def _get_deduction_split(entry_names):
    """Per Payment Entry (company currency): TDS ("Deduct" tax rows mentioning TDS) vs other deductions."""
    result = {}
    if not entry_names:
        return result
    for r in frappe.db.sql(
        """
		SELECT parent,
			SUM(CASE WHEN UPPER(IFNULL(description, '')) LIKE '%%TDS%%' THEN base_tax_amount ELSE 0 END) AS tds,
			SUM(CASE WHEN UPPER(IFNULL(description, '')) LIKE '%%TDS%%' THEN 0 ELSE base_tax_amount END) AS other
		FROM `tabAdvance Taxes and Charges`
		WHERE parenttype = 'Payment Entry' AND parent IN %(names)s AND add_deduct_tax = 'Deduct'
		GROUP BY parent
		""",
        {"names": tuple(entry_names)},
        as_dict=True,
    ):
        result[r.parent] = {"tds": flt(r.tds), "other_tax": flt(r.other), "pe_deductions": 0.0}
    for r in frappe.db.sql(
        """
		SELECT parent, SUM(amount) AS amt
		FROM `tabPayment Entry Deduction`
		WHERE parenttype = 'Payment Entry' AND parent IN %(names)s AND IFNULL(is_exchange_gain_loss, 0) = 0
		GROUP BY parent
		""",
        {"names": tuple(entry_names)},
        as_dict=True,
    ):
        result.setdefault(r.parent, {"tds": 0.0, "other_tax": 0.0, "pe_deductions": 0.0})["pe_deductions"] = flt(r.amt)
    return result


def get_po_payment_totals(po_names):
    """Payments recorded against each PO.

    gross settled = paid amount + deduction-table rows (what reduces the PO balance);
    TDS / other deductions are withheld; net = cash paid to the vendor.
    Draft (not yet approved) Payment Entries are reported separately as pending.
    """
    po_names = [p for p in po_names if p]
    totals = {
        p: {
            "gross_paid": 0.0, "pending_paid": 0.0, "tds_deducted": 0.0, "other_deductions": 0.0,
            "net_paid": 0.0, "instalments": 0, "first_payment_date": None, "last_payment_date": None,
            "payment_entries": [],
        }
        for p in po_names
    }
    if not po_names:
        return totals

    # Same PO linkage the rest of the app uses (link fields, references, invoices, remarks).
    vendors = frappe.get_all("Vendor Purchase Order", filters={"name": ["in", po_names]}, pluck="vendor", distinct=True)
    wanted = set(po_names)
    links = []
    for pe in frappe.get_all(
        "Payment Entry",
        filters={"docstatus": ["<", 2], "party_type": "Supplier", "payment_type": "Pay", "party": ["in", [v for v in vendors if v]]},
        fields=["name", "docstatus", "paid_amount", "posting_date"],
        order_by="posting_date asc, name asc",
    ):
        doc = frappe.get_doc("Payment Entry", pe.name)
        linked = sorted(get_linked_vendor_purchase_orders(doc))
        hits = [po for po in linked if po in wanted]
        if not hits:
            continue
        allocated = {
            row.reference_name: flt(row.allocated_amount)
            for row in (doc.get("references") or [])
            if row.reference_doctype == "Vendor Purchase Order" and row.reference_name in wanted
        }
        for po in hits:
            if len(linked) == 1:
                amount = flt(pe.paid_amount)
            else:
                amount = allocated.get(po) or flt(pe.paid_amount) / len(linked)
            links.append(frappe._dict(pe=pe.name, po=po, docstatus=pe.docstatus, amount=amount,
                                      posting_date=pe.posting_date, share=amount / flt(pe.paid_amount) if flt(pe.paid_amount) else 1.0))

    split = _get_deduction_split(list({r.pe for r in links if r.docstatus == 1}))
    for r in links:
        t = totals.get(r.po)
        if t is None:
            continue
        if r.docstatus == 0:
            t["pending_paid"] = flt(t["pending_paid"] + flt(r.amount), 2)
            continue
        d = split.get(r.pe, {})
        share = flt(r.get("share")) or 1.0
        gross = flt(flt(r.amount) + flt(d.get("pe_deductions")) * share, 2)
        tds = flt(flt(d.get("tds")) * share, 2)
        other = flt((flt(d.get("other_tax")) + flt(d.get("pe_deductions"))) * share, 2)
        t["gross_paid"] = flt(t["gross_paid"] + gross, 2)
        t["tds_deducted"] = flt(t["tds_deducted"] + tds, 2)
        t["other_deductions"] = flt(t["other_deductions"] + other, 2)
        t["net_paid"] = flt(t["net_paid"] + gross - tds - other, 2)
        t["instalments"] += 1
        date = str(r.posting_date) if r.posting_date else None
        t["first_payment_date"] = t["first_payment_date"] or date
        t["last_payment_date"] = date or t["last_payment_date"]
        t["payment_entries"].append({"name": r.pe, "date": date, "gross": gross, "tds": tds, "net": flt(gross - tds - other, 2)})
    return totals


def get_po_schedules(po_names):
    """Payment schedule (instalments with due dates) per PO."""
    schedules = {p: [] for p in po_names}
    if not po_names:
        return schedules
    for r in frappe.get_all(
        "Payment Schedule",
        filters={"parenttype": "Vendor Purchase Order", "parent": ["in", list(po_names)]},
        fields=["parent", "idx", "payment_term", "due_date", "invoice_portion", "payment_amount", "paid_amount", "outstanding"],
        order_by="parent asc, idx asc",
    ):
        schedules.setdefault(r.parent, []).append(
            {
                "term": r.payment_term or _("Instalment {0}").format(r.idx),
                "due_date": str(r.due_date) if r.due_date else "",
                "portion": flt(r.invoice_portion, 2),
                "amount": flt(r.payment_amount, 2),
                "paid": flt(r.paid_amount, 2),
                "outstanding": flt(r.outstanding, 2),
            }
        )
    return schedules


PO_FIELDS = [
    "name", "ref_number", "vendor", "company", "po_type", "po_date", "creation", "docstatus", "workflow_state",
    "currency", "taxable_value", "tax_amount", "grand_total", "cumulative_items_total", "advance_amount",
    "advance_percentage", "expected_delivery", "payment_status",
]


def build_po_rows(pos, current_po=None):
    """PO rows with base / gross values, advance, TDS (due and withheld), instalments, due dates,
    paid and remaining balance. ``pos`` are PO records carrying ``PO_FIELDS``."""
    from sarveksha_erp.payment_tracking.tds_engine import (
        build_fy_tds_schedule,
        get_linked_suppliers,
        get_po_base_value,
        get_supplier_tds_settings,
        get_vendor_fy_pos,
    )
    from sarveksha_erp.payment_tracking.tds_engine import get_financial_year_bounds as tds_fy_bounds

    names = [p.name for p in pos]
    totals = get_po_payment_totals(names)
    schedules = get_po_schedules(names)

    # TDS due per PO from the FY threshold engine: one walk per (vendor PAN group, FY).
    tds_due, walked, linked_cache = {}, {}, {}
    for p in pos:
        fy_start, fy_end, _label = tds_fy_bounds(p.po_date or p.creation)
        if p.vendor not in linked_cache:
            linked_cache[p.vendor] = get_linked_suppliers(p.vendor)[0]
        suppliers = linked_cache[p.vendor]
        key = (tuple(sorted(suppliers)), fy_start)
        if key not in walked:
            settings = get_supplier_tds_settings(p.vendor)
            fy_rows = get_vendor_fy_pos(suppliers, fy_start, fy_end)
            schedule = build_fy_tds_schedule(fy_rows, settings["threshold"], settings["rate"])
            walked[key] = (settings, {r["po_name"]: r for r in schedule})
        settings, by_po = walked[key]
        entry = by_po.get(p.name)
        tds_due[p.name] = {
            "rate": settings["rate"],
            "taxable_base": entry["taxable_base"] if entry else 0.0,
            "tds_due": entry["tds_amount"] if entry else 0.0,
        }

    rows = []
    for p in pos:
        t = totals.get(p.name, {})
        grand_total = flt(p.grand_total, 2)
        sched = schedules.get(p.name) or []
        if not sched and flt(p.advance_amount) > 0:
            adv_pct = flt(p.advance_percentage, 2)
            sched = [
                {"term": _("Advance"), "due_date": str(p.po_date or ""), "portion": adv_pct,
                 "amount": flt(p.advance_amount, 2), "paid": 0.0, "outstanding": 0.0},
                {"term": _("Balance"), "due_date": str(p.expected_delivery or ""), "portion": flt(100 - adv_pct, 2),
                 "amount": flt(grand_total - flt(p.advance_amount), 2), "paid": 0.0, "outstanding": 0.0},
            ]
        gross_paid = flt(t.get("gross_paid"), 2)
        balance = flt(max(grand_total - gross_paid, 0.0), 2)
        dated = [s for s in sched if s["due_date"]]
        tds = tds_due.get(p.name, {})
        rows.append(
            {
                "po_name": p.name,
                "ref_number": p.ref_number or p.name,
                "vendor": p.vendor,
                "company": p.company,
                "po_type": p.po_type or "",
                "po_date": str(p.po_date or ""),
                "workflow_state": p.workflow_state or "",
                "payment_status": p.payment_status or "Pending",
                "currency": p.currency or "",
                "base_value": get_po_base_value(p),
                "gst_amount": flt(p.tax_amount, 2),
                "gross_value": grand_total,
                "advance_amount": flt(p.advance_amount, 2),
                "advance_percentage": flt(p.advance_percentage, 2),
                "tds_rate": tds.get("rate", 0.0),
                "tds_taxable_base": tds.get("taxable_base", 0.0),
                "tds_due": tds.get("tds_due", 0.0),
                "tds_deducted": flt(t.get("tds_deducted"), 2),
                "other_deductions": flt(t.get("other_deductions"), 2),
                "gross_paid": gross_paid,
                "net_paid": flt(t.get("net_paid"), 2),
                "pending_approval": flt(t.get("pending_paid"), 2),
                "balance": balance,
                "instalments_paid": t.get("instalments", 0),
                "instalments_planned": len(sched),
                "first_payment_date": t.get("first_payment_date") or "",
                "last_payment_date": t.get("last_payment_date") or "",
                "next_due_date": dated[min(t.get("instalments", 0), len(dated) - 1)]["due_date"] if dated and balance > 0 else "",
                "schedule": sched,
                "payment_entries": t.get("payment_entries", []),
                "is_current_po": bool(current_po and p.name == current_po),
            }
        )
    return rows


def get_vendor_fy_po_rows(suppliers, from_date, to_date, current_po=None):
    """The vendor's (non-cancelled) POs dated inside the FY, oldest first."""
    if not suppliers:
        return []
    pos = frappe.get_all(
        "Vendor Purchase Order",
        filters={
            "vendor": ["in", list(suppliers)],
            "docstatus": ["<", 2],
            "po_date": ["between", [from_date, to_date]],
        },
        fields=PO_FIELDS,
        order_by="po_date asc, creation asc",
    )
    pos = [p for p in pos if (p.workflow_state or "") != "Cancelled"]
    return build_po_rows(pos, current_po=current_po)


PO_TOTAL_KEYS = (
    "base_value", "gst_amount", "gross_value", "advance_amount", "tds_due", "tds_deducted",
    "other_deductions", "gross_paid", "net_paid", "pending_approval", "balance",
)


def summarize_po_rows(po_rows):
    totals = OrderedDict()
    for r in po_rows:
        t = totals.setdefault(r["currency"], dict({"currency": r["currency"], "count": 0}, **{k: 0.0 for k in PO_TOTAL_KEYS}))
        t["count"] += 1
        for k in PO_TOTAL_KEYS:
            t[k] = flt(t[k] + flt(r.get(k)), 2)
    return list(totals.values())


def _tds_position_summary(vendor, po_rows):
    """FY threshold position. Only approved POs (and the PO being viewed) count towards it."""
    from sarveksha_erp.payment_tracking.tds_engine import get_supplier_tds_settings

    settings = get_supplier_tds_settings(vendor)
    counted = [r for r in po_rows if r["workflow_state"] == "Approved" or r["is_current_po"]]
    fy_base = flt(sum(r["base_value"] for r in counted), 2)
    return {
        "applicable": settings["applicable"],
        "rate": settings["rate"],
        "threshold": settings["threshold"],
        "fy_base_total": fy_base,
        "threshold_remaining": flt(max(settings["threshold"] - fy_base, 0.0), 2),
        "threshold_exhausted": bool(settings["threshold"] and fy_base >= settings["threshold"]),
        "taxable_base_total": flt(sum(r["tds_taxable_base"] for r in counted), 2),
        "tds_due_total": flt(sum(r["tds_due"] for r in counted), 2),
        "tds_deducted_total": flt(sum(r["tds_deducted"] for r in po_rows), 2),
    }
