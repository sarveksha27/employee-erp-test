"""Give every existing Supplier an auto-generated Vendor Code mapped to its PAN / GSTIN."""

import frappe


def execute():
	frappe.reload_doc("vendor_management", "custom_field", "custom_vendor_code")
	from sarveksha_erp.vendor_management.vendor_identity import backfill_vendor_codes

	backfill_vendor_codes()
