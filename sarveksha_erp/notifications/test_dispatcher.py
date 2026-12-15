# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Unit tests for sarveksha_erp.notifications.dispatcher (Task Allocation 10, Member 1)."""

from html import escape as _html_escape
import importlib
import sys
import types
import unittest
from unittest.mock import MagicMock, patch


def _ensure_frappe_stub():
	"""Install a minimal frappe stub only when running outside a Frappe bench environment."""
	if "frappe" in sys.modules:
		return

	frappe_mod = types.ModuleType("frappe")
	frappe_mod._ = lambda s: s
	frappe_mod.whitelist = lambda *a, **kw: (lambda f: f)
	frappe_mod.session = types.SimpleNamespace(user="po_generator@sarveksha.com")
	frappe_mod.db = MagicMock()
	frappe_mod.new_doc = MagicMock()
	frappe_mod.sendmail = MagicMock()
	frappe_mod.get_all = MagicMock()
	frappe_mod.log_error = MagicMock()
	frappe_mod.get_traceback = MagicMock(return_value="Traceback (mock)")

	utils_mod = types.ModuleType("frappe.utils")
	utils_mod.cint = lambda val: int(val or 0) if str(val or "").strip() not in ("True", "False") else (1 if val else 0)
	utils_mod.flt = lambda val, precision=None: round(float(val or 0), precision) if precision is not None else float(val or 0)
	utils_mod.fmt_money = lambda val, currency="": f"{currency} {float(val or 0):,.2f}".strip()
	utils_mod.escape_html = lambda val: _html_escape("" if val is None else str(val), quote=True)
	utils_mod.get_url_to_form = lambda dt, dn: f"https://erp.example.com/app/{dt.lower().replace(' ', '-')}/{dn}"

	pdf_mod = types.ModuleType("frappe.utils.pdf")
	pdf_mod.get_pdf = lambda html: b""

	frappe_mod.utils = utils_mod
	sys.modules["frappe"] = frappe_mod
	sys.modules["frappe.utils"] = utils_mod
	sys.modules["frappe.utils.pdf"] = pdf_mod


_ensure_frappe_stub()

dispatcher = importlib.import_module("sarveksha_erp.notifications.dispatcher")


class _FakeNotificationDoc:
	def __init__(self, idx):
		self.name = f"NL-{idx:04d}"
		self.type = None
		self.document_type = None
		self.document_name = None
		self.for_user = None
		self.from_user = None
		self.subject = None
		self.email_content = None
		self.insert_calls = []

	def insert(self, ignore_permissions=False):
		self.insert_calls.append(ignore_permissions)


class TestNotifyUsers(unittest.TestCase):
	def setUp(self):
		self.created_notifs = []

		def _new_doc(doctype):
			self.assertEqual(doctype, "Notification Log")
			doc = _FakeNotificationDoc(len(self.created_notifs) + 1)
			self.created_notifs.append(doc)
			return doc

		self.new_doc_side_effect = _new_doc

	def _mock_user_db(self, enabled_map, email_map=None):
		email_map = email_map or {}

		def _get_value(doctype, name, fieldname):
			self.assertEqual(doctype, "User")
			if fieldname == "enabled":
				return enabled_map.get(name, 0)
			if fieldname == "email":
				return email_map.get(name, name if "@" in name else None)
			return None

		return _get_value

	def test_forward_notification_filters_dedups_creates_bell_and_queues_email(self):
		enabled_map = {
			"po_generator@sarveksha.com": 1,
			"verifier1@sarveksha.com": 1,
			"verifier2@sarveksha.com": 1,
			"disabled@sarveksha.com": 0,
		}
		fake_frappe = MagicMock()
		fake_frappe.session = types.SimpleNamespace(user="po_generator@sarveksha.com")
		fake_frappe.db.get_value.side_effect = self._mock_user_db(enabled_map)
		fake_frappe.db.exists.return_value = "Default SMTP"
		fake_frappe.new_doc.side_effect = self.new_doc_side_effect
		fake_frappe.get_traceback.return_value = "tb"

		with (
			patch.object(dispatcher, "frappe", fake_frappe),
			patch.object(
				dispatcher,
				"get_url_to_form",
				side_effect=lambda dt, dn: f"https://erp.sarveksha.com/app/{dt.lower().replace(' ', '-')}/{dn}",
			),
		):
			result = dispatcher.notify_users(
				recipients=[
					"po_generator@sarveksha.com",
					"verifier1@sarveksha.com",
					"verifier1@sarveksha.com",
					"disabled@sarveksha.com",
					"Guest",
					"",
					"verifier2@sarveksha.com",
				],
				subject="PO SRIPO-0001 Ready for Verification",
				task_completed="PO SRIPO-0001 was submitted by po_generator@sarveksha.com.",
				pending_action="Please review items, rates, and payment terms and verify the PO.",
				doctype="Vendor Purchase Order",
				docname="SRIPO-0001",
			)

		self.assertEqual(result["notified_users"], ["verifier1@sarveksha.com", "verifier2@sarveksha.com"])
		self.assertEqual(result["notification_logs"], ["NL-0001", "NL-0002"])
		self.assertTrue(result["email_queued"])
		self.assertEqual(result["primary_url"], "https://erp.sarveksha.com/app/vendor-purchase-order/SRIPO-0001")

		self.assertEqual(len(self.created_notifs), 2)
		for notif, expected_user in zip(self.created_notifs, ["verifier1@sarveksha.com", "verifier2@sarveksha.com"]):
			self.assertEqual(notif.type, "Alert")
			self.assertEqual(notif.document_type, "Vendor Purchase Order")
			self.assertEqual(notif.document_name, "SRIPO-0001")
			self.assertEqual(notif.for_user, expected_user)
			self.assertEqual(notif.from_user, "po_generator@sarveksha.com")
			self.assertEqual(notif.insert_calls, [True])
			self.assertIn("Action Required", notif.email_content)
			self.assertIn("Open Vendor Purchase Order (SRIPO-0001)", notif.email_content)
			self.assertNotIn("Send-Back Remarks", notif.email_content)

		fake_frappe.sendmail.assert_called_once()
		kwargs = fake_frappe.sendmail.call_args.kwargs
		self.assertEqual(kwargs["recipients"], ["verifier1@sarveksha.com", "verifier2@sarveksha.com"])
		self.assertEqual(kwargs["now"], False)
		self.assertEqual(kwargs["reference_doctype"], "Vendor Purchase Order")
		self.assertEqual(kwargs["reference_name"], "SRIPO-0001")
		self.assertIn("https://erp.sarveksha.com/app/vendor-purchase-order/SRIPO-0001", kwargs["message"])

	def test_send_back_notification_includes_remarks_secondary_links_and_escapes_html(self):
		fake_frappe = MagicMock()
		fake_frappe.session = types.SimpleNamespace(user="finance_mgr@sarveksha.com")
		fake_frappe.db.get_value.side_effect = self._mock_user_db(
			{"Administrator": 1},
			{"Administrator": "admin@sarveksha.com"},
		)
		fake_frappe.db.exists.return_value = "Default SMTP"
		fake_frappe.new_doc.side_effect = self.new_doc_side_effect

		with (
			patch.object(dispatcher, "frappe", fake_frappe),
			patch.object(
				dispatcher,
				"get_url_to_form",
				side_effect=lambda dt, dn: f"https://erp.sarveksha.com/app/{dt.lower().replace(' ', '-')}/{dn}",
			),
		):
			result = dispatcher.notify_users(
				recipients="Administrator",
				subject="PO SRIPO-0009 Sent Back",
				task_completed="Finance action was sent back.",
				pending_action="Correct tax breakup <GST & TDS> and resubmit.",
				doctype="Payment Entry",
				docname="ACC-PAY-2026-0001",
				secondary_links=[("Vendor Purchase Order", "SRIPO-0009")],
				reason="Tax mismatch <script>alert(1)</script> & missing UTR",
			)

		self.assertEqual(result["notified_users"], ["Administrator"])
		self.assertEqual(result["email_recipients"], ["admin@sarveksha.com"])
		html = fake_frappe.sendmail.call_args.kwargs["message"]
		self.assertIn("Sent Back for Revision", html)
		self.assertIn("Send-Back Remarks", html)
		self.assertIn("Tax mismatch &lt;script&gt;alert(1)&lt;/script&gt; &amp; missing UTR", html)
		self.assertNotIn("<script>", html)
		self.assertIn("Open Payment Entry (ACC-PAY-2026-0001)", html)
		self.assertIn("https://erp.sarveksha.com/app/vendor-purchase-order/SRIPO-0009", html)
		self.assertIn("Open Vendor Purchase Order (SRIPO-0009)", html)

	def test_completed_badge_and_include_actor_option(self):
		fake_frappe = MagicMock()
		fake_frappe.session = types.SimpleNamespace(user="store@sarveksha.com")
		fake_frappe.db.get_value.side_effect = self._mock_user_db({"store@sarveksha.com": 1})
		fake_frappe.db.exists.return_value = "Default SMTP"
		fake_frappe.new_doc.side_effect = self.new_doc_side_effect

		with (
			patch.object(dispatcher, "frappe", fake_frappe),
			patch.object(dispatcher, "get_url_to_form", return_value="https://erp.sarveksha.com/app/pr/PR-001"),
		):
			# Excluded when include_actor=False
			skipped = dispatcher.notify_users(
				recipients=["store@sarveksha.com"],
				subject="Done",
				task_completed="Submitted.",
				pending_action="No further action required. Audit trail complete.",
				doctype="Purchase Receipt",
				docname="PR-001",
			)
			self.assertEqual(skipped["notified_users"], [])
			fake_frappe.sendmail.assert_not_called()

			# Included when include_actor=True
			sent = dispatcher.notify_users(
				recipients=["store@sarveksha.com"],
				subject="Done",
				task_completed="Submitted.",
				pending_action="No further action required. Audit trail complete.",
				doctype="Purchase Receipt",
				docname="PR-001",
				include_actor=True,
			)
			self.assertEqual(sent["notified_users"], ["store@sarveksha.com"])
			html = fake_frappe.sendmail.call_args.kwargs["message"]
			self.assertIn("Task Completed", html)

	def test_sendmail_error_is_logged_and_does_not_abort_or_raise(self):
		fake_frappe = MagicMock()
		fake_frappe.session = types.SimpleNamespace(user="actor@sarveksha.com")
		fake_frappe.db.get_value.side_effect = self._mock_user_db({"target@sarveksha.com": 1})
		fake_frappe.db.exists.return_value = "Default SMTP"
		fake_frappe.new_doc.side_effect = self.new_doc_side_effect
		fake_frappe.get_traceback.return_value = "OutgoingEmailError traceback"
		fake_frappe.sendmail.side_effect = RuntimeError("SMTP connection refused")

		with (
			patch.object(dispatcher, "frappe", fake_frappe),
			patch.object(dispatcher, "get_url_to_form", return_value="https://erp.sarveksha.com/app/vpo/PO-1"),
		):
			result = dispatcher.notify_users(
				recipients=["target@sarveksha.com"],
				subject="PO Approved",
				task_completed="Approved.",
				pending_action="Verify taxes.",
				doctype="Vendor Purchase Order",
				docname="PO-1",
			)

		self.assertEqual(result["notification_logs"], ["NL-0001"])
		self.assertFalse(result["email_queued"])
		fake_frappe.log_error.assert_called_once()
		self.assertEqual(fake_frappe.log_error.call_args.kwargs["title"], "Notification Dispatch Error")

	def test_notification_log_error_does_not_block_email_or_other_users(self):
		fake_frappe = MagicMock()
		fake_frappe.session = types.SimpleNamespace(user="actor@sarveksha.com")
		fake_frappe.db.get_value.side_effect = self._mock_user_db({"u1@sarveksha.com": 1, "u2@sarveksha.com": 1})
		fake_frappe.db.exists.return_value = "Default SMTP"
		fake_frappe.get_traceback.return_value = "LogError traceback"

		bad_doc = MagicMock()
		bad_doc.insert.side_effect = RuntimeError("DB lock")
		good_doc = _FakeNotificationDoc(2)
		fake_frappe.new_doc.side_effect = [bad_doc, good_doc]

		with (
			patch.object(dispatcher, "frappe", fake_frappe),
			patch.object(dispatcher, "get_url_to_form", return_value="https://erp.sarveksha.com/app/vpo/PO-2"),
		):
			result = dispatcher.notify_users(
				recipients=["u1@sarveksha.com", "u2@sarveksha.com"],
				subject="Test",
				task_completed="Transitioned.",
				pending_action="Review.",
				doctype="Vendor Purchase Order",
				docname="PO-2",
			)

		self.assertEqual(result["notification_logs"], ["NL-0002"])
		self.assertTrue(result["email_queued"])
		fake_frappe.log_error.assert_called_once()
		self.assertEqual(fake_frappe.log_error.call_args.kwargs["title"], "Notification Log Error")

	def test_email_is_optional_when_no_outgoing_email_account_or_disabled(self):
		fake_frappe = MagicMock()
		fake_frappe.session = types.SimpleNamespace(user="actor@sarveksha.com")
		fake_frappe.db.get_value.side_effect = self._mock_user_db({"target@sarveksha.com": 1})
		fake_frappe.db.exists.return_value = None
		fake_frappe.new_doc.side_effect = self.new_doc_side_effect

		with (
			patch.object(dispatcher, "frappe", fake_frappe),
			patch.object(dispatcher, "get_url_to_form", return_value="https://erp.sarveksha.com/app/vpo/PO-3"),
		):
			no_smtp = dispatcher.notify_users(
				recipients=["target@sarveksha.com"],
				subject="PO Ready",
				task_completed="Generated.",
				pending_action="Verify.",
				doctype="Vendor Purchase Order",
				docname="PO-3",
			)
			fake_frappe.db.exists.return_value = "Default SMTP"
			caller_off = dispatcher.notify_users(
				recipients=["target@sarveksha.com"],
				subject="PO Ready",
				task_completed="Generated.",
				pending_action="Verify.",
				doctype="Vendor Purchase Order",
				docname="PO-3",
				send_email=False,
			)

		self.assertEqual(len(no_smtp["notification_logs"]), 1)
		self.assertFalse(no_smtp["email_queued"])
		self.assertEqual(no_smtp["email_skipped_reason"], "no_outgoing_email_account")
		self.assertEqual(len(caller_off["notification_logs"]), 1)
		self.assertFalse(caller_off["email_queued"])
		self.assertEqual(caller_off["email_skipped_reason"], "email_disabled_by_caller")
		fake_frappe.sendmail.assert_not_called()
		fake_frappe.log_error.assert_not_called()


class TestGetUsersByRole(unittest.TestCase):
	def test_get_users_by_role_filters_inactive_and_respects_company_permissions(self):
		fake_frappe = MagicMock()

		def _get_all(doctype, filters=None, fields=None, pluck=None):
			if doctype == "Has Role":
				return ["u1@s.com", "u2@s.com", "u3@s.com", "disabled@s.com", "u1@s.com", "Guest"]
			if doctype == "User":
				return ["u1@s.com", "u2@s.com", "u3@s.com"]
			if doctype == "User Permission":
				# u1 is unrestricted (not present), u2 allowed for Company A, u3 restricted to Company B
				return [
					{"user": "u2@s.com", "for_value": "Company A"},
					{"user": "u3@s.com", "for_value": "Company B"},
				]
			return []

		fake_frappe.get_all.side_effect = _get_all

		with patch.object(dispatcher, "frappe", fake_frappe):
			all_active = dispatcher.get_users_by_role("PO Verifier")
			company_a = dispatcher.get_users_by_role("PO Verifier", company="Company A")
			company_b = dispatcher.get_users_by_role(["PO Verifier", "PO Approver"], company="Company B")

		self.assertEqual(all_active, ["u1@s.com", "u2@s.com", "u3@s.com"])
		self.assertEqual(company_a, ["u1@s.com", "u2@s.com"])
		self.assertEqual(company_b, ["u1@s.com", "u3@s.com"])


if __name__ == "__main__":
	unittest.main()
