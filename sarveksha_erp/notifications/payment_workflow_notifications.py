# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Member 3 (Pavitra) — Finance & Payment Workflow Notifications (Forward & Send-Back).

Covers:
- Approved PO Finance queue transitions (``Pending Tax Verification``,
  ``Forwarded to Accounts Manager``, ``Payment Details Sent to Clerk``,
  ``Returned by Accounts Clerk``, Manager send-back to Clerk)
- ``Payment Entry`` lifecycle events (``after_insert`` Draft, ``on_update``
  Send for Approval / Reject, ``on_submit`` GL completion, ``on_cancel``)
"""

import frappe
from frappe import _
from frappe.utils import flt, fmt_money

from sarveksha_erp.notifications.dispatcher import get_users_by_role, notify_users
from sarveksha_erp.payment_tracking.events.payment_entry_events import get_linked_vendor_purchase_orders


def _get_actor():
	return getattr(getattr(frappe, "session", None), "user", None) or "Administrator"


def _po_label(po):
	return po.get("ref_number") or po.name


def _vendor_display(vendor_id):
	if not vendor_id:
		return ""
	return frappe.db.get_value("Supplier", vendor_id, "supplier_name") or vendor_id


def _pe_amount_display(doc):
	currency = (
		doc.get("paid_to_account_currency")
		or doc.get("paid_from_account_currency")
		or doc.get("party_account_currency")
		or "INR"
	)
	amt = flt(doc.get("paid_amount") or doc.get("received_amount") or 0)
	return fmt_money(amt, currency=currency)


def _po_secondary_links(po_names):
	links = []
	for po_name in sorted(po_names or []):
		if frappe.db.exists("Vendor Purchase Order", po_name):
			po_ref = frappe.db.get_value("Vendor Purchase Order", po_name, "ref_number") or po_name
			links.append(
				{
					"doctype": "Vendor Purchase Order",
					"name": po_name,
					"label": f"Open Vendor Purchase Order ({po_ref})",
				}
			)
	return links


def _get_latest_pe_comment(doc):
	if not getattr(doc, "name", None):
		return ""
	try:
		return (
			frappe.db.get_value(
				"Comment",
				{
					"reference_doctype": "Payment Entry",
					"reference_name": doc.name,
					"comment_type": "Comment",
				},
				"content",
				order_by="creation desc",
			)
			or ""
		).strip()
	except Exception:
		return ""


def notify_po_ready_for_finance(po, reforwarded=False):
	"""Notify Accounts Clerk(s) when an Approved PO enters or re-enters Finance queue."""
	po_ref = _po_label(po)
	actor = _get_actor()
	vendor_name = _vendor_display(po.get("vendor")) or "Vendor"
	total_fmt = fmt_money(flt(po.get("grand_total") or 0), currency=po.get("currency") or "INR")
	clerks = get_users_by_role("Accounts Clerk", company=po.get("company"))

	if reforwarded:
		task_msg = _("PO {0} for vendor {1} ({2}) was re-forwarded to Finance by {3}.").format(
			po_ref, vendor_name, total_fmt, actor
		)
	else:
		task_msg = _("PO {0} for vendor {1} ({2}) is approved and ready for Finance.").format(
			po_ref, vendor_name, total_fmt
		)

	return notify_users(
		recipients=clerks,
		subject=_("PO {0} Ready for Finance Tax Verification").format(po_ref),
		task_completed=task_msg,
		pending_action=_("Verify applicable taxes/TDS and prepare the installment payment."),
		doctype="Vendor Purchase Order",
		docname=po.name,
	)


def notify_taxes_verified(po, remarks=None, breakdown=None):
	"""Notify Accounts Manager(s) when Accounts Clerk verifies PO taxes & forwards.

	``breakdown`` is the clerk's payment preparation (amount due, TDS, other deductions,
	net payable); when given, the figures are included so the manager can pay directly.
	"""
	po_ref = _po_label(po)
	actor = _get_actor()
	managers = get_users_by_role("Accounts Manager", company=po.get("company"))
	task_msg = _("Taxes and deduction breakup for PO {0} verified by {1}.").format(po_ref, actor)
	pending_msg = _("Review payable amount, deductions, and approve payment release.")
	if breakdown:
		currency = po.get("currency") or "INR"

		def money(key):
			return fmt_money(flt(breakdown.get(key)), currency=currency)

		task_msg += " " + _(
			"Amount due: {0}; TDS: {1}; other deductions: {2}; net payable: {3}."
		).format(money("amount_due"), money("tds_amount"), money("other_deductions"), money("net_payable"))
		pending_msg = _("Review the prepared details and pay the net payable of {0}, then send the transaction details to the Accounts Clerk.").format(
			money("net_payable")
		)
	if remarks and str(remarks).strip():
		task_msg += f" Remarks: {str(remarks).strip()}"

	return notify_users(
		recipients=managers,
		subject=_("PO {0} Taxes Verified — Pending Payment Approval").format(po_ref),
		task_completed=task_msg,
		pending_action=pending_msg,
		doctype="Vendor Purchase Order",
		docname=po.name,
	)


def notify_manager_payment_details(po, details):
	"""Notify Accounts Clerk(s) when Accounts Manager sends payment UTR/bank details."""
	po_ref = _po_label(po)
	actor = _get_actor()
	currency = po.get("currency") or "INR"
	amt_fmt = fmt_money(flt((details or {}).get("amount") or 0), currency=currency)
	utr = (details or {}).get("reference_no") or "N/A"
	recipients = []
	if po.get("payment_forwarded_by"):
		recipients.append(po.get("payment_forwarded_by"))
	recipients.extend(get_users_by_role("Accounts Clerk", company=po.get("company")))

	return notify_users(
		recipients=recipients,
		subject=_("Payment Details Recorded for PO {0} — Create Payment Entry").format(po_ref),
		task_completed=_("Payment details for PO {0} ({1}, UTR: {2}) sent by {3}.").format(
			po_ref, amt_fmt, utr, actor
		),
		pending_action=_("Initiate and submit the Payment Entry ticket using the recorded UTR/bank details."),
		doctype="Vendor Purchase Order",
		docname=po.name,
	)


def notify_finance_send_back(po, target, reason):
	"""Notify previous actor (Accounts Clerk or Procurement) when Finance sends a PO back."""
	po_ref = _po_label(po)
	actor = _get_actor()
	company = po.get("company")

	if target == "clerk":
		recipients = []
		if po.get("payment_forwarded_by"):
			recipients.append(po.get("payment_forwarded_by"))
		recipients.extend(get_users_by_role("Accounts Clerk", company=company))
		pending_msg = _("Review Finance Manager remarks, correct tax/payment preparation details, and resubmit.")
	else:
		recipients = [u for u in (po.get("prepared_by"), po.get("owner"), po.get("verified_by"), po.get("approved_by")) if u]
		if not recipients:
			recipients = get_users_by_role(["PO Generator", "PO Approver"], company=company)
		pending_msg = _("Review Finance remarks, correct tax/invoice details, and re-forward to Accounts Clerk.")

	return notify_users(
		recipients=recipients,
		subject=_("Finance Action Sent Back for PO {0}").format(po_ref),
		task_completed=_("Finance action on PO {0} was sent back by {1}.").format(po_ref, actor),
		pending_action=pending_msg,
		doctype="Vendor Purchase Order",
		docname=po.name,
		reason=reason,
	)


def on_payment_entry_after_insert(doc, method=None):
	"""Notify Accounts Manager(s) when a Draft Payment Entry is created."""
	if getattr(doc, "docstatus", 0) != 0:
		return

	po_names = get_linked_vendor_purchase_orders(doc)
	if not po_names and doc.get("party_type") != "Supplier":
		return

	actor = _get_actor()
	amount_fmt = _pe_amount_display(doc)
	po_refs = [frappe.db.get_value("Vendor Purchase Order", p, "ref_number") or p for p in sorted(po_names)]
	po_label = ", ".join(po_refs) if po_refs else (doc.get("party") or "Supplier")
	managers = get_users_by_role("Accounts Manager", company=doc.get("company"))

	notify_users(
		recipients=managers,
		subject=_("Draft Payment Entry {0} Created for PO {1}").format(doc.name, po_label),
		task_completed=_("Draft Payment Entry {0} ({1}) created for PO {2} by {3}.").format(
			doc.name, amount_fmt, po_label, actor
		),
		pending_action=_("Verify UTR/bank details and submit the Payment Entry."),
		doctype="Payment Entry",
		docname=doc.name,
		secondary_links=_po_secondary_links(po_names),
	)


def on_payment_entry_update(doc, method=None):
	"""Notify on Payment Entry workflow transitions (Send for Approval / Reject back to Draft)."""
	if getattr(doc, "docstatus", 0) != 0:
		return

	previous = doc.get_doc_before_save() if hasattr(doc, "get_doc_before_save") else None
	if not previous:
		return

	old_state = (previous.get("workflow_state") or "Draft").strip()
	new_state = (doc.get("workflow_state") or "Draft").strip()
	if old_state == new_state:
		return

	actor = _get_actor()
	po_names = get_linked_vendor_purchase_orders(doc)
	secondary = _po_secondary_links(po_names)
	po_refs = [frappe.db.get_value("Vendor Purchase Order", p, "ref_number") or p for p in sorted(po_names)]
	po_label = ", ".join(po_refs) if po_refs else (doc.get("party") or "Supplier")
	amount_fmt = _pe_amount_display(doc)

	if old_state == "Draft" and new_state == "Pending Approval":
		managers = get_users_by_role("Accounts Manager", company=doc.get("company"))
		notify_users(
			recipients=managers,
			subject=_("Payment Entry {0} Pending Approval ({1})").format(doc.name, po_label),
			task_completed=_("Payment Entry {0} ({1}) for PO {2} was sent for approval by {3}.").format(
				doc.name, amount_fmt, po_label, actor
			),
			pending_action=_("Verify UTR/bank details and Approve & Submit the Payment Entry."),
			doctype="Payment Entry",
			docname=doc.name,
			secondary_links=secondary,
		)
		return

	if old_state == "Pending Approval" and new_state == "Draft":
		reason = _get_latest_pe_comment(doc) or _("Rejected back to Draft by Accounts Manager.")
		recipients = [doc.get("owner")] if doc.get("owner") else []
		if not recipients:
			recipients = get_users_by_role("Accounts Clerk", company=doc.get("company"))
		notify_users(
			recipients=recipients,
			subject=_("Payment Entry {0} Sent Back for Revision").format(doc.name),
			task_completed=_("Finance action on Payment Entry {0} (PO {1}) was sent back by {2}.").format(
				doc.name, po_label, actor
			),
			pending_action=_("Review Finance remarks, correct payment/UTR details, and resend for approval."),
			doctype="Payment Entry",
			docname=doc.name,
			secondary_links=secondary,
			reason=reason,
		)


def on_payment_entry_submit(doc, method=None):
	"""Notify the Payment Entry creator (Accounts Clerk) when GL posting completes."""
	if getattr(doc, "docstatus", 0) != 1:
		return

	po_names = get_linked_vendor_purchase_orders(doc)
	if not po_names and doc.get("party_type") != "Supplier":
		return

	actor = _get_actor()
	amount_fmt = _pe_amount_display(doc)
	utr = doc.get("reference_no") or doc.name
	recipients = [doc.get("owner")] if doc.get("owner") else []
	if not recipients:
		recipients = get_users_by_role("Accounts Clerk", company=doc.get("company"))

	notify_users(
		recipients=recipients,
		subject=_("Payment Entry {0} Approved & Posted ({1})").format(doc.name, amount_fmt),
		task_completed=_("Payment Entry {0} of {1} (UTR: {2}) was approved and submitted by {3}.").format(
			doc.name, amount_fmt, utr, actor
		),
		pending_action=_("No further action required. General Ledger posting complete."),
		doctype="Payment Entry",
		docname=doc.name,
		secondary_links=_po_secondary_links(po_names),
		status_label="Task Completed",
	)


def on_payment_entry_cancel(doc, method=None):
	"""Notify Finance & Procurement stakeholders when a Payment Entry is cancelled."""
	po_names = get_linked_vendor_purchase_orders(doc)
	if not po_names and doc.get("party_type") != "Supplier":
		return

	actor = _get_actor()
	amount_fmt = _pe_amount_display(doc)
	recipients = [doc.get("owner")] if doc.get("owner") else []
	recipients.extend(get_users_by_role("Accounts Clerk", company=doc.get("company")))
	for po_name in po_names:
		po_info = frappe.db.get_value(
			"Vendor Purchase Order", po_name, ["prepared_by", "owner", "verified_by"], as_dict=True
		)
		if po_info:
			recipients.extend([po_info.prepared_by, po_info.owner, po_info.verified_by])

	notify_users(
		recipients=recipients,
		subject=_("Payment Entry {0} Cancelled").format(doc.name),
		task_completed=_("Payment Entry {0} ({1}) was cancelled by {2}.").format(doc.name, amount_fmt, actor),
		pending_action=_("Review the cancelled payment and prepare a revised Payment Entry if payment is still due."),
		doctype="Payment Entry",
		docname=doc.name,
		secondary_links=_po_secondary_links(po_names),
		status_label="Sent Back for Revision",
	)
