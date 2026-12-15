# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Member 4 (Umesh) — Post-Payment, Material Received & Purchase Receipt Notifications.

All notifications route through ``dispatcher.notify_users`` so Bell alerts
(``Notification Log``) are compulsory and HTML emails are sent optionally when
an outgoing ``Email Account`` is configured.
"""

import frappe
from frappe import _
from frappe.utils import flt, fmt_money

from sarveksha_erp.notifications.dispatcher import get_users_by_role, notify_users
from sarveksha_erp.payment_tracking.events.payment_entry_events import get_linked_vendor_purchase_orders


def _get_actor():
	return getattr(getattr(frappe, "session", None), "user", None) or "Administrator"


def notify_procurement_on_payment(doc, method=None):
	"""Notify Procurement Team (PO Generator & PO Verifier) when a Payment Entry is submitted."""
	po_names = get_linked_vendor_purchase_orders(doc)
	if not po_names:
		return

	actor = _get_actor()
	currency = (
		doc.get("paid_to_account_currency")
		or doc.get("paid_from_account_currency")
		or doc.get("party_account_currency")
		or "INR"
	)
	paid_amount = fmt_money(flt(doc.get("paid_amount") or doc.get("received_amount") or 0), currency=currency)
	utr = doc.get("reference_no") or doc.name

	for po_name in sorted(po_names):
		if not frappe.db.exists("Vendor Purchase Order", po_name):
			continue
		po = frappe.db.get_value(
			"Vendor Purchase Order",
			po_name,
			["name", "company", "owner", "prepared_by", "verified_by", "vendor", "ref_number"],
			as_dict=True,
		)
		recipients = [u for u in (po.prepared_by, po.owner, po.verified_by) if u]
		recipients.extend(get_users_by_role(["PO Generator", "PO Verifier"], company=po.company))
		po_ref = po.ref_number or po.name

		notify_users(
			recipients=recipients,
			subject=_("Payment Recorded for PO {0} ({1}) — Confirm Material Received").format(
				po_ref, paid_amount
			),
			task_completed=_("Payment of {0} (UTR: {1}) completed by {2} for PO {3}.").format(
				paid_amount, utr, actor, po_ref
			),
			pending_action=_(
				"Payment proof attached. Track vendor dispatch, upload Vendor Tax Invoice, and confirm Material Received upon delivery."
			),
			doctype="Vendor Purchase Order",
			docname=po.name,
			secondary_links=[
				{
					"doctype": "Payment Entry",
					"name": doc.name,
					"label": f"Open Payment Entry ({doc.name})",
				}
			],
		)


def notify_material_received(po, tax_invoice_no, tax_invoice_date, remarks=None, created_assets=None):
	"""Notify Accounts Clerk(s), Accounts Manager(s), and Store User(s) when Material Received is confirmed."""
	actor = _get_actor()
	po_ref = po.get("ref_number") or po.name
	recipients = get_users_by_role(
		["Accounts Clerk", "Accounts Manager", "Stock User", "Store User"],
		company=po.get("company"),
	)

	asset_count = len(created_assets or [])
	task_msg = _("Material Received confirmed for PO {0} by {1} (Tax Invoice: {2}, dated {3}).").format(
		po_ref, actor, tax_invoice_no, tax_invoice_date
	)
	if asset_count:
		task_msg += f" {asset_count} Received Asset record(s) created."
	if remarks and str(remarks).strip():
		task_msg += f" Remarks: {str(remarks).strip()}"

	return notify_users(
		recipients=recipients,
		subject=_("Material Received for PO {0} (Tax Invoice: {1})").format(po_ref, tax_invoice_no),
		task_completed=task_msg,
		pending_action=_("Proceed with Purchase Receipt verification and Stock/Fixed Asset booking."),
		doctype="Vendor Purchase Order",
		docname=po.name,
	)


def notify_on_purchase_receipt(doc, method=None):
	"""Notify Store & Accounts when a Purchase Receipt is created (Draft) or submitted."""
	actor = _get_actor()
	company = doc.get("company")
	linked_pos = sorted(
		{
			item.get("purchase_order")
			for item in (doc.get("items") or [])
			if item.get("purchase_order") and frappe.db.exists("Vendor Purchase Order", item.get("purchase_order"))
		}
	)
	secondary_links = []
	po_labels = []
	for po_name in linked_pos:
		po_ref = frappe.db.get_value("Vendor Purchase Order", po_name, "ref_number") or po_name
		po_labels.append(po_ref)
		secondary_links.append(
			{
				"doctype": "Vendor Purchase Order",
				"name": po_name,
				"label": f"Open Vendor Purchase Order ({po_ref})",
			}
		)
	po_text = f" against PO {', '.join(po_labels)}" if po_labels else ""

	if getattr(doc, "docstatus", 0) == 0:
		recipients = get_users_by_role(
			["Stock User", "Store User", "Accounts Clerk", "Accounts User", "Accounts Manager"],
			company=company,
		)
		notify_users(
			recipients=recipients,
			subject=_("Draft Purchase Receipt {0} Created").format(doc.name),
			task_completed=_("Draft Purchase Receipt {0} created{1} for supplier {2}.").format(
				doc.name, po_text, doc.get("supplier") or ""
			),
			pending_action=_("Verify linked Purchase Invoice payment status & receipt attachment before submitting."),
			doctype="Purchase Receipt",
			docname=doc.name,
			secondary_links=secondary_links or None,
		)
	else:
		recipients = []
		for po_name in linked_pos:
			po_info = frappe.db.get_value(
				"Vendor Purchase Order", po_name, ["prepared_by", "owner"], as_dict=True
			)
			if po_info:
				recipients.extend([po_info.prepared_by, po_info.owner])
		recipients.extend(get_users_by_role(["Stock User", "Store User", "Accounts Clerk"], company=company))

		notify_users(
			recipients=recipients,
			subject=_("Purchase Receipt {0} Submitted — Stock / Assets Updated").format(doc.name),
			task_completed=_("Purchase Receipt {0} submitted by {1}. Stock/Fixed Assets updated.").format(
				doc.name, actor
			),
			pending_action=_("No further action required. Audit trail complete."),
			doctype="Purchase Receipt",
			docname=doc.name,
			secondary_links=secondary_links or None,
			status_label="Task Completed",
		)
