# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Unit tests for Members 2, 3, and 4 notification modules (Task Allocation 10)."""

import importlib
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from sarveksha_erp.notifications.test_dispatcher import _ensure_frappe_stub

_ensure_frappe_stub()

po_notif = importlib.import_module("sarveksha_erp.notifications.po_workflow_notifications")
pay_notif = importlib.import_module("sarveksha_erp.notifications.payment_workflow_notifications")
post_notif = importlib.import_module("sarveksha_erp.notifications.post_payment_notifications")


class _FakeDoc(dict):
	def __init__(self, **kwargs):
		super().__init__(**kwargs)
		self._prev = None

	def __getattr__(self, key):
		try:
			return self[key]
		except KeyError:
			return None

	def get_doc_before_save(self):
		return self._prev


class TestPOWorkflowNotifications(unittest.TestCase):
	def test_draft_to_generated_notifies_verifiers(self):
		doc = _FakeDoc(
			name="SRIPO-0010",
			ref_number="SRIPOREF-0010",
			company="SRI",
			docstatus=0,
			workflow_state="Generated (Yet to be Verified)",
			prepared_by="po_generator@sarveksha.com",
		)
		doc._prev = _FakeDoc(workflow_state="Draft")

		with (
			patch.object(po_notif, "get_users_by_role", return_value=["po_verifier@sarveksha.com"]) as mock_role,
			patch.object(po_notif, "notify_users") as mock_notify,
		):
			po_notif.on_vpo_update(doc)

		mock_role.assert_called_once_with("PO Verifier", company="SRI")
		kwargs = mock_notify.call_args.kwargs
		self.assertEqual(kwargs["recipients"], ["po_verifier@sarveksha.com"])
		self.assertEqual(kwargs["doctype"], "Vendor Purchase Order")
		self.assertEqual(kwargs["docname"], "SRIPO-0010")
		self.assertIn("SRIPOREF-0010", kwargs["subject"])

	def test_verifier_send_back_includes_verifier_comments(self):
		doc = _FakeDoc(
			name="SRIPO-0011",
			company="SRI",
			docstatus=0,
			workflow_state="Draft",
			prepared_by="po_generator@sarveksha.com",
			verifier_comments="Attach updated quote.",
		)
		doc._prev = _FakeDoc(workflow_state="Generated (Yet to be Verified)")

		with patch.object(po_notif, "notify_users") as mock_notify:
			po_notif.on_vpo_update(doc)

		kwargs = mock_notify.call_args.kwargs
		self.assertEqual(kwargs["recipients"], ["po_generator@sarveksha.com"])
		self.assertEqual(kwargs["reason"], "Attach updated quote.")

	def test_approver_send_back_notifies_verifier_and_generator_with_reason(self):
		doc = _FakeDoc(
			name="SRIPO-0012",
			company="SRI",
			docstatus=0,
			workflow_state="Generated (Yet to be Verified)",
			prepared_by="po_generator@sarveksha.com",
			verified_by="po_verifier@sarveksha.com",
			approver_comments="Margin exceeds budget.",
		)
		doc._prev = _FakeDoc(workflow_state="Verified (Yet to be approved)")

		with patch.object(po_notif, "notify_users") as mock_notify:
			po_notif.on_vpo_update(doc)

		kwargs = mock_notify.call_args.kwargs
		self.assertEqual(kwargs["recipients"], ["po_verifier@sarveksha.com", "po_generator@sarveksha.com"])
		self.assertEqual(kwargs["reason"], "Margin exceeds budget.")

	def test_on_submit_skips_in_on_update_and_fires_once_in_on_submit(self):
		doc = _FakeDoc(
			name="SRIPO-0013",
			ref_number="SRIPOREF-0013",
			company="SRI",
			vendor="SUP-1",
			currency="INR",
			grand_total=50000,
			docstatus=1,
			workflow_state="Approved",
			prepared_by="po_generator@sarveksha.com",
		)
		doc._prev = _FakeDoc(workflow_state="Verified (Yet to be approved)")

		fake_frappe = MagicMock()
		fake_frappe.session = types.SimpleNamespace(user="po_approver@sarveksha.com")
		fake_frappe.db.get_value.return_value = "Acme Vendor"

		with (
			patch.object(po_notif, "frappe", fake_frappe),
			patch.object(po_notif, "get_users_by_role", return_value=["finance_clerk1@sarveksha.com"]),
			patch.object(po_notif, "notify_users") as mock_notify,
		):
			po_notif.on_vpo_update(doc)
			mock_notify.assert_not_called()

			po_notif.on_vpo_submit(doc)
			self.assertEqual(mock_notify.call_count, 2)
			self.assertEqual(mock_notify.call_args_list[0].kwargs["status_label"], "Task Completed")
			self.assertEqual(mock_notify.call_args_list[1].kwargs["recipients"], ["finance_clerk1@sarveksha.com"])


class TestPaymentWorkflowNotifications(unittest.TestCase):
	def test_draft_payment_entry_links_both_pe_and_po(self):
		pe = _FakeDoc(
			name="ACC-PAY-0001",
			company="SRI",
			party_type="Supplier",
			party="Acme",
			paid_amount=25000,
			paid_to_account_currency="INR",
			docstatus=0,
		)
		fake_frappe = MagicMock()
		fake_frappe.session = types.SimpleNamespace(user="finance_clerk1@sarveksha.com")
		fake_frappe.db.exists.return_value = True
		fake_frappe.db.get_value.return_value = "SRIPOREF-0020"

		with (
			patch.object(pay_notif, "frappe", fake_frappe),
			patch.object(pay_notif, "get_linked_vendor_purchase_orders", return_value={"SRIPO-0020"}),
			patch.object(pay_notif, "get_users_by_role", return_value=["finance_manager1@sarveksha.com"]),
			patch.object(pay_notif, "notify_users") as mock_notify,
		):
			pay_notif.on_payment_entry_after_insert(pe)

		kwargs = mock_notify.call_args.kwargs
		self.assertEqual(kwargs["doctype"], "Payment Entry")
		self.assertEqual(kwargs["docname"], "ACC-PAY-0001")
		self.assertEqual(kwargs["recipients"], ["finance_manager1@sarveksha.com"])
		self.assertEqual(kwargs["secondary_links"][0]["doctype"], "Vendor Purchase Order")
		self.assertEqual(kwargs["secondary_links"][0]["name"], "SRIPO-0020")

	def test_finance_send_back_passes_reason(self):
		po = _FakeDoc(
			name="SRIPO-0021",
			ref_number="SRIPOREF-0021",
			company="SRI",
			payment_forwarded_by="finance_clerk1@sarveksha.com",
			prepared_by="po_generator@sarveksha.com",
		)
		with (
			patch.object(pay_notif, "get_users_by_role", return_value=["finance_clerk2@sarveksha.com"]),
			patch.object(pay_notif, "notify_users") as mock_notify,
		):
			pay_notif.notify_finance_send_back(po, target="clerk", reason="Wrong TDS ledger.")

		kwargs = mock_notify.call_args.kwargs
		self.assertEqual(kwargs["reason"], "Wrong TDS ledger.")
		self.assertIn("finance_clerk1@sarveksha.com", kwargs["recipients"])


class TestPostPaymentNotifications(unittest.TestCase):
	def test_material_received_notifies_accounts_and_store(self):
		po = _FakeDoc(name="SRIPO-0030", ref_number="SRIPOREF-0030", company="SRI")
		with (
			patch.object(post_notif, "get_users_by_role", return_value=["finance_clerk1@sarveksha.com", "store1@sarveksha.com"]) as mock_role,
			patch.object(post_notif, "notify_users") as mock_notify,
		):
			post_notif.notify_material_received(po, "TAX-991", "2026-12-15", created_assets=["RA-001"])

		mock_role.assert_called_once_with(
			["Accounts Clerk", "Accounts Manager", "Stock User", "Store User"],
			company="SRI",
		)
		kwargs = mock_notify.call_args.kwargs
		self.assertIn("TAX-991", kwargs["subject"])
		self.assertIn("1 Received Asset", kwargs["task_completed"])

	def test_purchase_receipt_draft_and_submit(self):
		pr_draft = _FakeDoc(
			name="MAT-PRE-0001",
			company="SRI",
			supplier="Acme",
			docstatus=0,
			items=[_FakeDoc(purchase_order="SRIPO-0030")],
		)
		fake_frappe = MagicMock()
		fake_frappe.session = types.SimpleNamespace(user="store1@sarveksha.com")
		fake_frappe.db.exists.return_value = True
		fake_frappe.db.get_value.side_effect = [
			"SRIPOREF-0030",
			"SRIPOREF-0030",
			types.SimpleNamespace(prepared_by="po_generator@sarveksha.com", owner="po_generator@sarveksha.com"),
		]

		with (
			patch.object(post_notif, "frappe", fake_frappe),
			patch.object(post_notif, "get_users_by_role", return_value=["finance_clerk1@sarveksha.com"]),
			patch.object(post_notif, "notify_users") as mock_notify,
		):
			post_notif.notify_on_purchase_receipt(pr_draft)
			self.assertEqual(mock_notify.call_args.kwargs["doctype"], "Purchase Receipt")
			self.assertEqual(mock_notify.call_args.kwargs["secondary_links"][0]["name"], "SRIPO-0030")

			pr_draft["docstatus"] = 1
			post_notif.notify_on_purchase_receipt(pr_draft)
			self.assertEqual(mock_notify.call_args.kwargs["status_label"], "Task Completed")


if __name__ == "__main__":
	unittest.main()
