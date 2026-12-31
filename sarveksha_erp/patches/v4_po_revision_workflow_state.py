"""Add dedicated 'Revised (Yet to be Approved)' state for PO revisions between Approved and payment initiation.

- Only PO Generator can revise an Approved PO (before any payment is initiated).
- Revised PO goes directly to 'Revised (Yet to be Approved)'.
- Only PO Approver can Approve (-> Approved) or Send Back (-> Draft) a revised PO.
"""

import frappe

WORKFLOW = "Vendor Purchase Order Workflow"
REVISED_STATE = "Revised (Yet to be Approved)"


def execute():
	if not frappe.db.exists("Workflow", WORKFLOW):
		return

	if not frappe.db.exists("Workflow State", REVISED_STATE):
		frappe.get_doc(
			{"doctype": "Workflow State", "workflow_state_name": REVISED_STATE, "style": "Warning"}
		).insert(ignore_permissions=True)

	for action in ("Approve", "Send Back"):
		if not frappe.db.exists("Workflow Action Master", action):
			frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
				ignore_permissions=True
			)

	wf = frappe.get_doc("Workflow", WORKFLOW)

	if not any(s.state == REVISED_STATE for s in wf.states):
		wf.append(
			"states",
			{"state": REVISED_STATE, "doc_status": "0", "allow_edit": "PO Approver", "send_email": 0},
		)

	def ensure(state, action, next_state, allowed, condition=None):
		for t in wf.transitions:
			if t.state == state and t.action == action and t.next_state == next_state:
				t.allowed = allowed
				t.allow_self_approval = 1
				t.condition = condition
				return
		wf.append(
			"transitions",
			{
				"state": state,
				"action": action,
				"next_state": next_state,
				"allowed": allowed,
				"allow_self_approval": 1,
				"condition": condition,
			},
		)

	ensure(REVISED_STATE, "Approve", "Approved", "PO Approver")
	ensure(REVISED_STATE, "Send Back", "Draft", "PO Approver")

	wf.save(ignore_permissions=True)
	frappe.clear_cache(doctype="Vendor Purchase Order")
	frappe.clear_cache(doctype="Workflow")
