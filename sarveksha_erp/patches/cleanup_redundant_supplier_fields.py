import frappe


REDUNDANT_SUPPLIER_MAPPINGS = [
	# (redundant_fieldname, canonical_fieldname)
	("custom_pan", "pan"),
	("custom_bank_account_no", "custom_account_number"),
	("custom_gstin", "tax_id"),
]

SUPPLIER_BANK_FIELDS = (
	"custom_bank_name",
	"custom_bank_branch",
	"custom_account_number",
	"custom_ifsc",
	"custom_swift_code",
	"custom_iban",
	"custom_bank_currency",
)


def execute():
	"""Migrate redundant Supplier fields to canonical fields, drop duplicates, and unify permlevel=0."""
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

	# Ensure Vendor & Equipment Manager and all Supplier viewers see Bank Details consistently
	for fn in SUPPLIER_BANK_FIELDS:
		cf_name = f"Supplier-{fn}"
		if frappe.db.exists("Custom Field", cf_name):
			frappe.db.set_value("Custom Field", cf_name, "permlevel", 0)
		ps_name = f"Supplier-{fn}-permlevel"
		if frappe.db.exists("Property Setter", ps_name):
			frappe.delete_doc("Property Setter", ps_name, ignore_permissions=True, force=True)

	frappe.db.commit()
	frappe.clear_cache(doctype="Supplier")
