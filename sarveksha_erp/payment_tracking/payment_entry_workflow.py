import re
import frappe
from frappe import _

UTR_PATTERN = re.compile(r"^[A-Za-z0-9]{15,}$")


def validate_utr_reference(reference_no, reference_date=None):
    """Validate UTR / Transaction Reference: >= 15 alphanumeric chars (longer allowed) and payment date required."""
    raw = (reference_no or "").strip()
    if not raw:
        frappe.throw(_("UTR / Transaction Reference Number is required."), frappe.ValidationError)
    if not UTR_PATTERN.fullmatch(raw):
        frappe.throw(
            _("UTR / Transaction Reference must be at least 15 alphanumeric characters (letters and digits only, no spaces)."),
            frappe.ValidationError,
        )
    if reference_date is not None and not reference_date:
        frappe.throw(_("Payment Date is required alongside the UTR."), frappe.ValidationError)
    return raw


def validate_payment_entry_workflow(doc, method=None):
    """Allow immediate backend auto-submission after pre-payment approval, and enforce UTR format."""
    if getattr(frappe.flags, "auto_submit_from_approved_request", False):
        return

    current_user = frappe.session.user
    user_roles = set(frappe.get_roles(current_user))

    if doc.get("reference_no"):
        validate_utr_reference(doc.get("reference_no"), doc.get("reference_date"))

    if "System Manager" in user_roles or "Administrator" in user_roles or current_user == "Administrator":
        return

    if not user_roles.intersection({"Accounts Clerk", "Accounts Manager"}):
        frappe.throw(
            _("Only Finance (Accounts Clerk or Accounts Manager) can submit a Payment Entry."),
            frappe.PermissionError,
        )
