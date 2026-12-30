# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Unique vendor number mapped to PAN / GSTIN (meeting item #4).

Every vendor gets an auto-generated Vendor Code (``custom_vendor_code``). The code belongs
to the vendor's PAN: a second Supplier record created for the same PAN (or a GSTIN that
contains it), even under a different name, gets the same code and a duplicate warning.
That PAN grouping is what the FY TDS engine uses to share one threshold per vendor.
"""

import frappe
from frappe import _
from frappe.model.naming import make_autoname
from frappe.utils import cint, get_link_to_form

from sarveksha_erp.payment_tracking.tds_engine import (
    _supplier_pan_field,
    find_suppliers_by_identity,
    normalize_gstin,
    normalize_pan,
    pan_from_gstin,
)

VENDOR_CODE_FIELD = "custom_vendor_code"
VENDOR_CODE_SERIES = "VEN-.#####"


def _has_code_field():
    return frappe.get_meta("Supplier").has_field(VENDOR_CODE_FIELD)


def _doc_identity(doc, pan_field):
    gstin = normalize_gstin(doc.get("tax_id"))
    pan = normalize_pan(doc.get(pan_field)) if pan_field else ""
    return pan or pan_from_gstin(gstin), gstin


def _existing_code_for(pan, gstin, exclude):
    """Vendor code already used by another Supplier with the same PAN / GSTIN."""
    for name in find_suppliers_by_identity(pan, gstin, exclude=exclude):
        code = frappe.db.get_value("Supplier", name, VENDOR_CODE_FIELD)
        if code:
            return code, name
    return None, None


def _code_owners(code, exclude):
    return frappe.get_all(
        "Supplier",
        filters={VENDOR_CODE_FIELD: code, "name": ["!=", exclude or ""]},
        pluck="name",
    )


def _new_vendor_code(exclude=None):
    for _attempt in range(50):
        code = make_autoname(VENDOR_CODE_SERIES, "Supplier")
        if not _code_owners(code, exclude):
            return code
    frappe.throw(_("Could not generate a unique Vendor Code. Please try again."))


def assign_vendor_code(doc, pan=None, gstin=None):
    """Return the vendor code ``doc`` should carry: its PAN group's code, or a new one."""
    code, _owner = _existing_code_for(pan, gstin, exclude=doc.name)
    return code or _new_vendor_code(exclude=doc.name)


def validate_supplier_identity(doc, method=None):
    """Supplier validate: normalise PAN, keep it in step with GSTIN, assign the vendor code."""
    pan_field = _supplier_pan_field()

    # PAN: upper-case and well formed; fill it from the GSTIN when missing.
    if pan_field:
        raw_pan = (doc.get(pan_field) or "").strip()
        if raw_pan:
            pan = normalize_pan(raw_pan)
            if not pan:
                frappe.throw(
                    _("PAN {0} is not valid. A PAN has 10 characters: 5 letters, 4 digits, 1 letter (e.g. ABCDE1234F).").format(
                        frappe.bold(raw_pan)
                    ),
                    title=_("Invalid PAN"),
                )
            doc.set(pan_field, pan)
        elif pan_from_gstin(doc.get("tax_id")):
            doc.set(pan_field, pan_from_gstin(doc.get("tax_id")))

    pan, gstin = _doc_identity(doc, pan_field)
    gst_pan = pan_from_gstin(gstin)
    if pan and gst_pan and pan != gst_pan:
        frappe.msgprint(
            _("PAN {0} does not match the PAN inside GSTIN {1} ({2}). Please check both.").format(pan, gstin, gst_pan),
            indicator="orange",
            alert=True,
        )

    # Same PAN / GSTIN already on another Supplier: warn (names may differ).
    duplicates = find_suppliers_by_identity(pan, gstin, exclude=doc.name)
    if duplicates:
        frappe.msgprint(
            _("This vendor already exists with the same PAN/GSTIN as {0}. They share one Vendor Code and one FY TDS threshold.").format(
                ", ".join(get_link_to_form("Supplier", d) for d in duplicates[:5])
            ),
            title=_("Possible duplicate vendor"),
            indicator="orange",
        )

    if cint(doc.get("custom_tds_applicable")) and not pan:
        frappe.msgprint(
            _("TDS is applicable but this vendor has no PAN. Enter the PAN (or a GSTIN) so TDS can be tracked against the vendor's FY threshold."),
            title=_("PAN required for TDS"),
            indicator="orange",
        )

    if not _has_code_field():
        return

    group_code, group_owner = _existing_code_for(pan, gstin, exclude=doc.name)
    current = (doc.get(VENDOR_CODE_FIELD) or "").strip()

    if not current:
        doc.set(VENDOR_CODE_FIELD, group_code or _new_vendor_code(exclude=doc.name))
        return

    if group_code and current != group_code:
        # Joined an existing PAN group: take that vendor's code.
        doc.set(VENDOR_CODE_FIELD, group_code)
        return

    # The code must not belong to a different vendor (different PAN, or no PAN at all).
    for owner in _code_owners(current, exclude=doc.name):
        owner_pan = _owner_pan(owner, pan_field)
        if not pan or not owner_pan or owner_pan != pan:
            frappe.throw(
                _("Vendor Code {0} is already used by {1}, which has a different PAN.").format(
                    frappe.bold(current), get_link_to_form("Supplier", owner)
                ),
                title=_("Duplicate Vendor Code"),
            )


def _owner_pan(supplier, pan_field):
    fields = ["tax_id"] + ([pan_field] if pan_field else [])
    row = frappe.db.get_value("Supplier", supplier, fields, as_dict=True) or {}
    return (normalize_pan(row.get(pan_field)) if pan_field else "") or pan_from_gstin(row.get("tax_id"))


def backfill_vendor_codes():
    """Give every Supplier without a code its PAN group's code (oldest supplier first)."""
    if not _has_code_field():
        return 0
    pan_field = _supplier_pan_field()
    fields = ["name", "tax_id", VENDOR_CODE_FIELD] + ([pan_field] if pan_field else [])
    count = 0
    for row in frappe.get_all("Supplier", fields=fields, order_by="creation asc"):
        if (row.get(VENDOR_CODE_FIELD) or "").strip():
            continue
        gstin = normalize_gstin(row.get("tax_id"))
        pan = (normalize_pan(row.get(pan_field)) if pan_field else "") or pan_from_gstin(gstin)
        code, _owner = _existing_code_for(pan, gstin, exclude=row.name)
        frappe.db.set_value(
            "Supplier", row.name, VENDOR_CODE_FIELD, code or _new_vendor_code(exclude=row.name), update_modified=False
        )
        count += 1
    return count
