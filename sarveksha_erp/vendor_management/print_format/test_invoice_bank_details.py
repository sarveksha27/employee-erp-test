import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment


PRINT_FORMATS = Path(__file__).parent
REQUIRED_BANK_DETAILS = (
    "Sarveksha Realty &amp; Inframine LLP",
    "409002556124",
    "RBL Bank Ltd.",
    "RATNINBBXXX",
    "Standard Chartered Bank",
    "SCBLUS33XXX",
)


def extract_block(template_path, start_marker, end_marker):
    template = template_path.read_text()
    start = template.index(start_marker)
    end = template.index(end_marker, start)
    return template, template[start:end]


class TestInvoiceBankDetails(unittest.TestCase):
    def render_block(self, template_path, start_marker, end_marker, doc):
        _, block = extract_block(template_path, start_marker, end_marker)
        return Environment(autoescape=False).from_string(block).render(doc=doc)

    def test_proforma_invoice_prints_required_details_over_stale_fields(self):
        template_path = PRINT_FORMATS / "proforma_invoice_format" / "proforma_invoice_format.html"
        rendered = self.render_block(
            template_path,
            "<!-- ── SRI BANK DETAIL ── -->",
            "<!-- ── SIGNATURES & CLOSING ── -->",
            SimpleNamespace(
                beneficiary_name="Incorrect Name",
                beneficiary_acc_no="111111111111",
                beneficiary_bank="Incorrect Bank",
                beneficiary_swift="WRONGSWIFT",
                nostro_bank="Incorrect Correspondent",
                nostro_swift="WRONGNOSTRO",
            ),
        )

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
        for stale_value in ("Incorrect Name", "111111111111", "Incorrect Bank", "WRONGSWIFT"):
            self.assertNotIn(stale_value, rendered)

    def test_internal_proforma_invoice_prints_required_details(self):
        template_path = PRINT_FORMATS / "internal_proforma_invoice_format" / "internal_proforma_invoice_format.html"
        rendered = self.render_block(
            template_path,
            "<!-- ── SRI BANK DETAIL ── -->",
            "<!-- ── SIGNATURES ── -->",
            SimpleNamespace(
                vendor_bank_name="HDFC Bank Ltd.",
                vendor_account_number="50200012345678",
                vendor_ifsc="HDFC0001234",
            ),
        )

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
        self.assertNotIn("HDFC", rendered)
        self.assertNotIn("50200012345678", rendered)

    def test_invoice_print_templates_are_valid_jinja(self):
        for name in ("proforma_invoice_format", "internal_proforma_invoice_format"):
            path = PRINT_FORMATS / name / f"{name}.html"
            Environment(autoescape=False).from_string(path.read_text())

    def test_invoice_print_format_json_matches_html(self):
        for name in ("proforma_invoice_format", "internal_proforma_invoice_format"):
            directory = PRINT_FORMATS / name
            html = (directory / f"{name}.html").read_text()
            print_format = json.loads((directory / f"{name}.json").read_text())

            self.assertEqual(print_format["html"], html)


if __name__ == "__main__":
    unittest.main()
