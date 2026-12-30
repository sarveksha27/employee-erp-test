# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Vendor-specific Financial Year TDS engine.

Rules (meeting item #4):
- TDS is calculated on the PO's *base value* (taxable value before GST), never the gross total.
- Each vendor's base values are summed across the Financial Year (1 April - 31 March).
- The TDS rate applies only to the part of the FY cumulative base above the vendor's annual
  threshold (Supplier ``custom_tds_threshold``). Example with a 1,00,000 threshold:
  59,000 (PO 1, below threshold) + 50,000 (PO 2) = 1,09,000 -> PO 2 is taxed on 9,000;
  a following 40,000 PO is fully taxable.
- POs are taken in a fixed order (PO date, then creation), so every base amount is counted
  against the threshold exactly once and nothing is taxed twice.
- The running total starts again at zero every Financial Year.
- A vendor is identified by PAN (or the PAN inside the GSTIN), so the same vendor entered
  under two Supplier names still shares one threshold.

``calculate_vendor_fy_tds`` is the entry point used by the payment workflow.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

FY_START_MONTH = 4  # April

PAN_PATTERN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")

# PO workflow states that never count towards the FY total.
EXCLUDED_PO_STATES = ("Cancelled", "Rejected", "Rejected by Verifier", "Rejected by Approver")


# ---------------------------------------------------------------------------
# Financial Year
# ---------------------------------------------------------------------------


def get_financial_year_bounds(date=None):
    """Return (start_date, end_date, label) of the 1 April - 31 March FY containing ``date``."""
    d = getdate(date or nowdate())
    start_year = d.year if d.month >= FY_START_MONTH else d.year - 1
    start = getdate(f"{start_year}-04-01")
    end = getdate(f"{start_year + 1}-03-31")
    return start, end, f"FY {start_year}-{str(start_year + 1)[-2:]}"


# ---------------------------------------------------------------------------
# Vendor identity (PAN / GSTIN)
# ---------------------------------------------------------------------------


def normalize_pan(value):
    """Upper-case, strip spaces; return the PAN if it is well formed, else ""."""
    value = re.sub(r"\s+", "", (value or "")).upper()
    return value if PAN_PATTERN.match(value) else ""


def normalize_gstin(value):
    value = re.sub(r"\s+", "", (value or "")).upper()
    return value if GSTIN_PATTERN.match(value) else ""


def pan_from_gstin(gstin):
    """Characters 3-12 of a GSTIN are the holder's PAN."""
    gstin = normalize_gstin(gstin)
    return gstin[2:12] if gstin else ""


def _supplier_pan_field():
    meta = frappe.get_meta("Supplier")
    for fieldname in ("custom_pan", "pan"):
        if meta.has_field(fieldname):
            return fieldname
    return None


def get_supplier_identity(supplier):
    """PAN and GSTIN of a Supplier. PAN falls back to the PAN embedded in the GSTIN."""
    if not supplier:
        return {"supplier": None, "pan": "", "gstin": "", "pan_source": None}
    pan_field = _supplier_pan_field()
    fields = ["name", "tax_id"] + ([pan_field] if pan_field else [])
    row = frappe.db.get_value("Supplier", supplier, fields, as_dict=True) or {}
    gstin = normalize_gstin(row.get("tax_id"))
    pan = normalize_pan(row.get(pan_field)) if pan_field else ""
    source = "pan" if pan else None
    if not pan and gstin:
        pan, source = pan_from_gstin(gstin), "gstin"
    return {"supplier": supplier, "pan": pan, "gstin": gstin, "pan_source": source}


def find_suppliers_by_identity(pan=None, gstin=None, exclude=None):
    """Suppliers whose PAN, GSTIN, or GSTIN-embedded PAN matches. Names may differ."""
    pan = normalize_pan(pan) or pan_from_gstin(gstin)
    gstin = normalize_gstin(gstin)
    if not pan and not gstin:
        return []

    pan_field = _supplier_pan_field()
    conditions, values = [], {}
    if gstin:
        conditions.append("UPPER(REPLACE(IFNULL(tax_id, ''), ' ', '')) = %(gstin)s")
        values["gstin"] = gstin
    if pan:
        # Characters 3-12 of a GSTIN hold the PAN.
        conditions.append("SUBSTRING(UPPER(REPLACE(IFNULL(tax_id, ''), ' ', '')), 3, 10) = %(pan)s")
        if pan_field:
            conditions.append(f"UPPER(REPLACE(IFNULL(`{pan_field}`, ''), ' ', '')) = %(pan)s")
        values["pan"] = pan

    names = frappe.db.sql_list(
        f"SELECT name FROM `tabSupplier` WHERE ({' OR '.join(conditions)}) ORDER BY creation",
        values,
    )
    return [n for n in names if n != exclude]


def get_linked_suppliers(supplier):
    """The supplier plus every other Supplier record sharing its PAN / GSTIN."""
    identity = get_supplier_identity(supplier)
    linked = find_suppliers_by_identity(identity["pan"], identity["gstin"])
    if supplier not in linked:
        linked.insert(0, supplier)
    return linked, identity


@frappe.whitelist()
def resolve_vendor(pan=None, gstin=None):
    """Look up existing vendors by PAN or GSTIN, even if the vendor name was typed differently."""
    frappe.has_permission("Supplier", "read", throw=True)
    names = find_suppliers_by_identity(pan, gstin)
    if not names:
        return []
    code_field = "custom_vendor_code" if frappe.get_meta("Supplier").has_field("custom_vendor_code") else None
    fields = ["name", "supplier_name", "tax_id", "disabled"] + ([code_field] if code_field else [])
    return frappe.get_all("Supplier", filters={"name": ["in", names]}, fields=fields, order_by="creation asc")


# ---------------------------------------------------------------------------
# Supplier TDS settings and PO base value
# ---------------------------------------------------------------------------


def get_supplier_tds_settings(supplier):
    meta = frappe.get_meta("Supplier")
    fields = [f for f in ("custom_tds_applicable", "custom_tds_percentage", "custom_tds_threshold") if meta.has_field(f)]
    vals = (frappe.db.get_value("Supplier", supplier, fields, as_dict=True) if supplier and fields else None) or {}
    applicable = cint(vals.get("custom_tds_applicable"))
    return {
        "applicable": applicable,
        "rate": flt(vals.get("custom_tds_percentage")) if applicable else 0.0,
        "threshold": flt(vals.get("custom_tds_threshold")) if applicable else 0.0,
    }


def get_po_base_value(po):
    """Taxable value before GST. ``po`` is a doc or dict with the PO totals."""
    base = flt(po.get("taxable_value"), 2)
    if base > 0:
        return base
    grand_total, tax = flt(po.get("grand_total"), 2), flt(po.get("tax_amount"), 2)
    if grand_total > 0 and tax > 0:
        return flt(grand_total - tax, 2)
    return flt(po.get("cumulative_items_total"), 2) or grand_total


def split_taxable(prior_base, base_value, threshold):
    """Split ``base_value`` into (taxable, exempt) given the FY base already counted.

    Only the part of the cumulative base above ``threshold`` is taxable. A threshold of 0
    means there is no exemption, so the whole base is taxable.
    """
    prior_base, base_value, threshold = flt(prior_base, 2), max(flt(base_value, 2), 0.0), max(flt(threshold, 2), 0.0)
    already_over = max(prior_base - threshold, 0.0)
    now_over = max(prior_base + base_value - threshold, 0.0)
    taxable = flt(now_over - already_over, 2)
    return taxable, flt(base_value - taxable, 2)


def _po_sort_key(row):
    return (getdate(row.get("po_date") or row.get("creation")), str(row.get("creation") or ""), row.get("name") or "")


def get_vendor_fy_pos(suppliers, fy_start, fy_end, company=None, include_po=None):
    """Approved POs of these suppliers dated inside the FY, in threshold order.

    ``include_po`` is also returned (if dated in the FY) even when not yet approved, so the
    PO being prepared can be placed in the sequence.
    """
    if not suppliers:
        return []
    values = {"suppliers": tuple(suppliers), "fy_start": fy_start, "fy_end": fy_end, "excluded": EXCLUDED_PO_STATES}
    status_cond = "(po.docstatus = 1 AND IFNULL(po.workflow_state, '') NOT IN %(excluded)s)"
    if include_po:
        status_cond = f"({status_cond} OR po.name = %(include_po)s)"
        values["include_po"] = include_po
    company_cond = ""
    if company:
        company_cond = "AND po.company = %(company)s"
        values["company"] = company

    rows = frappe.db.sql(
        f"""
        SELECT po.name, po.vendor, po.company, po.po_date, po.creation, po.docstatus, po.workflow_state,
            po.taxable_value, po.tax_amount, po.grand_total, po.cumulative_items_total, po.currency
        FROM `tabVendor Purchase Order` po
        WHERE po.vendor IN %(suppliers)s
            AND po.docstatus < 2
            AND IFNULL(po.po_date, DATE(po.creation)) BETWEEN %(fy_start)s AND %(fy_end)s
            AND {status_cond}
            {company_cond}
        """,
        values,
        as_dict=True,
    )
    for r in rows:
        r["base_value"] = get_po_base_value(r)
    rows.sort(key=_po_sort_key)
    return rows


def build_fy_tds_schedule(po_rows, threshold, rate):
    """Walk POs in order and give each its taxable / exempt base and TDS.

    Pure helper (no DB): ``po_rows`` must already be sorted and carry ``base_value``.
    Returns a list of dicts with the running FY base before and after each PO.
    """
    schedule, cumulative = [], 0.0
    for r in po_rows:
        base = flt(r.get("base_value"), 2)
        taxable, exempt = split_taxable(cumulative, base, threshold)
        schedule.append(
            {
                "po_name": r.get("name"),
                "po_date": str(r.get("po_date") or ""),
                "base_value": base,
                "fy_base_before": flt(cumulative, 2),
                "fy_base_after": flt(cumulative + base, 2),
                "taxable_base": taxable,
                "exempt_base": exempt,
                "tds_amount": flt(taxable * flt(rate) / 100.0, 2),
            }
        )
        cumulative = flt(cumulative + base, 2)
    return schedule


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def calculate_vendor_fy_tds(vendor, po_base_value=None, po_name=None, tds_rate=None, as_of=None, company=None):
    """TDS for one PO of ``vendor`` under the FY threshold rules.

    - ``po_base_value``: pre-GST base of the PO (read from the PO when omitted).
    - ``po_name``: the PO being prepared; earlier POs in the FY are counted before it.
    - ``tds_rate``: rate (%) entered by the Accounts Clerk; defaults to the Supplier's rate.
    - ``as_of``: date that decides the FY when the PO has no PO date (default today).
    - ``company``: restrict the FY total to one company (default: all companies).
    """
    if not vendor:
        frappe.throw(_("Vendor is required to calculate TDS."), frappe.ValidationError)

    po = None
    if po_name and frappe.db.exists("Vendor Purchase Order", po_name):
        po = frappe.db.get_value(
            "Vendor Purchase Order",
            po_name,
            ["name", "po_date", "creation", "taxable_value", "tax_amount", "grand_total", "cumulative_items_total"],
            as_dict=True,
        )
    if po_base_value is None:
        po_base_value = get_po_base_value(po) if po else 0.0
    po_base_value = flt(po_base_value, 2)

    settings = get_supplier_tds_settings(vendor)
    rate = flt(tds_rate) if tds_rate is not None else settings["rate"]
    threshold = settings["threshold"]

    fy_date = (po and (po.po_date or po.creation)) or as_of or nowdate()
    fy_start, fy_end, fy_label = get_financial_year_bounds(fy_date)

    suppliers, identity = get_linked_suppliers(vendor)
    fy_pos = get_vendor_fy_pos(suppliers, fy_start, fy_end, company=company, include_po=po_name)

    # Base counted before this PO: every FY PO that sorts ahead of it.
    if po:
        current_key = _po_sort_key({"name": po.name, "po_date": po.po_date, "creation": po.creation})
        prior_rows = [r for r in fy_pos if r.name != po.name and _po_sort_key(r) < current_key]
    else:
        prior_rows = [r for r in fy_pos]
    prior_base = flt(sum(flt(r.base_value) for r in prior_rows), 2)

    taxable, exempt = split_taxable(prior_base, po_base_value, threshold)
    tds_amount = flt(taxable * rate / 100.0, 2) if rate > 0 else 0.0

    return {
        "vendor": vendor,
        "pan": identity["pan"],
        "gstin": identity["gstin"],
        "pan_missing": not identity["pan"],
        "linked_suppliers": suppliers,
        "financial_year": fy_label,
        "fy_start": str(fy_start),
        "fy_end": str(fy_end),
        "tds_applicable": settings["applicable"],
        "tds_rate": rate,
        "threshold": threshold,
        "base_value": po_base_value,
        "fy_base_before": prior_base,
        "fy_base_after": flt(prior_base + po_base_value, 2),
        "threshold_remaining_before": flt(max(threshold - prior_base, 0.0), 2),
        "threshold_remaining_after": flt(max(threshold - prior_base - po_base_value, 0.0), 2),
        "threshold_crossed": bool(threshold and prior_base + po_base_value > threshold),
        "taxable_base": taxable,
        "exempt_base": exempt,
        "tds_amount": tds_amount,
        "prior_pos": [r.name for r in prior_rows],
    }


@frappe.whitelist()
def get_po_tds_calculation(po_name, tds_rate=None):
    """TDS calculation for a PO, for display in the payment dialogs."""
    po = frappe.get_doc("Vendor Purchase Order", po_name)
    po.check_permission("read")
    return calculate_vendor_fy_tds(
        po.vendor,
        po_name=po.name,
        tds_rate=flt(tds_rate) if tds_rate not in (None, "") else None,
    )


@frappe.whitelist()
def get_vendor_fy_tds_position(vendor, as_of=None, company=None):
    """FY threshold position of a vendor: POs in order with their taxable / exempt base and TDS."""
    frappe.has_permission("Supplier", "read", throw=True)
    settings = get_supplier_tds_settings(vendor)
    fy_start, fy_end, fy_label = get_financial_year_bounds(as_of)
    suppliers, identity = get_linked_suppliers(vendor)
    rows = get_vendor_fy_pos(suppliers, fy_start, fy_end, company=company)
    schedule = build_fy_tds_schedule(rows, settings["threshold"], settings["rate"])
    fy_base = flt(sum(r["base_value"] for r in schedule), 2)
    return {
        "vendor": vendor,
        "pan": identity["pan"],
        "pan_missing": not identity["pan"],
        "linked_suppliers": suppliers,
        "financial_year": fy_label,
        "fy_start": str(fy_start),
        "fy_end": str(fy_end),
        "tds_applicable": settings["applicable"],
        "tds_rate": settings["rate"],
        "threshold": settings["threshold"],
        "fy_base_total": fy_base,
        "threshold_remaining": flt(max(settings["threshold"] - fy_base, 0.0), 2),
        "threshold_exhausted": bool(settings["threshold"] and fy_base >= settings["threshold"]),
        "taxable_base_total": flt(sum(r["taxable_base"] for r in schedule), 2),
        "tds_total": flt(sum(r["tds_amount"] for r in schedule), 2),
        "schedule": schedule,
    }
