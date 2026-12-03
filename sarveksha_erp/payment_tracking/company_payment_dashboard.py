# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Company Payment Dashboard (finance only).

One row per paying Sarveksha company (the PO's ``company``) and currency across Approved,
non-cancelled Vendor Purchase Orders: PO value, paid (submitted Payment Entries), in process
(draft Payment Entries), paid in the current Financial Year, remaining, next due date / amount
and overdue amount. Each row drills down to the POs (and vendors) behind it.

- Payment Entries are tied to POs with ``get_linked_vendor_purchase_orders`` (same rule as the
  per-PO FY history card). A payment linked to several POs counts once, against the first PO
  in sorted order, so totals are never doubled.
- Due dates come only from the PO's own Payment Schedule; POs without one are "Not scheduled".
"""

from collections import OrderedDict, defaultdict

import frappe
from frappe.utils import flt, getdate, nowdate

from sarveksha_erp.payment_tracking.events.payment_entry_events import get_linked_vendor_purchase_orders
from sarveksha_erp.payment_tracking.vendor_fy_payment_history import _check_access, get_financial_year_bounds

STATUS_OVERDUE = "Overdue"
STATUS_DUE = "Due"
STATUS_PAID = "Paid"
STATUS_NOT_SCHEDULED = "Not scheduled"

SHOW_ALL = "All"
SHOW_WITH_DUES = "With dues"
SHOW_OVERDUE = "Overdue only"

CHART_LIMIT = 10


def compute_schedule_status(schedule_rows, paid, today):
    """Next due date / amount and overdue amount for one PO.

    ``schedule_rows``: iterable of dicts with ``due_date`` and ``payment_amount``.
    Payments are applied to schedule rows in due-date order.
    """
    today = getdate(today)
    paid = flt(paid)
    rows = sorted(
        (r for r in schedule_rows or [] if r.get("due_date") and flt(r.get("payment_amount")) > 0),
        key=lambda r: getdate(r.get("due_date")),
    )
    result = {"next_due_date": None, "next_due_amount": 0.0, "overdue_amount": 0.0, "status": None}
    if not rows:
        result["status"] = STATUS_NOT_SCHEDULED
        return result

    cumulative = 0.0
    for r in rows:
        prev = cumulative
        cumulative = flt(cumulative + flt(r.get("payment_amount")), 2)
        unpaid = flt(max(cumulative - max(paid, prev), 0.0), 2)
        if unpaid <= 0:
            continue
        due = getdate(r.get("due_date"))
        if result["next_due_date"] is None:
            result["next_due_date"] = str(due)
            result["next_due_amount"] = unpaid
        if due < today:
            result["overdue_amount"] = flt(result["overdue_amount"] + unpaid, 2)

    if result["overdue_amount"] > 0:
        result["status"] = STATUS_OVERDUE
    elif result["next_due_date"]:
        result["status"] = STATUS_DUE
    else:
        result["status"] = STATUS_PAID
    return result


def build_po_row(po, schedule_rows, paid, in_process, today, fy_paid=0.0):
    grand_total = flt(po.get("grand_total"), 2)
    paid = flt(paid, 2)
    remaining = flt(max(grand_total - paid, 0.0), 2)
    sched = compute_schedule_status(schedule_rows, paid, today)
    status = sched["status"]
    if remaining <= 0:
        status = STATUS_PAID
    return {
        "po": po.get("name"),
        "ref_number": po.get("ref_number") or "",
        "company": po.get("company"),
        "vendor": po.get("vendor"),
        "po_date": str(po.get("po_date")) if po.get("po_date") else "",
        "currency": po.get("currency") or "",
        "grand_total": grand_total,
        "paid": paid,
        "in_process": flt(in_process, 2),
        "fy_paid": flt(fy_paid, 2),
        "remaining": remaining,
        "next_due_date": sched["next_due_date"] if remaining > 0 else None,
        "next_due_amount": sched["next_due_amount"] if remaining > 0 else 0.0,
        "overdue_amount": sched["overdue_amount"] if remaining > 0 else 0.0,
        "status": status,
    }


def _group_status(pos):
    statuses = {p["status"] for p in pos}
    if STATUS_OVERDUE in statuses:
        return STATUS_OVERDUE
    if STATUS_DUE in statuses:
        return STATUS_DUE
    if STATUS_NOT_SCHEDULED in statuses:
        return STATUS_NOT_SCHEDULED
    return STATUS_PAID


def aggregate_companies(po_rows_by_company):
    """Roll PO rows up to one row per (paying company, currency) and compute KPIs per currency.

    ``po_rows_by_company``: {(company, currency): [po_row, ...]}
    """
    companies = []
    for (company, currency), pos in po_rows_by_company.items():
        pos = sorted(pos, key=lambda p: (p["next_due_date"] or "9999-12-31", p["po"]))
        due_dates = [p["next_due_date"] for p in pos if p["next_due_date"]]
        next_due_date = min(due_dates) if due_dates else None
        companies.append(
            {
                "company": company,
                "currency": currency,
                "po_count": len(pos),
                "vendor_count": len({p["vendor"] for p in pos if p.get("vendor")}),
                "grand_total": flt(sum(p["grand_total"] for p in pos), 2),
                "paid": flt(sum(p["paid"] for p in pos), 2),
                "in_process": flt(sum(p["in_process"] for p in pos), 2),
                "fy_paid": flt(sum(p["fy_paid"] for p in pos), 2),
                "remaining": flt(sum(p["remaining"] for p in pos), 2),
                "next_due_date": next_due_date,
                "next_due_amount": flt(
                    sum(p["next_due_amount"] for p in pos if p["next_due_date"] == next_due_date), 2
                )
                if next_due_date
                else 0.0,
                "overdue_amount": flt(sum(p["overdue_amount"] for p in pos), 2),
                "status": _group_status(pos),
                "pos": pos,
            }
        )

    status_rank = {STATUS_OVERDUE: 0, STATUS_DUE: 1, STATUS_NOT_SCHEDULED: 2, STATUS_PAID: 3}
    companies.sort(key=lambda c: (status_rank.get(c["status"], 9), -c["remaining"], c["company"]))

    kpis = OrderedDict()
    for v in companies:
        k = kpis.setdefault(
            v["currency"],
            {
                "currency": v["currency"],
                "grand_total": 0.0,
                "paid": 0.0,
                "in_process": 0.0,
                "fy_paid": 0.0,
                "remaining": 0.0,
                "overdue_amount": 0.0,
                "company_count": 0,
                "companies_with_dues": 0,
            },
        )
        for field in ("grand_total", "paid", "in_process", "fy_paid", "remaining", "overdue_amount"):
            k[field] = flt(k[field] + v[field], 2)
        k["company_count"] += 1
        if v["remaining"] > 0:
            k["companies_with_dues"] += 1

    return companies, list(kpis.values())


def filter_rows(rows, show):
    if show == SHOW_WITH_DUES:
        return [r for r in rows if r["remaining"] > 0]
    if show == SHOW_OVERDUE:
        return [r for r in rows if r["overdue_amount"] > 0]
    return rows


def build_chart(companies, currency=None):
    """Top paying companies by remaining amount, in a single currency."""
    if not currency:
        by_ccy = defaultdict(float)
        for v in companies:
            by_ccy[v["currency"]] += v["remaining"]
        currency = max(by_ccy, key=by_ccy.get) if by_ccy else None
    top = sorted(
        (v for v in companies if v["currency"] == currency and v["remaining"] > 0),
        key=lambda v: -v["remaining"],
    )[:CHART_LIMIT]
    return {
        "currency": currency,
        "labels": [v["company"] for v in top],
        "paid": [v["paid"] for v in top],
        "remaining": [v["remaining"] for v in top],
    }


@frappe.whitelist()
def get_company_payment_dashboard(company=None, currency=None, vendor=None, show=SHOW_ALL, as_of=None):
    _check_access()
    today = getdate(as_of or nowdate())
    fy_start, fy_end, fy_label = get_financial_year_bounds(today)

    po_filters = {"workflow_state": "Approved", "docstatus": ["!=", 2]}
    if company:
        po_filters["company"] = company
    if currency:
        po_filters["currency"] = currency
    if vendor:
        po_filters["vendor"] = vendor

    pos = frappe.get_all(
        "Vendor Purchase Order",
        filters=po_filters,
        fields=["name", "ref_number", "company", "vendor", "currency", "grand_total", "po_date"],
        order_by="name asc",
    )
    po_names = [p.name for p in pos]
    vendors_involved = sorted({p.vendor for p in pos if p.vendor})

    schedules = defaultdict(list)
    if po_names:
        for r in frappe.get_all(
            "Payment Schedule",
            filters={"parenttype": "Vendor Purchase Order", "parent": ["in", po_names]},
            fields=["parent", "due_date", "payment_amount"],
            order_by="idx asc",
        ):
            schedules[r.parent].append(r)

    paid_by_po, in_process_by_po, fy_paid_by_po = _collect_payments(
        vendors_involved, {p.name: p for p in pos}, fy_start, fy_end
    )

    po_rows_by_company = OrderedDict()
    for p in pos:
        row = build_po_row(
            p,
            schedules.get(p.name),
            paid_by_po.get(p.name),
            in_process_by_po.get(p.name),
            today,
            fy_paid_by_po.get(p.name),
        )
        po_rows_by_company.setdefault((p.company, p.currency or ""), []).append(row)

    companies, kpis = aggregate_companies(po_rows_by_company)
    companies = filter_rows(companies, show)

    return {
        "as_of": str(today),
        "fy_label": fy_label,
        "fy_from": str(fy_start),
        "fy_to": str(fy_end),
        "companies": companies,
        "kpis_by_currency": kpis,
        "chart": build_chart(companies, currency),
    }


def _amount_in_currency(pe, currency):
    """Payment amount expressed in the PO currency where the entry allows it."""
    if pe.paid_from_account_currency == currency:
        return flt(pe.paid_amount)
    if pe.paid_to_account_currency == currency:
        return flt(pe.received_amount)
    return flt(pe.paid_amount)


def _collect_payments(vendors, pos_by_name, fy_start, fy_end):
    paid_by_po = defaultdict(float)
    in_process_by_po = defaultdict(float)
    fy_paid_by_po = defaultdict(float)
    if not vendors:
        return paid_by_po, in_process_by_po, fy_paid_by_po

    entries = frappe.get_all(
        "Payment Entry",
        filters={
            "payment_type": "Pay",
            "party_type": "Supplier",
            "party": ["in", vendors],
            "docstatus": ["in", [0, 1]],
        },
        fields=[
            "name",
            "party",
            "docstatus",
            "posting_date",
            "paid_amount",
            "received_amount",
            "paid_from_account_currency",
            "paid_to_account_currency",
        ],
        order_by="posting_date asc, name asc",
    )

    for pe in entries:
        linked = sorted(
            n
            for n in get_linked_vendor_purchase_orders(frappe.get_doc("Payment Entry", pe.name))
            if n in pos_by_name
        )
        if not linked:
            continue
        po = pos_by_name[linked[0]]
        amount = _amount_in_currency(pe, po.currency)
        if pe.docstatus == 1:
            paid_by_po[po.name] += amount
            if pe.posting_date and fy_start <= getdate(pe.posting_date) <= fy_end:
                fy_paid_by_po[po.name] += amount
        else:
            in_process_by_po[po.name] += amount

    return paid_by_po, in_process_by_po, fy_paid_by_po
