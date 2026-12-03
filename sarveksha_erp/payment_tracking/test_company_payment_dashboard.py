# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sarveksha_erp.payment_tracking.company_payment_dashboard import (
    STATUS_DUE,
    STATUS_NOT_SCHEDULED,
    STATUS_OVERDUE,
    STATUS_PAID,
    aggregate_companies,
    build_chart,
    build_po_row,
    compute_schedule_status,
    get_company_payment_dashboard,
)

VENDOR_A = "CPD Unit Vendor A"
VENDOR_B = "CPD Unit Vendor B"
SRI = "Sarveksha Realty and Inframine LLP"
SL = "Sarveksha SL Limited"
AS_OF = "2030-06-15"  # FY 2030-31
SRI_PO_SCHEDULED = "SRIPO-991001"
SRI_PO_UNSCHEDULED = "SRIPO-991002"
SRI_PO_DRAFT = "SRIPO-991003"
SRI_PO_CANCELLED = "SRIPO-991004"
SL_PO = "SRIPO-991005"


def _schedule(*rows):
    return [frappe._dict(due_date=d, payment_amount=a) for d, a in rows]


class TestComputeScheduleStatus(IntegrationTestCase):
    def test_unpaid_with_past_row_is_overdue(self):
        res = compute_schedule_status(_schedule(("2030-05-01", 300), ("2030-08-01", 700)), 0, AS_OF)
        self.assertEqual(res["status"], STATUS_OVERDUE)
        self.assertEqual(res["next_due_date"], "2030-05-01")
        self.assertEqual(res["next_due_amount"], 300)
        self.assertEqual(res["overdue_amount"], 300)

    def test_partly_paid_next_due_is_unpaid_part_of_current_row(self):
        res = compute_schedule_status(_schedule(("2030-07-01", 300), ("2030-08-01", 700)), 100, AS_OF)
        self.assertEqual(res["status"], STATUS_DUE)
        self.assertEqual(res["next_due_date"], "2030-07-01")
        self.assertEqual(res["next_due_amount"], 200)
        self.assertEqual(res["overdue_amount"], 0)

    def test_first_row_covered_moves_to_second(self):
        res = compute_schedule_status(_schedule(("2030-05-01", 300), ("2030-08-01", 700)), 500, AS_OF)
        self.assertEqual(res["status"], STATUS_DUE)
        self.assertEqual(res["next_due_date"], "2030-08-01")
        self.assertEqual(res["next_due_amount"], 500)

    def test_rows_are_applied_in_due_date_order(self):
        res = compute_schedule_status(_schedule(("2030-08-01", 700), ("2030-05-01", 300)), 300, AS_OF)
        self.assertEqual(res["next_due_date"], "2030-08-01")
        self.assertEqual(res["overdue_amount"], 0)

    def test_fully_paid(self):
        res = compute_schedule_status(_schedule(("2030-05-01", 300)), 300, AS_OF)
        self.assertEqual(res["status"], STATUS_PAID)
        self.assertIsNone(res["next_due_date"])

    def test_no_schedule(self):
        self.assertEqual(compute_schedule_status([], 0, AS_OF)["status"], STATUS_NOT_SCHEDULED)


class TestAggregation(IntegrationTestCase):
    def test_company_rollup_kpis_and_chart(self):
        def po(name, total, vendor):
            return frappe._dict(name=name, grand_total=total, currency="INR", company=SRI, vendor=vendor)

        rows = {
            (SRI, "INR"): [
                build_po_row(po("P1", 1000, "V1"), _schedule(("2030-05-01", 1000)), 200, 50, AS_OF, 150),
                build_po_row(po("P2", 500, "V2"), [], 0, 0, AS_OF),
            ],
            (SL, "INR"): [build_po_row(po("P3", 400, "V1"), _schedule(("2030-09-01", 400)), 400, 0, AS_OF)],
        }
        companies, kpis = aggregate_companies(rows)
        sri = next(c for c in companies if c["company"] == SRI)
        sl = next(c for c in companies if c["company"] == SL)

        self.assertEqual(sri["po_count"], 2)
        self.assertEqual(sri["vendor_count"], 2)
        self.assertEqual(sri["grand_total"], 1500)
        self.assertEqual(sri["paid"], 200)
        self.assertEqual(sri["in_process"], 50)
        self.assertEqual(sri["fy_paid"], 150)
        self.assertEqual(sri["remaining"], 1300)
        self.assertEqual(sri["next_due_date"], "2030-05-01")
        self.assertEqual(sri["overdue_amount"], 800)
        self.assertEqual(sri["status"], STATUS_OVERDUE)
        self.assertEqual(sl["status"], STATUS_PAID)
        self.assertEqual(companies[0]["company"], SRI)  # overdue first

        self.assertEqual(len(kpis), 1)
        self.assertEqual(kpis[0]["remaining"], 1300)
        self.assertEqual(kpis[0]["company_count"], 2)
        self.assertEqual(kpis[0]["companies_with_dues"], 1)

        chart = build_chart(companies)
        self.assertEqual(chart["currency"], "INR")
        self.assertEqual(chart["labels"], [SRI])
        self.assertEqual(chart["remaining"], [1300])


def _insert_po(name, company, vendor, workflow_state, docstatus, grand_total, currency="INR"):
    po = frappe.new_doc("Vendor Purchase Order")
    po.update(
        {
            "name": name,
            "vendor": vendor,
            "company": company,
            "currency": currency,
            "grand_total": grand_total,
            "workflow_state": workflow_state,
            "docstatus": docstatus,
            "po_date": "2030-04-10",
        }
    )
    po.db_insert()


def _insert_schedule_row(parent, idx, due_date, amount):
    row = frappe.new_doc("Payment Schedule")
    row.update(
        {
            "name": frappe.generate_hash(length=10),
            "parent": parent,
            "parenttype": "Vendor Purchase Order",
            "parentfield": "payment_schedule",
            "idx": idx,
            "due_date": due_date,
            "payment_amount": amount,
        }
    )
    row.db_insert()


def _insert_payment(name, party, company, posting_date, amount, docstatus, remarks, currency="INR"):
    pe = frappe.new_doc("Payment Entry")
    pe.update(
        {
            "name": name,
            "payment_type": "Pay",
            "party_type": "Supplier",
            "party": party,
            "company": company,
            "posting_date": posting_date,
            "paid_amount": amount,
            "received_amount": amount,
            "paid_from_account_currency": currency,
            "paid_to_account_currency": currency,
            "source_exchange_rate": 1,
            "remarks": remarks,
            "docstatus": docstatus,
        }
    )
    pe.db_insert()


class TestCompanyPaymentDashboard(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _insert_po(SRI_PO_SCHEDULED, SRI, VENDOR_A, "Approved", 1, 10000)
        _insert_schedule_row(SRI_PO_SCHEDULED, 1, "2030-05-01", 3000)
        _insert_schedule_row(SRI_PO_SCHEDULED, 2, "2030-09-01", 7000)
        _insert_po(SRI_PO_UNSCHEDULED, SRI, VENDOR_B, "Approved", 1, 2000)
        _insert_po(SRI_PO_DRAFT, SRI, VENDOR_A, "Draft", 0, 5000)
        _insert_po(SRI_PO_CANCELLED, SRI, VENDOR_A, "Approved", 2, 4000)
        _insert_po(SL_PO, SL, VENDOR_A, "Approved", 1, 800, currency="USD")

        _insert_payment("CPD-PE-0001", VENDOR_A, SRI, "2030-05-02", 1000, 1, f"Advance {SRI_PO_SCHEDULED}")
        _insert_payment("CPD-PE-0002", VENDOR_A, SRI, "2030-06-01", 500, 0, f"Milestone {SRI_PO_SCHEDULED}")
        # previous FY: counts as paid, not as FY paid
        _insert_payment(
            "CPD-PE-0003", VENDOR_B, SRI, "2030-03-15", 400, 1, f"Old payment {SRI_PO_UNSCHEDULED}"
        )
        _insert_payment(
            "CPD-PE-0004", VENDOR_A, SRI, "2030-06-05", 999, 1, f"For cancelled {SRI_PO_CANCELLED}"
        )
        _insert_payment("CPD-PE-0005", VENDOR_A, SL, "2030-06-06", 800, 1, f"Full {SL_PO}", currency="USD")

    def _get(self, **kw):
        # Limit to the test POs: real POs belong to other vendors
        data_a = get_company_payment_dashboard(vendor=VENDOR_A, as_of=AS_OF, **kw)
        data_b = get_company_payment_dashboard(vendor=VENDOR_B, as_of=AS_OF, **kw)
        return data_a, data_b

    def test_rows_are_paying_companies(self):
        data_a, _ = self._get()
        self.assertEqual(
            {(c["company"], c["currency"]) for c in data_a["companies"]}, {(SRI, "INR"), (SL, "USD")}
        )
        sri = next(c for c in data_a["companies"] if c["company"] == SRI)
        # draft and cancelled POs are excluded
        self.assertEqual({p["po"] for p in sri["pos"]}, {SRI_PO_SCHEDULED})
        self.assertEqual(sri["pos"][0]["vendor"], VENDOR_A)

    def test_paid_in_process_remaining_and_due(self):
        data_a, data_b = self._get()
        sri = next(c for c in data_a["companies"] if c["company"] == SRI)
        self.assertEqual(sri["paid"], 1000)
        self.assertEqual(sri["in_process"], 500)
        self.assertEqual(sri["fy_paid"], 1000)
        self.assertEqual(sri["remaining"], 9000)
        self.assertEqual(sri["next_due_date"], "2030-05-01")
        self.assertEqual(sri["next_due_amount"], 2000)
        self.assertEqual(sri["overdue_amount"], 2000)
        self.assertEqual(sri["status"], STATUS_OVERDUE)

        sri_b = data_b["companies"][0]
        self.assertEqual(sri_b["paid"], 400)
        self.assertEqual(sri_b["fy_paid"], 0)  # paid in the previous FY
        self.assertEqual(sri_b["remaining"], 1600)
        self.assertEqual(sri_b["status"], STATUS_NOT_SCHEDULED)

        sl = next(c for c in data_a["companies"] if c["company"] == SL)
        self.assertEqual(sl["remaining"], 0)
        self.assertEqual(sl["status"], STATUS_PAID)

    def test_kpis_are_per_currency(self):
        data_a, _ = self._get()
        kpis = {k["currency"]: k for k in data_a["kpis_by_currency"]}
        self.assertEqual(kpis["INR"]["remaining"], 9000)
        self.assertEqual(kpis["USD"]["paid"], 800)
        self.assertEqual(kpis["USD"]["companies_with_dues"], 0)

    def test_show_and_company_filters(self):
        data_a, _ = self._get(show="With dues")
        self.assertEqual([c["company"] for c in data_a["companies"]], [SRI])
        data_a, _ = self._get(show="Overdue only")
        self.assertEqual([c["company"] for c in data_a["companies"]], [SRI])
        early = get_company_payment_dashboard(vendor=VENDOR_A, as_of="2030-04-20", show="Overdue only")
        self.assertEqual(early["companies"], [])
        only_sl = get_company_payment_dashboard(vendor=VENDOR_A, company=SL, as_of=AS_OF)
        self.assertEqual([c["company"] for c in only_sl["companies"]], [SL])

    def test_non_finance_user_is_refused(self):
        frappe.set_user("Guest")
        try:
            with patch("frappe.get_roles", return_value=["PO Approver"]):
                with self.assertRaises(frappe.PermissionError):
                    get_company_payment_dashboard(as_of=AS_OF)
        finally:
            frappe.set_user("Administrator")
