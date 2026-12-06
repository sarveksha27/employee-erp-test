# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Tests for Part 3 / Member 1 — PO Payment Summary & Installment Breakup (TC-P3-01)."""

import frappe
from frappe.tests import IntegrationTestCase

from sarveksha_erp.payment_tracking.po_payment_summary import (
    SOURCE_ADVANCE,
    SOURCE_BALANCE,
    SOURCE_SAVED,
    SOURCE_SCHEDULE,
    build_payment_summary,
    calculate_installment,
    get_po_payment_summary,
    preview_po_installment,
    save_po_payment_summary,
    suggest_installment_percent,
)

VENDOR = "PPS Unit Vendor"
COMPANY = "Sarveksha Realty and Inframine LLP"
PO_NAME = "SRIPO-990101"
OTHER_PO = "SRIPO-990102"


def _insert_po(name, grand_total, *, workflow_state="Approved", docstatus=1, advance=0.0, vendor=VENDOR):
    po = frappe.new_doc("Vendor Purchase Order")
    po.update(
        {
            "name": name,
            "company": COMPANY,
            "vendor": vendor,
            "currency": "INR",
            "po_type": "Vendor PO",
            "grand_total": grand_total,
            "advance_percentage": advance,
            "workflow_state": workflow_state,
            "docstatus": docstatus,
        }
    )
    po.db_insert()
    return po


def _insert_payment(name, paid_amount, po_name, *, docstatus=1, deduction=0.0):
    pe = frappe.new_doc("Payment Entry")
    pe.update(
        {
            "name": name,
            "payment_type": "Pay",
            "party_type": "Supplier",
            "party": VENDOR,
            "company": COMPANY,
            "posting_date": "2030-06-01",
            "paid_amount": paid_amount,
            "received_amount": paid_amount,
            "paid_from_account_currency": "INR",
            "source_exchange_rate": 1,
            "remarks": f"Payment against {po_name}",
            "docstatus": docstatus,
        }
    )
    pe.db_insert()
    if deduction:
        row = frappe.new_doc("Payment Entry Deduction")
        row.update(
            {
                "name": frappe.generate_hash(length=10),
                "parent": name,
                "parenttype": "Payment Entry",
                "parentfield": "deductions",
                "amount": deduction,
                "is_exchange_gain_loss": 0,
            }
        )
        row.db_insert()


class TestCalculateInstallment(IntegrationTestCase):
    def test_spec_example_total_10000_at_50_percent(self):
        r = calculate_installment(10000, 50)
        self.assertEqual(r["amount_to_pay_now"], 5000)
        self.assertEqual(r["remaining_balance_preview"], 5000)
        self.assertEqual(r["balance_before_installment"], 10000)

    def test_percentage_split_with_paise_rounding(self):
        r = calculate_installment(9999.99, 33.3333)
        self.assertEqual(r["amount_to_pay_now"], 3333.33)
        self.assertEqual(r["remaining_balance_preview"], 6666.66)

    def test_remaining_balance_accounts_for_earlier_payments(self):
        r = calculate_installment(10000, 30, already_paid=3000)
        self.assertEqual(r["amount_to_pay_now"], 3000)
        self.assertEqual(r["remaining_balance_preview"], 4000)

    def test_installment_capped_at_unpaid_balance(self):
        r = calculate_installment(10000, 70, already_paid=5000)
        self.assertEqual(r["amount_to_pay_now"], 5000)
        self.assertEqual(r["remaining_balance_preview"], 0)

    def test_full_payment_and_zero_percent(self):
        self.assertEqual(calculate_installment(10000, 100)["remaining_balance_preview"], 0)
        r = calculate_installment(10000, 0)
        self.assertEqual(r["amount_to_pay_now"], 0)
        self.assertEqual(r["remaining_balance_preview"], 10000)

    def test_preview_updates_when_percentage_changes(self):
        previews = [calculate_installment(10000, p)["remaining_balance_preview"] for p in (10, 25, 50, 100)]
        self.assertEqual(previews, [9000, 7500, 5000, 0])

    def test_invalid_percentage_rejected(self):
        for bad in (-1, 100.01, 150):
            with self.assertRaises(frappe.ValidationError):
                calculate_installment(10000, bad)


class TestSuggestInstallmentPercent(IntegrationTestCase):
    SCHEDULE = [
        {"invoice_portion": 30, "payment_amount": 3000, "payment_term": "30% Advance"},
        {"invoice_portion": 70, "payment_amount": 7000, "payment_term": "70% Against BL"},
    ]

    def test_first_milestone_when_nothing_paid(self):
        s = suggest_installment_percent(10000, 0, self.SCHEDULE)
        self.assertEqual((s["percent"], s["source"], s["milestone"]), (30, SOURCE_SCHEDULE, "30% Advance"))

    def test_next_milestone_after_advance_paid(self):
        s = suggest_installment_percent(10000, 3000, self.SCHEDULE)
        self.assertEqual((s["percent"], s["milestone"]), (70, "70% Against BL"))

    def test_partially_paid_milestone_suggests_its_unpaid_part(self):
        s = suggest_installment_percent(10000, 2000, self.SCHEDULE)
        self.assertEqual((s["percent"], s["milestone"]), (10, "30% Advance"))

    def test_fully_paid_schedule_suggests_zero(self):
        self.assertEqual(suggest_installment_percent(10000, 10000, self.SCHEDULE)["percent"], 0)

    def test_without_schedule_uses_advance_then_balance(self):
        s = suggest_installment_percent(10000, 0, [], advance_percent=50)
        self.assertEqual((s["percent"], s["source"]), (50, SOURCE_ADVANCE))
        s = suggest_installment_percent(10000, 5000, [], advance_percent=50)
        self.assertEqual((s["percent"], s["source"]), (50, SOURCE_BALANCE))
        s = suggest_installment_percent(10000, 0, [], advance_percent=0)
        self.assertEqual((s["percent"], s["source"]), (100, SOURCE_BALANCE))


class TestBuildPaymentSummary(IntegrationTestCase):
    def test_contract_a_fields_present(self):
        s = build_payment_summary(
            frappe._dict(name="SRIPO-1", vendor="V", grand_total=10000, advance_percentage=50, currency="INR")
        )
        for key in (
            "po_reference",
            "vendor",
            "grand_total",
            "advance_or_milestone_percent",
            "amount_to_pay_now",
            "remaining_balance_preview",
            "payment_summary_remarks",
        ):
            self.assertIn(key, s)
        self.assertEqual((s["amount_to_pay_now"], s["remaining_balance_preview"]), (5000, 5000))

    def test_saved_percent_used_only_until_next_payment(self):
        po = frappe._dict(
            name="SRIPO-1",
            grand_total=10000,
            advance_percentage=50,
            advance_or_milestone_percent=40,
            payment_summary_paid_basis=0,
            payment_summary_updated_on="2030-06-01 10:00:00",
            payment_summary_remarks="40% advance",
        )
        s = build_payment_summary(po, already_paid=0)
        self.assertEqual((s["percent_source"], s["amount_to_pay_now"]), (SOURCE_SAVED, 4000))
        self.assertTrue(s["saved_summary_is_current"])

        s = build_payment_summary(po, already_paid=4000)
        self.assertNotEqual(s["percent_source"], SOURCE_SAVED)
        self.assertFalse(s["saved_summary_is_current"])
        self.assertEqual((s["amount_to_pay_now"], s["remaining_balance_preview"]), (6000, 0))


class TestPaymentSummaryAPI(IntegrationTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        _insert_po(PO_NAME, 10000, advance=50)

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.db.rollback()

    def test_summary_for_approved_po(self):
        s = get_po_payment_summary(PO_NAME)
        self.assertEqual(s["grand_total"], 10000)
        self.assertEqual(s["advance_or_milestone_percent"], 50)
        self.assertEqual(s["amount_to_pay_now"], 5000)
        self.assertEqual(s["remaining_balance_preview"], 5000)
        self.assertTrue(s["can_edit"])

    def test_settled_counts_submitted_payments_with_deductions_only(self):
        _insert_payment("PPS-PE-1", 2700, PO_NAME, deduction=300)  # 3000 gross settled
        _insert_payment("PPS-PE-2", 1000, PO_NAME, docstatus=0)  # draft: in process only
        _insert_po(OTHER_PO, 5000)
        _insert_payment("PPS-PE-3", 999, OTHER_PO)  # other PO: ignored
        s = get_po_payment_summary(PO_NAME)
        self.assertEqual(s["already_paid"], 3000)
        self.assertEqual(s["in_process_amount"], 1000)
        # Something already paid and no schedule: suggest the full remaining balance.
        self.assertEqual(s["amount_to_pay_now"], 7000)
        self.assertEqual(s["remaining_balance_preview"], 0)

    def test_preview_reflects_percentage_live(self):
        _insert_payment("PPS-PE-4", 2000, PO_NAME)
        p = preview_po_installment(PO_NAME, 25)
        self.assertEqual((p["amount_to_pay_now"], p["remaining_balance_preview"]), (2500, 5500))

    def test_remarks_persist_on_record(self):
        save_po_payment_summary(PO_NAME, 40, "  40% advance as per PI, balance on delivery  ")
        row = frappe.db.get_value(
            "Vendor Purchase Order",
            PO_NAME,
            [
                "payment_summary_remarks",
                "advance_or_milestone_percent",
                "amount_to_pay_now",
                "remaining_balance_preview",
                "payment_summary_updated_by",
                "payment_summary_updated_on",
            ],
            as_dict=True,
        )
        self.assertEqual(row.payment_summary_remarks, "40% advance as per PI, balance on delivery")
        self.assertEqual(row.advance_or_milestone_percent, 40)
        self.assertEqual(row.amount_to_pay_now, 4000)
        self.assertEqual(row.remaining_balance_preview, 6000)
        self.assertEqual(row.payment_summary_updated_by, "Administrator")
        self.assertTrue(row.payment_summary_updated_on)

        reloaded = frappe.get_doc("Vendor Purchase Order", PO_NAME)
        self.assertEqual(reloaded.payment_summary_remarks, "40% advance as per PI, balance on delivery")
        s = get_po_payment_summary(PO_NAME)
        self.assertEqual((s["percent_source"], s["amount_to_pay_now"]), (SOURCE_SAVED, 4000))
        self.assertTrue(
            frappe.db.exists(
                "Comment",
                {"reference_doctype": "Vendor Purchase Order", "reference_name": PO_NAME, "comment_type": "Info"},
            )
        )

    def test_save_requires_remarks_and_valid_percent(self):
        with self.assertRaises(frappe.ValidationError):
            save_po_payment_summary(PO_NAME, 40, "   ")
        with self.assertRaises(frappe.ValidationError):
            save_po_payment_summary(PO_NAME, 120, "too much")
        with self.assertRaises(frappe.ValidationError):
            save_po_payment_summary(PO_NAME, 0, "nothing to pay")

    def test_save_blocked_when_fully_paid(self):
        _insert_payment("PPS-PE-5", 10000, PO_NAME)
        with self.assertRaises(frappe.ValidationError):
            save_po_payment_summary(PO_NAME, 10, "extra")

    def test_only_approved_pos(self):
        _insert_po("SRIPO-990103", 1000, workflow_state="Verified (Yet to be approved)", docstatus=0)
        with self.assertRaises(frappe.ValidationError):
            get_po_payment_summary("SRIPO-990103")

    def test_non_finance_user_blocked(self):
        user = "pps-guest-test@example.com"
        if not frappe.db.exists("User", user):
            frappe.get_doc(
                {"doctype": "User", "email": user, "first_name": "PPS", "send_welcome_email": 0}
            ).insert(ignore_permissions=True)
        frappe.set_user(user)
        with self.assertRaises(frappe.PermissionError):
            get_po_payment_summary(PO_NAME)
        with self.assertRaises(frappe.PermissionError):
            save_po_payment_summary(PO_NAME, 10, "not allowed")
