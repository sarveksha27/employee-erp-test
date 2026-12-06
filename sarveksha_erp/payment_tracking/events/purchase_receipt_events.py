# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt


def validate_payment_before_submit(doc, method=None):
	"""Gate Purchase Receipt submission behind full payment & receipt attachment on linked POs."""
	checked_pos = set()
	for item in doc.get("items") or []:
		po_name = item.get("purchase_order")
		if not po_name or po_name in checked_pos:
			continue
		checked_pos.add(po_name)

		invoices = frappe.db.sql(
			"""
			SELECT DISTINCT pi.name, pi.status, pi.outstanding_amount
			FROM `tabPurchase Invoice` pi
			JOIN `tabPurchase Invoice Item` pii ON pii.parent = pi.name
			WHERE pii.purchase_order = %s AND pi.docstatus = 1
			""",
			(po_name,),
			as_dict=True,
		)
		if not invoices:
			frappe.throw(
				_(
					"No submitted Purchase Invoice found for PO {0}. Complete billing and payment first."
				).format(po_name),
				frappe.ValidationError,
			)

		for inv in invoices:
			if inv.status != "Paid" or flt(inv.outstanding_amount) > 0:
				frappe.throw(
					_(
						"Cannot submit Purchase Receipt. Invoice {0} still has pending payment of {1}."
					).format(inv.name, flt(inv.outstanding_amount, 2)),
					frappe.ValidationError,
				)

		inv_names = [inv.name for inv in invoices]
		payments = frappe.db.sql(
			"""
			SELECT DISTINCT per.parent
			FROM `tabPayment Entry Reference` per
			WHERE per.reference_name IN %s AND per.docstatus = 1
			""",
			(inv_names,),
			as_dict=True,
		)
		has_attachment = any(
			frappe.db.exists(
				"File", {"attached_to_doctype": "Payment Entry", "attached_to_name": p.parent}
			)
			for p in payments
		)
		if not has_attachment:
			frappe.throw(
				_(
					"Please attach the vendor payment receipt on the Payment Entry before receiving items into stock/assets."
				),
				frappe.ValidationError,
			)
