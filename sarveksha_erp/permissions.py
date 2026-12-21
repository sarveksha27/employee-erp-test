import frappe
from frappe import _

PROCUREMENT_ROLES = ("PO Generator", "PO Verifier", "PO Approver")


@frappe.whitelist()
def get_supplier_payment_details(supplier):
	"""Mask supplier bank details from non-finance roles, including direct RPC calls."""
	from sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order import (
		get_supplier_payment_details as get_supplier_details,
	)

	details = get_supplier_details(supplier)
	roles = set(frappe.get_roles(frappe.session.user))
	if frappe.session.user == "Administrator" or roles.intersection(
		{"Accounts Manager", "System Manager"}
	):
		return details

	for fieldname in ("custom_bank_name", "custom_account_number", "custom_ifsc"):
		details[fieldname] = ""
	return details


def payment_entry_has_permission(doc, ptype="read", user=None, **kwargs):
	"""Deny Payment Entry document access to procurement-role users."""
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	roles = set(frappe.get_roles(user))
	if "System Manager" in roles:
		return True
	if roles.intersection(PROCUREMENT_ROLES):
		return False
	return True


def validate_payment_entry_creator(doc, method=None):
	"""Only an Accounts Clerk may create a Payment Entry; the Accounts Manager approves it.

	Runs on before_insert so it covers the form, the PO "Generate Payment Entry" action
	and API calls alike, independent of each site's DocPerm setup.
	"""
	user = frappe.session.user
	if user == "Administrator":
		return
	roles = set(frappe.get_roles(user))
	if "System Manager" in roles:
		return
	if "Accounts Clerk" not in roles or roles.intersection(PROCUREMENT_ROLES):
		frappe.throw(
			_("Only an Accounts Clerk can create a Payment Entry."),
			frappe.PermissionError,
		)


def payment_entry_permission_query_conditions(user=None):
	"""Hide every Payment Entry from procurement-only list routes."""
	user = user or frappe.session.user
	if user == "Administrator":
		return ""
	roles = set(frappe.get_roles(user))
	if "System Manager" not in roles and roles.intersection(PROCUREMENT_ROLES):
		frappe.throw(
			_("Procurement roles are not permitted to access Payment Entries."),
			frappe.PermissionError,
		)
	return ""
