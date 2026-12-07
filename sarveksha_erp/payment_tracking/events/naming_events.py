# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

import frappe

SERIES_PREFIX_MAP = {
	"Purchase Invoice": "PINV",
	"Purchase Receipt": "PR",
	"Payment Entry": "PAY",
}


def set_company_naming_series(doc, method=None):
	"""Prefix naming_series with the Company's abbreviation for POs, PIs, Receipts, and Payments."""
	if not doc.get("company"):
		return
	abbr = (frappe.db.get_value("Company", doc.company, "abbr") or "").strip().upper()
	if not abbr:
		return

	if doc.doctype == "Vendor Purchase Order":
		suffix = "RPO" if "RPO" in (doc.get("naming_series") or "") else "PO"
		doc.naming_series = f"{abbr}.{suffix}.-.####"
		return

	code = SERIES_PREFIX_MAP.get(doc.doctype)
	if code:
		doc.naming_series = f"{abbr}-{code}-.YYYY.-.####"
