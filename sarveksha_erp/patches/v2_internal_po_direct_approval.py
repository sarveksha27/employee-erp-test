"""Internal POs skip the PO Verifier: Draft -> Generated (Yet to be approved) -> Approved.

Vendor POs keep Draft -> Generated (Yet to be Verified) -> Verified (Yet to be approved) -> Approved.
The workflow is no longer shipped as a fixture, so it is updated in place on every site; the
patch is idempotent and only adds or adjusts the rows it needs.
"""

import frappe

WORKFLOW = "Vendor Purchase Order Workflow"
INTERNAL_STATE = "Generated (Yet to be approved)"
VENDOR_STATE = "Generated (Yet to be Verified)"
IS_INTERNAL = 'doc.po_type == "Internal PO"'
IS_NOT_INTERNAL = 'doc.po_type != "Internal PO"'


def execute():
	if not frappe.db.exists("Workflow", WORKFLOW):
		return

	if not frappe.db.exists("Workflow State", INTERNAL_STATE):
		frappe.get_doc(
			{"doctype": "Workflow State", "workflow_state_name": INTERNAL_STATE, "style": "Warning"}
		).insert(ignore_permissions=True)

	for action in ("Generate PO", "Approve", "Send Back"):
		if not frappe.db.exists("Workflow Action Master", action):
			frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
				ignore_permissions=True
			)

	wf = frappe.get_doc("Workflow", WORKFLOW)

	if not any(s.state == INTERNAL_STATE for s in wf.states):
		wf.append(
			"states",
			{"state": INTERNAL_STATE, "doc_status": "0", "allow_edit": "PO Approver", "send_email": 1},
		)

	# Vendor POs only go to the Verifier
	for t in wf.transitions:
		if t.state == "Draft" and t.action == "Generate PO" and t.next_state == VENDOR_STATE:
			t.condition = IS_NOT_INTERNAL

	def ensure(state, action, next_state, allowed, condition=None):
		for t in wf.transitions:
			if t.state == state and t.action == action and t.next_state == next_state:
				t.allowed = allowed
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

	# Internal POs go straight to the Approver, who approves or sends back to the Generator
	ensure("Draft", "Generate PO", INTERNAL_STATE, "PO Generator", IS_INTERNAL)
	ensure(INTERNAL_STATE, "Approve", "Approved", "PO Approver")
	ensure(INTERNAL_STATE, "Send Back", "Draft", "PO Approver")

	wf.save(ignore_permissions=True)
