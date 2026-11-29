frappe.listview_settings["Purchase Invoice"] = {
	onload: function (listview) {
		listview.can_create = false;
		listview.page.clear_primary_action();
	},
	refresh: function (listview) {
		listview.can_create = false;
		listview.page.clear_primary_action();
		if (listview.page.btn_primary) {
			listview.page.btn_primary.hide();
		}
	},
};
