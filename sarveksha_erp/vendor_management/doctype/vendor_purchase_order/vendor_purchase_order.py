# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.utils import flt, fmt_money, getdate, nowdate


# Internal POs skip the PO Verifier and wait in this state for the PO Approver.
INTERNAL_PENDING_APPROVAL = "Generated (Yet to be Approved)"
REVISED_PENDING_APPROVAL = "Revised (Yet to be Approved)"


class VendorPurchaseOrder(Document):

    def validate(self):
        """Called on every Save. Validates data and recalculates totals."""
        if self.is_new() or (self.workflow_state or "Draft") == "Draft":
            self.ref_number = None

        if self.is_new() or not self.prepared_by:
            self.prepared_by = frappe.session.user or "Administrator"

        self.validate_entity_policy()
        self.set_company_details()
        self.enforce_currency_policy()
        self.set_default_letter_head()
        self.set_default_notify_party()
        self.set_default_terms()
        self.validate_uom()
        self.validate_generator_edit_rights()
        self.validate_reviewer_edit_rights()
        self.validate_payment_permissions()
        self.validate_audit_comments_edit_rights()
        self.validate_internal_review_remarks_access()
        self.validate_quotation_audit_integrity()
        self.validate_quotation_governance()
        self.track_workflow_audit_trail()
        self.sanitize_text_fields()
        self.calculate_grand_total()
        self.calculate_advance()
        self.validate_non_negative_values()
        self.validate_required_fields()
        self.validate_unique_ref_number()
        self.validate_payment_terms_schedule()
        self.sync_payment_check_fields()

    SRI_ENTITY_NAME = "Sarveksha Realty and Inframine LLP"

    def validate_entity_policy(self):
        """Enforce company/supplier separation for Internal POs and active suppliers for External POs."""
        if not self.company or not self.vendor:
            return

        company_is_sri = self._is_sri_entity(self.company)
        supplier_name = frappe.db.get_value("Supplier", self.vendor, "supplier_name") or self.vendor
        supplier_is_sri = self._is_sri_entity(supplier_name)

        if self.po_type == "Internal PO":
            if not supplier_is_sri:
                frappe.throw(
                    _("Internal POs can be issued only to {0}.").format(self.SRI_ENTITY_NAME),
                    frappe.ValidationError,
                )
            if company_is_sri:
                frappe.throw(
                    _("{0} cannot issue an Internal PO to itself. Select a child company.").format(
                        self.SRI_ENTITY_NAME
                    ),
                    frappe.ValidationError,
                )
        elif self.po_type == "Vendor PO" and frappe.db.get_value("Supplier", self.vendor, "disabled"):
            frappe.throw(_("External POs can be issued only to active, authorized suppliers."), frappe.ValidationError)

    def get_attached_details(self):
        """Returns a list of dicts describing attached documents categorized by label and filename."""
        import os
        attached = []
        seen_urls = set()

        labels = [
            ("invoice_doc", "Invoice Document"),
            ("shipping_bill", "Shipping Bill"),
            ("bill_of_lading", "Bill of Lading"),
            ("packing_list", "Packing List"),
            ("commercial_invoice", "Commercial Invoice"),
            ("certificate_of_origin", "Certificate of Origin"),
            ("inspection_report", "Inspection Report"),
            ("insurance_doc", "Insurance Document"),
            ("cfa_doc", "CFA Document"),
            ("quotation_comparison_sheet", "Quotation Comparison Sheet"),
            ("attachments", "Supporting Document"),
        ]

        # 1. Known form fields
        for fieldname, label in labels:
            val = getattr(self, fieldname, None)
            if val and isinstance(val, str) and val not in seen_urls:
                fname = os.path.basename(val)
                attached.append({
                    "category": label,
                    "filename": fname,
                    "url": val,
                })
                seen_urls.add(val)

        # 2. Child table vendor quotations
        if hasattr(self, "quotations") and self.quotations:
            for q in self.quotations:
                q_pdf = getattr(q, "quotation_pdf", None)
                if q_pdf and isinstance(q_pdf, str) and q_pdf not in seen_urls:
                    fname = os.path.basename(q_pdf)
                    supplier = getattr(q, "supplier", "") or "Vendor"
                    attached.append({
                        "category": f"Vendor Quotation ({supplier})",
                        "filename": fname,
                        "url": q_pdf,
                    })
                    seen_urls.add(q_pdf)

        # 3. Sidebar attachments via File doctype
        sidebar_files = frappe.get_all(
            "File",
            filters={
                "attached_to_doctype": "Vendor Purchase Order",
                "attached_to_name": self.name,
            },
            fields=["file_name", "file_url"],
            order_by="creation asc",
        )
        for sf in sidebar_files:
            if sf.file_url and sf.file_url not in seen_urls:
                fname = sf.file_name or os.path.basename(sf.file_url)
                attached.append({
                    "category": "Attachment",
                    "filename": fname,
                    "url": sf.file_url,
                })
                seen_urls.add(sf.file_url)

        return attached

    @classmethod
    def _is_sri_entity(cls, value):
        return (value or "").strip().casefold() == cls.SRI_ENTITY_NAME.casefold()

    def validate_quotation_governance(self):
        """Quotation evidence is optional. If multiple quotations are provided, validate distinct suppliers."""
        if not hasattr(self, "quotations") or not self.quotations or len(self.quotations) <= 1:
            return

        suppliers = [row.supplier for row in self.quotations if getattr(row, "supplier", None)]
        if len(set(suppliers)) != len(suppliers):
            frappe.throw(_("Each quotation must be from a distinct supplier."), frappe.ValidationError)

    def validate_quotation_audit_integrity(self):
        """Quotation evidence remains visible but immutable after the Draft stage."""
        previous = self.get_doc_before_save()
        if not previous or (previous.workflow_state or "Draft") == "Draft":
            return

        if (self.quotation_comparison_sheet or "") != (previous.quotation_comparison_sheet or ""):
            frappe.throw(
                _("Quotation records and the Comparison Sheet are read-only after the Draft stage."),
                frappe.PermissionError,
            )

        prev_quotes = [
            (q.get("supplier"), q.get("quotation_reference"), flt(q.get("quotation_amount")), q.get("quotation_pdf"))
            for q in (previous.get("quotations") or [])
        ]
        curr_quotes = [
            (q.get("supplier"), q.get("quotation_reference"), flt(q.get("quotation_amount")), q.get("quotation_pdf"))
            for q in (self.get("quotations") or [])
        ]
        if prev_quotes != curr_quotes:
            frappe.throw(
                _("Quotation records and the Comparison Sheet are read-only after the Draft stage."),
                frappe.PermissionError,
            )

    def validate_unique_ref_number(self):
        """Enforces uniqueness of approved PO reference numbers."""
        if self.ref_number:
            duplicate = frappe.db.get_value(
                "Vendor Purchase Order",
                {"ref_number": self.ref_number, "name": ["!=", self.name]},
                "name"
            )
            if duplicate:
                frappe.throw(
                    _("Reference Number {0} is already assigned to {1}. "
                      "Each approved PO must have a unique reference number.")
                    .format(self.ref_number, duplicate),
                    frappe.UniqueValidationError
                )

    def enforce_currency_policy(self):
        """
        Enforce strict PO currency rules:
        - Internal PO: always USD (no AED/EUR/INR).
        - External PO by non-SRI companies: always USD.
        - External PO by SRI to Indian vendors: INR.
        - External PO by SRI to foreign vendors: USD.
        """
        is_internal = (self.po_type or "") == "Internal PO"
        company_is_sri = self._is_sri_entity(self.company) if self.company else False

        if is_internal or (self.company and not company_is_sri):
            if (self.currency or "").upper() != "USD":
                self.currency = "USD"
                self.exchange_rate = 1.0
            return

        if company_is_sri and not is_internal:
            vendor_country = ""
            if self.vendor:
                vendor_country = (frappe.db.get_value("Supplier", self.vendor, "country") or "").strip()
            is_indian_vendor = (not vendor_country) or (vendor_country.lower() == "india")
            target_curr = "INR" if is_indian_vendor else "USD"
            if (self.currency or "").upper() != target_curr:
                self.currency = target_curr
                self.exchange_rate = 1.0

    def set_company_details(self):
        """Auto-set company address, PAN, GSTIN, default port, currency from Company Master."""
        if not self.company:
            return

        comp_doc = frappe.get_doc("Company", self.company)
        self.enforce_currency_policy()

        if not self.default_port and comp_doc.get("custom_default_port"):
            self.default_port = comp_doc.get("custom_default_port")
            if not self.port:
                first_port = comp_doc.get("custom_default_port").split(',')[0].strip()
                if frappe.db.exists("Port", first_port):
                    self.port = first_port

        if comp_doc.get("tax_id"):
            self.company_gstin = comp_doc.get("tax_id")
        if comp_doc.get("custom_pan"):
            self.company_pan = comp_doc.get("custom_pan")
        elif comp_doc.get("pan"):
            self.company_pan = comp_doc.get("pan")
        elif self.company_gstin and len(self.company_gstin) == 15:
            self.company_pan = self.company_gstin[2:12]

        # Fetch physical address of the Company from linked Address doctype
        address_text = ""
        addr_name = frappe.db.get_value(
            "Dynamic Link",
            {"link_doctype": "Company", "link_name": self.company, "parenttype": "Address"},
            "parent"
        )
        if addr_name:
            from frappe.contacts.doctype.address.address import get_address_display
            address_text = get_address_display(addr_name)
            if address_text:
                address_text = address_text.replace("<br>", "\n").strip()

        details_arr = []
        if address_text:
            details_arr.append(address_text)
        if comp_doc.get("registration_details"):
            details_arr.append(comp_doc.get("registration_details"))
        if self.company_gstin:
            details_arr.append(f"Tax ID / GSTIN: {self.company_gstin}")
        if self.company_pan:
            details_arr.append(f"PAN: {self.company_pan}")

        if details_arr:
            self.company_address = "\n".join([d for d in details_arr if d])

    @staticmethod
    def _normalize_company_tokens(value):
        """Create stable, case-insensitive tokens from company and letterhead labels."""
        if not value:
            return set()
        value = value.lower().replace("&", " and ").replace("-", " ")
        return {token for token in re.findall(r"[a-z0-9]+", value) if token}

    @classmethod
    def _resolve_letter_head_for_company(cls, company_name):
        """Match a Letter Head by company alias or fallback country naming conventions."""
        if not company_name:
            return None

        company_doc = frappe.db.get_value("Company", company_name, ["name", "default_letter_head"], as_dict=True)
        if company_doc and company_doc.default_letter_head and frappe.db.exists("Letter Head", company_doc.default_letter_head):
            return company_doc.default_letter_head

        company_tokens = cls._normalize_company_tokens(company_name)
        if not company_tokens:
            return None

        letter_heads = frappe.get_all(
            "Letter Head",
            fields=["name"],
            filters={"disabled": 0},
            order_by="name asc",
            limit=200,
        )
        for letter_head in letter_heads or []:
            candidate_name = letter_head.get("name")
            if not candidate_name or not frappe.db.exists("Letter Head", candidate_name):
                continue

            candidate_tokens = cls._normalize_company_tokens(candidate_name)
            if not candidate_tokens:
                continue

            if company_tokens & candidate_tokens:
                return candidate_name

            if company_tokens.issubset(candidate_tokens) or candidate_tokens.issubset(company_tokens):
                return candidate_name

        return None

    def set_default_letter_head(self):
        """Auto-detect and set default letter head based on Company."""
        if not self.company:
            return

        resolved = self._resolve_letter_head_for_company(self.company)
        if resolved:
            self.letter_head = resolved
            return

        comp_name = (self.company or "").lower()
        if "botswana" in comp_name and frappe.db.exists("Letter Head", "Botswana (Sarveksha Botswana)"):
            self.letter_head = "Botswana (Sarveksha Botswana)"
        elif "baani" in comp_name and frappe.db.exists("Letter Head", "Cameroon (Baani Minerals)"):
            self.letter_head = "Cameroon (Baani Minerals)"
        elif "plc" in comp_name and frappe.db.exists("Letter Head", "Cameroon (Sarveksha Cameroon PLC)"):
            self.letter_head = "Cameroon (Sarveksha Cameroon PLC)"
        elif "mining" in comp_name and frappe.db.exists("Letter Head", "Cameroon (Sarveksha Mining SARL)"):
            self.letter_head = "Cameroon (Sarveksha Mining SARL)"
        elif "cameroon" in comp_name and frappe.db.exists("Letter Head", "Cameroon (Sarveksha Cameroon PLC)"):
            self.letter_head = "Cameroon (Sarveksha Cameroon PLC)"
        elif "bstp" in comp_name and frappe.db.exists("Letter Head", "Guinea (Sarveksha BSTP SAS)"):
            self.letter_head = "Guinea (Sarveksha BSTP SAS)"
        elif "sl limited" in comp_name and frappe.db.exists("Letter Head", "Sierra Leone (Sarveksha SL Limited)"):
            self.letter_head = "Sierra Leone (Sarveksha SL Limited)"
        elif frappe.db.exists("Letter Head", "India (Sarveksha Realty)"):
            self.letter_head = "India (Sarveksha Realty)"

    def set_default_terms(self):
        """Auto-set default Terms and Conditions if not explicitly selected."""
        if self.po_type == "Internal PO":
            return

        if getattr(self, "standard_terms", None):
            return

        terms_to_add = []

        if getattr(self, "is_lut_applicable", None) and frappe.db.exists("Terms and Conditions", "LUT Certificate Terms"):
            terms_to_add.append("LUT Certificate Terms")

        if self.company:
            comp_name = (self.company or "").lower()
            if "bstp" in comp_name and frappe.db.exists("Terms and Conditions", "Guinea BSTP SAS Procurement Terms"):
                terms_to_add.append("Guinea BSTP SAS Procurement Terms")
            elif ("mining" in comp_name or "baani" in comp_name) and frappe.db.exists("Terms and Conditions", "Cameroon Mining & Minerals Terms"):
                terms_to_add.append("Cameroon Mining & Minerals Terms")
            elif "sl limited" in comp_name and frappe.db.exists("Terms and Conditions", "Sierra Leone Procurement Terms"):
                terms_to_add.append("Sierra Leone Procurement Terms")
            elif "botswana" in comp_name and frappe.db.exists("Terms and Conditions", "Botswana Mining & Equipment Terms"):
                terms_to_add.append("Botswana Mining & Equipment Terms")

        # Always append general export terms as a default as well if not already added
        if frappe.db.exists("Terms and Conditions", "Standard Export PO Terms"):
            if "Standard Export PO Terms" not in terms_to_add:
                terms_to_add.append("Standard Export PO Terms")

        for term in terms_to_add:
            self.append("standard_terms", {"standard_term": term})

    def set_default_notify_party(self):
        """Set the standard notify party for Internal POs when one is not specified."""
        if self.po_type == "Internal PO" and not self.notify_party:
            self.notify_party = (
                "Globe Multitrade & Service LLC\n"
                "Office No. 112, AL Jabri Building,\n"
                "Industrial Area, Sharjah (UAE)"
            )

    def validate_uom(self):
        """Ensure all UOMs in parent and child items exist in the database to prevent Link Validation errors."""
        # Collect all unique UOMs present on the document
        uoms = set()
        if self.unit:
            uoms.add(self.unit)
        
        if hasattr(self, "items") and self.items:
            for item in self.items:
                if getattr(item, "unit", None):
                    uoms.add(item.unit)

        # For each UOM, ensure it exists or dynamically create it
        validated_uoms = {}
        for uom_name in uoms:
            if not uom_name:
                continue
            if frappe.db.exists("UOM", uom_name):
                validated_uoms[uom_name] = uom_name
            else:
                try:
                    # Create the UOM record dynamically
                    uom_doc = frappe.new_doc("UOM")
                    uom_doc.name = uom_name
                    uom_doc.uom_name = uom_name
                    uom_doc.insert(ignore_permissions=True)
                    validated_uoms[uom_name] = uom_name
                except Exception:
                    # Fallback to an existing UOM
                    fallback_found = None
                    for fallback in ["Nos", "Unit"]:
                        if frappe.db.exists("UOM", fallback):
                            fallback_found = fallback
                            break
                    if fallback_found:
                        validated_uoms[uom_name] = fallback_found
                    else:
                        validated_uoms[uom_name] = uom_name

        # Apply validated/fallback UOMs back to parent and items
        if self.unit and self.unit in validated_uoms:
            self.unit = validated_uoms[self.unit]
        else:
            self.unit = "Nos"

        if hasattr(self, "items") and self.items:
            for item in self.items:
                if getattr(item, "unit", None) and item.unit in validated_uoms:
                    item.unit = validated_uoms[item.unit]
                else:
                    item.unit = "Nos"

    def validate_generator_edit_rights(self):
        """Prevent PO Generator from modifying PO once generated / submitted for verification."""
        if self.is_new():
            return
            
        user_roles = set(frappe.get_roles(frappe.session.user))
        admin_or_higher = {"PO Verifier", "PO Approver", "System Manager", "Administrator"}
        
        # If user is PO Generator and does not have higher roles
        if "PO Generator" in user_roles and not user_roles.intersection(admin_or_higher):
            previous = self.get_doc_before_save()
            old_state = (previous.workflow_state if previous else None) or "Draft"
            if old_state in ["Generated (Yet to be Verified)", INTERNAL_PENDING_APPROVAL, "Verified (Yet to be approved)", "Approved"]:
                frappe.throw(
                    _("PO Generator cannot modify a Purchase Order once generated and submitted for review."),
                    frappe.PermissionError
                )

    def validate_reviewer_edit_rights(self):
        """Prevent reviewers from changing procurement inputs at their workflow stage."""
        if self.is_new() or frappe.session.user == "Administrator":
            return

        user_roles = set(frappe.get_roles(frappe.session.user))
        if user_roles.intersection({"PO Generator", "System Manager"}):
            return

        previous = self.get_doc_before_save()
        if not previous:
            return

        old_state = previous.workflow_state or "Draft"
        protected_roles = set()
        if old_state in {
            "Generated (Yet to be Verified)",
            "Verified (Yet to be approved)",
            "Approved",
        } and "PO Verifier" in user_roles:
            protected_roles.add("PO Verifier")
        if old_state in {"Verified (Yet to be approved)", INTERNAL_PENDING_APPROVAL, "Approved"} and "PO Approver" in user_roles:
            protected_roles.add("PO Approver")

        if not protected_roles:
            return

        protected_fields = [
            ("rate", "Unit Rate"),
            ("quantity", "Quantity"),
            ("discount_percent", "Discount %"),
            ("freight", "Freight Charges"),
            ("insurance", "Insurance"),
            ("packing_charges", "Packing Charges"),
            ("other_charges", "Other Charges"),
        ]
        for fieldname, label in protected_fields:
            if previous.get(fieldname) != self.get(fieldname):
                frappe.throw(
                    _("{0} cannot modify protected procurement field {1}.").format(
                        "/".join(sorted(protected_roles)), label
                    ),
                    frappe.PermissionError,
                )

        previous_items = {item.name: item for item in (previous.get("items") or []) if item.name}
        current_items = {item.name: item for item in (self.get("items") or []) if item.name}
        if set(previous_items) != set(current_items):
            frappe.throw(
                _("{0} cannot add, remove, or replace protected procurement items.").format(
                    "/".join(sorted(protected_roles))
                ),
                frappe.PermissionError,
            )

        for item_name, previous_item in previous_items.items():
            current_item = current_items[item_name]
            for fieldname, label in [
                ("rate", "Unit Rate"),
                ("quantity", "Quantity"),
                ("discount_percent", "Discount %"),
            ]:
                if previous_item.get(fieldname) != current_item.get(fieldname):
                    frappe.throw(
                        _("{0} cannot modify protected item field {1}.").format(
                            "/".join(sorted(protected_roles)), label
                        ),
                        frappe.PermissionError,
                    )

    def validate_payment_permissions(self):
        """Ensure only authorized roles can modify payment fields on save."""
        if self.is_new():
            return

        previous = self.get_doc_before_save()
        if not previous:
            return

        payment_fields = ["payment_status", "payment_pending", "payment_partially_paid", "payment_fully_paid"]
        changed = any(previous.get(f) != self.get(f) for f in payment_fields)
        if changed:
            if previous.payment_forwarded_on or self.payment_forwarded_on:
                frappe.throw(
                    _("Payment status is synchronized from Purchase Invoices and Payment Entries after forwarding."),
                    frappe.PermissionError,
                )
            old_state = previous.workflow_state or "Draft"
            if old_state in ["Draft", "Generated (Yet to be Verified)", INTERNAL_PENDING_APPROVAL]:
                frappe.throw(
                    _("Payment status can only be changed after the Purchase Order is verified."),
                    frappe.PermissionError
                )
            self._check_payment_role()

    def validate_audit_comments_edit_rights(self):
        """Ensure verifier_comments cannot be modified outside Generated (Yet to be Verified) stage,
        and approver_comments cannot be modified outside Verified (Yet to be approved) stage."""
        if self.is_new():
            return

        previous = self.get_doc_before_save()
        if not previous:
            return

        old_state = previous.workflow_state or "Draft"

        # Check verifier_comments modification
        if self.has_value_changed("verifier_comments"):
            if old_state != "Generated (Yet to be Verified)":
                frappe.throw(
                    _("Verifier comments can only be edited during the 'Generated (Yet to be Verified)' stage."),
                    frappe.PermissionError
                )

        # Check approver_comments modification
        if self.has_value_changed("approver_comments"):
            if old_state not in ("Verified (Yet to be approved)", INTERNAL_PENDING_APPROVAL):
                frappe.throw(
                    _("Approver comments can only be edited while the Purchase Order is awaiting approval."),
                    frappe.PermissionError
                )

    def validate_internal_review_remarks_access(self):
        """Restrict internal review remark changes to reviewers and system managers."""
        fieldname = "internal_review_remarks"
        if not self.meta.has_field(fieldname):
            return

        previous = self.get_doc_before_save()
        previous_value = previous.get(fieldname) if previous else None
        current_value = self.get(fieldname)
        if (current_value or "") == (previous_value or ""):
            return

        allowed_roles = {"PO Verifier", "PO Approver", "System Manager", "Administrator"}
        user_roles = set(frappe.get_roles(frappe.session.user))
        if not user_roles.intersection(allowed_roles):
            frappe.throw(
                _("Only PO Verifiers, PO Approvers, and System Managers can modify internal review remarks."),
                frappe.PermissionError,
            )

    def track_workflow_audit_trail(self):
        """Update audit fields (verified_by, verified_on, approved_by, approved_on) on workflow transition."""
        if self.is_new():
            return

        previous = self.get_doc_before_save()
        if not previous:
            return

        old_state = previous.workflow_state
        new_state = self.workflow_state

        if old_state != new_state:
            now = frappe.utils.now_datetime()

            # Transition to Verified (Yet to be approved) (Verifier verified)
            if new_state == "Verified (Yet to be approved)" and old_state == "Generated (Yet to be Verified)":
                self.verified_by = frappe.session.user
                self.verified_on = now
                self.verifier_status = "Verified"

            # Transition to Draft (Verifier returned to Generator)
            elif new_state == "Draft" and old_state == "Generated (Yet to be Verified)":
                self.verified_by = frappe.session.user
                self.verified_on = now
                self.verifier_status = "Returned to Generator"
                self.revision = (self.revision or 0) + 1

            # Transition to Approved (Approver approved)
            elif new_state == "Approved":
                self.approved_by = frappe.session.user
                self.approved_on = now
                self.approver_status = "Approved"
                self.status = "Approved"
                self.signatory = frappe.db.get_value("User", self.approved_by, "full_name") or self.approved_by
                if not self.ref_number:
                    self.assign_ref_number()

            # Internal PO: Approver returned it straight to the Generator
            elif new_state == "Draft" and old_state == INTERNAL_PENDING_APPROVAL:
                self.approved_by = frappe.session.user
                self.approved_on = now
                self.approver_status = "Returned to Generator"
                self.revision = (self.revision or 0) + 1

            # Transition from Verified (Yet to be approved) back to Generated (Yet to be Verified) (Approver returned to Verifier)
            elif new_state == "Generated (Yet to be Verified)" and old_state == "Verified (Yet to be approved)":
                self.approved_by = frappe.session.user
                self.approved_on = now
                self.approver_status = "Returned to Verifier"
                self.revision = (self.revision or 0) + 1

    def assign_ref_number(self):
        """Generate and assign a sequential reference number for approved POs."""
        if self.ref_number:
            return

        if self.amended_from:
            amended_from_doc = frappe.get_doc("Vendor Purchase Order", self.amended_from)
            amended_ref = amended_from_doc.ref_number
            if amended_ref:
                if amended_from_doc.amended_from:
                    # Parent was also amended, so amended_ref already has a suffix like -1, -2 etc.
                    import re
                    match = re.match(r"^(.*)-(\d+)$", amended_ref)
                    if match:
                        base, suffix = match.groups()
                        self.ref_number = f"{base}-{int(suffix) + 1}"
                    else:
                        self.ref_number = f"{amended_ref}-1"
                else:
                    # Parent was not amended, so it is the original approved PO. Suffix is -1.
                    self.ref_number = f"{amended_ref}-1"
                return

        # Generate a new reference number using the series
        series_prefix = self.naming_series or "SRI.PO.-.####"
        if ".-." in series_prefix:
            ref_series = series_prefix.replace(".-.", ".REF.-.")
        else:
            ref_series = series_prefix.replace(".####", ".REF.####")

        from frappe.model.naming import make_autoname
        generated_ref = make_autoname(ref_series)
        self.ref_number = generated_ref

    def before_submit(self):
        """Called just before the document is submitted (docstatus → 1)."""
        # Enforce that a PO cannot be submitted without a grand total
        if not self.grand_total or self.grand_total <= 0:
            frappe.throw(
                _("Cannot submit a Purchase Order with zero Grand Total. "
                  "Please fill in Rate and Quantity.")
            )
        # Set status to Submitted automatically
        self.status = "Submitted"

    def on_submit(self):
        """Called after the document is successfully submitted."""
        # Ensure payment status starts as Pending on submission
        if not self.payment_status:
            self.db_set("payment_status", "Pending")
        self.db_set("payment_pending", 1)
        self.db_set("payment_partially_paid", 0)
        self.db_set("payment_fully_paid", 0)
        frappe.msgprint(
            _("Purchase Order {0} submitted successfully. "
              "Grand Total: {1} {2}").format(
                self.name,
                self.currency,
                frappe.utils.fmt_money(self.grand_total, currency=self.currency)
            ),
            title=_("PO Submitted"),
            indicator="green"
        )

    def on_cancel(self):
        """Called when a submitted document is cancelled."""
        self.db_set("status", "Cancelled")
        self.db_set("workflow_state", "Cancelled")
        self.db_set("payment_status", "Pending")
        self.db_set("payment_pending", 1)
        self.db_set("payment_partially_paid", 0)
        self.db_set("payment_fully_paid", 0)

    def before_cancel(self):
        """Require a reason and protect any active Proforma Invoice from orphaning."""
        if (self.workflow_state or "").strip() != "Approved":
            frappe.throw(
                _("Only approved Purchase Orders can be cancelled."),
                frappe.ValidationError,
            )

        if not (self.cancellation_reason or "").strip():
            frappe.throw(
                _("A cancellation reason is required."),
                frappe.ValidationError,
            )

        active_pi = frappe.db.exists(
            "Proforma Invoice",
            {"internal_po": self.name, "docstatus": ["!=", 2]},
        )
        if active_pi:
            frappe.throw(
                _("Cancel Proforma Invoice {0} before cancelling this Purchase Order.").format(
                    active_pi
                ),
                frappe.ValidationError,
            )

    def on_update_after_submit(self):
        """Validate that critical fields are not tampered with after submission."""
        self._validate_immutable_fields_after_submit()

    # ─── SANITIZATION METHODS ─────────────────────────────

    def sanitize_text_fields(self):
        """Strip potentially dangerous content from free-text fields."""
        text_fields = ["remarks", "payment_terms", "delivery_location",
                       "warehouse", "warehouse_address",
                       "container_number", "quotation_ref", "pi_number",
                       "signatory"]
        for field in text_fields:
            value = self.get(field)
            if value and isinstance(value, str):
                # Remove script tags and event handlers (XSS prevention)
                import re
                cleaned = re.sub(r'<script[^>]*>.*?</script>', '', value,
                                 flags=re.IGNORECASE | re.DOTALL)
                cleaned = re.sub(r'\bon\w+\s*=', '', cleaned,
                                 flags=re.IGNORECASE)
                if cleaned != value:
                    self.set(field, cleaned)

    # ─── VALIDATION METHODS ───────────────────────────────

    def validate_non_negative_values(self):
        """Reject any negative monetary or quantity values."""
        currency_fields = [
            ("freight", "Freight Charges"),
            ("insurance", "Insurance"),
            ("packing_charges", "Packing Charges"),
            ("other_charges", "Other Charges"),
        ]
        for field, label in currency_fields:
            val = flt(self.get(field))
            if val < 0:
                frappe.throw(
                    _("{0} cannot be negative. Current value: {1}").format(
                        label, val
                    )
                )

        if hasattr(self, "items") and self.items:
            for i, item in enumerate(self.items, 1):
                if flt(item.rate) < 0:
                    frappe.throw(_("Row #{0}: Unit Rate cannot be negative.").format(i))
                if flt(item.quantity) <= 0:
                    frappe.throw(_("Row #{0}: Quantity must be greater than zero.").format(i))
        else:
            if flt(self.rate) < 0:
                frappe.throw(_("Unit Rate cannot be negative."))
            if flt(self.quantity) <= 0:
                frappe.throw(_("Quantity must be greater than zero."))

        if flt(self.discount_percent) < 0 or flt(self.discount_percent) > 100:
            frappe.throw(_("Discount % must be between 0 and 100."))

        if flt(self.advance_percentage) < 0 or flt(self.advance_percentage) > 100:
            frappe.throw(_("Advance % must be between 0 and 100."))

        if flt(self.exchange_rate) <= 0:
            frappe.throw(_("Exchange Rate must be greater than zero."))

    def validate_required_fields(self):
        """Validate business logic rules."""
        # Ensure PO date is not in the future by more than 7 days
        # (Allows backdating for reconciliation but not pre-dating by too much)
        if self.expected_delivery and self.po_date:
            if getdate(self.expected_delivery) < getdate(self.po_date):
                frappe.throw(
                    _("Expected Delivery Date cannot be before the PO Date.")
                )

        # Warn if quantity is unusual (not hard stop, just a warning)
        if self.quantity and self.quantity > 1000:
            frappe.msgprint(
                _("Quantity is set to {0}. Please verify this is correct.").format(
                    self.quantity
                ),
                title=_("High Quantity Warning"),
                indicator="orange"
            )

    def validate_payment_terms_schedule(self):
        """
        Validates payment_schedule if configured on the PO.
        PO creation and approval do NOT require payment schedule up front, as payment terms and
        milestone execution are managed separately.
        """
        if self.po_type == "Internal PO":
            return

        schedule = self.get("payment_schedule", [])
        if not schedule:
            return

        grand_total = flt(getattr(self, "grand_total", 0.0), 2)
        schedule_total = flt(sum(flt(row.payment_amount, 2) for row in schedule), 2)

        if round(abs(grand_total - schedule_total), 2) > 0.01:
            frappe.throw(
                _("Payment Schedule total ({0}) does not match Grand Total ({1}). Please balance the milestones.").format(
                    schedule_total, grand_total
                ),
                frappe.ValidationError,
            )

    def sync_payment_check_fields(self):
        """Sync boolean Check fields with payment_status Select field value."""
        status = self.payment_status or "Pending"
        self.payment_pending = 1 if status == "Pending" else 0
        self.payment_partially_paid = 1 if status in ["Advance Paid", "Partially Paid"] else 0
        self.payment_fully_paid = 1 if status == "Fully Paid" else 0

    def _validate_immutable_fields_after_submit(self):
        """Prevent critical fields and child tables from being changed after submission."""
        if getattr(self.flags, 'ignore_immutable_validation', False):
            return
        if self.docstatus != 1:
            return

        previous = self.get_doc_before_save()
        if not previous:
            return

        # 1. Parent level financial/tax fields
        immutable_fields = [
            ("ref_number", "Reference Number"),
            ("vendor", "Vendor"),
            ("company", "Company"),
            ("grand_total", "Grand Total"),
            ("cgst_amount", "CGST Amount"),
            ("sgst_amount", "SGST Amount"),
            ("igst_amount", "IGST Amount"),
            ("freight", "Freight Charges"),
            ("insurance", "Insurance"),
            ("packing_charges", "Packing Charges"),
            ("other_charges", "Other Charges"),
            ("vendor_gstin", "Vendor GSTIN"),
            ("company_gstin", "Company GSTIN"),
        ]
        for field, label in immutable_fields:
            if previous.get(field) != self.get(field):
                frappe.throw(
                    _("Critical field {0} cannot be changed after submission.").format(label),
                    frappe.PermissionError
                )

        # 2. Child table 'items' verification
        prev_items = previous.get("items") or []
        curr_items = self.get("items") or []

        if len(prev_items) != len(curr_items):
            frappe.throw(
                _("Items table cannot be modified after submission (cannot add/remove rows)."),
                frappe.PermissionError
            )

        # Compare row by row
        critical_item_fields = ["equipment", "quantity", "rate", "gst_percentage", "amount", "cgst_amount", "sgst_amount", "igst_amount"]
        for idx, prev_item in enumerate(prev_items):
            curr_item = curr_items[idx]
            for field in critical_item_fields:
                if prev_item.get(field) != curr_item.get(field):
                    frappe.throw(
                        _("Item details at row {0} ({1}) cannot be changed after submission.").format(idx + 1, field),
                        frappe.PermissionError
                    )

    # ─── CALCULATION METHODS ──────────────────────────────

    def calculate_grand_total(self):
        """
        Grand Total (authoritative server-side calculation):
        - External PO: Taxable Value + Tax + Logistics Cost
        - Internal PO: Taxable Value + 0 Tax + Logistics Cost + Margin
                       (Internal & Child Company POs are ALWAYS tax-free)

        Running Totals (per spec Section 4):
          cumulative_items_total    = Sum of all line item taxable amounts
          cumulative_after_tax      = cumulative_items_total + tax_amount
          cumulative_after_logistics = cumulative_after_tax + logistics_cost

        LUT Reversion: When LUT is unchecked and item gst% is 0.1, restore from Equipment master.
        """
        freight = flt(self.freight)
        insurance = flt(self.insurance)
        packing = flt(self.packing_charges)
        other = flt(self.other_charges)

        # Aggregate logistics cost
        self.logistics_cost = flt(freight + insurance + packing + other, 2)

        # Determine if this is an internal / child company PO or non-INR foreign transaction
        is_internal = (self.po_type or "") == "Internal PO"
        is_child_company = not self._is_sri_entity(self.company) if self.company else False
        is_foreign_currency = (self.currency or "").upper() != "INR"
        is_tax_exempt = is_internal or is_child_company or is_foreign_currency

        # Default or sync gst_percentage
        if is_tax_exempt:
            self.gst_percentage = 0.0
        elif self.gst_percentage is None or self.gst_percentage == "":
            self.gst_percentage = 18.0
        else:
            self.gst_percentage = flt(self.gst_percentage)

        total_taxable_value = 0.0
        total_item_tax = 0.0

        if self.items:
            for item in self.items:
                if is_tax_exempt:
                    item.gst_percentage = 0.0
                elif item.gst_percentage is None or item.gst_percentage == "":
                    item.gst_percentage = self.gst_percentage
                else:
                    item.gst_percentage = flt(item.gst_percentage)

                rate = flt(item.rate)
                qty = flt(item.quantity) or 1
                discount_pct = flt(item.discount_percent)
                gst_pct = flt(item.gst_percentage)

                base_amount = rate * qty
                discount_amount = base_amount * (discount_pct / 100.0)
                taxable_amount = base_amount - discount_amount

                item.taxable_amount = flt(taxable_amount, 2)
                item.tax_amount = flt(taxable_amount * (gst_pct / 100.0), 2)
                item.total_amount = flt(item.taxable_amount + item.tax_amount, 2)

                total_taxable_value += item.taxable_amount
                total_item_tax += item.tax_amount

            # Keep legacy single-equipment fields synced with first item for backwards compatibility
            first = self.items[0]
            self.equipment = getattr(first, 'equipment', None)
            self.equipment_name = getattr(first, 'equipment_name', None)
            self.hsn_code = getattr(first, 'hsn_code', None)
            self.brand = getattr(first, 'brand', None)
            self.manufacturer = getattr(first, 'manufacturer', None)
            self.quantity = getattr(first, 'quantity', None)
            self.unit = getattr(first, 'unit', None)
            self.rate = getattr(first, 'rate', None)
            self.specification = getattr(first, 'specification', None)
        else:
            # Fallback for single item legacy POs
            if is_tax_exempt:
                self.gst_percentage = 0.0

            rate = flt(self.rate)
            qty = flt(self.quantity) or 1
            discount_pct = flt(self.discount_percent)
            gst_pct = flt(self.gst_percentage)

            base_amount = rate * qty
            discount_amount = base_amount * (discount_pct / 100.0)
            total_taxable_value = base_amount - discount_amount
            total_item_tax = total_taxable_value * (gst_pct / 100.0)

        self.taxable_value = flt(total_taxable_value, 2)

        # ── RUNNING TOTAL 1: Items ──────────────────────────────────────────
        self.cumulative_items_total = flt(total_taxable_value, 2)

        # ── CHILD COMPANY / INTERNAL PO: Force zero GST ─────────────────────
        if is_tax_exempt:
            if self.items:
                for item in self.items:
                    item.gst_percentage = 0.0
                    item.tax_amount = 0.0
                    item.total_amount = item.taxable_amount
            total_item_tax = 0.0
            self.gst_type = None
            self.cgst_amount = 0.0
            self.sgst_amount = 0.0
            self.igst_amount = 0.0
            self.tax_amount = 0.0
        else:
            # Determine GST Type (Intra-state vs Inter-state)
            vendor_gstin = self.vendor_gstin or ""
            company_gstin = self.company_gstin or ""

            gst_type = "IGST"
            if len(vendor_gstin) >= 2 and len(company_gstin) >= 2:
                if vendor_gstin[:2] == company_gstin[:2]:
                    gst_type = "CGST + SGST"

            self.gst_type = gst_type

            # Calculate GST amounts
            if gst_type == "CGST + SGST":
                self.cgst_amount = flt(total_item_tax / 2.0, 2)
                self.sgst_amount = flt(total_item_tax / 2.0, 2)
                self.igst_amount = 0.0
                self.tax_amount = flt(self.cgst_amount + self.sgst_amount, 2)
            else:
                self.cgst_amount = 0.0
                self.sgst_amount = 0.0
                self.igst_amount = flt(total_item_tax, 2)
                self.tax_amount = flt(self.igst_amount, 2)

        # ── RUNNING TOTAL 2: After Tax ──────────────────────────────────────
        self.cumulative_after_tax = flt(self.cumulative_items_total + self.tax_amount, 2)

        # ── RUNNING TOTAL 3: After Logistics ───────────────────────────────
        self.cumulative_after_logistics = flt(self.cumulative_after_tax + self.logistics_cost, 2)

        # ── INTERNAL MARGIN (Internal PO only) ─────────────────────────────
        if is_internal:
            margin_pct = flt(self.internal_margin_percentage)
            if margin_pct <= 0:
                margin_pct = 5.0
                self.internal_margin_percentage = margin_pct
            if margin_pct < 5.0 or margin_pct > 30.0:
                frappe.throw(_("Internal Margin % must be between 5% and 30%."))
            self.internal_margin_amount = flt(
                (total_taxable_value + self.logistics_cost) * (margin_pct / 100.0), 2
            )
        else:
            # External PO — zero out margin fields
            self.internal_margin_percentage = 0.0
            self.internal_margin_amount = 0.0

        # Grand Total (Internal Margin is excluded from total amount)
        self.grand_total = flt(
            self.taxable_value
            + self.tax_amount
            + self.logistics_cost,
            2
        )

    def calculate_advance(self):
        """
        Advance Amount = Grand Total × (Advance % / 100)
        """
        grand_total = flt(self.grand_total)
        advance_pct = flt(self.advance_percentage)
        self.advance_amount = flt(grand_total * (advance_pct / 100), 2)
        self.balance_due = flt(grand_total - self.advance_amount, 2)

    # ─── UTILITY METHODS ─────────────────────────────────

    @frappe.whitelist()
    def mark_advance_paid(self):
        """API method to mark advance as paid. Can be called from JS button."""
        self._check_payment_role()
        if self.docstatus != 1:
            frappe.throw(_("Document must be submitted to mark payment."))
        if self.payment_status == "Fully Paid":
            frappe.throw(_("This PO is already fully paid."))

        self.payment_status = "Advance Paid"
        self.status = "Partially Paid"
        self.payment_pending = 0
        self.payment_partially_paid = 1
        self.payment_fully_paid = 0
        self.save()
        self.add_comment("Info",
            _("Advance payment marked by {0}").format(frappe.session.user)
        )
        frappe.msgprint(
            _("Advance payment marked successfully."),
            indicator="green"
        )

    @frappe.whitelist()
    def mark_fully_paid(self):
        """API method to mark the PO as fully paid."""
        self._check_payment_role()
        if self.docstatus != 1:
            frappe.throw(_("Document must be submitted to mark payment."))

        self.payment_status = "Fully Paid"
        self.status = "Fully Paid"
        self.payment_pending = 0
        self.payment_partially_paid = 0
        self.payment_fully_paid = 1
        self.save()
        self.add_comment("Info",
            _("Marked as Fully Paid by {0}").format(frappe.session.user)
        )
        frappe.msgprint(
            _("PO marked as Fully Paid."),
            indicator="green"
        )

    def _check_payment_role(self):
        """Ensure only authorized roles can modify payment status."""
        allowed_roles = {"System Manager", "Administrator", "PO Generator", "PO Verifier", "PO Approver"}
        user_roles = set(frappe.get_roles(frappe.session.user))
        if not allowed_roles.intersection(user_roles):
            frappe.throw(
                _("You do not have permission to modify payment status."),
                frappe.PermissionError
            )


@frappe.whitelist()
def cancel_vendor_purchase_order(po_name, reason):
    """Cancel an approved PO with an auditable reason."""
    reason = (reason or "").strip()
    if not reason:
        frappe.throw(_("A cancellation reason is required."), frappe.ValidationError)

    po = frappe.get_doc("Vendor Purchase Order", po_name)
    if not frappe.has_permission("Vendor Purchase Order", "cancel", doc=po):
        frappe.throw(
            _("You do not have permission to cancel a Purchase Order."),
            frappe.PermissionError,
        )
    po.check_permission("cancel")

    if po.docstatus != 1 or (po.workflow_state or "").strip() != "Approved":
        frappe.throw(
            _("Only approved Purchase Orders can be cancelled."),
            frappe.ValidationError,
        )

    po.cancellation_reason = reason
    po.flags.ignore_permissions = True
    po.flags.ignore_immutable_validation = True
    po.save(ignore_permissions=True)
    po.cancel()

    frappe.get_doc(
        {
            "doctype": "Comment",
            "comment_type": "Info",
            "reference_doctype": "Vendor Purchase Order",
            "reference_name": po_name,
            "content": _("Purchase Order cancelled by {0}. Reason: {1}").format(
                frappe.session.user, reason
            ),
        }
    ).insert(ignore_permissions=True)

    return {"status": "cancelled", "po_name": po_name}


def _require_finance_user():
    roles = set(frappe.get_roles(frappe.session.user))
    allowed_roles = {"Accounts Clerk", "Accounts Manager", "Accounts User", "System Manager"}
    if frappe.session.user != "Administrator" and not roles.intersection(allowed_roles):
        frappe.throw(
            _("Only finance users can create bills from a forwarded Purchase Order."),
            frappe.PermissionError,
        )


def _get_item_code_for_equipment(item):
    equipment_code = getattr(item, "equipment", None)
    equipment_name = getattr(item, "equipment_name", None)

    if equipment_code and frappe.db.exists("Item", equipment_code):
        return equipment_code

    if equipment_name:
        matches = frappe.get_all(
            "Item", filters={"item_name": equipment_name}, pluck="name", limit=2
        )
        if len(matches) == 1:
            return matches[0]

    # If the equipment exists in Equipment DocType, auto-create ERPNext Item
    eq_name = equipment_code if (equipment_code and frappe.db.exists("Equipment", equipment_code)) else None
    if not eq_name and equipment_name:
        eq_name = frappe.db.get_value("Equipment", {"equipment_name": equipment_name}, "name")

    if eq_name and frappe.db.exists("Equipment", eq_name):
        eq_doc = frappe.get_doc("Equipment", eq_name)
        item_code = eq_doc.name
        if not frappe.db.exists("Item", item_code):
            default_item_group = "Products"
            if not frappe.db.exists("Item Group", default_item_group):
                default_item_group = (
                    frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
                )
            uom = eq_doc.unit if (eq_doc.unit and frappe.db.exists("UOM", eq_doc.unit)) else "Nos"
            if not frappe.db.exists("UOM", uom):
                uom = "Unit" if frappe.db.exists("UOM", "Unit") else "Nos"

            new_item = frappe.new_doc("Item")
            new_item.item_code = item_code
            new_item.item_name = eq_doc.equipment_name or item_code
            new_item.item_group = default_item_group
            new_item.stock_uom = uom
            new_item.is_stock_item = 0
            new_item.is_purchase_item = 1
            if getattr(eq_doc, "hsn_code", None):
                new_item.gst_hsn_code = eq_doc.hsn_code
            if getattr(eq_doc, "brand", None) and frappe.db.exists("Brand", eq_doc.brand):
                new_item.brand = eq_doc.brand
            new_item.insert(ignore_permissions=True)
            return new_item.name
        return item_code

    frappe.throw(
        _(
            "No unique ERPNext Item matches equipment {0} ({1}). Create or correct the Item master before creating the bill."
        ).format(equipment_name or equipment_code, equipment_code),
        frappe.ValidationError,
    )


def calculate_vendor_po_payment_rollup(is_forwarded, invoices, current_status=None):
    active_invoices = [invoice for invoice in invoices if int(invoice.get("docstatus") or 0) != 2]
    submitted_invoices = [invoice for invoice in active_invoices if int(invoice.get("docstatus") or 0) == 1]
    billed_amount = sum(flt(invoice.get("grand_total")) for invoice in submitted_invoices)
    outstanding_amount = max(
        sum(flt(invoice.get("outstanding_amount")) for invoice in submitted_invoices), 0
    )
    paid_amount = max(billed_amount - outstanding_amount, 0)

    preserved_states = (
        "Pending Tax Verification",
        "Returned by Accounts Clerk",
        "Forwarded to Accounts Manager",
        "Payment Details Sent to Clerk",
    )

    if billed_amount > 0 and outstanding_amount <= 0:
        payment_status = "Fully Paid"
        payment_workflow_status = "Paid"
    elif paid_amount > 0:
        payment_status = "Partially Paid"
        # Keep an instalment that is mid-cycle (with the clerk/manager) instead of resetting it.
        in_progress = ("Pending Tax Verification", "Returned by Accounts Clerk", "Forwarded to Accounts Manager")
        payment_workflow_status = current_status if current_status in in_progress else "Partially Paid"
    elif submitted_invoices:
        payment_status = "Pending"
        payment_workflow_status = "Billed"
    elif active_invoices:
        payment_status = "Pending"
        payment_workflow_status = "Bill Draft"
    elif current_status in preserved_states:
        payment_status = "Pending"
        payment_workflow_status = current_status
    elif is_forwarded:
        payment_status = "Pending"
        payment_workflow_status = "Forwarded for Payment"
    else:
        payment_status = "Pending"
        payment_workflow_status = "Not Forwarded"

    return {
        "purchase_invoice": active_invoices[0].get("name") if active_invoices else None,
        "billed_amount": flt(billed_amount, 2),
        "outstanding_amount": flt(outstanding_amount, 2),
        "payment_status": payment_status,
        "payment_workflow_status": payment_workflow_status,
        "payment_pending": int(payment_status == "Pending"),
        "payment_partially_paid": int(payment_status == "Partially Paid"),
        "payment_fully_paid": int(payment_status == "Fully Paid"),
    }


@frappe.whitelist()
def forward_vendor_purchase_order_for_payment(po_name, invoice_file, invoice_number, invoice_date):
    roles = set(frappe.get_roles(frappe.session.user))
    allowed_roles = {
        "PO Approver", "Purchase User", "Purchase Manager", "System Manager"
    }
    if frappe.session.user != "Administrator" and not roles.intersection(allowed_roles):
        frappe.throw(
            _("You do not have permission to forward this Purchase Order for payment."),
            frappe.PermissionError,
        )

    po = frappe.get_doc("Vendor Purchase Order", po_name)
    po.check_permission("write")
    if po.docstatus == 2 or po.workflow_state == "Cancelled":
        frappe.throw(
            _("Cancelled Purchase Orders cannot be forwarded for payment."),
            frappe.ValidationError,
        )
    if not invoice_file or not (invoice_number or "").strip() or not invoice_date:
        frappe.throw(_("Attach the supplier invoice and enter its number and date."), frappe.ValidationError)
    if getdate(invoice_date) > getdate(nowdate()):
        frappe.throw(_("Supplier invoice date cannot be in the future."), frappe.ValidationError)
    if po.payment_workflow_status not in (None, "", "Not Forwarded"):
        frappe.throw(_("This Purchase Order has already entered payment processing."), frappe.ValidationError)

    # Validate payment schedule is complete and balanced before forwarding (if configured)
    if po.get("payment_schedule"):
        from sarveksha_erp.payment_tracking.vpo_payment_terms import validate_vpo_payment_schedule
        validate_vpo_payment_schedule(po)

    file_name = frappe.db.get_value("File", {"file_url": invoice_file}, "name")
    if not file_name:
        frappe.throw(_("The attached invoice file was not found. Upload it again and retry."), frappe.ValidationError)
    file_doc = frappe.get_doc("File", file_name)
    if file_doc.attached_to_doctype and (
        file_doc.attached_to_doctype != po.doctype or file_doc.attached_to_name != po.name
    ):
        frappe.throw(_("This file is already attached to another document."), frappe.ValidationError)

    file_doc.attached_to_doctype = po.doctype
    file_doc.attached_to_name = po.name
    file_doc.attached_to_field = "invoice_doc"
    file_doc.save(ignore_permissions=True)
    frappe.db.set_value(
        po.doctype,
        po.name,
        {
            "invoice_doc": invoice_file,
            "supplier_invoice_no": invoice_number.strip(),
            "supplier_invoice_date": getdate(invoice_date),
            "payment_forwarded_by": frappe.session.user,
            "payment_forwarded_on": frappe.utils.now_datetime(),
            "payment_workflow_status": "Forwarded for Payment",
        },
        update_modified=True,
    )
    frappe.get_doc(po.doctype, po.name).notify_update()
    return {"name": po.name, "payment_workflow_status": "Forwarded for Payment"}


def _check_post_approval_po(po_name):
    po = frappe.get_doc("Vendor Purchase Order", po_name)
    if po.docstatus != 1 or po.workflow_state != "Approved":
        frappe.throw(_("This action is only allowed on an Approved Purchase Order."), frappe.ValidationError)
    return po


def _require_role(allowed_roles, error_msg):
    roles = set(frappe.get_roles(frappe.session.user))
    if frappe.session.user != "Administrator" and not roles.intersection(allowed_roles):
        frappe.throw(_(error_msg), frappe.PermissionError)


@frappe.whitelist()
def clerk_verify_taxes_and_forward(
    po_name, remarks=None, amount_due=None, tds_amount=0, other_deductions=0, deduction_reason=None, tds_rate=None
):
    """Accounts Clerk verifies taxes, prepares the payment and forwards it to the Accounts Manager.

    The clerk records the amount due now, TDS and any other deductions; the net payable is
    recalculated here and stored on the PO so the manager pays exactly that and the
    Payment Entry can later be prefilled without re-entering anything.
    """
    import json
    from sarveksha_erp.payment_tracking.payment_generator import compute_clerk_breakdown

    _require_role({"Accounts Clerk", "System Manager"}, "Only an Accounts Clerk can verify taxes and forward to the Accounts Manager.")
    po = _check_post_approval_po(po_name)
    if po.payment_workflow_status != "Pending Tax Verification":
        frappe.throw(
            _("Procurement must raise a Payment Request (with the vendor Proforma Invoice attached) before tax verification."),
            frappe.ValidationError,
        )

    from sarveksha_erp.payment_tracking.payment_generator import get_po_payment_summary_for_generator
    payment_summary = get_po_payment_summary_for_generator(po.name)
    # Next instalment: the previous instalment's Payment Entry must be approved (submitted) first.
    if po.payment_workflow_status == "Partially Paid" and flt(payment_summary.get("draft_paid"), 2) > 0:
        frappe.throw(
            _("The previous instalment's Payment Entry is still awaiting approval. Approve it before preparing the next instalment."),
            frappe.ValidationError,
        )
    from sarveksha_erp.payment_tracking.payment_generator import get_po_tds_position
    # Clerk-entered TDS rate (applied by the FY threshold engine to the taxable base before GST).
    tds_rate = flt(tds_rate) if tds_rate not in (None, "") else None
    tds_outstanding = get_po_tds_position(po.name, tds_rate=tds_rate)["tds_outstanding"]
    if flt(tds_amount, 2) > tds_outstanding + 0.01:
        frappe.throw(
            _("TDS entered ({0}) is more than the TDS still to be withheld on this PO ({1}). TDS is charged once on the PO total, not on every instalment.").format(
                frappe.format_value(flt(tds_amount, 2), {"fieldtype": "Currency"}),
                frappe.format_value(tds_outstanding, {"fieldtype": "Currency"}),
            ),
            frappe.ValidationError,
        )

    remarks = (remarks or "").strip()
    if not remarks:
        frappe.throw(_("Enter remarks describing the advance, TDS and deductions before forwarding."), frappe.ValidationError)

    breakdown = compute_clerk_breakdown(amount_due, tds_amount, other_deductions)
    deduction_reason = (deduction_reason or "").strip()
    if breakdown["other_deductions"] and not deduction_reason:
        frappe.throw(_("Enter a reason for the other deductions."), frappe.ValidationError)
    breakdown.update(
        {
            "deduction_reason": deduction_reason,
            "remarks": remarks,
            "tds_rate": tds_rate,
            "prepared_by": frappe.session.user,
            "prepared_on": str(frappe.utils.now_datetime()),
        }
    )

    frappe.db.set_value(
        po.doctype,
        po.name,
        {
            "payment_workflow_status": "Forwarded to Accounts Manager",
            "payment_forwarded_by": frappe.session.user,
            "payment_forwarded_on": frappe.utils.now_datetime(),
            "clerk_payment_preparation": json.dumps(breakdown),
        },
        update_modified=True,
    )
    currency = po.currency or "INR"
    msg = _(
        "Taxes verified by Accounts Clerk and forwarded to Accounts Manager. "
        "Amount due: {0}; TDS: {1}; other deductions: {2}; net payable: {3}."
    ).format(
        fmt_money(breakdown["amount_due"], currency=currency),
        fmt_money(breakdown["tds_amount"], currency=currency),
        fmt_money(breakdown["other_deductions"], currency=currency),
        fmt_money(breakdown["net_payable"], currency=currency),
    )
    msg += f" — {remarks}"
    po.add_comment("Comment", msg)
    from sarveksha_erp.notifications.payment_workflow_notifications import notify_taxes_verified
    notify_taxes_verified(po, remarks=remarks, breakdown=breakdown)
    po.notify_update()
    return {"name": po.name, "payment_workflow_status": "Forwarded to Accounts Manager"}


@frappe.whitelist()
def clerk_send_back_po(po_name, reason):
    """Accounts Clerk sends an Approved PO back with mandatory comment if tax or commercial errors are found."""
    _require_role({"Accounts Clerk", "System Manager"}, "Only an Accounts Clerk can send back this Purchase Order.")
    if not reason or not reason.strip():
        frappe.throw(_("Please provide a reason in the comment box before sending back."), frappe.ValidationError)
    po = _check_post_approval_po(po_name)
    frappe.db.set_value(
        po.doctype,
        po.name,
        {
            "payment_workflow_status": "Returned by Accounts Clerk",
            "verifier_comments": reason.strip(),
        },
        update_modified=True,
    )
    po.add_comment("Comment", _("Returned by Accounts Clerk: {0}").format(reason.strip()))
    from sarveksha_erp.notifications.payment_workflow_notifications import notify_finance_send_back
    notify_finance_send_back(po, target="procurement", reason=reason.strip())
    po.notify_update()
    return {"name": po.name, "payment_workflow_status": "Returned by Accounts Clerk"}


@frappe.whitelist()
def reforward_po_to_clerk(po_name):
    """Procurement/Approver re-forwards a returned PO back to Accounts Clerk for tax verification."""
    _require_role(
        {"PO Approver", "PO Verifier", "PO Generator", "Purchase Manager", "System Manager"},
        "You do not have permission to re-forward this Purchase Order to the Accounts Clerk.",
    )
    po = _check_post_approval_po(po_name)
    frappe.db.set_value(
        po.doctype,
        po.name,
        {"payment_workflow_status": "Pending Tax Verification"},
        update_modified=True,
    )
    po.add_comment("Comment", _("Re-forwarded to Accounts Clerk for tax verification."))
    from sarveksha_erp.notifications.payment_workflow_notifications import notify_po_ready_for_finance
    notify_po_ready_for_finance(po, reforwarded=True)
    po.notify_update()
    return {"name": po.name, "payment_workflow_status": "Pending Tax Verification"}


@frappe.whitelist()
def manager_send_payment_details_to_clerk(po_name, payment_date, mode_of_payment, paid_from, reference_no, amount, notes=None):
    """Accounts Manager records payment details after making payment and sends them to Accounts Clerk to initiate the Payment Entry."""
    _require_role({"Accounts Manager", "System Manager"}, "Only an Accounts Manager can send payment details to the Accounts Clerk.")
    po = _check_post_approval_po(po_name)
    if po.payment_workflow_status != "Forwarded to Accounts Manager":
        frappe.throw(_("This Purchase Order has not been forwarded to the Accounts Manager."), frappe.ValidationError)

    amt = flt(amount, 2)
    if amt <= 0:
        frappe.throw(_("Payment amount must be greater than zero."), frappe.ValidationError)
    if not (reference_no or "").strip() or not payment_date or not mode_of_payment or not paid_from:
        frappe.throw(_("Payment date, mode of payment, bank account, and reference number are required."), frappe.ValidationError)

    from sarveksha_erp.payment_tracking.payment_entry_workflow import validate_utr_reference
    reference_no = validate_utr_reference(reference_no, payment_date)

    import json
    from sarveksha_erp.payment_tracking.payment_generator import get_saved_clerk_preparation

    # The manager pays the clerk's net payable; a different amount needs an explanation.
    prepared = get_saved_clerk_preparation(po)
    prepared_net = flt((prepared or {}).get("net_payable"), 2)
    if prepared and abs(amt - prepared_net) > 0.01 and not (notes or "").strip():
        frappe.throw(
            _("Amount paid ({0}) differs from the net payable prepared by the Accounts Clerk ({1}). Add a note explaining why.").format(
                fmt_money(amt, currency=po.currency or "INR"), fmt_money(prepared_net, currency=po.currency or "INR")
            ),
            frappe.ValidationError,
        )

    details = {
        "payment_date": str(payment_date),
        "mode_of_payment": mode_of_payment,
        "paid_from": paid_from,
        "reference_no": reference_no.strip(),
        "amount": amt,
        "notes": (notes or "").strip(),
        "sent_by": frappe.session.user,
        "sent_on": str(frappe.utils.now_datetime()),
    }
    frappe.db.set_value(
        po.doctype,
        po.name,
        {
            "manager_payment_details": json.dumps(details),
            "payment_workflow_status": "Payment Details Sent to Clerk",
        },
        update_modified=True,
    )
    po.add_comment(
        "Comment",
        _("Payment details sent to Accounts Clerk by {0}: {1} {2} via {3} (Ref: {4} on {5}).").format(
            frappe.session.user,
            po.currency or "USD",
            amt,
            mode_of_payment,
            reference_no.strip(),
            payment_date,
        ),
    )
    from sarveksha_erp.notifications.payment_workflow_notifications import notify_manager_payment_details
    notify_manager_payment_details(po, details)
    po.notify_update()
    return {"name": po.name, "payment_workflow_status": "Payment Details Sent to Clerk", "details": details}


@frappe.whitelist()
def manager_send_back_to_clerk(po_name, reason):
    """Accounts Manager sends a PO back to Accounts Clerk with a comment."""
    _require_role({"Accounts Manager", "System Manager"}, "Only an Accounts Manager can send this back to the Accounts Clerk.")
    if not reason or not reason.strip():
        frappe.throw(_("Please provide a reason in the comment box before sending back."), frappe.ValidationError)
    po = _check_post_approval_po(po_name)
    frappe.db.set_value(
        po.doctype,
        po.name,
        {
            "payment_workflow_status": "Pending Tax Verification",
            "verifier_comments": reason.strip(),
        },
        update_modified=True,
    )
    po.add_comment("Comment", _("Sent back to Accounts Clerk by Accounts Manager: {0}").format(reason.strip()))
    from sarveksha_erp.notifications.payment_workflow_notifications import notify_finance_send_back
    notify_finance_send_back(po, target="clerk", reason=reason.strip())
    po.notify_update()
    return {"name": po.name, "payment_workflow_status": "Pending Tax Verification"}


@frappe.whitelist()
def procurement_raise_payment_request(po_name, requested_amount, pi_attachment, payment_term=None, remarks=None, expected_amount=None):
    """Step 1: Procurement raises a Payment Request on an Approved PO with mandatory PI attachment."""
    import json

    _require_role(
        {"PO Generator", "System Manager"},
        "Only a PO Generator can raise a Payment Request.",
    )
    po = _check_post_approval_po(po_name)
    if po.payment_workflow_status not in (None, "", "Not Forwarded", "Partially Paid", "Returned by Accounts Clerk"):
        frappe.throw(
            _("A Payment Request is already in progress ({0}) for this Purchase Order.").format(po.payment_workflow_status),
            frappe.ValidationError,
        )

    req_amt = flt(requested_amount, 2)
    if req_amt <= 0:
        frappe.throw(_("Requested payment amount must be greater than zero."), frappe.ValidationError)

    from sarveksha_erp.payment_tracking.payment_generator import get_po_payment_summary_for_generator
    summary = get_po_payment_summary_for_generator(po.name)
    balance_due = flt(summary.get("balance_due"), 2)
    if req_amt > balance_due + 0.01:
        frappe.throw(
            _("Requested amount ({0}) cannot exceed the remaining balance ({1}).").format(
                fmt_money(req_amt, currency=po.currency or "INR"),
                fmt_money(balance_due, currency=po.currency or "INR"),
            ),
            frappe.ValidationError,
        )

    if not pi_attachment:
        frappe.throw(_("Please attach the vendor's Proforma Invoice (PI) before raising the Payment Request."), frappe.ValidationError)

    file_name = frappe.db.get_value("File", {"file_url": pi_attachment}, "name")
    if file_name:
        file_doc = frappe.get_doc("File", file_name)
        if not file_doc.attached_to_doctype:
            file_doc.attached_to_doctype = po.doctype
            file_doc.attached_to_name = po.name
            file_doc.save(ignore_permissions=True)

    exp_amt = flt(expected_amount, 2) if expected_amount not in (None, "") else req_amt
    remarks = (remarks or "").strip()
    if abs(req_amt - exp_amt) > 0.01 and not remarks:
        frappe.throw(
            _("Requested amount ({0}) differs from the PO payment terms ({1}). Please add remarks explaining why.").format(
                fmt_money(req_amt, currency=po.currency or "INR"),
                fmt_money(exp_amt, currency=po.currency or "INR"),
            ),
            frappe.ValidationError,
        )

    grand_total = flt(po.grand_total, 2)
    req_data = {
        "payment_term": (payment_term or "").strip(),
        "expected_amount": exp_amt,
        "requested_amount": req_amt,
        "requested_percentage": flt((req_amt / grand_total) * 100.0, 2) if grand_total > 0 else 0.0,
        "pi_attachment": pi_attachment,
        "remarks": remarks,
        "requested_by": frappe.session.user,
        "requested_on": str(frappe.utils.now_datetime()),
    }

    frappe.db.set_value(
        po.doctype,
        po.name,
        {
            "payment_request_details": json.dumps(req_data),
            "payment_workflow_status": "Pending Tax Verification",
            "payment_forwarded_by": frappe.session.user,
            "payment_forwarded_on": frappe.utils.now_datetime(),
        },
        update_modified=True,
    )
    msg = _("Payment Request raised by {0}: {1} ({2}%){3}.").format(
        frappe.session.user,
        fmt_money(req_amt, currency=po.currency or "INR"),
        req_data["requested_percentage"],
        f" — {remarks}" if remarks else "",
    )
    po.add_comment("Comment", msg)
    from sarveksha_erp.notifications.payment_workflow_notifications import notify_po_ready_for_finance
    notify_po_ready_for_finance(po, reforwarded=False)
    po.notify_update()
    return {"name": po.name, "payment_workflow_status": "Pending Tax Verification", "request": req_data}


@frappe.whitelist()
def manager_approve_payment_request(po_name, notes=None):
    """Step 3: Accounts Manager approves the Payment Request BEFORE money is sent."""
    import json

    _require_role({"Accounts Manager", "System Manager"}, "Only an Accounts Manager can approve a Payment Request.")
    po = _check_post_approval_po(po_name)
    if po.payment_workflow_status != "Forwarded to Accounts Manager":
        frappe.throw(_("This Purchase Order is not awaiting Accounts Manager approval."), frappe.ValidationError)

    approval_data = {
        "approved_by": frappe.session.user,
        "approved_on": str(frappe.utils.now_datetime()),
        "notes": (notes or "").strip(),
    }
    frappe.db.set_value(
        po.doctype,
        po.name,
        {
            "manager_payment_details": json.dumps(approval_data),
            "payment_workflow_status": "Approved for Payment",
        },
        update_modified=True,
    )
    po.add_comment(
        "Comment",
        _("Payment Request approved for payment by {0}.{1}").format(
            frappe.session.user,
            f" Notes: {approval_data['notes']}" if approval_data["notes"] else "",
        ),
    )
    from sarveksha_erp.notifications.payment_workflow_notifications import notify_manager_payment_details
    notify_manager_payment_details(po, approval_data)
    po.notify_update()
    return {"name": po.name, "payment_workflow_status": "Approved for Payment", "approval": approval_data}


@frappe.whitelist()
def finance_record_payment_and_utr(
    po_name,
    payment_date,
    mode_of_payment,
    paid_from,
    reference_no,
    amount,
    deduction_account=None,
    notes=None,
):
    """Step 4: Finance records actual payment + UTR after pre-approval; auto-creates and submits Payment Entry."""
    from sarveksha_erp.payment_tracking.payment_entry_workflow import validate_utr_reference
    from sarveksha_erp.payment_tracking.payment_generator import (
        generate_payment_entry_against_po,
        get_po_payment_summary_for_generator,
        get_saved_clerk_preparation,
    )

    _require_role(
        {"Accounts Manager", "System Manager"},
        "Only an Accounts Manager can record payment and create a Payment Entry.",
    )
    po = _check_post_approval_po(po_name)
    if po.payment_workflow_status not in ("Forwarded to Accounts Manager", "Approved for Payment"):
        frappe.throw(
            _("This Purchase Order must be forwarded to Accounts Manager before recording payment."),
            frappe.ValidationError,
        )

    reference_no = validate_utr_reference(reference_no, payment_date)
    if not mode_of_payment or not paid_from:
        frappe.throw(_("Mode of payment and paid-from account are required."), frappe.ValidationError)

    paid_net = flt(amount, 2)
    if paid_net <= 0:
        frappe.throw(_("Actual payment amount must be greater than zero."), frappe.ValidationError)

    summary = get_po_payment_summary_for_generator(po.name)
    balance_due = flt(summary.get("balance_due"), 2)
    prepared = get_saved_clerk_preparation(po) or {}
    deduction_amount = flt(prepared.get("total_deductions"), 2)
    deduction_reason_parts = []
    if flt(prepared.get("tds_amount"), 2) > 0:
        deduction_reason_parts.append("TDS")
    if flt(prepared.get("other_deductions"), 2) > 0:
        deduction_reason_parts.append(prepared.get("deduction_reason") or "Other deductions")
    deduction_reason = " + ".join(deduction_reason_parts)

    gross_amount = flt(paid_net + deduction_amount, 2)
    if gross_amount > balance_due + 0.01:
        frappe.throw(
            _("Payment amount + deductions ({0}) cannot exceed remaining PO balance ({1}).").format(
                fmt_money(gross_amount, currency=po.currency or "INR"),
                fmt_money(balance_due, currency=po.currency or "INR"),
            ),
            frappe.ValidationError,
        )

    if deduction_amount > 0 and not deduction_account:
        tds_acc = frappe.db.get_value(
            "Account",
            {
                "company": po.company,
                "is_group": 0,
                "disabled": 0,
                "root_type": "Liability",
                "account_name": ["like", "%TDS%"],
            },
            "name",
        )
        deduction_account = tds_acc
        if not deduction_account:
            frappe.throw(_("Please select a Liability/Income Deduction Account for TDS/deductions."), frappe.ValidationError)

    payment_target_type = "Full Outstanding Balance" if abs(gross_amount - balance_due) <= 0.01 else "Custom Partial Amount"
    res = generate_payment_entry_against_po(
        po_name=po.name,
        payment_target_type=payment_target_type,
        amount=gross_amount,
        mode_of_payment=mode_of_payment,
        paid_from=paid_from,
        reference_no=reference_no,
        reference_date=str(payment_date),
        deduction_amount=deduction_amount,
        deduction_reason=deduction_reason or None,
        deduction_account=deduction_account or None,
        user_remarks=(notes or "").strip() or f"Payment against PO {po.ref_number or po.name} (UTR: {reference_no})",
    )
    pe_name = res.get("payment_entry")
    pe = frappe.get_doc("Payment Entry", pe_name)

    prev_flag = getattr(frappe.flags, "auto_submit_from_approved_request", False)
    frappe.flags.auto_submit_from_approved_request = True
    try:
        if pe.meta.has_field("workflow_state"):
            pe.workflow_state = "Completed"
        pe.flags.ignore_permissions = True
        pe.submit()
    finally:
        frappe.flags.auto_submit_from_approved_request = prev_flag

    frappe.db.set_value(
        po.doctype,
        po.name,
        {
            "payment_workflow_status": "Partially Paid",
            "payment_request_details": "",
            "clerk_payment_preparation": "",
            "manager_payment_details": "",
        },
        update_modified=True,
    )
    from sarveksha_erp.payment_tracking.events.payment_entry_events import (
        recalculate_po_payment_status as recalculate_pe_rollup,
    )
    recalculate_pe_rollup(po.name)
    po.add_comment(
        "Comment",
        _("Payment recorded & auto-submitted ({0}): {1} via {2} (UTR: {3} on {4}).").format(
            pe_name,
            fmt_money(paid_net, currency=po.currency or "INR"),
            mode_of_payment,
            reference_no,
            payment_date,
        ),
    )
    po.notify_update()
    return {
        "name": po.name,
        "payment_entry": pe_name,
        "payment_workflow_status": frappe.db.get_value(po.doctype, po.name, "payment_workflow_status"),
    }


@frappe.whitelist()
def revise_approved_po(po_name, reason_for_revision):
    """Revise an Approved PO before any payment is initiated.

    - Only PO Generator (or System Manager / Administrator) can revise.
    - Blocked once any Payment Request or Payment Entry has been initiated.
    - Routes to 'Revised (Yet to be Approved)' for PO Approver only.
    - Reason is stored internally and never printed on the PO.
    """
    _require_role(
        {"PO Generator", "System Manager"},
        "Only a PO Generator can revise an Approved Purchase Order.",
    )
    reason = (reason_for_revision or "").strip()
    if not reason:
        frappe.throw(_("Please enter an internal reason for revision."), frappe.ValidationError)

    old_po = frappe.get_doc("Vendor Purchase Order", po_name)
    if old_po.docstatus != 1 or old_po.workflow_state != "Approved":
        frappe.throw(_("Only an Approved Purchase Order can be revised."), frappe.ValidationError)

    pws = (old_po.get("payment_workflow_status") or "").strip()
    if pws not in ("", "Not Forwarded"):
        frappe.throw(
            _("Cannot revise this PO because payment has already been initiated (status: {0}).").format(pws),
            frappe.ValidationError,
        )

    from sarveksha_erp.payment_tracking.payment_generator import get_po_payment_summary_for_generator
    pay_summary = get_po_payment_summary_for_generator(old_po.name)
    if flt(pay_summary.get("total_paid"), 2) > 0 or flt(pay_summary.get("draft_paid"), 2) > 0:
        frappe.throw(
            _("Cannot revise this PO because a Payment Entry already exists against it."),
            frappe.ValidationError,
        )

    old_po.cancellation_reason = _("Superseded by revision: {0}").format(reason)
    old_po.flags.ignore_permissions = True
    old_po.cancel()

    new_po = frappe.copy_doc(old_po)
    new_po.amended_from = old_po.name
    new_po.cancellation_reason = ""
    new_po.revision = str(frappe.utils.cint(old_po.revision) + 1)
    new_po.reason_for_revision = reason
    new_po.workflow_state = "Draft"
    new_po.payment_workflow_status = "Not Forwarded"
    new_po.payment_request_details = ""
    new_po.clerk_payment_preparation = ""
    new_po.manager_payment_details = ""
    new_po.flags.ignore_permissions = True
    new_po.flags.ignore_mandatory = True
    new_po.insert(ignore_permissions=True, ignore_mandatory=True)
    new_po.db_set("workflow_state", REVISED_PENDING_APPROVAL, update_modified=False)

    new_po.add_comment(
        "Comment",
        _("Revision {0} created from {1} and sent to PO Approver ({2}). Internal reason: {3}").format(
            new_po.revision, old_po.name, REVISED_PENDING_APPROVAL, reason
        ),
    )
    return {"name": new_po.name, "workflow_state": REVISED_PENDING_APPROVAL, "revision": new_po.revision}


@frappe.whitelist()
def get_po_payment_overview(po_name):
    """Unified payment status, schedule, request details & full payment history for Procurement, Accounts & Finance."""
    import json
    from sarveksha_erp.payment_tracking.payment_generator import (
        get_po_payment_summary_for_generator,
        get_saved_clerk_preparation,
    )

    po = frappe.get_doc("Vendor Purchase Order", po_name)
    summary = get_po_payment_summary_for_generator(po.name)
    req = None
    if po.get("payment_request_details"):
        try:
            req = json.loads(po.payment_request_details)
        except Exception:
            req = None
    prep = get_saved_clerk_preparation(po)
    mgr = None
    if po.get("manager_payment_details"):
        try:
            mgr = json.loads(po.manager_payment_details)
        except Exception:
            mgr = None

    link_cols = [c for c in ("vendor_purchase_order", "custom_vendor_purchase_order") if frappe.db.has_column("Payment Entry", c)]
    conds = [f"`{c}` = %(po)s" for c in link_cols]
    conds.append("COALESCE(remarks, '') LIKE %(po_like)s")
    or_cond = " OR ".join(conds)
    payments = []
    rows = frappe.db.sql(
        f"""
        SELECT name, posting_date, reference_no, reference_date, mode_of_payment,
               paid_from, paid_amount, total_taxes_and_charges, docstatus, status
        FROM `tabPayment Entry`
        WHERE docstatus != 2 AND ({or_cond})
        ORDER BY posting_date ASC, creation ASC
        """,
        {"po": po.name, "po_like": f"%{po.name}%"},
        as_dict=True,
    )
    for r in rows:
        ded = abs(flt(r.total_taxes_and_charges, 2)) if flt(r.total_taxes_and_charges) < 0 else 0.0
        gross = flt(r.paid_amount, 2)
        net = flt(gross - ded, 2)
        payments.append(
            {
                "name": r.name,
                "posting_date": str(r.posting_date or ""),
                "reference_no": r.reference_no or "",
                "reference_date": str(r.reference_date or ""),
                "mode_of_payment": r.mode_of_payment or "",
                "paid_from": r.paid_from or "",
                "gross_amount": gross,
                "deduction_amount": ded,
                "net_paid": net,
                "status": "Cleared" if r.docstatus == 1 else "Draft",
            }
        )

    return {
        "currency": summary.get("currency") or po.currency or "INR",
        "grand_total": flt(summary.get("grand_total"), 2),
        "total_paid": flt(summary.get("total_paid"), 2),
        "cleared_paid": flt(summary.get("cleared_paid"), 2),
        "draft_paid": flt(summary.get("draft_paid"), 2),
        "balance_due": flt(summary.get("balance_due"), 2),
        "advance_amount": flt(summary.get("advance_amount"), 2),
        "payment_status": summary.get("payment_status") or "Pending",
        "payment_workflow_status": po.payment_workflow_status or "Not Forwarded",
        "schedule": summary.get("schedule") or [],
        "payment_request": req,
        "clerk_preparation": prep,
        "manager_approval": mgr,
        "payments": payments,
    }


@frappe.whitelist()
def mark_material_received(po_name, tax_invoice_file, tax_invoice_no, tax_invoice_date, remarks=None):
    """Procurement Team uploads Vendor Tax Invoice and marks Material Received after payment is recorded."""
    _require_role(
        {"PO Generator", "PO Verifier", "PO Approver", "Purchase User", "Purchase Manager", "System Manager"},
        "Only Procurement Team users can confirm Material Received.",
    )
    po = _check_post_approval_po(po_name)
    if getattr(po, "material_received", 0):
        frappe.throw(_("Material has already been marked as received for this Purchase Order."), frappe.ValidationError)

    # Payment Verification Gate: ensure at least one payment has been recorded against this PO
    has_recorded_payment = (
        po.payment_status in ("Advance Paid", "Partially Paid", "Fully Paid")
        or po.payment_workflow_status in ("Payment Details Sent to Clerk", "Partially Paid", "Paid")
        or bool(frappe.db.exists("Payment Entry", {"remarks": ["like", f"%{po.name}%"], "docstatus": ["!=", 2]}))
    )
    if not has_recorded_payment:
        frappe.throw(
            _("Material cannot be marked as received before a payment transaction is recorded for this Purchase Order."),
            frappe.ValidationError,
        )

    if not tax_invoice_file or not (tax_invoice_no or "").strip() or not tax_invoice_date:
        frappe.throw(_("Please upload the Vendor Tax Invoice and enter the Invoice Number and Date."), frappe.ValidationError)
    if getdate(tax_invoice_date) > getdate(nowdate()):
        frappe.throw(_("Vendor Tax Invoice date cannot be in the future."), frappe.ValidationError)

    file_name = frappe.db.get_value("File", {"file_url": tax_invoice_file}, "name")
    if not file_name:
        frappe.throw(_("The uploaded Tax Invoice file was not found. Please upload it again."), frappe.ValidationError)
    file_doc = frappe.get_doc("File", file_name)
    if file_doc.attached_to_doctype and (
        file_doc.attached_to_doctype != po.doctype or file_doc.attached_to_name != po.name
    ):
        frappe.throw(_("This file is already attached to another document."), frappe.ValidationError)
    file_doc.attached_to_doctype = po.doctype
    file_doc.attached_to_name = po.name
    file_doc.attached_to_field = "tax_invoice_doc"
    file_doc.save(ignore_permissions=True)

    now_dt = frappe.utils.now_datetime()
    clean_tax_no = tax_invoice_no.strip()
    clean_tax_date = getdate(tax_invoice_date)
    clean_remarks = (remarks or "").strip()

    frappe.db.set_value(
        po.doctype,
        po.name,
        {
            "material_received": 1,
            "material_received_by": frappe.session.user,
            "material_received_on": now_dt,
            "tax_invoice_doc": tax_invoice_file,
            "tax_invoice_no": clean_tax_no,
            "tax_invoice_date": clean_tax_date,
            "material_received_remarks": clean_remarks,
        },
        update_modified=True,
    )

    created_assets = _create_received_assets_for_po(
        po=po,
        received_on=now_dt,
        received_by=frappe.session.user,
        tax_invoice_no=clean_tax_no,
        tax_invoice_date=clean_tax_date,
        tax_invoice_doc=tax_invoice_file,
        remarks=clean_remarks,
    )

    msg = _("Material Received confirmed by {0}. Vendor Tax Invoice {1} (dated {2}) uploaded. {3} asset record(s) created.").format(
        frappe.session.user, clean_tax_no, tax_invoice_date, len(created_assets)
    )
    if clean_remarks:
        msg += f" — {clean_remarks}"
    po.add_comment("Comment", msg)

    from sarveksha_erp.notifications.post_payment_notifications import notify_material_received
    notify_material_received(
        po=po,
        tax_invoice_no=clean_tax_no,
        tax_invoice_date=clean_tax_date,
        remarks=clean_remarks,
        created_assets=created_assets,
    )

    po.notify_update()
    return {"name": po.name, "material_received": 1, "received_assets": created_assets}


def _create_received_assets_for_po(
    po,
    received_on,
    received_by,
    tax_invoice_no,
    tax_invoice_date,
    tax_invoice_doc,
    remarks="",
):
    """Create Received Asset records in Asset Management for each equipment item on the PO."""
    if not frappe.db.table_exists("Received Asset"):
        return []

    created = []
    for item in po.get("items") or []:
        if not item.get("equipment"):
            continue

        equip_meta = frappe.db.get_value(
            "Equipment",
            item.equipment,
            ["category", "model", "warranty_months"],
            as_dict=True,
        ) or {}

        asset_doc = frappe.new_doc("Received Asset")
        asset_doc.company = po.company
        asset_doc.vendor = po.vendor
        asset_doc.vendor_purchase_order = po.name
        asset_doc.po_date = po.po_date
        asset_doc.po_type = po.po_type
        asset_doc.asset_status = "Received"
        asset_doc.received_on = received_on
        asset_doc.received_by = received_by
        asset_doc.delivery_location = po.get("delivery_location")
        asset_doc.warehouse = po.get("warehouse")
        asset_doc.tax_invoice_no = tax_invoice_no
        asset_doc.tax_invoice_date = tax_invoice_date
        asset_doc.tax_invoice_doc = tax_invoice_doc
        asset_doc.equipment = item.equipment
        asset_doc.equipment_name = item.equipment_name or item.equipment
        asset_doc.category = equip_meta.get("category")
        asset_doc.hsn_code = item.get("hsn_code")
        asset_doc.brand = item.get("brand")
        asset_doc.manufacturer = item.get("manufacturer")
        asset_doc.model = equip_meta.get("model")
        asset_doc.unit = item.get("unit") or "Nos"
        asset_doc.quantity = flt(item.get("quantity") or 1)
        asset_doc.currency = po.currency
        asset_doc.rate = flt(item.get("rate") or 0)
        asset_doc.tax_amount = flt(item.get("tax_amount") or 0)
        asset_doc.total_amount = flt(item.get("total_amount") or 0)
        asset_doc.warranty_months = equip_meta.get("warranty_months") or 0
        asset_doc.remarks = remarks
        asset_doc.insert(ignore_permissions=True)
        created.append(asset_doc.name)

    return created


@frappe.whitelist()
def make_purchase_invoice_from_vendor_purchase_order(source_name, target_doc=None):
    _require_finance_user()
    po = frappe.get_doc("Vendor Purchase Order", source_name)
    po.check_permission("read")
    if po.docstatus == 2 or po.workflow_state == "Cancelled":
        frappe.throw(_("Cancelled Purchase Orders cannot be billed."), frappe.ValidationError)
    if po.payment_workflow_status not in (
        "Forwarded for Payment",
        "Forwarded to Accounts Manager",
        "Payment Details Sent to Clerk",
        "Bill Draft",
    ):
        frappe.throw(_("This Purchase Order has not been forwarded for payment."), frappe.ValidationError)

    existing_invoice = frappe.db.get_value(
        "Purchase Invoice",
        {"vendor_purchase_order": po.name, "docstatus": ["!=", 2]},
        "name",
    )
    if existing_invoice:
        return frappe.get_doc("Purchase Invoice", existing_invoice)

    for item in po.items:
        _get_item_code_for_equipment(item)

    def postprocess(source, target):
        po_currency = source.currency or "USD"
        company_currency = frappe.db.get_value("Company", source.company, "default_currency") or po_currency
        if po_currency == company_currency:
            conv_rate = 1.0
        else:
            conv_rate = flt(source.exchange_rate)
            if conv_rate <= 0 or (conv_rate == 1.0 and po_currency != company_currency):
                try:
                    from erpnext.setup.utils import get_exchange_rate
                    conv_rate = flt(get_exchange_rate(po_currency, company_currency)) or 1.0
                except Exception:
                    conv_rate = 1.0

        target.vendor_purchase_order = source.name
        target.bill_no = source.supplier_invoice_no
        target.bill_date = source.supplier_invoice_date
        target.ignore_pricing_rule = 1

        try:
            target.run_method("set_missing_values")
        except Exception:
            pass

        # Enforce exact PO currency everywhere on the Purchase Invoice (no extra/conflicting currencies)
        target.currency = po_currency
        target.conversion_rate = conv_rate
        target.price_list_currency = po_currency
        target.plc_conversion_rate = conv_rate
        if target.buying_price_list:
            pl_cur = frappe.db.get_value("Price List", target.buying_price_list, "currency")
            if pl_cur and pl_cur != po_currency:
                matching_pl = frappe.db.get_value("Price List", {"buying": 1, "enabled": 1, "currency": po_currency}, "name")
                target.buying_price_list = matching_pl or None

        # Ensure credit_to payable account does not conflict with currency
        if target.credit_to:
            acc_cur = frappe.db.get_value("Account", target.credit_to, "account_currency")
            if acc_cur and acc_cur not in (po_currency, company_currency):
                target.credit_to = frappe.db.get_value("Company", source.company, "default_payable_account") or target.credit_to

        for source_item, target_item in zip(source.items, target.items):
            target_item.item_code = _get_item_code_for_equipment(source_item)
            target_item.item_name = source_item.equipment_name or source_item.equipment
            target_item.description = (
                source_item.specification or source_item.equipment_name or source_item.equipment
            )
            target_item.qty = flt(source_item.quantity)
            target_item.rate = flt(source_item.rate)
            target_item.price_list_rate = flt(source_item.rate)
            target_item.uom = source_item.unit if frappe.db.exists("UOM", source_item.unit) else "Nos"
            target_item.stock_uom = (
                frappe.db.get_value("Item", target_item.item_code, "stock_uom") or target_item.uom
            )
            if target_item.uom == target_item.stock_uom:
                target_item.conversion_factor = 1
            else:
                target_item.conversion_factor = frappe.db.get_value(
                    "UOM Conversion Detail",
                    {"parent": target_item.item_code, "uom": target_item.uom},
                    "conversion_factor",
                )
                if not target_item.conversion_factor:
                    frappe.throw(
                        _("Item {0} has no conversion factor for PO unit {1}.").format(
                            target_item.item_code, target_item.uom
                        ),
                        frappe.ValidationError,
                    )
        try:
            target.run_method("calculate_taxes_and_totals")
        except Exception:
            pass

    return get_mapped_doc(
        "Vendor Purchase Order",
        source_name,
        {
            "Vendor Purchase Order": {
                "doctype": "Purchase Invoice",
                "field_map": {
                    "vendor": "supplier",
                    "company": "company",
                    "currency": "currency",
                    "exchange_rate": "conversion_rate",
                },
            },
            "Vendor Purchase Order Item": {
                "doctype": "Purchase Invoice Item",
                "field_map": {
                    "equipment_name": "item_name",
                    "specification": "description",
                    "quantity": "qty",
                    "rate": "rate",
                    "unit": "uom",
                },
            },
        },
        target_doc,
        postprocess,
    )


def validate_vendor_purchase_invoice_reference(doc, method=None):
    if not doc.get("vendor_purchase_order"):
        return

    po = frappe.get_doc("Vendor Purchase Order", doc.vendor_purchase_order)
    if po.docstatus != 1 or po.workflow_state != "Approved" or not po.payment_forwarded_on:
        frappe.throw(
            _("A Purchase Invoice can only reference an approved PO that has been forwarded for payment."),
            frappe.ValidationError,
        )
    if doc.supplier != po.vendor or doc.company != po.company:
        frappe.throw(
            _("The Purchase Invoice supplier and company must match Vendor Purchase Order {0}.").format(po.name),
            frappe.ValidationError,
        )
    if po.currency and doc.currency != po.currency:
        frappe.throw(
            _("Purchase Invoice currency ({0}) must match Vendor Purchase Order {1} currency ({2}).").format(
                doc.currency, po.name, po.currency
            ),
            frappe.ValidationError,
        )
    if doc.buying_price_list:
        pl_cur = frappe.db.get_value("Price List", doc.buying_price_list, "currency")
        if pl_cur and po.currency and pl_cur != po.currency:
            doc.buying_price_list = None
            doc.price_list_currency = po.currency
            doc.plc_conversion_rate = doc.conversion_rate or 1.0


def recalculate_po_payment_status(po_name):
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
    if hasattr(po, "payment_tracking_status") or (hasattr(po, "as_dict") and "payment_tracking_status" in po.as_dict()):
        rollup["payment_tracking_status"] = rollup.get("payment_workflow_status")
    frappe.db.set_value(getattr(po, "doctype", "Vendor Purchase Order"), getattr(po, "name", po_name), rollup, update_modified=True)
    if hasattr(po, "notify_update"):
        po.notify_update()
    elif frappe.db.exists("Vendor Purchase Order", po_name):
        frappe.get_doc("Vendor Purchase Order", po_name).notify_update()


def sync_vendor_purchase_order_payment_status(doc, method=None):
    po_names = set()
    if doc.doctype == "Purchase Invoice" and doc.get("vendor_purchase_order"):
        po_names.add(doc.vendor_purchase_order)
    elif doc.doctype == "Payment Entry":
        from sarveksha_erp.payment_tracking.events.payment_entry_events import get_linked_vendor_purchase_orders
        po_names.update(get_linked_vendor_purchase_orders(doc))

    for po_name in po_names:
        recalculate_po_payment_status(po_name)


def has_permission(doc, ptype="read", user=None):
    """Custom permission check for Vendor Purchase Order."""
    if not user:
        user = frappe.session.user

    user_roles = set(frappe.get_roles(user))

    # Print Permission Guard
    if ptype == "print":
        admin_roles = {"System Manager", "Administrator"}
        if admin_roles.intersection(user_roles):
            return True

        state = (doc.workflow_state if doc else None) or "Draft"
        if state != "Approved":
            return False

        # Only the PO Generator (or administrators) can print.
        # Verifiers and Approvers cannot print.
        allowed_roles = {"PO Generator", "System Manager", "Administrator"}
        if allowed_roles.intersection(user_roles):
            return True
        return False

    # Finance users (without Procurement or Admin roles) can only access Approved POs
    finance_roles = {"Accounts Clerk", "Accounts Manager", "Accounts User"}
    procurement_or_admin = {
        "System Manager",
        "Administrator",
        "PO Generator",
        "PO Verifier",
        "PO Approver",
        "Purchase User",
        "Purchase Manager",
    }
    if finance_roles.intersection(user_roles) and not procurement_or_admin.intersection(user_roles):
        if doc and (doc.workflow_state != "Approved" or doc.docstatus != 1):
            return False

    return True


def get_permission_query_conditions(user=None):
    """Apply automatic filtering to the purchase order list view for Verifiers and Approvers."""
    if not user:
        user = frappe.session.user

    if user == "Administrator":
        return ""

    user_roles = set(frappe.get_roles(user))

    # If user is a PO Approver and not a PO Generator, restrict view
    if "PO Approver" in user_roles and "PO Generator" not in user_roles:
        return "(`tabVendor Purchase Order`.workflow_state in ('Verified (Yet to be approved)', 'Generated (Yet to be Approved)', 'Revised (Yet to be Approved)', 'Approved'))"

    # If user is a PO Verifier and not a PO Generator, restrict view (exclude Internal POs completely)
    if "PO Verifier" in user_roles and "PO Generator" not in user_roles:
        return "(`tabVendor Purchase Order`.workflow_state in ('Generated (Yet to be Verified)', 'Verified (Yet to be approved)', 'Approved') AND COALESCE(`tabVendor Purchase Order`.po_type, '') != 'Internal PO')"

    # Finance users (without Procurement or Admin roles) must see only Approved POs
    finance_roles = {"Accounts Clerk", "Accounts Manager", "Accounts User"}
    procurement_or_admin = {
        "System Manager",
        "PO Generator",
        "PO Verifier",
        "PO Approver",
        "Purchase User",
        "Purchase Manager",
    }
    if finance_roles.intersection(user_roles) and not procurement_or_admin.intersection(user_roles):
        return "(`tabVendor Purchase Order`.workflow_state = 'Approved' AND `tabVendor Purchase Order`.docstatus = 1)"

    return ""



@frappe.whitelist()
def get_company_details(company, po_type=None, vendor=None):
    if not company:
        return {}

    comp_doc = frappe.get_doc("Company", company)

    # Fetch physical address of the Company from linked Address doctype
    address_text = ""
    addr_name = frappe.db.get_value(
        "Dynamic Link",
        {"link_doctype": "Company", "link_name": company, "parenttype": "Address"},
        "parent"
    )
    if addr_name:
        from frappe.contacts.doctype.address.address import get_address_display
        address_text = get_address_display(addr_name)
        if address_text:
            address_text = address_text.replace("<br>", "\n").strip()

    company_pan = comp_doc.get("custom_pan") or comp_doc.get("pan") or ""
    company_tax_id = comp_doc.get("tax_id") or ""
    if not company_pan and company_tax_id and len(company_tax_id) == 15:
        company_pan = company_tax_id[2:12]

    details_arr = []
    if address_text:
        details_arr.append(address_text)
    if comp_doc.get("registration_details"):
        details_arr.append(comp_doc.get("registration_details"))
    if company_tax_id:
        details_arr.append(f"Tax ID / GSTIN: {company_tax_id}")
    if company_pan:
        details_arr.append(f"PAN: {company_pan}")

    company_address = "\n".join([d for d in details_arr if d])

    # Auto-detect letter head
    letter_head = comp_doc.get("default_letter_head")
    if not letter_head:
        company_name = company.lower()
        country = (comp_doc.get("country") or "").lower()
        letter_head = "India (Sarveksha Realty)"
        if "botswana" in company_name or "botswana" in country:
            letter_head = "Botswana (Sarveksha Botswana)"
        elif "baani" in company_name:
            letter_head = "Cameroon (Baani Minerals)"
        elif "plc" in company_name:
            letter_head = "Cameroon (Sarveksha Cameroon PLC)"
        elif "mining" in company_name:
            letter_head = "Cameroon (Sarveksha Mining SARL)"
        elif "cameroon" in company_name or "cameroon" in country:
            letter_head = "Cameroon (Sarveksha Cameroon PLC)"
        elif "bstp" in company_name or "guinea" in country:
            letter_head = "Guinea (Sarveksha BSTP SAS)"
        elif "sl limited" in company_name or "sierra" in country:
            letter_head = "Sierra Leone (Sarveksha SL Limited)"
        elif "india" in country:
            letter_head = "India (Sarveksha Realty)"

    policy_currency = "USD"
    if (po_type or "") != "Internal PO" and VendorPurchaseOrder._is_sri_entity(company):
        vendor_country = ""
        if vendor:
            vendor_country = (frappe.db.get_value("Supplier", vendor, "country") or "").strip()
        policy_currency = "INR" if (not vendor_country or vendor_country.lower() == "india") else "USD"

    return {
        "default_port": comp_doc.get("custom_default_port") or "",
        "currency": policy_currency,
        "company_gstin": company_tax_id,
        "company_pan": company_pan,
        "company_address": company_address,
        "letter_head": letter_head
    }


@frappe.whitelist()
def get_supplier_payment_details(supplier):
    if not supplier:
        return {}

    # PAN lives in different columns per site ("pan" on hosted, absent locally); only
    # select columns that exist so a missing one doesn't break vendor selection.
    pan_field = next((f for f in ("pan", "custom_pan") if frappe.db.has_column("Supplier", f)), None)
    fields = ["tax_id", "custom_bank_name", "custom_account_number", "custom_ifsc", "payment_terms", "country"]
    if pan_field:
        fields.append(pan_field)

    db_vals = frappe.db.get_value("Supplier", supplier, fields, as_dict=True)
    if not db_vals:
        return {}

    tax_id = db_vals.tax_id
    pan = db_vals.get(pan_field) if pan_field else None
    custom_bank_name = db_vals.custom_bank_name
    custom_account_number = db_vals.custom_account_number
    custom_ifsc = db_vals.custom_ifsc
    payment_terms = db_vals.payment_terms
    sup_country = db_vals.country

    vendor_address_display = ""
    vendor_address_name = frappe.db.get_value(
        "Dynamic Link",
        {"link_doctype": "Supplier", "link_name": supplier, "parenttype": "Address"},
        "parent"
    )
    if vendor_address_name and frappe.db.exists("Address", vendor_address_name):
        addr = frappe.get_doc("Address", vendor_address_name)
        parts = []
        if addr.address_line1: parts.append(addr.address_line1)
        if addr.address_line2: parts.append(addr.address_line2)
        city_pin = []
        if addr.city: city_pin.append(addr.city)
        if addr.pincode: city_pin.append(f"- {addr.pincode}")
        if city_pin: parts.append(" ".join(city_pin))
        if addr.state: parts.append(addr.state)
        if addr.country: parts.append(addr.country)
        vendor_address_display = ", ".join(parts)

    details = {
        "tax_id": tax_id or "",
        "pan": pan or "",
        "custom_pan": pan or "",
        "custom_bank_name": custom_bank_name or "",
        "custom_account_number": custom_account_number or "",
        "custom_ifsc": custom_ifsc or "",
        "country": sup_country or "",
        "vendor_address": vendor_address_display,
        "payment_terms_template": payment_terms or "",
        "payment_terms_description": "",
        "advance_percentage": 0.0
    }

    if payment_terms:
        # Fetch payment terms from the template
        terms = frappe.get_all("Payment Terms Template Detail",
                               filters={"parent": payment_terms},
                               fields=["description", "invoice_portion", "payment_term", "credit_days"])
        lines = []
        advance_pct = 0.0
        for t in terms:
            portion = f"{flt(t.invoice_portion, 2)}%"
            desc = t.description or t.payment_term or ""
            lines.append(f"{portion}: {desc}")

            # Count towards advance percentage if name/description contains "advance" or credit days is 0
            name_lower = (t.payment_term or "").lower()
            desc_lower = desc.lower()
            if "advance" in name_lower or "advance" in desc_lower or t.credit_days == 0:
                advance_pct += flt(t.invoice_portion)

        details["payment_terms_description"] = "\n".join(lines)
        details["advance_percentage"] = advance_pct

    return details


@frappe.whitelist()
def get_workflow_activity_history(docname):
    """Fetch complete audit trail including which user made what changes at each stage."""
    if not docname:
        return []

    try:
        doc = frappe.get_doc("Vendor Purchase Order", docname)
    except Exception:
        return []
    doc.check_permission("read")

    import json

    # Human-readable field labels
    vpo_meta = frappe.get_meta("Vendor Purchase Order")
    field_labels = {df.fieldname: df.label for df in vpo_meta.fields if df.label}
    item_meta = frappe.get_meta("Vendor Purchase Order Item")
    item_field_labels = {df.fieldname: df.label for df in item_meta.fields if df.label}

    ignore_fields = {
        "modified", "modified_by", "__unsaved", "docstatus", "idx",
        "naming_series", "workflow_history_html", "sec_workflow_history",
        "sec_cumulative_breakdown", "cumulative_breakdown_html"
    }

    # User full name helper
    user_cache = {}
    def get_user_display(user_id):
        if not user_id:
            return "System", ""
        if user_id in user_cache:
            return user_cache[user_id]
        info = frappe.db.get_value("User", user_id, ["first_name", "last_name"], as_dict=True)
        name = f"{info.first_name} {info.last_name or ''}".strip() if info else user_id
        user_cache[user_id] = (name, user_id)
        return name, user_id

    def fmt_val(v):
        if v is None or v == "":
            return "—"
        s = str(v).strip()
        if "<" in s and ">" in s:
            s = frappe.utils.strip_html(s).strip()
        if len(s) > 80:
            return s[:77] + "..."
        return s or "—"

    # Query all versions for this document
    versions = frappe.get_all(
        "Version",
        filters={"ref_doctype": "Vendor Purchase Order", "docname": docname},
        fields=["name", "owner", "creation", "data"],
        order_by="creation asc"
    )

    # Query all workflow & manual comments
    comments = frappe.get_all(
        "Comment",
        filters={
            "reference_doctype": "Vendor Purchase Order",
            "reference_name": docname,
            "comment_type": ["in", ["Workflow", "Comment"]]
        },
        fields=["name", "owner", "comment_type", "content", "creation"],
        order_by="creation asc"
    )

    history = []
    
    # 1. Event #1: Initial Document Creation
    prep_user = doc.prepared_by or doc.owner or "Administrator"
    u_name, u_email = get_user_display(prep_user)
    history.append({
        "datetime": frappe.utils.format_datetime(doc.creation, "yyyy-MM-dd HH:mm:ss"),
        "timestamp": frappe.utils.get_datetime(doc.creation),
        "user": u_name,
        "email": u_email,
        "state": "Draft",
        "action": "Created PO (Draft)",
        "changes": [{"field": "Order", "old": "—", "new": "Initial draft created", "text": "Initial Purchase Order draft created"}],
        "remarks": doc.remarks or ""
    })

    running_state = "Draft"

    # 2. Process Version records
    for v in versions:
        try:
            vdata = json.loads(v.data) if isinstance(v.data, str) else (v.data or {})
        except Exception:
            vdata = {}

        v_changes = []
        state_transition = None
        remarks = ""

        # Field changes
        for chg in vdata.get("changed", []):
            if not isinstance(chg, list) or len(chg) < 3:
                continue
            fname, old_v, new_v = chg[0], chg[1], chg[2]
            if fname in ignore_fields or old_v == new_v:
                continue

            if fname == "workflow_state":
                state_transition = (old_v, new_v)
                continue

            if fname in ["verifier_comments", "approver_comments", "remarks"] and new_v:
                remarks = fmt_val(new_v)

            flabel = field_labels.get(fname, fname.replace("_", " ").title())
            old_str = fmt_val(old_v)
            new_str = fmt_val(new_v)
            v_changes.append({
                "field": flabel,
                "old": old_str,
                "new": new_str,
                "text": f"{flabel}: {old_str} → {new_str}"
            })

        # Child table row changes
        for rchg in vdata.get("row_changed", []):
            if not isinstance(rchg, list) or len(rchg) < 4:
                continue
            tname, row_idx, row_name, field_changes = rchg[0], rchg[1], rchg[2], rchg[3]
            tlabel = field_labels.get(tname, tname.title())
            for fc in field_changes:
                if not isinstance(fc, list) or len(fc) < 3:
                    continue
                rfname, rold, rnew = fc[0], fc[1], fc[2]
                if rfname in ignore_fields or rold == rnew:
                    continue
                rlabel = item_field_labels.get(rfname, rfname.replace("_", " ").title())
                rold_str = fmt_val(rold)
                rnew_str = fmt_val(rnew)
                v_changes.append({
                    "field": f"{tlabel} #{row_idx} - {rlabel}",
                    "old": rold_str,
                    "new": rnew_str,
                    "text": f"{tlabel} #{row_idx} ({rlabel}): {rold_str} → {rnew_str}"
                })

        # Added child rows
        for a_row in vdata.get("added", []):
            if not isinstance(a_row, list) or len(a_row) < 2:
                continue
            tname, rdict = a_row[0], a_row[1]
            tlabel = field_labels.get(tname, tname.title())
            if tname == "items":
                item_name = rdict.get("equipment_name") or rdict.get("equipment") or "Item"
                qty = rdict.get("quantity", 1)
                rate = rdict.get("rate", 0)
                desc = f"Added Item: {item_name} (Qty: {qty}, Rate: {rate})"
            elif tname == "quotations":
                supp = rdict.get("supplier") or "Vendor"
                amt = rdict.get("quotation_amount") or 0
                desc = f"Added Quotation: {supp} (Amount: {amt})"
            elif tname == "standard_terms":
                desc = f"Added Term: {rdict.get('standard_term', 'Term')}"
            else:
                desc = f"Added row in {tlabel}"
            v_changes.append({
                "field": tlabel,
                "old": "—",
                "new": desc,
                "text": desc
            })

        # Removed child rows
        for r_row in vdata.get("removed", []):
            if not isinstance(r_row, list) or len(r_row) < 2:
                continue
            tname, rdict = r_row[0], r_row[1]
            tlabel = field_labels.get(tname, tname.title())
            if tname == "items":
                item_name = rdict.get("equipment_name") or rdict.get("equipment") or "Item"
                desc = f"Removed Item: {item_name}"
            elif tname == "quotations":
                desc = f"Removed Quotation: {rdict.get('supplier', 'Vendor')}"
            elif tname == "standard_terms":
                desc = f"Removed Term: {rdict.get('standard_term', 'Term')}"
            else:
                desc = f"Removed row in {tlabel}"
            v_changes.append({
                "field": tlabel,
                "old": desc,
                "new": "—",
                "text": desc
            })

        # Action & State resolution
        if state_transition:
            old_s, new_s = state_transition
            running_state = new_s
            if new_s == "Generated (Yet to be Verified)":
                action = "Generated PO (Forwarded for Verification)"
            elif new_s == "Verified (Yet to be approved)":
                action = "Verified PO (Forwarded for Approval)"
            elif new_s == INTERNAL_PENDING_APPROVAL:
                action = "Generated Internal PO (Forwarded for Approval)"
            elif new_s == "Approved":
                action = "Approved PO"
            elif "Draft" in new_s:
                action = "Returned to Generator"
                returned_by_approver = old_s == INTERNAL_PENDING_APPROVAL
                # Keep a separate name: `comments` holds the Comment records used below.
                send_back_comment = doc.approver_comments if returned_by_approver else doc.verifier_comments
                if not remarks and send_back_comment:
                    remarks = fmt_val(send_back_comment)
            elif "Cancel" in new_s:
                action = "Cancelled PO"
            else:
                action = f"Stage changed to {new_s}"
        else:
            action = "Updated PO Details"

        vu_name, vu_email = get_user_display(v.owner)
        
        # If no changes and no state transition, skip noise version
        if not v_changes and not state_transition:
            continue

        history.append({
            "datetime": frappe.utils.format_datetime(v.creation, "yyyy-MM-dd HH:mm:ss"),
            "timestamp": frappe.utils.get_datetime(v.creation),
            "user": vu_name,
            "email": vu_email,
            "state": running_state,
            "action": action,
            "changes": v_changes if v_changes else [{"field": "Workflow", "old": "—", "new": action, "text": action}],
            "remarks": remarks
        })

    # 3. Associate standalone comments
    for c in comments:
        c_time = frappe.utils.get_datetime(c.creation)
        c_user = c.owner
        c_content = frappe.utils.strip_html(c.content or "").strip()
        if not c_content:
            continue

        matched = False
        for h in history:
            if abs((h["timestamp"] - c_time).total_seconds()) <= 5 and h["email"] == c_user:
                if not h["remarks"] and c.comment_type != "Workflow":
                    h["remarks"] = c_content
                matched = True
                break

        if not matched and c.comment_type != "Workflow":
            cu_name, cu_email = get_user_display(c_user)
            history.append({
                "datetime": frappe.utils.format_datetime(c.creation, "yyyy-MM-dd HH:mm:ss"),
                "timestamp": c_time,
                "user": cu_name,
                "email": cu_email,
                "state": running_state,
                "action": "Manual Comment",
                "changes": [],
                "remarks": c_content
            })

    # Sort all history by timestamp
    history.sort(key=lambda x: x["timestamp"])

    # Assign sequential numbers and clean internal timestamp
    for idx, h in enumerate(history, 1):
        h["no"] = idx
        h.pop("timestamp", None)

    return history


@frappe.whitelist()
def get_po_generated_amount_summary(from_date=None, to_date=None, company=None, vendor=None, status=None, po_type=None, year=None, month=None):
    """
    Generate summary of PO generated amounts for the selected period, year, or month.
    Supports:
      - Yearwise filtering (e.g. year=2026)
      - Monthwise filtering (e.g. year=2026, month=11 or month='November')
      - Custom date range (from_date, to_date)
    Returns aggregated metrics:
      - Total PO count, total generated amount
      - Currency breakdown with formatted totals
      - Monthly breakdown (by_month) with counts and totals
      - Status breakdown (counts, amounts, percentage)
      - Vendor breakdown
      - Company breakdown
      - Available years list
      - Detailed PO records list
    """
    import calendar
    from frappe.utils import flt, fmt_money, getdate, nowdate

    if year:
        try:
            year = int(year)
        except (ValueError, TypeError):
            year = getdate(nowdate()).year

        if month:
            month_num = None
            if isinstance(month, int) or (isinstance(month, str) and month.isdigit()):
                month_num = int(month)
            elif isinstance(month, str) and month.strip():
                m_str = month.strip().lower()
                for m_idx in range(1, 13):
                    if calendar.month_name[m_idx].lower().startswith(m_str) or calendar.month_abbr[m_idx].lower().startswith(m_str):
                        month_num = m_idx
                        break

            if month_num and 1 <= month_num <= 12:
                last_day = calendar.monthrange(year, month_num)[1]
                from_date = f"{year:04d}-{month_num:02d}-01"
                to_date = f"{year:04d}-{month_num:02d}-{last_day:02d}"
            else:
                from_date = f"{year:04d}-01-01"
                to_date = f"{year:04d}-12-31"
        else:
            from_date = f"{year:04d}-01-01"
            to_date = f"{year:04d}-12-31"
    else:
        if not to_date:
            to_date = nowdate()
        if not from_date:
            today = getdate(to_date)
            from_date = today.replace(day=1).strftime("%Y-%m-%d")

    from_date_str = str(getdate(from_date))
    to_date_str = str(getdate(to_date))

    if from_date_str > to_date_str:
        frappe.throw(_("From Date ({0}) cannot be greater than To Date ({1}).").format(from_date_str, to_date_str))

    conditions = ["COALESCE(po_date, DATE(creation)) BETWEEN %(from_date)s AND %(to_date)s", "docstatus != 2"]
    values = {"from_date": from_date_str, "to_date": to_date_str}

    if company:
        conditions.append("company = %(company)s")
        values["company"] = company
    if vendor:
        conditions.append("vendor = %(vendor)s")
        values["vendor"] = vendor
    if status:
        conditions.append("status = %(status)s")
        values["status"] = status
    if po_type:
        conditions.append("po_type = %(po_type)s")
        values["po_type"] = po_type

    where_clause = " AND ".join(conditions)

    po_records = frappe.db.sql(
        f"""
        SELECT
            name,
            po_date,
            DATE(creation) as creation_date,
            company,
            vendor,
            po_type,
            status,
            workflow_state,
            currency,
            COALESCE(grand_total, 0.0) as grand_total,
            COALESCE(taxable_value, 0.0) as taxable_value,
            COALESCE(tax_amount, 0.0) as tax_amount,
            COALESCE(advance_amount, 0.0) as advance_amount,
            COALESCE(billed_amount, 0.0) as billed_amount,
            COALESCE(outstanding_amount, 0.0) as outstanding_amount
        FROM `tabVendor Purchase Order`
        WHERE {where_clause}
        ORDER BY COALESCE(po_date, DATE(creation)) DESC, creation DESC
        """,
        values,
        as_dict=True,
    )

    total_pos = len(po_records)
    total_amount = sum(flt(r.grand_total) for r in po_records)

    by_currency = {}
    for r in po_records:
        curr = r.currency or "INR"
        if curr not in by_currency:
            by_currency[curr] = {
                "currency": curr,
                "count": 0,
                "total_amount": 0.0,
                "taxable_value": 0.0,
                "tax_amount": 0.0,
            }
        by_currency[curr]["count"] += 1
        by_currency[curr]["total_amount"] += flt(r.grand_total, 2)
        by_currency[curr]["taxable_value"] += flt(r.taxable_value, 2)
        by_currency[curr]["tax_amount"] += flt(r.tax_amount, 2)

    for curr, data in by_currency.items():
        data["total_amount"] = flt(data["total_amount"], 2)
        data["taxable_value"] = flt(data["taxable_value"], 2)
        data["tax_amount"] = flt(data["tax_amount"], 2)
        data["formatted_total"] = fmt_money(data["total_amount"], currency=curr)

    # Monthly breakdown (Jan - Dec)
    month_abbrs = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    month_map = {}
    for r in po_records:
        dt = getdate(r.po_date) if r.po_date else getdate(r.creation_date)
        if dt:
            m_key = f"{dt.year:04d}-{dt.month:02d}"
            if m_key not in month_map:
                month_map[m_key] = {
                    "key": m_key,
                    "year": dt.year,
                    "month": dt.month,
                    "month_name": month_abbrs[dt.month],
                    "label": f"{month_abbrs[dt.month]} {dt.year}",
                    "count": 0,
                    "total_amount": 0.0,
                    "taxable_value": 0.0,
                }
            month_map[m_key]["count"] += 1
            month_map[m_key]["total_amount"] += flt(r.grand_total, 2)
            month_map[m_key]["taxable_value"] += flt(r.taxable_value, 2)

    by_month = sorted(month_map.values(), key=lambda x: x["key"])
    for m in by_month:
        m["total_amount"] = flt(m["total_amount"], 2)
        m["taxable_value"] = flt(m["taxable_value"], 2)
        m["percentage"] = flt((m["total_amount"] / total_amount * 100.0), 2) if total_amount > 0 else 0.0

    status_map = {}
    for r in po_records:
        st = r.status or "Draft"
        if st not in status_map:
            status_map[st] = {"status": st, "count": 0, "total_amount": 0.0}
        status_map[st]["count"] += 1
        status_map[st]["total_amount"] += flt(r.grand_total, 2)

    by_status = []
    for st, sdata in status_map.items():
        sdata["total_amount"] = flt(sdata["total_amount"], 2)
        sdata["percentage"] = flt((sdata["total_amount"] / total_amount * 100.0), 2) if total_amount > 0 else 0.0
        by_status.append(sdata)
    by_status.sort(key=lambda x: x["total_amount"], reverse=True)

    vendor_map = {}
    for r in po_records:
        v = r.vendor or "Unspecified"
        if v not in vendor_map:
            vendor_map[v] = {"vendor": v, "count": 0, "total_amount": 0.0, "currency": r.currency or "INR"}
        vendor_map[v]["count"] += 1
        vendor_map[v]["total_amount"] += flt(r.grand_total, 2)

    by_vendor = list(vendor_map.values())
    for v in by_vendor:
        v["total_amount"] = flt(v["total_amount"], 2)
    by_vendor.sort(key=lambda x: x["total_amount"], reverse=True)

    comp_map = {}
    for r in po_records:
        c = r.company or "Unspecified"
        if c not in comp_map:
            comp_map[c] = {"company": c, "count": 0, "total_amount": 0.0}
        comp_map[c]["count"] += 1
        comp_map[c]["total_amount"] += flt(r.grand_total, 2)

    by_company = list(comp_map.values())
    for c in by_company:
        c["total_amount"] = flt(c["total_amount"], 2)
    by_company.sort(key=lambda x: x["total_amount"], reverse=True)

    # Dynamic available years from database
    years_data = frappe.db.sql(
        "SELECT DISTINCT YEAR(COALESCE(po_date, creation)) as yr FROM `tabVendor Purchase Order` WHERE docstatus != 2 ORDER BY yr DESC",
        as_dict=True
    )
    available_years = [int(y.yr) for y in years_data if y.yr]
    current_year = getdate(nowdate()).year
    if current_year not in available_years:
        available_years.insert(0, current_year)

    return {
        "period": {"from_date": from_date_str, "to_date": to_date_str},
        "query_params": {"year": year, "month": month},
        "available_years": available_years,
        "filters": {"company": company, "vendor": vendor, "status": status, "po_type": po_type},
        "total_pos": total_pos,
        "total_amount": flt(total_amount, 2),
        "by_currency": by_currency,
        "by_month": by_month,
        "by_status": by_status,
        "by_vendor": by_vendor,
        "by_company": by_company,
        "pos": po_records,
    }
