// Copyright (c) 2026, Sarveksha and contributors
// For license information, please see license.txt

frappe.ui.form.on("Received Asset", {
	refresh(frm) {
		if (frm.doc.vendor_purchase_order && !frm.doc.__islocal) {
			frm.add_custom_button(__("View Purchase Order"), () => {
				frappe.set_route("Form", "Vendor Purchase Order", frm.doc.vendor_purchase_order);
			});
		}
	},
});
