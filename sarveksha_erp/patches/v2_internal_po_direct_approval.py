"""Separate Internal PO and External (Vendor) PO workflows inside Vendor Purchase Order Workflow.

- External / Vendor PO (doc.po_type != "Internal PO"):
    Draft -> Generate PO (PO Generator) -> Generated (Yet to be Verified)
          -> Verify (PO Verifier) -> Verified (Yet to be approved)
          -> Approve (PO Approver) -> Approved
- Internal PO (doc.po_type == "Internal PO"):
    Draft -> Generate PO (PO Generator) -> Generated (Yet to be Approved)
          -> Approve (PO Approver) -> Approved
          (Send Back -> Draft by PO Approver)
    No PO Verifier involvement and no Verified state.
"""

import frappe

WORKFLOW = "Vendor Purchase Order Workflow"
INTERNAL_STATE = "Generated (Yet to be Approved)"
OLD_INTERNAL_STATE = "Generated (Yet to be approved)"
VENDOR_GENERATED_STATE = "Generated (Yet to be Verified)"
VENDOR_VERIFIED_STATE = "Verified (Yet to be approved)"
IS_INTERNAL = 'doc.po_type == "Internal PO"'
IS_EXTERNAL = 'doc.po_type != "Internal PO"'


def execute():
	if not frappe.db.exists("Workflow", WORKFLOW):
		return

	# Ensure canonical Workflow State exists
	if not frappe.db.exists("Workflow State", INTERNAL_STATE):
		frappe.get_doc(
			{"doctype": "Workflow State", "workflow_state_name": INTERNAL_STATE, "style": "Warning"}
		).insert(ignore_permissions=True)

	for action in ("Generate PO", "Verify", "Approve", "Send Back"):
		if not frappe.db.exists("Workflow Action Master", action):
			frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
				ignore_permissions=True
			)

	# Migrate any existing records from old lowercase state name
	if frappe.db.table_exists("Vendor Purchase Order"):
		frappe.db.sql(
			"UPDATE `tabVendor Purchase Order` SET workflow_state = %s WHERE workflow_state = %s",
			(INTERNAL_STATE, OLD_INTERNAL_STATE),
		)

	wf = frappe.get_doc("Workflow", WORKFLOW)

	# Remove old lowercase state entry if present
	wf.states = [s for s in wf.states if s.state != OLD_INTERNAL_STATE]

	# Ensure canonical Internal PO state exists
	if not any(s.state == INTERNAL_STATE for s in wf.states):
		wf.append(
			"states",
			{"state": INTERNAL_STATE, "doc_status": "0", "allow_edit": "PO Approver", "send_email": 0},
		)

	# Remove any stale transitions pointing to/from old lowercase state name
	wf.transitions = [
		t
		for t in wf.transitions
		if t.state != OLD_INTERNAL_STATE and t.next_state != OLD_INTERNAL_STATE
	]

	def ensure(state, action, next_state, allowed, condition):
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

	# ── External / Vendor PO Workflow (doc.po_type != "Internal PO") ──
	ensure("Draft", "Generate PO", VENDOR_GENERATED_STATE, "PO Generator", IS_EXTERNAL)
	ensure(VENDOR_GENERATED_STATE, "Verify", VENDOR_VERIFIED_STATE, "PO Verifier", IS_EXTERNAL)
	ensure(VENDOR_GENERATED_STATE, "Send Back", "Draft", "PO Verifier", IS_EXTERNAL)
	ensure(VENDOR_VERIFIED_STATE, "Approve", "Approved", "PO Approver", IS_EXTERNAL)
	ensure(VENDOR_VERIFIED_STATE, "Send Back", VENDOR_GENERATED_STATE, "PO Approver", IS_EXTERNAL)

	# ── Internal PO Workflow (doc.po_type == "Internal PO") ──
	# No PO Verifier and no Verified state: Draft -> Generated (Yet to be Approved) -> Approved
	ensure("Draft", "Generate PO", INTERNAL_STATE, "PO Generator", IS_INTERNAL)
	ensure(INTERNAL_STATE, "Approve", "Approved", "PO Approver", IS_INTERNAL)
	ensure(INTERNAL_STATE, "Send Back", "Draft", "PO Approver", IS_INTERNAL)

	wf.save(ignore_permissions=True)
	frappe.clear_cache(doctype="Vendor Purchase Order")
