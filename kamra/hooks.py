app_name = "kamra"
app_title = "BizConnect.id Hotel"
# GARP Hotel: publisher and contact are Aiconec's, as on every GARP app. The
# upstream copyright (HeyKoala) stays in license.txt and the file headers.
app_publisher = "Aiconec"
app_description = (
	"Open-source, AI-native hotel PMS — front desk, direct booking, "
	"housekeeping, folios and tax billing, with an MCP tool layer so AI "
	"agents can run the property."
)
app_email = "engineering@aiconec.com"
app_license = "agpl-3.0"

# Branding shown in the Desk navbar, app switcher and marketplace listing.
app_logo_url = "/assets/kamra/kamra-mark.svg"
app_icon = "octicon octicon-home"
app_color = "#6D28D9"

# The product UI is the React SPA at /kamra; surface it in the Apps launcher
# (and the /apps grid) so users land on it instead of the Desk.
add_to_apps_screen = [
	{
		"name": "kamra",
		"logo": "/assets/kamra/kamra-mark.svg",
		"title": "BizConnect.id Hotel",
		"route": "/hotel",
	}
]

# Automated end-of-day: post room charges, flag no-shows, per property.
scheduler_events = {
	"cron": {
		"0 * * * *": ["kamra.channel_manager.push_all_ari"],
		# 03:00 site time, daily - the night audit closes the day
		"0 3 * * *": ["kamra.folio.nightly_audit_all_properties"],
		# 09:00 - send self check-in links to upcoming arrivals, for properties
		# that turned the setting on (a plain automation, not an agent)
		"0 9 * * *": ["kamra.prearrival.run_prearrival_outreach"],
		# every 15 min - escalate overdue housekeeping tasks up the ladder;
		# also release expired Held / Pending Payment reservations (ADR-006)
		"*/15 * * * *": [
			"kamra.housekeeping.escalate_overdue_tasks",
			"kamra.reservation_state.expire_holds",
		],
		# 08:30 - the banquet team's morning list: follow-ups gone quiet,
		# tentative holds about to lapse, payments due, event orders missing
		"30 8 * * *": ["kamra.banquet.run_banquet_reminders"],
		# 04:15 - wipe the public demo so it cannot be used as a live PMS
		# (no-op unless kamra_demo_mode is on and the site is a playground)
		"15 4 * * *": ["kamra.scripts.reset_demo.scheduled"],
		# 03:30 - storage limitation (DPDP s.8(7)): erase guests idle past
		# their property's retention period
		"30 3 * * *": ["kamra.privacy.apply_retention"],
		# 03:40 - the same for conversations: WhatsApp message text and AI
		# assistant chats past the property's message retention period
		"40 3 * * *": ["kamra.privacy.apply_message_retention"],
		# 04:45 - drop old kamrapms.com Hosting Enquiry leads (default 24 months;
		# Won / converted stays; site_config hosting_enquiry_retention_months)
		"45 4 * * *": ["kamra.hosting_enquiry_retention.purge_expired_hosting_enquiries"],
	},
}

# DPDP Rules: keep logs of access to personal data for at least one year
# (Frappe's own defaults are 30 and 90 days).
default_log_clearing_doctypes = {
	"Access Log": [365],
	"Activity Log": [365],
}

# Apps
# ------------------

required_apps = ["payments"]

# Localization packs by country (regional_overrides style). A future
# kamra_uae APP declares its own to claim "United Arab Emirates".
kamra_localization = {
	"India": "kamra.localization.india",
	"Indonesia": "kamra.localization.indonesia",
	"Thailand": "kamra.localization.thailand",
	"Malaysia": "kamra.localization.malaysia",
	"United Arab Emirates": "kamra.localization.uae",
	"Saudi Arabia": "kamra.localization.saudi",
}

# Served single-page app
# -----------------------
# The React front-end mounts at /kamra and owns all client-side routes
# (front desk, booking engine, housekeeping, self check-in). The `kamra` www
# page (kamra/www/kamra.py) serves the built shell with the CSRF token
# injected; every deep link falls through to it so browser refresh works.
website_route_rules = [
	{"from_route": "/kamra/<path:app_path>", "to_route": "kamra"},
	# BizConnect.id Hotel serves the SPA at /hotel; the www page stays `kamra`.
	{"from_route": "/hotel", "to_route": "kamra"},
	{"from_route": "/hotel/<path:app_path>", "to_route": "kamra"},
]

# Clean, shareable guest URLs redirect into the SPA's routes.
website_redirects = [
	{"source": r"/book$", "target": "/hotel/book", "forward_query_parameters": True},
	{"source": r"/book/(.*)", "target": r"/hotel/book/\1", "forward_query_parameters": True},
	{"source": r"/stay$", "target": "/hotel/stay", "forward_query_parameters": True},
	{"source": r"/stay/(.*)", "target": r"/hotel/stay/\1", "forward_query_parameters": True},
	{"source": r"/hk$", "target": "/hotel/hk", "forward_query_parameters": True},
	{"source": r"/checkin/(.*)", "target": r"/hotel/checkin/\1", "forward_query_parameters": True},
	# BizConnect.id Hotel: old /kamra links (bookmarks, sent check-in links) land on /hotel.
	{"source": r"/kamra$", "target": "/hotel", "forward_query_parameters": True},
	{"source": r"/kamra/(.*)", "target": r"/hotel/\1", "forward_query_parameters": True},
]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "kamra",
# 		"logo": "/assets/kamra/logo.png",
# 		"title": "Kamra",
# 		"route": "/kamra",
# 		"has_permission": "kamra.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/kamra/css/kamra.css"
# app_include_js = "/assets/kamra/js/kamra.js"

# include js, css files in header of web template
# web_include_css = "/assets/kamra/css/kamra.css"
# web_include_js = "/assets/kamra/js/kamra.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "kamra/public/scss/website"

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
# app_include_icons = "kamra/public/icons.svg"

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
# 	"methods": "kamra.utils.jinja_methods",
# 	"filters": "kamra.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "kamra.install.before_install"
after_install = "kamra.install.after_install"
after_migrate = ["kamra.install.after_migrate"]

# Uninstallation
# ------------

# before_uninstall = "kamra.uninstall.before_uninstall"
# after_uninstall = "kamra.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "kamra.utils.before_app_install"
# after_app_install = "kamra.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "kamra.utils.before_app_uninstall"
# after_app_uninstall = "kamra.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "kamra.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "kamra.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# Guest has no property link, so Property User Permissions can't limit it;
# these apply Kamra's stay-history rule to Frappe's own REST, Desk and
# private file downloads too (see kamra.authz.guest_query_conditions).
# Guest ID and address scans are for the roles that check IDs, on every path
# Frappe serves a File by (see kamra.id_documents).
permission_query_conditions = {
	"Guest": "kamra.authz.guest_query_conditions",
	"File": "kamra.id_documents.file_query_conditions",
}

has_permission = {
	"Guest": ["kamra.authz.guest_has_permission",
	          "kamra.id_documents.holder_has_permission"],
	"Reservation": "kamra.id_documents.holder_has_permission",
	"File": "kamra.id_documents.file_has_permission",
}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	doctype: {
		"on_update": "kamra.realtime.notify",
		"after_insert": "kamra.realtime.notify",
		"on_trash": "kamra.realtime.notify",
	}
	for doctype in ("Reservation", "Folio", "Room", "Housekeeping Task",
	                "Venue Booking", "Group Booking", "POS Order",
	                "Service Ticket", "Agent Action Log")
}

# A reservation booked/modified/cancelled moves availability, so fan the new
# numbers out to the channel manager (Pipeline 1). Runs alongside the realtime
# notify; best-effort and after-commit so it never affects the booking itself.
doc_events["Reservation"] = {
	"after_insert": ["kamra.realtime.notify",
	                 "kamra.channel_manager.on_reservation_change"],
	"on_update": ["kamra.realtime.notify",
	              "kamra.channel_manager.on_reservation_change"],
	"on_trash": "kamra.realtime.notify",
}

# Money records are written only by Kamra's own endpoints; Frappe's generic
# REST / Desk save paths are refused for them (kamra.authz.guard_money_write).
_MONEY_DOCTYPES = (
	"Folio", "Folio Ledger Entry", "Folio Reprint", "Proforma Folio",
	"Cashier", "Cashier PIN", "Cashier Session", "Cashier Transaction",
	"City Ledger Account", "City Ledger Entry", "Credit Note",
	"Cancelled Invoice", "Security Deposit", "Exchange Rate",
	"Exchange Transaction", "Petty Cash Voucher",
)
for _dt in _MONEY_DOCTYPES:
	_ev = doc_events.setdefault(_dt, {})
	for _event in ("validate", "on_trash"):
		_existing = _ev.get(_event)
		_handlers = _existing if isinstance(_existing, list) else ([_existing] if _existing else [])
		_ev[_event] = ["kamra.authz.guard_money_write", *_handlers]

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"kamra.tasks.all"
# 	],
# 	"daily": [
# 		"kamra.tasks.daily"
# 	],
# 	"hourly": [
# 		"kamra.tasks.hourly"
# 	],
# 	"weekly": [
# 		"kamra.tasks.weekly"
# 	],
# 	"monthly": [
# 		"kamra.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "kamra.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "kamra.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# The form's attachment list, without guest ID scans for roles that don't
# check IDs (kamra.id_documents).
override_whitelisted_methods = {
	"frappe.desk.form.load.getdoc": "kamra.id_documents.getdoc",
	"frappe.desk.form.load.get_docinfo": "kamra.id_documents.get_docinfo",
	"frappe.desk.form.load.get_filtered_attachments":
		"kamra.id_documents.get_filtered_attachments",
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "kamra.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Remote MCP + OAuth live at /mcp and /mcp/oauth/* (not the SPA).
page_renderer = ["kamra.mcp_http.MCPPageRenderer"]

# Request Events
# ----------------
# Preserve AioSell's Basic-auth header for the channel webhook before Frappe's
# own api-key auth rejects it (see kamra.channels.aiosell.preserve_webhook_auth).
before_request = ["kamra.channels.aiosell.preserve_webhook_auth"]
# after_request = ["kamra.utils.after_request"]

# Job Events
# ----------
# before_job = ["kamra.utils.before_job"]
# after_job = ["kamra.utils.after_job"]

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
# 	"kamra.auth.validate"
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

