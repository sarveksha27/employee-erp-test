# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Part 3 / Member 1 — Finance Clerk Payment Summary & Installment Breakup.

Shown on Approved Vendor Purchase Orders. For the current installment it gives:

- Grand Total of the PO
- Agreed Advance / Milestone Percentage for this installment
- Amount to Be Paid Now  = Grand Total x percentage / 100, capped at what is still unpaid
- Remaining Balance Preview = Grand Total - already settled - Amount to Be Paid Now
- A written Payment Summary / Remarks entered by the Finance Clerk

"Already settled" counts submitted Payment Entries linked to the PO (same linking rule as the
FY history card and the company dashboard), gross of any deductions / TDS on those entries,
because deductions also settle vendor liability against the PO.

The default percentage comes from the PO's Payment Schedule (the next milestone that is not
yet fully settled); without a schedule it is the PO's Advance % for the first payment, and
whatever is left for later payments. The Finance Clerk can override it when saving.

Data contract (Contract A): po_reference, vendor, grand_total, advance_or_milestone_percent,
amount_to_pay_now, remaining_balance_preview, payment_summary_remarks.
"""

import frappe
from frappe import _
from frappe.utils import cstr, flt, now_datetime

from sarveksha_erp.payment_tracking.events.payment_entry_events import get_linked_vendor_purchase_orders

VIEW_ROLES = {"Accounts Clerk", "Accounts Manager", "Accounts User", "System Manager"}
EDIT_ROLES = {"Accounts Clerk", "Accounts Manager", "System Manager"}

SOURCE_SCHEDULE = "Payment Schedule"
SOURCE_ADVANCE = "Advance %"
SOURCE_BALANCE = "Remaining Balance"
SOURCE_SAVED = "Saved by Finance"

MAX_REMARKS_LENGTH = 2000


# ─── Pure calculation helpers (unit tested without the database) ─────────────


def calculate_installment(grand_total, percent, already_paid=0.0):
    """Installment amount and remaining balance preview for one installment.

    amount_to_pay_now = grand_total x percent / 100, never more than what is still unpaid.
    remaining_balance_preview = grand_total - already_paid - amount_to_pay_now (never < 0).
    """
    grand_total = flt(grand_total, 2)
    percent = flt(percent, 4)
    already_paid = flt(already_paid, 2)

    if grand_total < 0:
        frappe.throw(_("Grand Total cannot be negative."), frappe.ValidationError)
    if percent < 0 or percent > 100:
        frappe.throw(
            _("Advance / Milestone Percentage must be between 0 and 100."), frappe.ValidationError
        )
    if already_paid < 0:
        frappe.throw(_("Already paid amount cannot be negative."), frappe.ValidationError)

    unpaid = flt(max(grand_total - already_paid, 0.0), 2)
    amount_now = flt(min(flt(grand_total * percent / 100.0, 2), unpaid), 2)
    remaining = flt(max(unpaid - amount_now, 0.0), 2)
    return {
        "grand_total": grand_total,
        "advance_or_milestone_percent": percent,
        "already_paid": already_paid,
        "balance_before_installment": unpaid,
        "amount_to_pay_now": amount_now,
        "remaining_balance_preview": remaining,
    }


def suggest_installment_percent(grand_total, already_paid, schedule_rows=None, advance_percent=0.0):
    """Default percentage (and a label for where it came from) for the current installment.

    ``schedule_rows``: dicts with ``invoice_portion`` / ``payment_amount`` and optional
    ``payment_term`` / ``description``, in schedule order. Payments settle rows in order;
    the first row that still has an unpaid part is the current milestone, and the
    suggested percent is that unpaid part as a share of the Grand Total.
    """
    grand_total = flt(grand_total, 2)
    already_paid = flt(already_paid, 2)
    if grand_total <= 0:
        return {"percent": 0.0, "source": SOURCE_BALANCE, "milestone": ""}

    rows = [r for r in (schedule_rows or []) if flt(r.get("invoice_portion")) > 0 or flt(r.get("payment_amount")) > 0]
    if rows:
        cumulative = 0.0
        for r in rows:
            amount = flt(r.get("payment_amount")) or flt(grand_total * flt(r.get("invoice_portion")) / 100.0, 2)
            prev = cumulative
            cumulative = flt(cumulative + amount, 2)
            unpaid_in_row = flt(cumulative - max(already_paid, prev), 2)
            if unpaid_in_row <= 0:
                continue
            label = cstr(r.get("payment_term") or r.get("description") or "").strip()
            if unpaid_in_row >= flt(amount, 2) and flt(r.get("invoice_portion")) > 0:
                percent = flt(r.get("invoice_portion"), 4)
            else:
                percent = flt(unpaid_in_row / grand_total * 100.0, 4)
            return {"percent": percent, "source": SOURCE_SCHEDULE, "milestone": label}
        return {"percent": 0.0, "source": SOURCE_SCHEDULE, "milestone": ""}

    if already_paid <= 0 and flt(advance_percent) > 0:
        return {"percent": flt(advance_percent, 4), "source": SOURCE_ADVANCE, "milestone": ""}

    unpaid = max(grand_total - already_paid, 0.0)
    return {"percent": flt(unpaid / grand_total * 100.0, 4), "source": SOURCE_BALANCE, "milestone": ""}


def build_payment_summary(po, already_paid=0.0, in_process=0.0, schedule_rows=None):
    """Contract A payload for a PO-like mapping (dict or Document)."""
    grand_total = flt(po.get("grand_total"), 2)
    suggestion = suggest_installment_percent(
        grand_total, already_paid, schedule_rows, po.get("advance_percentage")
    )

    # A saved installment applies only while nothing more has been settled since it was saved;
    # once that installment is paid the next one is suggested again from the schedule.
    saved_percent = flt(po.get("advance_or_milestone_percent"))
    saved_is_current = (
        bool(po.get("payment_summary_updated_on"))
        and saved_percent > 0
        and abs(flt(po.get("payment_summary_paid_basis")) - flt(already_paid)) < 0.01
    )
    if saved_is_current:
        percent = flt(saved_percent, 4)
        source = SOURCE_SAVED
    else:
        percent = suggestion["percent"]
        source = suggestion["source"]

    calc = calculate_installment(grand_total, percent, already_paid)
    calc.update(
        {
            "po_reference": po.get("name"),
            "ref_number": po.get("ref_number") or "",
            "vendor": po.get("vendor"),
            "currency": po.get("currency") or "",
            "percent_source": source,
            "milestone": suggestion["milestone"],
            "suggested_percent": suggestion["percent"],
            "saved_summary_is_current": saved_is_current,
            "in_process_amount": flt(in_process, 2),
            "payment_summary_remarks": po.get("payment_summary_remarks") or "",
            "payment_summary_updated_by": po.get("payment_summary_updated_by") or "",
            "payment_summary_updated_on": cstr(po.get("payment_summary_updated_on") or ""),
        }
    )
    return calc


# ─── Database access ──────────────────────────────────────────────────────────


def _has_role(roles, user=None):
    user = user or frappe.session.user
    if user == "Administrator":
        return True
    return bool(roles.intersection(frappe.get_roles(user)))


def _check_view_access():
    if not _has_role(VIEW_ROLES):
        frappe.throw(_("Only Finance users can view the PO Payment Summary."), frappe.PermissionError)


def _check_edit_access():
    if not _has_role(EDIT_ROLES):
        frappe.throw(
            _("Only the Finance Clerk / Accounts Manager can update the PO Payment Summary."),
            frappe.PermissionError,
        )


def _get_approved_po(po_name):
    if not po_name or not frappe.db.exists("Vendor Purchase Order", po_name):
        frappe.throw(_("Vendor Purchase Order {0} not found.").format(po_name), frappe.DoesNotExistError)
    po = frappe.get_doc("Vendor Purchase Order", po_name)
    if po.docstatus == 2 or (po.get("workflow_state") or "") != "Approved":
        frappe.throw(
            _("Payment Summary is available only on Approved Purchase Orders."), frappe.ValidationError
        )
    return po


def _entry_amount_in_currency(pe, currency):
    if currency and pe.get("paid_from_account_currency") == currency:
        return flt(pe.get("paid_amount"))
    if currency and pe.get("paid_to_account_currency") == currency:
        return flt(pe.get("received_amount"))
    return flt(pe.get("paid_amount"))


def _entry_deductions(pe, currency):
    """Deductions / TDS on a Payment Entry, in the PO currency where possible."""
    base = 0.0
    for row in pe.get("deductions") or []:
        if not row.get("is_exchange_gain_loss"):
            base += flt(row.get("amount"))
    for row in pe.get("taxes") or []:
        if row.get("add_deduct_tax") == "Deduct":
            base += flt(row.get("base_tax_amount"))
    if not base:
        return 0.0
    company_currency = frappe.get_cached_value("Company", pe.get("company"), "default_currency")
    rate = flt(pe.get("source_exchange_rate")) or 1.0
    if currency and company_currency and currency != company_currency:
        return flt(base / rate, 2)
    return flt(base, 2)


def get_po_settled_amounts(po):
    """(settled, in_process) for a PO from linked Payment Entries.

    settled = submitted entries (net paid + deductions); in_process = draft entries (net).
    A payment linked to several POs counts against the first PO in sorted order, matching
    the company payment dashboard, so it is never counted twice.
    """
    settled = 0.0
    in_process = 0.0
    if not po.get("vendor"):
        return settled, in_process

    names = frappe.get_all(
        "Payment Entry",
        filters={
            "payment_type": "Pay",
            "party_type": "Supplier",
            "party": po.vendor,
            "docstatus": ["in", [0, 1]],
        },
        pluck="name",
        order_by="posting_date asc, name asc",
    )
    for name in names:
        pe = frappe.get_doc("Payment Entry", name)
        linked = sorted(get_linked_vendor_purchase_orders(pe))
        if not linked or linked[0] != po.name:
            continue
        amount = _entry_amount_in_currency(pe, po.get("currency"))
        if pe.docstatus == 1:
            settled += amount + _entry_deductions(pe, po.get("currency"))
        else:
            in_process += amount
    return flt(settled, 2), flt(in_process, 2)


def _schedule_rows(po):
    return [
        {
            "invoice_portion": row.get("invoice_portion"),
            "payment_amount": row.get("payment_amount"),
            "payment_term": row.get("payment_term"),
            "description": row.get("description"),
        }
        for row in (po.get("payment_schedule") or [])
    ]


# ─── Whitelisted API ──────────────────────────────────────────────────────────


@frappe.whitelist()
def get_po_payment_summary(po_name):
    """Live Payment Summary & Installment Breakup for an Approved PO (Contract A + extras)."""
    _check_view_access()
    po = _get_approved_po(po_name)
    settled, in_process = get_po_settled_amounts(po)
    summary = build_payment_summary(po, settled, in_process, _schedule_rows(po))
    summary["can_edit"] = _has_role(EDIT_ROLES)
    return summary


@frappe.whitelist()
def preview_po_installment(po_name, percent):
    """Live preview for the edit dialog: amount now and remaining balance for ``percent``."""
    _check_view_access()
    po = _get_approved_po(po_name)
    settled, _in_process = get_po_settled_amounts(po)
    return calculate_installment(po.grand_total, percent, settled)


@frappe.whitelist(methods=["POST"])
def save_po_payment_summary(po_name, percent, remarks):
    """Persist the Finance Clerk's installment percentage and written Payment Summary / Remarks."""
    _check_edit_access()
    remarks = cstr(remarks).strip()
    if not remarks:
        frappe.throw(_("Payment Summary / Remarks is required."), frappe.ValidationError)
    if len(remarks) > MAX_REMARKS_LENGTH:
        frappe.throw(
            _("Payment Summary / Remarks cannot exceed {0} characters.").format(MAX_REMARKS_LENGTH),
            frappe.ValidationError,
        )

    po = _get_approved_po(po_name)
    settled, _in_process = get_po_settled_amounts(po)
    calc = calculate_installment(po.grand_total, percent, settled)
    if calc["balance_before_installment"] <= 0:
        frappe.throw(_("This Purchase Order has no remaining balance to pay."), frappe.ValidationError)
    if calc["amount_to_pay_now"] <= 0:
        frappe.throw(_("Amount to Be Paid Now must be greater than zero."), frappe.ValidationError)

    values = {
        "advance_or_milestone_percent": calc["advance_or_milestone_percent"],
        "amount_to_pay_now": calc["amount_to_pay_now"],
        "remaining_balance_preview": calc["remaining_balance_preview"],
        "payment_summary_remarks": remarks,
        "payment_summary_paid_basis": settled,
        "payment_summary_updated_by": frappe.session.user,
        "payment_summary_updated_on": now_datetime(),
    }
    # Approved POs are submitted; these fields are allow_on_submit and set directly so the
    # Finance Clerk does not need write access to the rest of the PO.
    po.db_set(values, update_modified=True)

    currency = po.get("currency")
    po.add_comment(
        "Info",
        _("Payment Summary updated by {0}: {1}% of {2} = {3} to be paid now; balance after this installment {4}. Remarks: {5}").format(
            frappe.session.user,
            flt(calc["advance_or_milestone_percent"], 2),
            frappe.utils.fmt_money(calc["grand_total"], currency=currency),
            frappe.utils.fmt_money(calc["amount_to_pay_now"], currency=currency),
            frappe.utils.fmt_money(calc["remaining_balance_preview"], currency=currency),
            frappe.utils.escape_html(remarks),
        ),
    )
    po.notify_update()
    return get_po_payment_summary(po_name)
