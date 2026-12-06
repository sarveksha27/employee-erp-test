# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import getdate

from sarveksha_erp.payment_tracking.vendor_fy_payment_history import (
    REALTIME_EVENT,
    build_history_rows,
    get_financial_year_bounds,
    get_vendor_fy_payment_history,
    publish_vendor_history_refresh,
)

VENDOR = "FYH Unit Vendor"
OTHER_VENDOR = "FYH Other Vendor"
INR_COMPANY = "Sarveksha Realty and Inframine LLP"
USD_COMPANY = "Sarveksha SL Limited"
PO_NAME = "SRIPO-990001"
AS_OF = "2030-06-15"  # FY 2030-31: far from real data


def _insert_payment(
    name,
    posting_date,
    paid_amount,
    *,
    party=VENDOR,
    docstatus=1,
    company=INR_COMPANY,
    currency="INR",
    rate=1.0,
    remarks="",
    payment_type="Pay",
):
    pe = frappe.new_doc("Payment Entry")
    pe.update(
        {
            "name": name,
            "payment_type": payment_type,
            "party_type": "Supplier",
            "party": party,
            "company": company,
            "posting_date": posting_date,
            "paid_amount": paid_amount,
            "received_amount": paid_amount,
            "paid_from_account_currency": currency,
            "source_exchange_rate": rate,
            "reference_no": f"BANK-{name}",
            "remarks": remarks,
            "docstatus": docstatus,
        }
    )
    if frappe.db.has_column("Payment Entry", "base_paid_amount_after_tax"):
        pe.base_paid_amount_after_tax = paid_amount * rate
    pe.db_insert()


def _insert_child(doctype, parentfield, parent, **values):
    row = frappe.new_doc(doctype)
    row.update(
        {
            "name": frappe.generate_hash(length=10),
            "parent": parent,
            "parenttype": "Payment Entry",
            "parentfield": parentfield,
            **values,
        }
    )
    row.db_insert()


class TestFinancialYearBounds(IntegrationTestCase):
    def test_april_starts_new_fy(self):
        start, end, label = get_financial_year_bounds("2026-04-01")
        self.assertEqual((start, end, label), (getdate("2026-04-01"), getdate("2027-03-31"), "FY 2026-27"))

    def test_march_31_belongs_to_previous_fy(self):
        start, end, label = get_financial_year_bounds("2026-03-31")
        self.assertEqual((start, end, label), (getdate("2025-04-01"), getdate("2026-03-31"), "FY 2025-26"))

    def test_january_belongs_to_fy_started_previous_april(self):
        start, end, _ = get_financial_year_bounds("2027-01-15")
        self.assertEqual((start, end), (getdate("2026-04-01"), getdate("2027-03-31")))


class TestBuildHistoryRows(IntegrationTestCase):
    def test_gross_is_net_plus_deduction_and_totals_split_by_currency(self):
        entries = [
            frappe._dict(
                name="PE-1",
                posting_date="2030-05-01",
                company=INR_COMPANY,
                paid_amount=9000,
                paid_from_account_currency="INR",
                source_exchange_rate=1,
            ),
            frappe._dict(
                name="PE-2",
                posting_date="2030-06-01",
                company=INR_COMPANY,
                paid_amount=1000,
                paid_from_account_currency="INR",
                source_exchange_rate=1,
            ),
            # USD account in an INR company: deduction of 830 INR at 83 = 10 USD
            frappe._dict(
                name="PE-3",
                posting_date="2030-06-02",
                company=INR_COMPANY,
                paid_amount=100,
                base_paid_amount_after_tax=7470,
                paid_from_account_currency="USD",
                source_exchange_rate=83,
            ),
        ]
        rows, totals = build_history_rows(
            entries,
            {"PE-1": 1000, "PE-3": 830},
            {"PE-1": [PO_NAME], "PE-2": ["SRIPO-1"], "PE-3": []},
            {INR_COMPANY: "INR"},
            current_po=PO_NAME,
        )
        self.assertEqual(rows[0]["gross_amount"], 10000)
        self.assertEqual(rows[0]["deduction_amount"], 1000)
        self.assertEqual(rows[0]["net_paid_amount"], 9000)
        self.assertTrue(rows[0]["is_current_po"])
        self.assertFalse(rows[1]["is_current_po"])
        self.assertEqual(rows[2]["net_paid_amount"], 90)
        self.assertEqual(rows[2]["deduction_amount"], 10)
        self.assertEqual(rows[2]["gross_amount"], 100)

        by_ccy = {t["currency"]: t for t in totals}
        self.assertEqual(set(by_ccy), {"INR", "USD"})
        self.assertEqual(by_ccy["INR"]["cumulative_fy_total"], 10000)
        self.assertEqual(by_ccy["INR"]["deduction_amount"], 1000)
        self.assertEqual(by_ccy["INR"]["gross_amount"], 11000)
        self.assertEqual(by_ccy["INR"]["count"], 2)
        self.assertEqual(by_ccy["USD"]["cumulative_fy_total"], 90)


class TestVendorFYPaymentHistory(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not frappe.db.exists("Vendor Purchase Order", PO_NAME):
            po = frappe.new_doc("Vendor Purchase Order")
            po.name = PO_NAME
            po.vendor = VENDOR
            po.db_insert()

        # Current FY (2030-31), submitted -> included
        _insert_payment("FYH-PE-0001", "2030-04-01", 9000, remarks=f"Advance against {PO_NAME}")
        _insert_child("Payment Entry Deduction", "deductions", "FYH-PE-0001", amount=600, account="TDS")
        _insert_child(
            "Advance Taxes and Charges",
            "taxes",
            "FYH-PE-0001",
            add_deduct_tax="Deduct",
            base_tax_amount=400,
            tax_amount=400,
            account_head="TDS",
        )
        # Exchange gain/loss row must not count as a deduction
        _insert_child(
            "Payment Entry Deduction",
            "deductions",
            "FYH-PE-0001",
            amount=50,
            account="FX",
            is_exchange_gain_loss=1,
        )
        _insert_payment("FYH-PE-0002", "2031-03-31", 500, company=USD_COMPANY, currency="USD")

        # Excluded: previous FY, draft, cancelled, other vendor, receive-type
        _insert_payment("FYH-PE-0003", "2030-03-31", 7000)
        _insert_payment("FYH-PE-0004", "2030-07-01", 1111, docstatus=0)
        _insert_payment("FYH-PE-0005", "2030-07-02", 2222, docstatus=2)
        _insert_payment("FYH-PE-0006", "2030-07-03", 3333, party=OTHER_VENDOR)
        _insert_payment("FYH-PE-0007", "2030-07-04", 4444, payment_type="Receive")

    def test_only_current_fy_submitted_payments_included(self):
        data = get_vendor_fy_payment_history(VENDOR, po_name=PO_NAME, as_of=AS_OF)
        self.assertEqual(data["financial_year_label"], "FY 2030-31")
        self.assertEqual(data["from_date"], "2030-04-01")
        self.assertEqual(data["to_date"], "2031-03-31")
        self.assertEqual([r["voucher_reference"] for r in data["rows"]], ["FYH-PE-0001", "FYH-PE-0002"])

    def test_previous_fy_shows_only_its_own_payment(self):
        data = get_vendor_fy_payment_history(VENDOR, as_of="2030-03-15")
        self.assertEqual([r["voucher_reference"] for r in data["rows"]], ["FYH-PE-0003"])

    def test_amounts_po_link_and_cumulative_totals(self):
        data = get_vendor_fy_payment_history(VENDOR, po_name=PO_NAME, as_of=AS_OF)
        first = data["rows"][0]
        self.assertEqual(first["po_reference"], PO_NAME)
        self.assertTrue(first["is_current_po"])
        self.assertEqual(first["bank_reference"], "BANK-FYH-PE-0001")
        self.assertEqual(first["deduction_amount"], 1000)  # 600 deduction + 400 TDS, FX row ignored
        self.assertEqual(first["net_paid_amount"], 9000)
        self.assertEqual(first["gross_amount"], 10000)

        by_ccy = {t["currency"]: t for t in data["totals_by_currency"]}
        self.assertEqual(by_ccy["INR"]["cumulative_fy_total"], 9000)
        self.assertEqual(by_ccy["USD"]["cumulative_fy_total"], 500)

    def test_non_finance_user_is_refused(self):
        frappe.set_user("Guest")
        try:
            with patch("frappe.get_roles", return_value=["PO Generator"]):
                with self.assertRaises(frappe.PermissionError):
                    get_vendor_fy_payment_history(VENDOR, as_of=AS_OF)
        finally:
            frappe.set_user("Administrator")

    def test_new_payment_appears_on_refetch(self):
        before = get_vendor_fy_payment_history(VENDOR, as_of=AS_OF)
        _insert_payment("FYH-PE-0008", "2030-08-01", 250)
        self.addCleanup(frappe.db.delete, "Payment Entry", {"name": "FYH-PE-0008"})
        after = get_vendor_fy_payment_history(VENDOR, as_of=AS_OF)
        self.assertEqual(len(after["rows"]), len(before["rows"]) + 1)
        inr = {t["currency"]: t for t in after["totals_by_currency"]}["INR"]
        self.assertEqual(inr["cumulative_fy_total"], 9250)


class TestRealtimeRefresh(IntegrationTestCase):
    def test_supplier_payment_publishes_refresh_event(self):
        doc = frappe._dict(party_type="Supplier", payment_type="Pay", party=VENDOR)
        with patch("frappe.publish_realtime") as pub:
            publish_vendor_history_refresh(doc)
        pub.assert_called_once_with(REALTIME_EVENT, {"vendor": VENDOR}, after_commit=True)

    def test_non_supplier_payment_does_not_publish(self):
        doc = frappe._dict(party_type="Customer", payment_type="Receive", party="Some Customer")
        with patch("frappe.publish_realtime") as pub:
            publish_vendor_history_refresh(doc)
        pub.assert_not_called()

    def test_hook_registered_for_submit_and_cancel(self):
        hooks = frappe.get_hooks("doc_events").get("Payment Entry", {})
        path = "sarveksha_erp.payment_tracking.vendor_fy_payment_history.publish_vendor_history_refresh"
        self.assertIn(path, hooks.get("on_submit", []))
        self.assertIn(path, hooks.get("on_cancel", []))
