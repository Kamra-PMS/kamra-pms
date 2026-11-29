app_name = "kamra"
app_title = "TravigoPMS"
app_publisher = "HeyKoala"
app_description = (
	"Open-source, AI-native hotel PMS — front desk, direct booking, "
	"housekeeping, folios and GST billing, with an MCP tool layer so AI "
	"agents can run the property."
)
app_email = "hello@kamrapms.com"
app_license = "apache-2.0"

# Branding shown in the Desk navbar, app switcher and marketplace listing.
app_logo_url = "/assets/kamra/kamra-mark.svg"
app_icon = "octicon octicon-home"
app_color = "#00A090"

# The product UI is the React SPA at /; surface it in the Apps launcher
# (and the /apps grid) so users land on it instead of the Desk.
add_to_apps_screen = [
	{
		"name": "kamra",
		"logo": "/assets/kamra/kamra-mark.svg",
		"title": "TravigoPMS",
		"route": "/",
	}
]

# Automated end-of-day: post room charges, flag no-shows, per property.
scheduler_events = {
	"cron": {
		"0 * * * *": [
			"kamra.channel_manager.push_all_ari",
			# custom reports with Daily/Weekly email schedule
			"kamra.custom_reports.run_scheduled_custom_reports",
			# online exchange rates for the business date (off unless a
			# property turns on fx_auto_fetch; only fills missing rates)
			"kamra.ledger.auto_fetch_exchange_rates",
		],
		# 09:00 - send self check-in links to upcoming arrivals, for properties
		# that turned the setting on (a plain automation, not an agent)
		# (and company payment reminders, off unless a property turns them on)
		"0 9 * * *": ["kamra.prearrival.run_prearrival_outreach",
		              "kamra.statements.run_payment_reminders"],
		# every 15 min - escalate overdue housekeeping tasks up the ladder;
		# also release expired Held / Pending Payment reservations (ADR-006)
		# and, past the property's release time, today's non-guaranteed
		# arrivals (no-show policy, off unless a release time is set)
		# also close the day: the night audit runs per property at its own
		# night_audit_time on its own clock (default 03:00), one date a tick
		"*/15 * * * *": [
			"kamra.folio.nightly_audit_all_properties",
			"kamra.housekeeping.escalate_overdue_tasks",
			"kamra.reservation_state.expire_holds",
			# group blocks past their cutoff give unpicked rooms back to sale
			"kamra.group_blocks.release_expired_blocks",
			"kamra.no_show.release_non_guaranteed_arrivals",
			# day-use past planned ETD → front-desk bell once per stay
			"kamra.day_use.alert_overdue_day_use",
		],
		# 08:30 - the banquet team's morning list: follow-ups gone quiet,
		# tentative holds about to lapse, payments due, event orders missing
		"30 8 * * *": ["kamra.banquet.run_banquet_reminders"],
		# 04:15 - wipe the public demo so it cannot be used as a live PMS
		# (no-op unless kamra_demo_mode is on and the site is a playground)
		"15 4 * * *": ["kamra.scripts.reset_demo.scheduled"],
		# 03:30 - storage limitation (DPDP s.8(7)): erase guests idle past
		# their property's retention period
		"30 3 * * *": ["kamra.privacy.apply_retention",
		               # recreation memberships past their last day (#632)
		               "kamra.recreation.expire_memberships"],
		# 03:40 - the same for conversations: WhatsApp message text and AI
		# assistant chats past the property's message retention period
		"40 3 * * *": ["kamra.privacy.apply_message_retention"],
		# 03:50 - finished kitchen print jobs (guest names on the ticket)
		# are kept a week for reprints, then dropped
		"50 3 * * *": ["kamra.printing.purge_old_jobs"],
		# 03:55 - bell notifications are kept 30 days, then dropped
		"55 3 * * *": ["kamra.notifications.purge_old"],
		# 04:45 - drop old kamrapms.com Hosting Enquiry leads (default 24 months;
		# Won / converted stays; site_config hosting_enquiry_retention_months)
		"45 4 * * *": ["kamra.hosting_enquiry_retention.purge_expired_hosting_enquiries"],
		# 06:00 and 18:00 - warm the GitHub latest-release cache for the update nag
		"0 6,18 * * *": ["kamra.health.poll_github_releases"],
		# 05:35 - the anonymous install heartbeat (#657); off in Settings,
		# or with KAMRA_TELEMETRY=0 / DO_NOT_TRACK=1 / kamra_telemetry: 0
		# ponytail: one fixed minute for every install; add jitter if the endpoint sees bursts
		"35 5 * * *": ["kamra.telemetry.send_heartbeat"],
		# every minute - outbound webhook retries that are due (backoff), and
		# the ARI outbox: what waited for its batch window, pause or retry
		"* * * * *": ["kamra.ttlock.sweep", "kamra.webhooks.retry_due", "kamra.channel_ari.enqueue_ari_flushes",
		              "kamra.beds24_bookings.retry_due", "kamra.beds24_bookings.poll_all"],
		# 06:20 - the ARI outbox's nightly sweep: only differences (the day
		# entering the 500-day horizon, what a trigger missed); never a full
		# sync on a timer
		"20 6 * * *": ["kamra.channel_ari.nightly_sweep"],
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
	"Brazil": "kamra.localization.brazil",
	"Brasil": "kamra.localization.brazil",
	"Nicaragua": "kamra.localization.nicaragua",
	"Germany": "kamra.localization.germany",
	"Philippines": "kamra.localization.philippines",
}

# Served single-page app
# -----------------------
# The React front-end mounts at / and owns all client-side routes
# (front desk, booking engine, housekeeping, self check-in). The `kamra` www
# page (kamra/www/kamra.py) serves the built shell with the CSRF token
# injected; every deep link falls through to it so browser refresh works.
# Website Settings.home_page = "kamra" serves /. Catch-all keeps refresh
# working for SPA paths; /api /app /assets /files are handled before this.
website_route_rules = [
	{"from_route": "/<path:app_path>", "to_route": "kamra"},
]

# Old /kamra URLs redirect to root. Guest shortcuts stay at /book, /hk, …
website_redirects = [
	{"source": r"/kamra$", "target": "/"},
	{"source": r"/kamra/(.*)", "target": r"/\1"},
]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "kamra",
# 		"logo": "/assets/kamra/logo.png",
# 		"title": "TravigoPMS",
# 		"route": "/kamra",
# 		"has_permission": "kamra.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
update_website_context = ["kamra.desk_theme.apply_default_theme"]
app_include_css = ["/assets/kamra/css/desk_theme.css"]
app_include_js = ["/assets/kamra/js/desk_theme.js"]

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
after_install = ["kamra.install.after_install", "kamra.desk_theme.ensure_hybrid_theme_option"]
after_migrate = ["kamra.install.after_migrate", "kamra.desk_theme.ensure_hybrid_theme_option"]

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
# Every Kamra DocType linking a Property fails closed under the opt-in
# kamra_strict_property_scope site setting; with it off these add nothing.
_PROPERTY_SCOPED = (
	"Agent Action Log", "AI Assistant Settings", "Allowance Request", "Banquet Checklist Template",
	"Banquet Dish", "Banquet Function Task", "Banquet Menu",
	"Banquet Service Item", "Cancelled Invoice", "Cash Transfer", "Cashier", "Cashier Session", "Cashier Terminal",
	"Cashier Transaction", "Channel ARI Outbox", "Channel Manager Connection",
	"Channel Provider Connection", "City Ledger Account", "City Ledger Entry",
	"Beds24 Booking Inbox", "Beds24 Booking State", "Beds24 Poll State", "Beds24 DEV Snapshot",
	"Copilot Conversation", "Credit Note", "Discount Voucher", "ERPNext Sync Log", "Exchange Rate",
	"Exchange Transaction", "Experience", "External POS Charge", "Floor", "Folio", "Folio Ledger Entry",
	"Folio Reprint", "Group Booking", "Holiday Package", "Housekeeping Task", "Hurdle Rate",
	"Ingredient", "Ingredient Ledger Entry", "Ingredient Stock", "Kamra Custom Report", "Kamra Notification", "Kitchen Printer",
	"Laundry Order", "Laundry Rate", "Lost And Found Item", "MCP OAuth Grant",
	"Meal Plan", "Menu Item", "Monthly Room Quota", "Night Audit Log", "Night Audit Run", "Nightly Sales Policy", "Outbound Webhook",
	"Outbound Webhook Delivery", "Payment Gateway Settings",
	"OTA Finance Claim", "OTA Statement Import", "OTA Statement Row", "OTA Finance Allocation",
	"Petty Cash Voucher", "POS Order", "POS Outlet", "POS Table Reservation",
	"Print Job",
	"Proforma Folio", "Property Setting", "Rate Guardrail", "Rate Plan", "Rate Restriction",
	"Recreation Booking", "Recreation Customer", "Recreation Facility",
	"Recreation Membership", "Recreation Plan", "Recreation Therapist",
	"Recreation Treatment", "Recreation Visit",
	"Reservation", "RR4 Registration", "RR4 Export Batch", "RR4 Schedule",
	"Long Stay Discount", "Revenue Budget", "Room", "Room Block", "Room Discrepancy", "Room Type", "Season",
	"Security Deposit", "Sellable Unit", "Service Ticket", "Shift Handover", "SOP Template", "Ticket Event",
	"Tax Withheld", "Transaction Code", "Turnover Profile", "Vendor", "Vendor Bill", "Venue", "Venue Booking",
	"WhatsApp Message", "ZATCA Invoice", "ZATCA Settings",
)

# These hang from a channel connection and have no property field: they are
# scoped through their connection's property, with the strict scope off too
# (kamra.authz.connection_query_conditions).
_CONNECTION_SCOPED = ("Channel ARI State", "Channel Room Mapping")

permission_query_conditions = {
	"Guest": "kamra.authz.guest_query_conditions",
	"Itinerary": "kamra.authz.itinerary_query_conditions",
	**{dt: "kamra.authz.property_query_conditions" for dt in _PROPERTY_SCOPED},
	**{dt: "kamra.authz.connection_query_conditions" for dt in _CONNECTION_SCOPED},
	# both apply (Frappe ANDs a doctype's conditions): chats stay their owner's
	"Copilot Conversation": ["kamra.authz.property_query_conditions",
	                         "kamra.authz.copilot_query_conditions"],
}

has_permission = {
	"Guest": "kamra.authz.guest_has_permission",
	"Itinerary": "kamra.authz.itinerary_has_permission",
	**{dt: "kamra.authz.property_has_permission" for dt in _PROPERTY_SCOPED},
	**{dt: "kamra.authz.connection_has_permission" for dt in _CONNECTION_SCOPED},
}

# Apartment access always requires explicit Property User Permissions, including
# generic REST/list/report reads; the legacy opt-in scope switch is irrelevant.
_APARTMENT_SCOPED = (
	"Apartment Lease", "Apartment Deposit Entry", "Apartment Meter Reading",
	"Apartment Work Order", "Apartment Billing Binding", "Apartment Billing Operation",
	"Apartment Work Evidence",
)
for _dt in _APARTMENT_SCOPED:
	permission_query_conditions[_dt] = "kamra.apartment_access.property_query_conditions"
	has_permission[_dt] = "kamra.apartment_access.property_has_permission"
permission_query_conditions["Apartment Work Order"] = "kamra.apartment_work_orders.work_order_query_conditions"
has_permission["Apartment Work Order"] = "kamra.apartment_work_orders.work_order_has_permission"
permission_query_conditions["Apartment Work Evidence"] = "kamra.apartment_work_orders.evidence_query_conditions"
has_permission["Apartment Work Evidence"] = "kamra.apartment_work_orders.evidence_has_permission"

# RR4 lists and personal details only travel through the capability-gated
# service API (no raw Desk/REST escape around masking or revoked rights).
for _rr4_record in ("RR4 Registration", "RR4 Export Batch", "RR4 Schedule"):
	permission_query_conditions[_rr4_record] = [
		"kamra.authz.property_query_conditions", "kamra.rr4_models.no_public_query",
	]
	has_permission[_rr4_record] = [
		"kamra.authz.property_has_permission", "kamra.rr4_models.no_public_access",
	]
permission_query_conditions["RR4 Batch Row"] = "kamra.rr4_models.no_public_query"
has_permission["RR4 Batch Row"] = "kamra.rr4_models.no_public_access"

# Beds24 credentials are tenant-bound even when the optional global
# property-scope setting is off. Retain the existing property guard too.
permission_query_conditions["PMS Company"] = "kamra.beds24_tenant.company_query_conditions"
has_permission["PMS Company"] = "kamra.beds24_tenant.company_has_permission"
permission_query_conditions["Channel Manager Connection"] = [
	"kamra.authz.property_query_conditions", "kamra.beds24_tenant.connection_query_conditions",
]
has_permission["Channel Manager Connection"] = [
	"kamra.authz.property_has_permission", "kamra.beds24_tenant.connection_has_permission",
]
for _beds24_record in ("Beds24 Booking Inbox", "Beds24 Booking State", "Beds24 Poll State",
                       "Beds24 DEV Snapshot", "Channel ARI Outbox"):
	permission_query_conditions[_beds24_record] = [
		"kamra.authz.property_query_conditions", "kamra.beds24_tenant.record_query_conditions",
	]
	has_permission[_beds24_record] = [
		"kamra.authz.property_has_permission", "kamra.beds24_tenant.record_has_permission",
	]
for _beds24_record in ("Channel Room Mapping", "Channel ARI State"):
	permission_query_conditions[_beds24_record] = [
		"kamra.authz.connection_query_conditions", "kamra.beds24_tenant.record_query_conditions",
	]
	has_permission[_beds24_record] = [
		"kamra.authz.connection_has_permission", "kamra.beds24_tenant.record_has_permission",
	]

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
	                "Service Ticket", "Laundry Order", "Agent Action Log")
}

# Guard original statement bytes before native File methods can move or
# delete them; doc_events alone run after those native side effects.
# Preserve cooperative inventory/payout mixins and all existing File events.
extend_doctype_class = globals().get("extend_doctype_class", {})
_statement_file_mixin = "kamra.ota_finance_file.ProtectedStatementFile"
_statement_file_mixins = extend_doctype_class.get("File")
_statement_file_mixins = ([_statement_file_mixins] if isinstance(_statement_file_mixins, str)
                          else list(_statement_file_mixins or []))
if _statement_file_mixin not in _statement_file_mixins:
	_statement_file_mixins.append(_statement_file_mixin)
extend_doctype_class["File"] = _statement_file_mixins
_statement_file_events = doc_events.setdefault("File", {})
_statement_file_guard = "kamra.ota_finance_reconciliation.protect_statement_file"
for _statement_file_event in ("validate", "on_trash", "before_rename"):
	_statement_file_handlers = _statement_file_events.get(_statement_file_event)
	_statement_file_handlers = ([_statement_file_handlers] if isinstance(_statement_file_handlers, str)
	                            else list(_statement_file_handlers or []))
	if _statement_file_guard not in _statement_file_handlers:
		_statement_file_handlers.append(_statement_file_guard)
	_statement_file_events[_statement_file_event] = _statement_file_handlers
del (_statement_file_mixin, _statement_file_mixins, _statement_file_events,
     _statement_file_guard, _statement_file_event, _statement_file_handlers)


# Financial evidence never inherits an explicit File share. These guards
# cover creation and retargeting, while ordinary File sharing is unchanged.
_statement_share_events = doc_events.setdefault("DocShare", {})
_statement_share_guard = "kamra.ota_finance_reconciliation.protect_statement_share"
for _statement_share_event in ("before_insert", "before_validate", "validate"):
	_statement_share_handlers = _statement_share_events.get(_statement_share_event)
	_statement_share_handlers = ([_statement_share_handlers] if isinstance(_statement_share_handlers, str)
	                             else list(_statement_share_handlers or []))
	if _statement_share_guard not in _statement_share_handlers:
		_statement_share_handlers.append(_statement_share_guard)
	_statement_share_events[_statement_share_event] = _statement_share_handlers
del (_statement_share_events, _statement_share_guard,
     _statement_share_event, _statement_share_handlers)

# The notification bell (kamra.notifications): a short line for the module
# that should know, written next to the realtime ping. The bell itself
# re-fetches when a new Kamra Notification is pinged.
for _dt, _events in {
	"Folio": {"on_update": "on_folio_update"},
	"Housekeeping Task": {"after_insert": "on_housekeeping_task_insert",
	                      "on_update": "on_housekeeping_task_update"},
	"Ingredient Ledger Entry": {"after_insert": "on_ingredient_ledger_insert"},
	"Laundry Order": {"after_insert": "on_laundry_order_insert"},
	"POS Order": {"after_insert": "on_pos_order_insert",
	              "on_update": "on_pos_order_update"},
	"Rate Plan": {"on_update": "on_rate_plan_update"},
	"Room Type": {"on_update": "on_room_type_update"},
	"Season": {"after_insert": "on_season_change", "on_update": "on_season_change"},
	"Service Ticket": {"after_insert": "on_service_ticket_insert",
	                   "on_update": "on_service_ticket_update"},
	"Venue Booking": {"after_insert": "on_venue_booking_insert",
	                  "on_update": "on_venue_booking_update"},
}.items():
	for _event, _fn in _events.items():
		_have = doc_events.setdefault(_dt, {}).get(_event)
		doc_events[_dt][_event] = ([_have] if _have else []) + [f"kamra.notifications.{_fn}"]
doc_events["Kamra Notification"] = {"after_insert": "kamra.realtime.notify"}

# A reservation booked/modified/cancelled moves availability, so fan the new
# numbers out to the channel manager (Pipeline 1). Runs alongside the realtime
# notify; best-effort and after-commit so it never affects the booking itself.
# The same changes are offered to integrators as outbound webhooks
# (reservation.*, guest.checked_in/out): queued in the transaction, sent
# after commit (kamra.webhooks).
doc_events["Reservation"] = {
	"validate": "kamra.rr4.protect_source_history",
	"after_insert": ["kamra.realtime.notify",
	                 "kamra.channel_manager.on_reservation_change",
	                 "kamra.webhooks.on_reservation_insert",
	                 "kamra.notifications.on_reservation_insert"],
	"on_update": ["kamra.realtime.notify",
	              "kamra.channel_manager.on_reservation_change",
	              "kamra.webhooks.on_reservation_update",
	              "kamra.ttlock.on_reservation_change",
	              "kamra.notifications.on_reservation_update"],
	"on_trash": ["kamra.ttlock.protect_reservation_delete", "kamra.realtime.notify"],
}

# What moves availability or price queues an ARI change for the connections
# with an outbox (kamra.channel_ari: only changes, in ranges, under the
# provider's rate limit). Reservations go through on_reservation_change.
for _doctype in ("Season", "Rate Restriction", "Rate Plan", "Room Type", "Hurdle Rate", "Rate Guardrail",
                 "Room", "Room Block", "Channel Room Mapping"):
	_events = doc_events.setdefault(_doctype, {})
	for _event in ("on_update", "after_insert", "on_trash"):
		_current = _events.get(_event) or []
		_events[_event] = ([_current] if isinstance(_current, str) else list(_current)) + [
			"kamra.channel_ari.on_ari_source_change"]
del _doctype, _events, _event, _current

# a unit added to (or moved between) unit types an owner holds joins
# that owner's scope at once (#639)
_room = doc_events.setdefault("Room", {})
for _event in ("after_insert", "on_update"):
	_current = _room.get(_event) or []
	_room[_event] = ([_current] if isinstance(_current, str) else list(_current)) + [
		"kamra.owners.on_room_change"]
del _room, _event, _current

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
# Frappe's setup wizard writes settings and a System Manager user; on a Kamra
# site only a System Manager may call it (see kamra.setup_guard).
override_whitelisted_methods = {
	"frappe.core.doctype.user.user.switch_theme": "kamra.desk_theme.switch_theme",
	"frappe.desk.page.setup_wizard.setup_wizard.setup_complete":
		"kamra.setup_guard.setup_complete",
	"frappe.desk.page.setup_wizard.setup_wizard.initialize_system_settings_and_user":
		"kamra.setup_guard.initialize_system_settings_and_user",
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

# Door lock connectors (kamra.door_lock). A vendor app adds its own:
# kamra_door_lock_adapters = {"acme": "acme_kamra.locks.AcmeAdapter"}
kamra_door_lock_adapters = {"manual": "kamra.door_lock.ManualAdapter", "ttlock": "kamra.ttlock.TTLockAdapter"}
kamra_guest_pin_bridge = ["kamra.guest_pin_bridge.factory"]

# Credentials/credential journals have an allowlisted Settings API, never raw REST.
for _ttlock_record in ("TTLock Connection", "TTLock Guest PIN"):
	permission_query_conditions[_ttlock_record] = "kamra.ttlock.no_raw_records"
	has_permission[_ttlock_record] = "kamra.ttlock.deny_raw_record"
del _ttlock_record

# Remote MCP + OAuth live at /mcp and /mcp/oauth/* (not the SPA).
page_renderer = ["kamra.mcp_http.MCPPageRenderer"]

# Request Events
# ----------------
# Preserve AioSell's Basic-auth header for the channel webhook before Frappe's
# own api-key auth rejects it (see kamra.channels.aiosell.preserve_webhook_auth).
before_request = [
	"kamra.channels.aiosell.preserve_webhook_auth",
	# the public demo shows the maintenance page while it rebuilds
	"kamra.demo_guard.block_while_rebuilding",
]
after_request = [
	"kamra.mcp_http.after_request",
	# every service account call goes in the Agent Action Log
	"kamra.service_accounts.after_request",
]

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

auth_hooks = [
	"kamra.mcp_http.authenticate",
	# a service account key reaches only its scoped endpoints (after the
	# key has been resolved to its user, before the endpoint runs)
	"kamra.service_accounts.enforce_scope",
]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

# Manual payout records contain private recipient/proof data. Custom endpoints
# enforce AP action permissions plus fail-closed Property grants; raw access
# cannot expose the record or bypass the approval/payment actions.
permission_query_conditions["Vendor Bill"] = [
    "kamra.authz.property_query_conditions", "kamra.manual_payout.bill_query_conditions",
]
has_permission["Vendor Bill"] = [
    "kamra.authz.property_has_permission", "kamra.manual_payout.bill_has_permission",
]
permission_query_conditions["File"] = "kamra.manual_payout.file_query_conditions"
has_permission["File"] = "kamra.manual_payout.file_has_permission"
for _event in ("before_insert", "before_validate", "validate"):
    _existing = doc_events.setdefault("File", {}).get(_event)
    doc_events["File"][_event] = ([_existing] if isinstance(_existing, str) else list(_existing or [])) + [
        "kamra.manual_payout.protect_evidence",
    ]
for _doctype in ("File", "Vendor Bill"):
    _existing = doc_events.setdefault(_doctype, {}).get("on_trash")
    doc_events[_doctype]["on_trash"] = ([_existing] if isinstance(_existing, str) else list(_existing or [])) + [
        "kamra.manual_payout.protect_delete",
    ]
for _doctype in ("File", "Vendor Bill"):
    _existing = doc_events.setdefault(_doctype, {}).get("before_rename")
    doc_events[_doctype]["before_rename"] = ([_existing] if isinstance(_existing, str) else list(_existing or [])) + [
        "kamra.manual_payout.protect_rename",
    ]
del _event, _existing, _doctype

# File doc_events run after the native controller. Guard proof bytes first,
# preserving cooperative extensions such as Hotel Finance's statement guard.
extend_doctype_class = globals().get("extend_doctype_class", {})
_payout_file_mixin = "kamra.manual_payout_file.ProtectedManualPayoutFile"
_file_mixins = extend_doctype_class.get("File", [])
_file_mixins = [_file_mixins] if isinstance(_file_mixins, str) else list(_file_mixins)
if _payout_file_mixin not in _file_mixins:
	_file_mixins.append(_payout_file_mixin)
extend_doctype_class["File"] = _file_mixins
del _payout_file_mixin, _file_mixins


# DocShare read fallback must not expose private manual payout records/proof.
# Preserve other bounded guards, including Hotel Finance statement protection.
_payout_share_events = doc_events.setdefault("DocShare", {})
for _payout_share_event in ("before_insert", "before_validate", "validate"):
	_payout_share_handlers = _payout_share_events.get(_payout_share_event)
	_payout_share_handlers = ([_payout_share_handlers] if isinstance(_payout_share_handlers, str)
	 else list(_payout_share_handlers or []))
	if "kamra.manual_payout.protect_share" not in _payout_share_handlers:
		_payout_share_handlers.append("kamra.manual_payout.protect_share")
	_payout_share_events[_payout_share_event] = _payout_share_handlers
del _payout_share_events, _payout_share_event, _payout_share_handlers

# Preparation-only quota: no inventory class mixin or mutation events are wired.
# before_validate runs even for ignore_validate and on custom controllers.
_policy_events = doc_events.setdefault("Nightly Sales Policy", {})
for _event, _handler in (("before_validate", "kamra.nightly_quota.validate_policy"),
                         ("on_trash", "kamra.nightly_quota.guard_policy_delete")):
	_handlers = _policy_events.get(_event) or []
	_handlers = [_handlers] if isinstance(_handlers, str) else list(_handlers)
	if _handler not in _handlers:
		_handlers.append(_handler)
	_policy_events[_event] = _handlers
before_migrate = ["kamra.nightly_quota.assert_preparation_migration_safe"]
del _policy_events, _event, _handler, _handlers

# Beds24 allocation admission needs property-before-document locks, including first opt-in.
# The preparation-only nightly quota remains closed and is not wired here.
extend_doctype_class = globals().get("extend_doctype_class", {})
for _pool_doctype in ("Reservation", "Room", "Room Block", "Channel Manager Connection",
                      "Channel Room Mapping", "Apartment Lease", "Room Type",
                      "Sellable Unit", "Group Booking"):
	_pool_mixins = extend_doctype_class.get(_pool_doctype, [])
	_pool_mixins = [_pool_mixins] if isinstance(_pool_mixins, str) else list(_pool_mixins)
	_pool_mixin = "kamra.channel_room_pool_config.ExplicitDailyInventoryLockMixin"
	if _pool_mixin not in _pool_mixins:
		_pool_mixins.append(_pool_mixin)
	extend_doctype_class[_pool_doctype] = _pool_mixins
for _pool_doctype in ("Property", "Room Type", "Sellable Unit", "Group Booking"):
	_pool_events = doc_events.setdefault(_pool_doctype, {})
	_pool_handlers = _pool_events.get("before_validate", [])
	_pool_handlers = [_pool_handlers] if isinstance(_pool_handlers, str) else list(_pool_handlers)
	_pool_handlers.append("kamra.channel_room_pool_config.guard_inventory_structure")
	_pool_events["before_validate"] = _pool_handlers
del _pool_doctype, _pool_mixins, _pool_mixin, _pool_events, _pool_handlers

_pool_cmc = doc_events.setdefault("Channel Manager Connection", {})
_pool_cmc["before_validate"] = "kamra.channel_room_pool_config.validate_connection_config"
_pool_cmc["before_rename"] = "kamra.channel_room_pool_config.guard_pool_identity"
_pool_rt = doc_events.setdefault("Room Type", {})
_pool_rt["before_rename"] = "kamra.channel_room_pool_config.guard_pool_identity"
_pool_rt["on_trash"] = ([_pool_rt["on_trash"]] if isinstance(_pool_rt.get("on_trash"), str)
                       else list(_pool_rt.get("on_trash") or [])) + ["kamra.channel_room_pool_config.guard_pool_identity"]
_pool_rt["before_validate"].append("kamra.channel_room_pool_config.guard_room_type_update")
del _pool_cmc, _pool_rt

_pool_map_events = doc_events.setdefault("Channel Room Mapping", {})
_pool_map_events["before_validate"] = "kamra.channel_room_pool_config.guard_mapping_change"
for _pool_doctype, _pool_guard in (
    ("Reservation", "kamra.channel_room_pool.validate_reservation_pool"),
    ("Room", "kamra.channel_room_pool.validate_room_pool_change"),
    ("Apartment Lease", "kamra.channel_room_pool.validate_apartment_pool_change"),
):
	_pool_events = doc_events.setdefault(_pool_doctype, {})
	_pool_handlers = _pool_events.get("before_validate", [])
	_pool_handlers = [_pool_handlers] if isinstance(_pool_handlers, str) else list(_pool_handlers)
	if _pool_guard not in _pool_handlers:
		_pool_handlers.append(_pool_guard)
	_pool_events["before_validate"] = _pool_handlers
del _pool_map_events, _pool_doctype, _pool_guard, _pool_events, _pool_handlers
