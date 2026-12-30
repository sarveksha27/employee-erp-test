// Copyright (c) 2026, Sarveksha and contributors
// For license information, please see license.txt

function sarveksha_fy_bounds() {
	const today = frappe.datetime.str_to_obj(frappe.datetime.get_today());
	const start_year = today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1;
	return [`${start_year}-04-01`, `${start_year + 1}-03-31`];
}

frappe.query_reports["Vendor PO Payment Report"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
		{
			fieldname: "vendor",
			label: __("Vendor"),
			fieldtype: "Link",
			options: "Supplier",
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: sarveksha_fy_bounds()[0],
			reqd: 1,
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: sarveksha_fy_bounds()[1],
			reqd: 1,
		},
		{
			fieldname: "po_type",
			label: __("PO Type"),
			fieldtype: "Select",
			options: ["", "Vendor PO", "Internal PO"],
		},
		{
			fieldname: "payment_status",
			label: __("Payment Status"),
			fieldtype: "Select",
			options: ["", "Pending", "Advance Paid", "Partially Paid", "Fully Paid"],
		},
		{
			fieldname: "only_outstanding",
			label: __("Only POs with Balance"),
			fieldtype: "Check",
		},
		{
			fieldname: "include_unapproved",
			label: __("Include Unapproved POs"),
			fieldtype: "Check",
		},
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (column.fieldname === "balance" && flt(data.balance) > 0) {
			value = `<span style="color:#dc2626; font-weight:600;">${value}</span>`;
		} else if (["tds_due", "tds_deducted"].includes(column.fieldname) && flt(data[column.fieldname]) > 0) {
			value = `<span style="color:#b45309;">${value}</span>`;
		} else if (column.fieldname === "net_paid" && flt(data.net_paid) > 0) {
			value = `<span style="color:#047857;">${value}</span>`;
		}
		return value;
	},

	onload(report) {
		report.page.add_inner_button(__("Export to Excel"), () => {
			// Standard Script Report export: typed columns become formatted .xlsx columns.
			if (report.export_report) {
				report.export_report();
			} else {
				frappe.msgprint(__("Use Menu → Export to download the report as Excel."));
			}
		});
	},
};
