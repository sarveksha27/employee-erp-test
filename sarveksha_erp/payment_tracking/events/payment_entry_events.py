# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

import os
import re
import frappe
from frappe import _
from frappe.utils import flt, fmt_money
from frappe.utils.pdf import get_pdf

if not hasattr(frappe, "get_pdf"):
    frappe.get_pdf = get_pdf


def on_payment_change(doc, method=None):
    """
    Triggered on Payment Entry after_insert, on_update, on_cancel to constantly
    update linked Vendor Purchase Orders' balances, advances, and payment statuses.
    """
    linked_pos = get_linked_vendor_purchase_orders(doc)
    for po_name in linked_pos:
        recalculate_po_payment_status(po_name)


def on_payment_trash(doc, method=None):
    """
    Triggered when a Payment Entry is deleted to release balance on linked POs.
    """
    linked_pos = get_linked_vendor_purchase_orders(doc)
    for po_name in linked_pos:
        recalculate_po_payment_status(po_name)


def on_payment_submit(doc, method=None):
    """Event listener bound to Payment Entry on_submit in hooks.py."""
    return on_payment_entry_submit(doc, method)


def on_payment_entry_submit(doc, method=None):
    """
    Member 4 - Post-Payment Execution Event Hook.

    Triggered when a Payment Entry is approved and submitted to the General Ledger:
    1. Locates all linked Vendor Purchase Orders (via Purchase Invoices or direct link).
    2. Renders the official Payment Receipt Proof PDF.
    3. Attaches the PDF file to each linked Vendor Purchase Order's sidebar attachments.
    4. Recalculates and synchronizes the PO payment tracking metrics and status.
    5. Dispatches dual notifications:
       - Real-time desk alert and email with PDF proof to the PO creator/procurement user.
       - General Ledger posting audit email to the Finance & Accounts team.
    """
    linked_po_names = get_linked_vendor_purchase_orders(doc)
    if not linked_po_names:
        return

    # Render Payment Receipt Proof PDF
    pdf_bytes = generate_payment_receipt_proof_pdf(doc)

    currency = (
        doc.paid_to_account_currency
        or doc.paid_from_account_currency
        or doc.get("party_account_currency")
        or "USD"
    )
    paid_amount = flt(doc.paid_amount or doc.received_amount or 0)
    formatted_amount = fmt_money(paid_amount, currency=currency)

    for po_name in linked_po_names:
        if not frappe.db.exists("Vendor Purchase Order", po_name):
            continue

        po = frappe.get_doc("Vendor Purchase Order", po_name)

        # 1. Attach the PDF file to the PO sidebar attachments
        if pdf_bytes:
            attach_payment_proof_to_po(po, doc, pdf_bytes)

        # 2. Recalculate and update PO payment tracking metrics & status
        recalculate_po_payment_status(po_name)

        # Reload PO with latest data
        po.reload()

        # 3. Dispatch Dual Notifications
        dispatch_procurement_notification(po, doc, currency, formatted_amount, pdf_bytes)
        dispatch_finance_audit_notification(po, doc, currency, formatted_amount)


def get_linked_vendor_purchase_orders(doc) -> set:
    """
    Finds all linked Vendor Purchase Order names from Payment Entry references or custom links.
    """
    po_names = set()

    # Direct field link on Payment Entry if present
    if doc.get("vendor_purchase_order"):
        po_names.add(doc.vendor_purchase_order)
    if doc.get("custom_vendor_purchase_order"):
        po_names.add(doc.custom_vendor_purchase_order)

    # From Payment Entry Reference child table (linked Purchase Invoices)
    invoice_names = [
        row.reference_name
        for row in (doc.get("references") or [])
        if row.reference_doctype == "Purchase Invoice" and row.reference_name
    ]

    if invoice_names:
        pos_from_invoices = frappe.get_all(
            "Purchase Invoice",
            filters={"name": ["in", invoice_names]},
            pluck="vendor_purchase_order",
        )
        for p in pos_from_invoices:
            if p:
                po_names.add(p)

    # From direct PO references in child table if any
    direct_pos = [
        row.reference_name
        for row in (doc.get("references") or [])
        if row.reference_doctype == "Vendor Purchase Order" and row.reference_name
    ]
    for p in direct_pos:
        if p:
            po_names.add(p)

    # From remarks or custom_remarks referencing PO
    remarks_text = f"{doc.get('remarks') or ''} {doc.get('custom_remarks') or ''}"
    for match in re.findall(r"SRIPO-\d+|SRIPOREF-\d+", remarks_text):
        if match.startswith("SRIPOREF"):
            actual_po = frappe.db.get_value("Vendor Purchase Order", {"ref_number": match}, "name")
            if actual_po:
                po_names.add(actual_po)
        elif frappe.db.exists("Vendor Purchase Order", match):
            po_names.add(match)

    return po_names


def generate_payment_receipt_proof_pdf(doc) -> bytes:
    """
    Renders the Payment Receipt Proof print format into standard PDF bytes.
    """
    # 1. Try standard frappe.get_print
    try:
        pdf_bytes = frappe.get_print(
            doctype="Payment Entry",
            name=doc.name,
            print_format="Payment Receipt Proof",
            doc=doc,
            as_pdf=True,
            no_letterhead=0,
        )
        if pdf_bytes:
            return pdf_bytes
    except Exception as e:
        frappe.log_error(
            title=f"Payment Proof PDF get_print notice ({doc.name})",
            message=f"Falling back to template rendering: {str(e)}",
        )

    # 2. Template fallback rendering with frappe.get_pdf
    try:
        html_path = os.path.join(
            frappe.get_app_path("sarveksha_erp"),
            "payment_tracking",
            "print_format",
            "payment_receipt_proof",
            "payment_receipt_proof.html",
        )
        if os.path.exists(html_path):
            with open(html_path, "r", encoding="utf-8") as f:
                template_str = f.read()
            rendered_html = frappe.render_template(template_str, {"doc": doc, "frappe": frappe})
            return frappe.get_pdf(rendered_html)
    except Exception as e:
        frappe.log_error(
            title=f"Payment Proof PDF Render Error ({doc.name})",
            message=f"Failed rendering HTML template: {str(e)}\n\n{frappe.get_traceback()}",
        )

    return b""


def attach_payment_proof_to_po(po, doc, pdf_bytes: bytes):
    """
    Attaches the generated PDF payment proof to the linked Vendor Purchase Order.
    """
    file_name = f"Payment_Proof_{doc.name}.pdf"

    # Remove previous files with same name to avoid duplicate clutter
    existing_files = frappe.get_all(
        "File",
        filters={
            "attached_to_doctype": "Vendor Purchase Order",
            "attached_to_name": po.name,
            "file_name": ["like", f"Payment_Proof_{doc.name}%"],
        },
        fields=["name", "file_url"],
    )
    for ef in existing_files:
        try:
            frappe.delete_doc("File", ef.name, ignore_permissions=True, force=True)
        except Exception:
            pass

    # Ensure disk file is removed if it already exists to prevent Frappe hash renaming
    disk_path = frappe.get_site_path("public", "files", file_name)
    if os.path.exists(disk_path):
        try:
            os.remove(disk_path)
        except Exception:
            pass

    file_doc = frappe.get_doc({
        "doctype": "File",
        "file_name": file_name,
        "attached_to_doctype": "Vendor Purchase Order",
        "attached_to_name": po.name,
        "content": pdf_bytes,
        "is_private": 0,
    })
    file_doc.insert(ignore_permissions=True)


def recalculate_po_payment_status(po_name: str):
    """
    Recalculates all financial rollup metrics and synchronizes status on the Vendor Purchase Order.
    """
    if not po_name:
        return

    try:
        po = frappe.get_doc("Vendor Purchase Order", po_name)
    except Exception:
        return

    invoices = frappe.get_all(
        "Purchase Invoice",
        filters={"vendor_purchase_order": po_name, "docstatus": ["!=", 2]},
        fields=["name", "docstatus", "grand_total", "outstanding_amount"],
        order_by="modified desc",
    )

    from sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order import (
        calculate_vendor_po_payment_rollup,
    )

    rollup = calculate_vendor_po_payment_rollup(
        bool(getattr(po, "payment_forwarded_on", None)),
        invoices,
        current_status=getattr(po, "payment_workflow_status", None),
    )
    has_submitted_invoice = any(int(invoice.get("docstatus") or 0) == 1 for invoice in invoices)

    rollup["balance_due"] = (
        rollup["outstanding_amount"]
        if has_submitted_invoice
        else flt(getattr(po, "grand_total", 0)) - flt(getattr(po, "advance_amount", 0))
    )

    # Calculate total payments made against the order
    total_paid_from_invoices = sum(
        max(flt(inv.get("grand_total")) - flt(inv.get("outstanding_amount")), 0)
        for inv in invoices
        if int(inv.get("docstatus") or 0) == 1
    )

    direct_pe_amounts = 0.0
    direct_draft_amounts = 0.0
    if frappe.db.has_column("Payment Entry", "vendor_purchase_order"):
        direct_pe_amounts += flt(frappe.db.sql(
            "SELECT COALESCE(SUM(paid_amount), 0) FROM `tabPayment Entry` WHERE docstatus = 1 AND vendor_purchase_order = %s",
            (po_name,),
        )[0][0])
        direct_draft_amounts += flt(frappe.db.sql(
            "SELECT COALESCE(SUM(paid_amount), 0) FROM `tabPayment Entry` WHERE docstatus = 0 AND vendor_purchase_order = %s",
            (po_name,),
        )[0][0])
    if frappe.db.has_column("Payment Entry", "custom_vendor_purchase_order"):
        direct_pe_amounts += flt(frappe.db.sql(
            "SELECT COALESCE(SUM(paid_amount), 0) FROM `tabPayment Entry` WHERE docstatus = 1 AND custom_vendor_purchase_order = %s",
            (po_name,),
        )[0][0])
        direct_draft_amounts += flt(frappe.db.sql(
            "SELECT COALESCE(SUM(paid_amount), 0) FROM `tabPayment Entry` WHERE docstatus = 0 AND custom_vendor_purchase_order = %s",
            (po_name,),
        )[0][0])

    ref_pe_amounts = flt(frappe.db.sql(
        """
        SELECT COALESCE(SUM(per.allocated_amount), 0)
        FROM `tabPayment Entry Reference` per
        JOIN `tabPayment Entry` pe ON pe.name = per.parent
        WHERE pe.docstatus = 1
        AND per.reference_doctype = 'Vendor Purchase Order'
        AND per.reference_name = %s
        """,
        (po_name,),
    )[0][0] or 0.0)

    ref_draft_amounts = flt(frappe.db.sql(
        """
        SELECT COALESCE(SUM(per.allocated_amount), 0)
        FROM `tabPayment Entry Reference` per
        JOIN `tabPayment Entry` pe ON pe.name = per.parent
        WHERE pe.docstatus = 0
        AND per.reference_doctype = 'Vendor Purchase Order'
        AND per.reference_name = %s
        """,
        (po_name,),
    )[0][0] or 0.0)

    remarks_conditions = ["remarks LIKE %(po_name_pat)s"]
    sql_params = {
        "po_name": po_name,
        "po_name_pat": f"%{po_name}%",
    }
    if getattr(po, "ref_number", None) and po.ref_number != po_name:
        remarks_conditions.append("remarks LIKE %(po_ref_pat)s")
        sql_params["po_ref_pat"] = f"%{po.ref_number}%"

    exclude_direct_clauses = [
        "name NOT IN (SELECT parent FROM `tabPayment Entry Reference` WHERE reference_name = %(po_name)s)"
    ]
    if frappe.db.has_column("Payment Entry", "vendor_purchase_order"):
        exclude_direct_clauses.append("COALESCE(vendor_purchase_order, '') != %(po_name)s")
    if frappe.db.has_column("Payment Entry", "custom_vendor_purchase_order"):
        exclude_direct_clauses.append("COALESCE(custom_vendor_purchase_order, '') != %(po_name)s")
    exclude_sql = " AND ".join(exclude_direct_clauses)

    remarks_submitted_amounts = flt(frappe.db.sql(
        f"""
        SELECT COALESCE(SUM(paid_amount), 0)
        FROM `tabPayment Entry`
        WHERE docstatus = 1
        AND ({' OR '.join(remarks_conditions)})
        AND {exclude_sql}
        """,
        sql_params,
    )[0][0])

    remarks_draft_amounts = flt(frappe.db.sql(
        f"""
        SELECT COALESCE(SUM(paid_amount), 0)
        FROM `tabPayment Entry`
        WHERE docstatus = 0
        AND ({' OR '.join(remarks_conditions)})
        AND {exclude_sql}
        """,
        sql_params,
    )[0][0])

    submitted_pe_total = direct_pe_amounts + ref_pe_amounts + remarks_submitted_amounts
    draft_pe_total = direct_draft_amounts + ref_draft_amounts + remarks_draft_amounts

    stored_advance = flt(getattr(po, "advance_amount", 0.0))
    cleared_payments = max(
        flt(total_paid_from_invoices) + submitted_pe_total,
        stored_advance,
        submitted_pe_total,
        flt(rollup.get("billed_amount", 0)) - flt(rollup.get("outstanding_amount", 0))
    )

    # Total payments recorded (cleared + in-progress draft entries waiting for cheque/UTR execution)
    po_grand_total = flt(getattr(po, "grand_total", 0))
    total_payments = min(cleared_payments + draft_pe_total, po_grand_total)
    balance_due = max(flt(po_grand_total - total_payments, 2), 0.0)

    rollup["balance_due"] = balance_due
    # Synchronize advance amount on the PO only from confirmed submitted payments
    if cleared_payments > stored_advance and not has_submitted_invoice:
        rollup["advance_amount"] = cleared_payments

    if po_grand_total > 0 and total_payments >= po_grand_total:
        tracking_status = "Paid"
        rollup["payment_status"] = "Fully Paid"
        rollup["payment_workflow_status"] = "Paid"
        rollup["payment_fully_paid"] = 1
        rollup["payment_partially_paid"] = 0
        rollup["payment_pending"] = 0
        rollup["balance_due"] = 0.0
    elif total_payments > 0:
        tracking_status = "Partially Paid"
        is_pure_advance = flt(getattr(po, "advance_amount", 0)) >= total_payments and not has_submitted_invoice
        rollup["payment_status"] = "Advance Paid" if is_pure_advance else "Partially Paid"
        rollup["payment_workflow_status"] = "Partially Paid"
        rollup["payment_fully_paid"] = 0
        rollup["payment_partially_paid"] = 1
        rollup["payment_pending"] = 0
        rollup["balance_due"] = max(po_grand_total - total_payments, 0.0)
    else:
        tracking_status = "Pending"

    rollup["payment_tracking_status"] = tracking_status

    frappe.db.set_value(getattr(po, "doctype", "Vendor Purchase Order"), getattr(po, "name", po_name), rollup, update_modified=True)
    if hasattr(po, "notify_update"):
        po.notify_update()
    elif frappe.db.exists("Vendor Purchase Order", po_name):
        frappe.get_doc("Vendor Purchase Order", po_name).notify_update()


def dispatch_procurement_notification(po, doc, currency: str, formatted_amount: str, pdf_bytes: bytes):
    """
    Dispatches real-time desk alert, Notification Log, PO timeline comment, and optional email
    to the Procurement Team so they can follow up on dispatch and confirm Material Received.
    """
    creator_user = po.prepared_by or po.owner or "Administrator"
    po_identifier = po.ref_number or po.name
    utr_display = doc.reference_no or doc.name
    vendor_name = frappe.db.get_value("Supplier", po.vendor, "supplier_name") or po.vendor

    # Collect Procurement Team recipients (PO creator + active PO Generator / PO Verifier users)
    procurement_users = {creator_user}
    role_users = frappe.get_all(
        "Has Role",
        filters={"role": ["in", ["PO Generator", "PO Verifier"]], "parenttype": "User"},
        pluck="parent",
    )
    if role_users:
        enabled_users = frappe.get_all(
            "User",
            filters={"name": ["in", list(set(role_users))], "enabled": 1},
            pluck="name",
        )
        procurement_users.update(enabled_users)

    followup_msg = _(
        "Payment of {0} {1} has been recorded for Purchase Order {2} ({3}, Ref: {4}). "
        "Please follow up with the vendor for delivery and upload the Tax Invoice upon Material Received."
    ).format(currency, formatted_amount, po_identifier, vendor_name, utr_display)

    # 1. PO Timeline Comment for Audit Trail
    try:
        po.add_comment("Info", followup_msg)
    except Exception:
        pass

    # 2. Real-time Desk Alert & Notification Log (Bell icon) for Procurement Team
    for p_user in procurement_users:
        if not p_user or not frappe.db.exists("User", p_user):
            continue
        try:
            frappe.publish_realtime(
                event="msgprint",
                message=followup_msg,
                user=p_user,
                title=_("Payment Recorded — Procurement Follow-Up"),
                indicator="green",
            )
        except Exception:
            pass

        try:
            notification = frappe.new_doc("Notification Log")
            notification.subject = f"Payment Recorded for PO {po_identifier} ({currency} {formatted_amount}) — Follow Up"
            notification.for_user = p_user
            notification.type = "Alert"
            notification.document_type = "Vendor Purchase Order"
            notification.document_name = po.name
            notification.email_content = followup_msg
            notification.insert(ignore_permissions=True)
        except Exception as e:
            frappe.log_error(
                title=f"Failed to create Notification Log for {p_user}",
                message=str(e),
            )

    # 3. Email Confirmation with PDF attachment
    creator_email = frappe.db.get_value("User", creator_user, "email") or (
        creator_user if "@" in creator_user else None
    )
    if creator_email and "@" in creator_email:
        attachments = []
        if pdf_bytes:
            attachments.append({
                "fname": f"Payment_Proof_{doc.name}.pdf",
                "fcontent": pdf_bytes,
            })

        vendor_name = frappe.db.get_value("Supplier", po.vendor, "supplier_name") or po.vendor
        if not frappe.db.exists("Email Account", {"enable_outgoing": 1, "default_outgoing": 1}):
            return
        try:
            frappe.sendmail(
                recipients=[creator_email],
                subject=f"Payment Confirmation: Sarveksha PO {po_identifier} - Funds Dispatched",
                message=f"""
                <div style="font-family: Arial, sans-serif; color: #1e293b; max-width: 600px;">
                    <h3 style="color: #0f766e; margin-bottom: 8px;">Payment Execution &amp; Settlement Confirmation</h3>
                    <p>Dear {frappe.db.get_value('User', creator_user, 'full_name') or creator_user},</p>
                    <p>We are pleased to inform you that payment for Purchase Order <b>{po_identifier}</b> has been successfully approved, executed, and posted to the General Ledger.</p>
                    <table style="border-collapse: collapse; width: 100%; margin: 14px 0; border: 1px solid #e2e8f0; font-size: 13px;">
                        <tr style="background: #f8fafc;"><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">PO Reference:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{po_identifier}</td></tr>
                        <tr><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Vendor / Supplier:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{vendor_name}</td></tr>
                        <tr style="background: #f8fafc;"><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Payment Entry:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{doc.name}</td></tr>
                        <tr><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Bank UTR / Ref:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{utr_display}</td></tr>
                        <tr style="background: #f8fafc;"><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Net Amount Paid:</td><td style="padding: 6px 10px; font-weight: bold; color: #0f766e; border: 1px solid #e2e8f0;">{currency} {formatted_amount}</td></tr>
                        <tr><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Posting Date:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{doc.posting_date}</td></tr>
                        <tr style="background: #f8fafc;"><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Payment Status:</td><td style="padding: 6px 10px; font-weight: bold; color: #059669; border: 1px solid #e2e8f0;">Paid (Completed)</td></tr>
                    </table>
                    <p>The official <b>Payment Receipt Proof PDF</b> is attached to this email and is now accessible directly under the Purchase Order attachments in the ERP desk.</p>
                    <p>You can now use the <b>"Send Payment Proof to Vendor"</b> button on the Purchase Order form to dispatch official payment advice to the supplier.</p>
                    <br>
                    <p style="margin: 0;">Best Regards,<br><b>Sarveksha Finance &amp; Accounts Team</b></p>
                </div>
                """,
                attachments=attachments,
                now=True,
            )
        except Exception as e:
            frappe.log_error(
                title=f"Failed sending payment email to procurement user {creator_email}",
                message=str(e),
            )


def dispatch_finance_audit_notification(po, doc, currency: str, formatted_amount: str):
    """
    Dispatches audit log email to the Finance & Accounts team confirming successful General Ledger posting.
    """
    finance_emails = set()

    # Find users with Accounts Manager or Accounts Clerk roles
    finance_user_records = frappe.get_all(
        "Has Role",
        filters={"role": ["in", ["Accounts Manager", "Accounts Clerk"]], "parenttype": "User"},
        pluck="parent",
    )
    if finance_user_records:
        for u in frappe.get_all(
            "User",
            filters={"name": ["in", list(finance_user_records)], "enabled": 1},
            fields=["email"],
        ):
            if u.email and "@" in u.email:
                finance_emails.add(u.email)

    # Known standard test accounts
    for default_email in ["finance_manager1@sarveksha.com", "finance_clerk1@sarveksha.com"]:
        if frappe.db.exists("User", default_email):
            finance_emails.add(default_email)

    if not finance_emails or not frappe.db.exists("Email Account", {"enable_outgoing": 1, "default_outgoing": 1}):
        return

    po_identifier = po.ref_number or po.name
    utr_display = doc.reference_no or doc.name

    try:
        frappe.sendmail(
            recipients=list(finance_emails),
            subject=f"Audit Alert: Payment Entry {doc.name} Posted to General Ledger",
            message=f"""
            <div style="font-family: Arial, sans-serif; color: #1e293b; max-width: 600px;">
                <h3 style="color: #0f766e; margin-bottom: 8px;">General Ledger Posting Audit Confirmation</h3>
                <p>Payment Entry <b>{doc.name}</b> has been approved and successfully submitted to the General Ledger.</p>
                <table style="border-collapse: collapse; width: 100%; margin: 14px 0; border: 1px solid #e2e8f0; font-size: 13px;">
                    <tr style="background: #f8fafc;"><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Payment Entry:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{doc.name}</td></tr>
                    <tr><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Approved / Submitted By:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{frappe.session.user}</td></tr>
                    <tr style="background: #f8fafc;"><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Beneficiary (Party):</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{doc.party_name or doc.party}</td></tr>
                    <tr><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Net Amount:</td><td style="padding: 6px 10px; font-weight: bold; color: #0f766e; border: 1px solid #e2e8f0;">{currency} {formatted_amount}</td></tr>
                    <tr style="background: #f8fafc;"><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Bank Ref / UTR:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{utr_display}</td></tr>
                    <tr><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Posting Date:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{doc.posting_date}</td></tr>
                    <tr style="background: #f8fafc;"><td style="padding: 6px 10px; font-weight: bold; border: 1px solid #e2e8f0;">Linked PO:</td><td style="padding: 6px 10px; border: 1px solid #e2e8f0;">{po_identifier}</td></tr>
                </table>
                <p style="font-size: 11px; color: #64748b;"><i>Automated audit notification generated on General Ledger transaction completion.</i></p>
            </div>
            """,
            now=True,
        )
    except Exception as e:
        frappe.log_error(title="Failed to send finance audit email", message=str(e))


@frappe.whitelist()
def get_mode_of_payment_account(mode_of_payment, company):
    """Fetch default account for given mode of payment and company."""
    if not mode_of_payment or not company:
        return None
    account = frappe.db.get_value(
        "Mode of Payment Account",
        {"parent": mode_of_payment, "company": company},
        "default_account",
    )
    if not account:
        mop_type = frappe.db.get_value("Mode of Payment", mode_of_payment, "type")
        if mop_type == "Cash":
            account = frappe.db.get_value("Company", company, "default_cash_account")
        else:
            account = frappe.db.get_value("Company", company, "default_bank_account")
    return account

