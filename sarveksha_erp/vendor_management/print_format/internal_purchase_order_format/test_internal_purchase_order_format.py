import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from jinja2 import Environment


FORMAT_PATH = Path(__file__).with_name("internal_purchase_order_format.html")
SUPPLIER = "SRI Vendor"


class TestInternalPurchaseOrderFormat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = FORMAT_PATH.read_text()
        start = cls.template.index("<!-- ── VENDOR BANK DETAILS ── -->")
        end = cls.template.index("<!-- ── SIGNATURES ── -->", start)
        cls.bank_block = cls.template[start:end]
        cls.environment = Environment(autoescape=False)

    def render_bank_block(self, supplier_details=None, supplier_bank_account=None):
        def get_value(doctype, filters, fields, as_dict=False):
            if doctype == "Supplier":
                self.assertEqual(filters, SUPPLIER)
                return supplier_details
            if doctype == "Bank Account":
                self.assertEqual(filters["party_type"], "Supplier")
                self.assertEqual(filters["party"], SUPPLIER)
                return supplier_bank_account
            self.fail(f"Unexpected lookup: {doctype}")

        frappe = SimpleNamespace(db=SimpleNamespace(get_value=Mock(side_effect=get_value)))
        doc = SimpleNamespace(
            vendor=SUPPLIER,
            vendor_bank_name="Unverified Vendor Bank",
            vendor_account_number="40998877661",
            vendor_ifsc="UNVERIFIED",
            get=lambda fieldname: "",
        )
        return self.environment.from_string(self.bank_block).render(frappe=frappe, doc=doc)

    def test_supplier_master_bank_details_override_cached_po_values(self):
        rendered = self.render_bank_block(
            supplier_details={
                "custom_bank_name": "Verified SRI Bank",
                "custom_account_number": "409002556124",
                "custom_ifsc": "VERIFIEDIFSC",
                "custom_swift_code": "",
                "custom_iban": "",
            },
            supplier_bank_account={
                "bank": "Other Supplier Bank",
                "bank_account_no": "other-supplier-account",
                "iban": "",
            },
        )

        self.assertIn("Verified SRI Bank", rendered)
        self.assertIn("409002556124", rendered)
        self.assertIn("VERIFIEDIFSC", rendered)
        self.assertNotIn("40998877661", rendered)
        self.assertNotIn("UNVERIFIED", rendered)
        self.assertNotIn("Other Supplier Bank", rendered)

    def test_supplier_linked_bank_account_is_fallback(self):
        rendered = self.render_bank_block(
            supplier_bank_account={
                "bank": "Supplier Bank",
                "bank_account_no": "supplier-account",
                "iban": "",
            },
        )

        self.assertIn("Supplier Bank", rendered)
        self.assertIn("supplier-account", rendered)
        self.assertNotIn("40998877661", rendered)

    def test_cached_po_bank_details_are_only_a_fallback(self):
        rendered = self.render_bank_block(None)

        self.assertIn("Unverified Vendor Bank", rendered)
        self.assertIn("40998877661", rendered)

    def test_print_format_template_is_valid_jinja(self):
        self.environment.from_string(self.template)


if __name__ == "__main__":
    unittest.main()
