import frappe


def validate_payment_entry_workflow(doc, method=None):
    """Allow Accounts Clerk (or Accounts Manager / System Manager) to approve and submit Payment Entries."""
    current_user = frappe.session.user
    user_roles = set(frappe.get_roles(current_user))

    if "System Manager" in user_roles or "Administrator" in user_roles or current_user == "Administrator":
        return

    if not user_roles.intersection({"Accounts Clerk", "Accounts Manager"}):
        frappe.throw(
            "Only an Accounts Clerk or Accounts Manager can submit a Payment Entry.",
            frappe.PermissionError,
        )

    workflow_state = doc.get("workflow_state") or "Draft"
    db_state = frappe.db.get_value("Payment Entry", doc.name, "workflow_state") if doc.name else None

    is_valid_transition = (
        workflow_state in ("Completed", "Pending Approval")
        and db_state in (None, "", "Draft", "Pending Approval")
    )

    if not is_valid_transition:
        frappe.throw(
            f"Cannot submit Payment Entry. Current workflow state is '{workflow_state}'. "
            "Use the 'Approve & Submit' workflow action button.",
            frappe.ValidationError,
        )
