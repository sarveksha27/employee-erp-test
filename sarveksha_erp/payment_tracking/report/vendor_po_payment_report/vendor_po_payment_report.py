# Copyright (c) 2026, Sarveksha and contributors
# For license information, please see license.txt

"""Vendor-wise Purchase Orders with base / gross values, TDS, payments and remaining balance.

Excel: use the report's standard Menu -> Export (choose Excel), which exports these
typed columns (currency, date, link) as formatted .xlsx.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from sarveksha_erp.payment_tracking.tds_engine import get_financial_year_bounds, get_supplier_identity
from sarveksha_erp.payment_tracking.vendor_fy_payment_history import PO_FIELDS, build_po_rows


def execute(filters=None):
    filters = frappe._dict(filters or {})
    frappe.has_permission("Vendor Purchase Order", "read", throw=True)

    if not filters.from_date or not filters.to_date:
        fy_start, fy_end, _label = get_financial_year_bounds()
        filters.from_date = filters.from_date or fy_start
        filters.to_date = filters.to_date or fy_end
    if getdate(filters.from_date) > getdate(filters.to_date):
        frappe.throw(_("From Date cannot be later than To Date."), frappe.ValidationError)

    return get_columns(), get_data(filters)


def get_columns():
    def col(fieldname, label, fieldtype="Currency", width=120, options=None):
        c = {"fieldname": fieldname, "label": _(label), "fieldtype": fieldtype, "width": width}
        if options:
            c["options"] = options
        return c

    return [
        col("vendor_code", "Vendor Code", "Data", 100),
        col("vendor", "Vendor", "Link", 180, "Supplier"),
        col("pan", "PAN", "Data", 110),
        col("po_name", "Purchase Order", "Link", 130, "Vendor Purchase Order"),
        col("ref_number", "PO Ref No", "Data", 130),
        col("po_date", "PO Date", "Date", 100),
        col("company", "Company", "Link", 150, "Company"),
        col("po_type", "PO Type", "Data", 90),
        col("workflow_state", "PO Status", "Data", 110),
        col("currency", "Currency", "Link", 70, "Currency"),
        col("base_value", "Base Value (pre-GST)"),
        col("gst_amount", "GST"),
        col("gross_value", "Gross Value"),
        col("advance_amount", "Advance"),
        col("tds_rate", "TDS %", "Percent", 70),
        col("tds_taxable_base", "TDS Taxable Base"),
        col("tds_due", "TDS Due"),
        col("tds_deducted", "TDS Withheld"),
        col("other_deductions", "Other Deductions"),
        col("gross_paid", "Settled (Gross)"),
        col("net_paid", "Paid to Vendor (Net)"),
        col("pending_approval", "Pending Approval"),
        col("balance", "Remaining Balance"),
        col("instalments", "Instalments", "Data", 130),
        col("last_payment_date", "Last Payment", "Date", 100),
        col("next_due_date", "Next Due Date", "Date", 100),
        col("payment_status", "Payment Status", "Data", 110),
    ]


def get_data(filters):
    conditions = {
        "docstatus": ["<", 2],
        "po_date": ["between", [filters.from_date, filters.to_date]],
    }
    if not filters.get("include_unapproved"):
        conditions["docstatus"] = 1
    for key in ("company", "vendor", "po_type"):
        if filters.get(key):
            conditions[key] = filters.get(key)
    if filters.get("payment_status"):
        conditions["payment_status"] = filters.payment_status

    pos = frappe.get_all(
        "Vendor Purchase Order",
        filters=conditions,
        fields=PO_FIELDS,
        order_by="vendor asc, po_date asc, creation asc",
    )
    pos = [p for p in pos if (p.workflow_state or "") != "Cancelled"]
    rows = build_po_rows(pos)

    code_field = frappe.get_meta("Supplier").has_field("custom_vendor_code")
    vendor_info = {}
    for v in {r["vendor"] for r in rows}:
        identity = get_supplier_identity(v)
        vendor_info[v] = {
            "pan": identity["pan"],
            "vendor_code": frappe.db.get_value("Supplier", v, "custom_vendor_code") if code_field else "",
        }

    data = []
    for r in rows:
        if filters.get("only_outstanding") and flt(r["balance"]) <= 0:
            continue
        info = vendor_info.get(r["vendor"], {})
        data.append(
            {
                "vendor_code": info.get("vendor_code") or "",
                "pan": info.get("pan") or "",
                "instalments": _("{0} paid · {1} scheduled").format(r["instalments_paid"], r["instalments_planned"])
                if r["instalments_planned"]
                else _("{0} paid").format(r["instalments_paid"]),
                **{k: r[k] for k in (
                    "vendor", "po_name", "ref_number", "po_date", "company", "po_type", "workflow_state",
                    "currency", "base_value", "gst_amount", "gross_value", "advance_amount", "tds_rate",
                    "tds_taxable_base", "tds_due", "tds_deducted", "other_deductions", "gross_paid", "net_paid",
                    "pending_approval", "balance", "last_payment_date", "next_due_date", "payment_status",
                )},
            }
        )
        for k in ("po_date", "last_payment_date", "next_due_date"):
            data[-1][k] = data[-1][k] or None
    return data
