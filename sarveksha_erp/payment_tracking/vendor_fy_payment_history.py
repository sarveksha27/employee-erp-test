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
def get_vendor_fy_payment_history(vendor, po_name=None, as_of=None):
    """Completed payments to ``vendor`` in the Financial Year containing ``as_of`` (default today)."""
    _check_access()
    if not vendor:
        frappe.throw(_("Vendor is required."), frappe.ValidationError)

    from_date, to_date, label = get_financial_year_bounds(as_of)

    after_tax_column = (
        ", base_paid_amount_after_tax"
        if frappe.db.has_column("Payment Entry", "base_paid_amount_after_tax")
        else ""
    )
    entries = frappe.db.sql(
        f"""
		SELECT name, posting_date, reference_no, company, paid_amount{after_tax_column},
			paid_from_account_currency, source_exchange_rate, remarks
		FROM `tabPayment Entry`
		WHERE docstatus = 1
			AND payment_type = 'Pay'
			AND party_type = 'Supplier'
			AND party = %(vendor)s
			AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		ORDER BY posting_date ASC, name ASC
		""",
        {"vendor": vendor, "from_date": from_date, "to_date": to_date},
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

    return {
        "financial_year_label": label,
        "from_date": str(from_date),
        "to_date": str(to_date),
        "vendor": vendor,
        "rows": rows,
        "totals_by_currency": totals,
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
