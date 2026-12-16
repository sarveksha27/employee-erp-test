import frappe


REDUNDANT_SUPPLIER_MAPPINGS = [
	# (redundant_fieldname, canonical_fieldname)
	("custom_pan", "pan"),
	("custom_bank_account_no", "custom_account_number"),
	("custom_gstin", "tax_id"),
	("custom_contact_email", "email_id"),
	("custom_contact_phone", "mobile_no"),
]


def execute():
	"""Migrate data from redundant Supplier custom fields to canonical fields and drop duplicates."""
	if not frappe.db.table_exists("Supplier"):
		return

	for old_col, new_col in REDUNDANT_SUPPLIER_MAPPINGS:
		if frappe.db.has_column("Supplier", old_col) and frappe.db.has_column("Supplier", new_col):
			frappe.db.sql(
				f"""
				UPDATE `tabSupplier`
				SET `{new_col}` = `{old_col}`
				WHERE COALESCE(`{new_col}`, '') = ''
				  AND COALESCE(`{old_col}`, '') != ''
				"""
			)

		cf_name = f"Supplier-{old_col}"
		if frappe.db.exists("Custom Field", cf_name):
			frappe.delete_doc("Custom Field", cf_name, ignore_permissions=True, force=True)

		if frappe.db.has_column("Supplier", old_col):
			try:
				frappe.db.sql_ddl(f"ALTER TABLE `tabSupplier` DROP COLUMN `{old_col}`")
			except Exception:
				pass

	frappe.db.commit()
	frappe.clear_cache(doctype="Supplier")
