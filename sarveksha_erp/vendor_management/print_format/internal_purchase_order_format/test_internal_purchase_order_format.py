import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from jinja2 import Environment


FORMAT_PATH = Path(__file__).with_name("internal_purchase_order_format.html")
COMPANY = "Sarveksha Realty and Inframine LLP"


class TestInternalPurchaseOrderFormat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = FORMAT_PATH.read_text()
        start = cls.template.index("<!-- ── SRI BANK DETAILS ── -->")
        end = cls.template.index("<!-- ── SIGNATURES ── -->", start)
        cls.bank_block = cls.template[start:end]
        cls.environment = Environment(autoescape=False)

    def render_bank_block(self, company_bank_account):
        def get_value(doctype, filters, fields, as_dict=False):
            self.assertEqual(doctype, "Bank Account")
            self.assertEqual(filters["company"], COMPANY)
            return company_bank_account

        frappe = SimpleNamespace(db=SimpleNamespace(get_value=Mock(side_effect=get_value)))
        doc = SimpleNamespace(
            vendor_bank_name="Unverified Vendor Bank",
            vendor_account_number="unverified-account",
            vendor_ifsc="UNVERIFIED",
        )
        return self.environment.from_string(self.bank_block).render(frappe=frappe, doc=doc)

    def test_unverified_po_bank_fields_are_not_printed(self):
        rendered = self.render_bank_block(None)

        self.assertNotIn('<div class="section-head">SRI BANK DETAILS</div>', rendered)
        self.assertNotIn("unverified-account", rendered)
        self.assertNotIn("UNVERIFIED", rendered)

    def test_company_bank_account_is_printed(self):
        rendered = self.render_bank_block(
            {
                "bank": "Verified SRI Bank",
                "bank_account_no": "sri-account",
                "branch_code": "sri-branch",
                "iban": "sri-iban",
            }
        )

        self.assertIn("Verified SRI Bank", rendered)
        self.assertIn("sri-account", rendered)
        self.assertIn("sri-branch", rendered)
        self.assertIn("sri-iban", rendered)
        self.assertNotIn("unverified-account", rendered)

    def test_print_format_template_is_valid_jinja(self):
        self.environment.from_string(self.template)


if __name__ == "__main__":
    unittest.main()
