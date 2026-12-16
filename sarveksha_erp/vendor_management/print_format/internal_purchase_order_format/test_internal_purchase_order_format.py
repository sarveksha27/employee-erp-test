import unittest
from pathlib import Path

from jinja2 import Environment


FORMAT_PATH = Path(__file__).with_name("internal_purchase_order_format.html")
REQUIRED_BANK_DETAILS = (
    "Sarveksha Realty &amp; Inframine LLP",
    "409002556124",
    "RBL Bank Ltd.",
    "RATNINBBXXX",
    "Standard Chartered Bank",
    "SCBLUS33XXX",
)


class TestInternalPurchaseOrderFormat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = FORMAT_PATH.read_text()
        start = cls.template.index("<!-- ── SRI BANK DETAIL ── -->")
        end = cls.template.index("<!-- ── SIGNATURES ── -->", start)
        cls.bank_block = cls.template[start:end]
        cls.environment = Environment(autoescape=False)

    def test_authoritative_beneficiary_and_remittance_details_are_printed(self):
        rendered = self.environment.from_string(self.bank_block).render()

        for value in REQUIRED_BANK_DETAILS:
            self.assertIn(value, rendered)
        for label in (
            "SRI Bank Detail:",
            "Account Name:",
            "Account No:",
            "Bank Name:",
            "Bank Swift:",
            "Correspondent Bank / Nostro Bank:",
            "Nostro Swift Code:",
        ):
            self.assertIn(label, rendered)
        self.assertNotIn("40998877661", rendered)
        self.assertNotIn("HDFC", rendered)

    def test_print_format_template_is_valid_jinja(self):
        self.environment.from_string(self.template)


if __name__ == "__main__":
    unittest.main()
