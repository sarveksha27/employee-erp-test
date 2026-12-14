# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import add_months, getdate


class ReceivedAsset(Document):
	"""Tracks equipment received against approved & paid Vendor Purchase Orders."""

	def validate(self):
		if self.warranty_months and not self.warranty_expiry_date:
			base_date = self.tax_invoice_date or (getdate(self.received_on) if self.received_on else None)
			if base_date:
				self.warranty_expiry_date = add_months(getdate(base_date), int(self.warranty_months))
