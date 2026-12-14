# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, fmt_money, get_url_to_form

from sarveksha_erp.payment_tracking.events.payment_entry_events import get_linked_vendor_purchase_orders


def _has_outgoing_email_account():
	return bool(frappe.db.exists("Email Account", {"enable_outgoing": 1, "default_outgoing": 1}))


def send_bell_and_optional_email(recipients, subject, message, doctype, docname):
	"""Create compulsory ERPNext Bell Notification Log; send email only if outgoing email is configured."""
	doc_url = get_url_to_form(doctype, docname)
	full_message = f"{message}<br><br><a href='{doc_url}'>Open {doctype}: {docname}</a>"

	valid_users = []
	for user in set(recipients or []):
		if not user or user in ("Guest",):
			continue
		if frappe.db.get_value("User", user, "enabled"):
			valid_users.append(user)

	for user in valid_users:
		try:
			notif = frappe.new_doc("Notification Log")
			notif.subject = subject
			notif.for_user = user
			notif.type = "Alert"
			notif.document_type = doctype
			notif.document_name = docname
			notif.email_content = full_message
			notif.insert(ignore_permissions=True)
		except Exception:
			frappe.log_error(frappe.get_traceback(), "Notification Log Error")

	if valid_users and _has_outgoing_email_account():
		try:
			frappe.sendmail(
				recipients=valid_users,
				subject=subject,
				message=full_message,
				reference_doctype=doctype,
				reference_name=docname,
				now=False,
			)
		except Exception:
			frappe.log_error(frappe.get_traceback(), "Optional Email Notification Error")


def _get_users_by_roles(roles):
	return frappe.get_all(
		"Has Role",
		filters={"role": ["in", list(roles)], "parenttype": "User"},
		pluck="parent",
	)


def notify_procurement_on_payment(doc, method=None):
	"""Notify Procurement Team (PO creator & verifier) when a Payment Entry is submitted."""
	po_names = get_linked_vendor_purchase_orders(doc)
	if not po_names:
		return

	currency = doc.get("paid_to_account_currency") or doc.get("paid_from_account_currency") or "USD"
	paid_amount = fmt_money(flt(doc.get("paid_amount") or doc.get("received_amount") or 0), currency=currency)

	for po_name in po_names:
		if not frappe.db.exists("Vendor Purchase Order", po_name):
			continue
		po = frappe.db.get_value(
			"Vendor Purchase Order",
			po_name,
			["name", "owner", "verified_by", "vendor", "ref_number"],
			as_dict=True,
		)
		recipients = [po.owner, po.verified_by]
		recipients.extend(_get_users_by_roles({"PO Generator", "PO Verifier"}))
		po_ref = po.ref_number or po.name
		pe_url = get_url_to_form("Payment Entry", doc.name)

		subject = _("Payment Recorded for PO {0} — Pending Tax Invoice & Material Received").format(po_ref)
		message = _(
			"Payment <b>{0}</b> of <b>{1}</b> to <b>{2}</b> has been recorded on {3}. "
			"Please upload the Vendor Tax Invoice and confirm <b>Material Received</b> on PO {4}."
			"<br><a href='{5}'>View Payment Entry: {0}</a>"
		).format(doc.name, paid_amount, po.vendor or doc.party, doc.posting_date, po_ref, pe_url)

		send_bell_and_optional_email(recipients, subject, message, "Vendor Purchase Order", po.name)


def notify_on_purchase_receipt(doc, method=None):
	"""Notify Store & Accounts when a Purchase Receipt is created (Draft) or submitted."""
	recipients = _get_users_by_roles({"Stock User", "Accounts Clerk", "Accounts Manager"})
	if doc.docstatus == 0:
		subject = _("Purchase Receipt {0} Created (Pending Submission)").format(doc.name)
		message = _(
			"Purchase Receipt <b>{0}</b> for supplier <b>{1}</b> is in Draft and pending submission."
		).format(doc.name, doc.supplier or "")
	else:
		subject = _("Purchase Receipt {0} Submitted — Stock / Assets Updated").format(doc.name)
		message = _(
			"Purchase Receipt <b>{0}</b> for supplier <b>{1}</b> has been submitted."
		).format(doc.name, doc.supplier or "")

	send_bell_and_optional_email(recipients, subject, message, "Purchase Receipt", doc.name)
