# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Member 2 (Kshitij) — Procurement PO Workflow Notifications (Forward & Send-Back).

Hooks into ``Vendor Purchase Order`` ``on_update`` and ``on_submit`` events to send
Bell alerts (compulsory) and optional HTML emails via ``dispatcher.notify_users``
on every forward and send-back workflow transition.
"""

import frappe
from frappe import _
from frappe.utils import flt, fmt_money

from sarveksha_erp.notifications.dispatcher import (
	get_users_by_role,
	notify_users,
	resolve_override_recipients,
)


def _get_actor():
	return getattr(getattr(frappe, "session", None), "user", None) or "Administrator"


def _po_label(doc):
	return doc.get("ref_number") or doc.name


def _get_latest_comment(doc):
	if not getattr(doc, "name", None):
		return ""
	try:
		return (
			frappe.db.get_value(
				"Comment",
				{
					"reference_doctype": "Vendor Purchase Order",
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


def _generator_recipients(doc):
	recipients = [u for u in (doc.get("prepared_by"), doc.get("owner")) if u]
	if not recipients:
		recipients = get_users_by_role("PO Generator", company=doc.get("company"))
	return recipients


def on_vpo_update(doc, method=None):
	"""Handle Draft-stage forward and send-back workflow transitions on Vendor Purchase Order."""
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
	po_ref = _po_label(doc)
	company = doc.get("company")

	# 1. PO Submitted for Verification: Draft -> Generated (Yet to be Verified)
	if old_state == "Draft" and new_state == "Generated (Yet to be Verified)":
		default_recipients = get_users_by_role("PO Verifier", company=company)
		recipients, send_email, include_actor = resolve_override_recipients(
			default_recipients, company=company
		)
		notify_users(
			recipients=recipients,
			subject=_("PO {0} Submitted for Verification").format(po_ref),
			task_completed=_("PO {0} has been generated and submitted by {1}.").format(po_ref, actor),
			pending_action=_("Please review items, rates, and payment terms and verify the PO."),
			doctype="Vendor Purchase Order",
			docname=doc.name,
			include_actor=include_actor,
			send_email=send_email,
		)
		return

	# 2. PO Verified: Generated (Yet to be Verified) -> Verified (Yet to be approved)
	if old_state == "Generated (Yet to be Verified)" and new_state == "Verified (Yet to be approved)":
		default_recipients = get_users_by_role("PO Approver", company=company)
		recipients, send_email, include_actor = resolve_override_recipients(
			default_recipients, company=company
		)
		notify_users(
			recipients=recipients,
			subject=_("PO {0} Verified — Pending Approval").format(po_ref),
			task_completed=_("PO {0} has been verified by {1}.").format(po_ref, actor),
			pending_action=_("Please review and approve the PO to release it to Finance."),
			doctype="Vendor Purchase Order",
			docname=doc.name,
			include_actor=include_actor,
			send_email=send_email,
		)
		return

	# 4. Send-Back: Verifier -> Generator
	if old_state == "Generated (Yet to be Verified)" and new_state in ("Draft", "Rejected by Verifier"):
		reason = (doc.get("verifier_comments") or "").strip() or _get_latest_comment(doc) or _(
			"Sent back by Verifier for revision."
		)
		notify_users(
			recipients=_generator_recipients(doc),
			subject=_("PO {0} Sent Back by Verifier").format(po_ref),
			task_completed=_("PO {0} was sent back by Verifier {1}.").format(po_ref, actor),
			pending_action=_("Review the send-back remarks, update the PO, and resubmit for verification."),
			doctype="Vendor Purchase Order",
			docname=doc.name,
			reason=reason,
		)
		return

	# 5. Send-Back: Approver -> Verifier / Generator
	if old_state == "Verified (Yet to be approved)" and new_state in (
		"Generated (Yet to be Verified)",
		"Draft",
		"Rejected by Approver",
	):
		reason = (doc.get("approver_comments") or "").strip() or _get_latest_comment(doc) or _(
			"Sent back by Approver for revision."
		)
		recipients = []
		if doc.get("verified_by"):
			recipients.append(doc.get("verified_by"))
		else:
			recipients.extend(get_users_by_role("PO Verifier", company=company))
		recipients.extend(_generator_recipients(doc))

		notify_users(
			recipients=recipients,
			subject=_("PO {0} Sent Back by Approver").format(po_ref),
			task_completed=_("PO {0} was sent back by Approver {1}.").format(po_ref, actor),
			pending_action=_("Address the approver's remarks and re-verify/resubmit."),
			doctype="Vendor Purchase Order",
			docname=doc.name,
			reason=reason,
		)


def on_vpo_submit(doc, method=None):
	"""Handle Transition 3: PO Approved (docstatus = 1) -> notify PO Generator and Accounts Clerks."""
	if getattr(doc, "docstatus", 0) != 1:
		return
	if (doc.get("workflow_state") or "").strip() != "Approved":
		return

	actor = _get_actor()
	po_ref = _po_label(doc)
	company = doc.get("company")
	vendor_name = doc.get("vendor") or ""
	if vendor_name:
		vendor_name = frappe.db.get_value("Supplier", vendor_name, "supplier_name") or vendor_name
	currency = doc.get("currency") or "INR"
	grand_total_fmt = fmt_money(flt(doc.get("grand_total") or 0), currency=currency)

	# Notify PO Generator
	_unused_recipients, send_email, include_actor = resolve_override_recipients([], company=company)
	notify_users(
		recipients=_generator_recipients(doc),
		subject=_("PO {0} Approved").format(po_ref),
		task_completed=_("PO {0} has been approved by {1}.").format(po_ref, actor),
		pending_action=_("Approved and routed to Finance."),
		doctype="Vendor Purchase Order",
		docname=doc.name,
		status_label="Task Completed",
		send_email=send_email,
	)

	# Notify Accounts Clerk(s) (or user-selected roles/persons) that PO is ready for Finance
	default_clerks = get_users_by_role("Accounts Clerk", company=company)
	clerk_recipients, send_email, include_actor = resolve_override_recipients(
		default_clerks, company=company
	)
	notify_users(
		recipients=clerk_recipients,
		subject=_("PO {0} Approved — Pending Tax Verification & Payment Prep").format(po_ref),
		task_completed=_("PO {0} for vendor {1} ({2}) has been approved by {3}.").format(
			po_ref, vendor_name or "Vendor", grand_total_fmt, actor
		),
		pending_action=_("Pending tax verification and payment preparation. Verify applicable taxes/TDS and prepare the installment payment."),
		doctype="Vendor Purchase Order",
		docname=doc.name,
		status_label="Action Required",
		include_actor=include_actor,
		send_email=send_email,
	)


def on_vpo_workflow_action(doc, method=None, action=None):
	"""Compatibility hook alias if wired to on_workflow_action."""
	if getattr(doc, "docstatus", 0) == 1:
		on_vpo_submit(doc, method=method)
	else:
		on_vpo_update(doc, method=method)
