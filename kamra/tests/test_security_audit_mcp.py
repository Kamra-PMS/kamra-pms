"""Security audit run 1: MCP tokens, property switches, provider redaction
and the cashier PIN. Needs a Frappe site (IntegrationTestCase)."""

from __future__ import annotations

from unittest.mock import Mock, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from kamra import authz, mcp_access, mcp_oauth, mcp_tools
from kamra.assistant_privacy import scrub_for_llm
from kamra.tests.audit_fixtures import ensure_user
from kamra.tests.fixtures import PROPERTY, build, ensure_roles_and_users

STAFF = "ut.secaudit.fd@test.local"
AGENT = "ut.secaudit.agent@test.local"


class TestSecurityAuditMCP(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture seeds as admin
		ensure_roles_and_users()
		build()
		mcp_access.ensure_roles()
		ensure_user(STAFF, ["Front Desk", "MCP Manage"])
		frappe.db.set_value("User", STAFF, "enabled", 1)
		for key in ("kamra_cashier_unlock", "kamra_supervisor_pin_fails"):
			frappe.cache.delete_value(f"{key}:{STAFF}")

	def tearDown(self):
		frappe.flags.kamra_agent_call = None
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture restores admin

	def _pin(self, pin="1234"):
		frappe.db.delete("Cashier PIN", {"name": STAFF})
		frappe.get_doc({"doctype": "Cashier PIN", "user": STAFF, "pin": pin,
		                "must_reset": 0}).insert(ignore_permissions=True)

	def test_disabled_user_loses_mcp_bearer_and_refresh(self):
		grant = frappe.get_doc({
			"doctype": "MCP OAuth Grant", "user": STAFF, "property": PROPERTY,
			"redirect_uri": "https://claude.ai/api/mcp/auth_callback", "scope": "kamra.mcp",
			"code_hash": mcp_oauth.hash_token("spent"),
			"code_expires": add_to_date(now_datetime(), minutes=5), "revoked": 0,
		}).insert(ignore_permissions=True)
		_, tokens = mcp_oauth._issue_tokens(grant)
		self.assertTrue(mcp_oauth.lookup_access_token(tokens["access_token"]))
		frappe.db.set_value("User", STAFF, "enabled", 0)
		self.assertIsNone(mcp_oauth.lookup_access_token(tokens["access_token"]))
		status, body = mcp_oauth.handle_token({
			"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
		self.assertEqual((status, body["error"]), (400, "invalid_grant"))

	def test_mcp_call_refuses_another_propertys_property_or_record(self):
		other = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST SecAudit Other " + frappe.generate_hash(length=6)}).insert(
			ignore_permissions=True).name
		outlet = frappe.get_doc({"doctype": "POS Outlet", "property": other,
			"outlet_name": "Bar"}).insert(ignore_permissions=True).name
		endpoint = Mock(return_value={})
		with patch.object(mcp_tools, "tool_allowed", return_value=True), \
				patch.object(mcp_tools, "module_allowed", return_value=True), \
				patch.object(mcp_tools, "resolve_endpoint", return_value=endpoint):
			with self.assertRaisesRegex(frappe.PermissionError, "another property"):
				mcp_tools.call_tool(mcp_tools.BY_NAME["pos_menu"], {"outlet": outlet}, PROPERTY)
			with self.assertRaisesRegex(frappe.PermissionError, "works for"):
				mcp_tools.call_tool(mcp_tools.BY_NAME["import_bookings"],
				                    {"bookings": [], "property": other}, PROPERTY)
		endpoint.assert_not_called()

	def test_mcp_call_refuses_a_trip_or_transfer_reaching_another_property(self):
		other = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST SecAudit Trip " + frappe.generate_hash(length=6)}).insert(
			ignore_permissions=True).name
		trip = "ITN-TEST-" + frappe.generate_hash(length=6)
		stay = "RES-TEST-" + frappe.generate_hash(length=6)
		# bare rows: the check reads only which property each leg is at
		frappe.get_doc({"doctype": "Itinerary", "name": trip}).db_insert()
		frappe.get_doc({"doctype": "Reservation", "name": stay, "property": PROPERTY,
		                "itinerary": trip}).db_insert()
		endpoint = Mock(return_value={})
		call = mcp_tools.call_tool
		with patch.object(mcp_tools, "tool_allowed", return_value=True), \
				patch.object(mcp_tools, "module_allowed", return_value=True), \
				patch.object(mcp_tools, "resolve_endpoint", return_value=endpoint):
			# every leg here: let through
			call(mcp_tools.BY_NAME["get_itinerary"], {"itinerary": trip}, PROPERTY)
			call(mcp_tools.BY_NAME["quote_itinerary"], {"legs": [{"property": PROPERTY}]}, PROPERTY)
			with self.assertRaisesRegex(frappe.PermissionError, "works for"):
				call(mcp_tools.BY_NAME["quote_itinerary"],
				     {"legs": [{"property": PROPERTY}, {"property": other}]}, PROPERTY)
			frappe.db.set_value("Reservation", stay, "property", other)
			with self.assertRaisesRegex(frappe.PermissionError, "another property"):
				call(mcp_tools.BY_NAME["get_itinerary"], {"itinerary": trip}, PROPERTY)
			with self.assertRaisesRegex(frappe.PermissionError, "another property"):
				call(mcp_tools.BY_NAME["transfer_folio_charge"],
				     {"to_reservation": stay}, PROPERTY)
		self.assertEqual(endpoint.call_count, 2)

	def test_precheckin_token_never_reaches_the_provider(self):
		out = scrub_for_llm({"arrivals": [{"name": "R1", "precheckin_token": "x" * 32}]},
		                    strict=False)
		self.assertEqual(out["arrivals"][0]["precheckin_token"], "[redacted]")
		self.assertEqual(out["arrivals"][0]["name"], "R1")

	def test_human_behind_the_copilot_still_needs_the_cashier_pin(self):
		frappe.db.set_value("Property", PROPERTY, "require_cashier_pin", 1)
		self._pin()
		ensure_user(AGENT, ["Kamra Agent"])
		frappe.flags.kamra_agent_call = "Chat"
		frappe.set_user(STAFF)  # nosemgrep: frappe-setuser -- a human using the copilot
		with self.assertRaisesRegex(frappe.ValidationError, "PIN_REQUIRED"):
			authz.require_cashier_pin(PROPERTY, "1234")  # a PIN typed to the AI is not taken
		frappe.cache.set_value(f"kamra_cashier_unlock:{STAFF}", 1, expires_in_sec=60)
		authz.require_cashier_pin(PROPERTY)  # unlocked on screen: passes
		frappe.set_user(AGENT)  # nosemgrep: frappe-setuser -- the agent identity itself
		authz.require_cashier_pin(PROPERTY)

	def test_pin_lockout_survives_the_refused_requests_rollback(self):
		self._pin()
		max_attempts = authz._pin_policy(PROPERTY)[0]
		for _ in range(max_attempts):
			frappe.db.savepoint("pin_try")
			with self.assertRaises(frappe.ValidationError):
				authz._check_user_pin(STAFF, "0000", PROPERTY)
			frappe.db.rollback(save_point="pin_try")  # what a refused request does
		with self.assertRaisesRegex(frappe.ValidationError, "PIN_LOCKED"):
			authz._check_user_pin(STAFF, "1234", PROPERTY)
