app_name = "sarveksha_erp"
app_title = "Sarveksha ERP"
app_publisher = "Sarveksha"
app_description = "Vendor Management and ERP for Sarveksha"
app_email = "info@sarveksha.com"
app_license = "mit"
app_logo_url = "/assets/sarveksha_erp/images/sarveksha-logo.svg"
app_home = "/desk/vendor-management/vendor-purchase-order"

# Apps
# ------------------

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": app_logo_url,
		"title": app_title,
		"route": app_home,
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
app_include_css = "/assets/sarveksha_erp/css/sarveksha_erp.css"
app_include_js = "/assets/sarveksha_erp/js/sarveksha_erp.js"

doctype_js = {
    "Purchase Invoice": "public/js/purchase_invoice.js",
    "Payment Entry": "public/js/payment_entry.js",
    "Vendor Purchase Order": [
        "public/js/vendor_fy_payment_history.js",
        "public/js/po_payment_summary.js",
    ],
}

doctype_list_js = {
    "Purchase Invoice": "public/js/purchase_invoice_list.js",
    "Payment Entry": "public/js/payment_entry_list.js",
}


fixtures = [
    {
        "dt": "Role",
        "filters": [
            ["name", "in", ["PO Generator", "PO Verifier", "PO Approver", "Vendor & Equipment Manager", "Accounts Clerk", "Accounts Manager"]]
        ]
    },
    {
        "dt": "Workflow",
        "filters": [
            ["name", "in", ["Vendor Purchase Order Workflow", "Payment Entry Approval Workflow"]]
        ]
    },
    {
        "dt": "Workflow State",
        "filters": [
            ["name", "in", [
                "Draft",
                "Generated (Yet to be Verified)",
                "Verified (Yet to be approved)",
                "Approved",
                "Rejected by Approver",
                "Rejected by Verifier",
                "Cancelled",
                "Pending Approval",
                "Completed"
            ]]
        ]
    },
    {
        "dt": "Workflow Action Master"
    },
    {
        "dt": "Port"
    },
    {
        "dt": "Client Script",
        "filters": [
            ["name", "in", ["Vendor PO List Buttons"]]
        ]
    },
    {
        "dt": "Custom DocPerm",
        "filters": [
            ["parent", "in", ["Payment Entry", "Journal Entry", "Purchase Invoice", "Supplier", "Bank Account", "Vendor Purchase Order"]],
            [
                "role",
                "in",
                [
                    "All",
                    "PO Generator",
                    "PO Verifier",
                    "PO Approver",
                    "Accounts Clerk",
                    "Accounts Manager",
                    "System Manager",
                ],
            ],
        ]
    },
    {
        "dt": "Payment Term",
        "filters": [
            ["name", "in", ["100% Advance", "30% Advance", "70% Against BL", "Net 30 Days"]]
        ]
    },
    {
        "dt": "Payment Terms Template",
        "filters": [
            ["name", "in", ["100% Advance", "30% Advance - 70% Against BL", "Net 30 Days"]]
        ]
    },
    {
        "dt": "Custom Field",
        "filters": [
            ["name", "in", [
                "Payment Entry-custom_payment_term_milestone",
                "Payment Entry-custom_milestone_row_id",
                "Payment Schedule-custom_milestone_status"
            ]]
        ]
    },
]

# include js, css files in header of web template
# web_include_css = "/assets/sarveksha_erp/css/sarveksha_erp.css"
# web_include_js = "/assets/sarveksha_erp/js/sarveksha_erp.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "sarveksha_erp/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "sarveksha_erp/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "sarveksha_erp.utils.jinja_methods",
# 	"filters": "sarveksha_erp.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "sarveksha_erp.install.before_install"
after_install = "sarveksha_erp.install.after_install"
after_migrate = "sarveksha_erp.install.after_migrate"

# Uninstallation
# ------------

# before_uninstall = "sarveksha_erp.uninstall.before_uninstall"
# after_uninstall = "sarveksha_erp.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "sarveksha_erp.utils.before_app_install"
# after_app_install = "sarveksha_erp.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "sarveksha_erp.utils.before_app_uninstall"
# after_app_uninstall = "sarveksha_erp.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "sarveksha_erp.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "sarveksha_erp.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

has_permission = {
    "Vendor Purchase Order": "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.has_permission",
    "Payment Entry": "sarveksha_erp.patches.v1_setup_departments_and_permissions.payment_entry_has_permission",
}

permission_query_conditions = {
    "Vendor Purchase Order": "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.get_permission_query_conditions",
    "Payment Entry": "sarveksha_erp.patches.v1_setup_departments_and_permissions.payment_entry_permission_query_conditions",
}

override_whitelisted_methods = {
    "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.get_supplier_payment_details": "sarveksha_erp.patches.v1_setup_departments_and_permissions.get_supplier_payment_details",
    "frappe.utils.print_format.download_pdf": "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.pdf_handler.download_pdf",
}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
    "Vendor Purchase Order": {
        "before_naming": "sarveksha_erp.payment_tracking.events.naming_events.set_company_naming_series",
        "on_update": "sarveksha_erp.notifications.po_workflow_notifications.on_vpo_update",
        "on_submit": "sarveksha_erp.notifications.po_workflow_notifications.on_vpo_submit",
    },
    "Purchase Receipt": {
        "before_naming": "sarveksha_erp.payment_tracking.events.naming_events.set_company_naming_series",
        "after_insert": "sarveksha_erp.notifications.post_payment_notifications.notify_on_purchase_receipt",
        "before_submit": "sarveksha_erp.payment_tracking.events.purchase_receipt_events.validate_payment_before_submit",
        "on_submit": "sarveksha_erp.notifications.post_payment_notifications.notify_on_purchase_receipt",
    },
    "Payment Terms Template": {
        "validate": "sarveksha_erp.payment_tracking.payment_terms_validator.validate_payment_terms_template"
    },
    "Purchase Invoice": {
        "before_naming": "sarveksha_erp.payment_tracking.events.naming_events.set_company_naming_series",
        "validate": [
            "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.validate_vendor_purchase_invoice_reference",
            "sarveksha_erp.payment_tracking.bill_schedule_mapper.reallocate_invoice_milestone_schedule"
        ],
        "before_submit": "sarveksha_erp.payment_tracking.bill_schedule_mapper.validate_invoice_milestone_schedule_before_submit",
        "after_insert": "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.sync_vendor_purchase_order_payment_status",
        "on_submit": "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.sync_vendor_purchase_order_payment_status",
        "on_cancel": "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.sync_vendor_purchase_order_payment_status",
        "on_update_after_submit": "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.sync_vendor_purchase_order_payment_status",
    },
    "Payment Entry": {
        "before_naming": "sarveksha_erp.payment_tracking.events.naming_events.set_company_naming_series",
        "after_insert": [
            "sarveksha_erp.payment_tracking.events.payment_entry_events.on_payment_change",
            "sarveksha_erp.notifications.payment_workflow_notifications.on_payment_entry_after_insert",
        ],
        "on_update": [
            "sarveksha_erp.payment_tracking.events.payment_entry_events.on_payment_change",
            "sarveksha_erp.notifications.payment_workflow_notifications.on_payment_entry_update",
        ],
        "on_trash": "sarveksha_erp.payment_tracking.events.payment_entry_events.on_payment_trash",
        "before_submit": [
            "sarveksha_erp.payment_tracking.payment_entry_workflow.validate_payment_entry_workflow",
            "sarveksha_erp.payment_tracking.milestone_payment_entry.validate_milestone_payment_entry",
        ],
        "on_submit": [
            "sarveksha_erp.payment_tracking.milestone_payment_entry.sync_milestone_payment_status",
            "sarveksha_erp.notifications.post_payment_notifications.notify_procurement_on_payment",
            "sarveksha_erp.notifications.payment_workflow_notifications.on_payment_entry_submit",
            "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.sync_vendor_purchase_order_payment_status",
            "sarveksha_erp.payment_tracking.events.payment_entry_events.on_payment_submit",
            "sarveksha_erp.payment_tracking.vendor_fy_payment_history.publish_vendor_history_refresh",
        ],
        "on_cancel": [
            "sarveksha_erp.payment_tracking.milestone_payment_entry.sync_milestone_payment_status",
            "sarveksha_erp.notifications.payment_workflow_notifications.on_payment_entry_cancel",
            "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.sync_vendor_purchase_order_payment_status",
            "sarveksha_erp.payment_tracking.events.payment_entry_events.on_payment_change",
            "sarveksha_erp.payment_tracking.vendor_fy_payment_history.publish_vendor_history_refresh",
        ],
        "on_update_after_submit": "sarveksha_erp.vendor_management.doctype.vendor_purchase_order.vendor_purchase_order.sync_vendor_purchase_order_payment_status",
    }
}

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"sarveksha_erp.tasks.all"
# 	],
# 	"daily": [
# 		"sarveksha_erp.tasks.daily"
# 	],
# 	"hourly": [
# 		"sarveksha_erp.tasks.hourly"
# 	],
# 	"weekly": [
# 		"sarveksha_erp.tasks.weekly"
# 	],
# 	"monthly": [
# 		"sarveksha_erp.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "sarveksha_erp.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "sarveksha_erp.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
# (Merged into override_whitelisted_methods above)
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "sarveksha_erp.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["sarveksha_erp.utils.before_request"]
# after_request = ["sarveksha_erp.utils.after_request"]

# Job Events
# ----------
# before_job = ["sarveksha_erp.utils.before_job"]
# after_job = ["sarveksha_erp.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"sarveksha_erp.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

# Extend bootinfo to control sidebar visibility
extend_bootinfo = "sarveksha_erp.boot.extend_bootinfo"
