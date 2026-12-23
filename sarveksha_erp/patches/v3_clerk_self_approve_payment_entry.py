"""Allow Accounts Clerk to draft, approve, and submit Payment Entries directly without Accounts Manager."""

import frappe


WORKFLOW = "Payment Entry Approval Workflow"


def _ensure_clerk_submit_permission():
	filters = {"parent": "Payment Entry", "role": "Accounts Clerk", "permlevel": 0}
	name = frappe.db.get_value("Custom DocPerm", filters, "name")
	if name:
		doc = frappe.get_doc("Custom DocPerm", name)
	else:
		doc = frappe.new_doc("Custom DocPerm")
		doc.parent = "Payment Entry"
		doc.parenttype = "DocType"
		doc.parentfield = "permissions"
		doc.role = "Accounts Clerk"
		doc.permlevel = 0

	for field, val in {
		"read": 1,
		"write": 1,
		"create": 1,
		"submit": 1,
		"cancel": 1,
		"amend": 1,
		"print": 1,
		"email": 1,
	}.items():
		setattr(doc, field, val)
	doc.flags.ignore_permissions = True
	doc.save()


def execute():
	_ensure_clerk_submit_permission()

	if not frappe.db.exists("Workflow", WORKFLOW):
		frappe.clear_cache(doctype="Payment Entry")
		return

	wf = frappe.get_doc("Workflow", WORKFLOW)

	for s in wf.states:
		if s.state in ("Draft", "Completed"):
			s.allow_edit = "Accounts Clerk"

	# Remove Draft -> Pending Approval (Send for Approval) so clerk goes straight Draft -> Completed
	wf.transitions = [
		t
		for t in wf.transitions
		if not (t.state == "Draft" and t.next_state == "Pending Approval")
	]

	def ensure(state, action, next_state, allowed):
		for t in wf.transitions:
			if t.state == state and t.action == action and t.next_state == next_state:
				t.allowed = allowed
				t.allow_self_approval = 1
				return
		wf.append(
			"transitions",
			{
				"state": state,
				"action": action,
				"next_state": next_state,
				"allowed": allowed,
				"allow_self_approval": 1,
			},
		)

	ensure("Draft", "Approve & Submit", "Completed", "Accounts Clerk")
	# Keep Pending Approval transitions usable by Accounts Clerk for any existing pending entries
	ensure("Pending Approval", "Approve & Submit", "Completed", "Accounts Clerk")
	ensure("Pending Approval", "Reject", "Draft", "Accounts Clerk")

	wf.save(ignore_permissions=True)
	frappe.clear_cache(doctype="Payment Entry")
	frappe.clear_cache(doctype="Workflow")
