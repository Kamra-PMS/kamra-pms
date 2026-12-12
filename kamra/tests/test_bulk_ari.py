"""Many prices and restrictions in one call, and channel sync issues (#538).

rates.bulk_update checks every row with the Rate calendar's own checks and
saves all of them or none; channel_manager.sync_issues reads what the System
Health of a channel connection would tell an agent. Both are MCP tools."""

from __future__ import annotations

import frappe

from kamra import channel_manager, rates
from kamra.mcp_tools import BY_NAME, annotations, mcp_tool_list, tool_allowed
from kamra.tests.audit_fixtures import TODAY, AuditTestCase, d, ensure_user, make_property, make_room_type

P = "UT Bulk ARI"
DESK = "ut.bulk.desk@test.local"
MANAGER = "ut.bulk.revenue@test.local"


class BulkUpdateTest(AuditTestCase):
	properties = (P,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date")
		make_property(P, business_date=TODAY)
		self.std = make_room_type(P, "STD", base_price=1000)
		self.dlx = make_room_type(P, "DLX", base_price=2000)

	def seasons(self):
		return frappe.db.count("Season", {"property": P})

	def restrictions(self):
		return frappe.db.count("Rate Restriction", {"property": P})

	def rate(self, rt, day):
		cal = rates.rate_calendar(P, day, days=1)
		return [r for r in cal["room_types"] if r["room_type"] == rt][0]["nights"][0]

	def test_every_row_is_saved(self):
		out = rates.bulk_update(P, [
			{"room_type": "STD", "start_date": d(1), "end_date": d(3), "price": 1500},
			{"room_type": self.dlx, "start_date": d(1), "end_date": d(7), "days_of_week": "sat,sun",
			 "percent": 10},
			{"room_type": "DLX", "start_date": d(10), "end_date": d(12), "stop_sell": 1,
			 "min_nights": 2},
		])
		self.assertTrue(out["ok"], out)
		self.assertEqual([r["nights"] for r in out["rows"]], [3, 2, 3])
		self.assertEqual(self.seasons(), 5)
		self.assertEqual(self.rate(self.std, d(2))["rate"], 1500.0)
		self.assertEqual(self.rate(self.dlx, d(3))["rate"], 2200.0)  # d(3) is a Saturday
		self.assertEqual(self.rate(self.dlx, d(2))["rate"], 2000.0)
		r = frappe.get_doc("Rate Restriction", out["rows"][2]["restriction"])
		self.assertEqual((r.room_type, r.stop_sell, r.min_nights), (self.dlx, 1, 2))
		self.assertTrue(self.rate(self.dlx, d(11))["restrictions"][0]["stop_sell"])
		# clear_price takes the nights back to the rate card
		out = rates.bulk_update(P, frappe.as_json([
			{"room_type": "STD", "start_date": d(1), "end_date": d(3), "clear_price": 1}]))
		self.assertEqual(out["rows"][0]["cleared"], 3)
		self.assertEqual(self.rate(self.std, d(2))["rate"], 1000.0)

	def test_one_bad_row_saves_none_and_every_bad_row_is_named(self):
		frappe.get_doc({"doctype": "Rate Guardrail", "property": P, "room_type": self.std,
		                "floor_price": 800, "ceiling_price": 1200}).insert(ignore_permissions=True)
		out = rates.bulk_update(P, [
			{"room_type": "DLX", "start_date": d(1), "end_date": d(2), "price": 2500},
			{"room_type": "STD", "start_date": d(1), "end_date": d(2), "price": 1500},  # over the ceiling
			{"room_type": "DLX", "start_date": d(5), "end_date": d(5), "min_nights": 3, "max_nights": 2},
			{"room_type": "NOPE", "start_date": d(1), "end_date": d(1), "price": 10},
			{"room_type": "DLX", "start_date": d(2), "end_date": d(2), "percent": 5},  # row 0 prices it
			{"room_type": "DLX", "start_date": d(1), "end_date": d(1)},
			{"room_type": "DLX", "start_date": d(-5), "end_date": d(-5), "price": 2100},  # before today
		])
		self.assertFalse(out["ok"])
		self.assertEqual([e["row"] for e in out["errors"]], [1, 2, 3, 4, 5, 6])
		self.assertIn("ceiling", out["errors"][0]["error"])
		self.assertIn("Row 0", out["errors"][3]["error"])
		self.assertEqual((self.seasons(), self.restrictions()), (0, 0))

	def test_dry_run_checks_but_saves_nothing(self):
		rows = [{"room_type": "STD", "start_date": d(1), "end_date": d(2), "price": 1500, "stop_sell": 1}]
		out = rates.bulk_update(P, rows, dry_run=1)
		self.assertEqual(out, {"ok": True, "dry_run": True,
		                       "rows": [{"row": 0, "nights": 2, "restriction": True}]})
		self.assertEqual((self.seasons(), self.restrictions()), (0, 0))

	def test_what_is_not_a_list_of_rows_is_refused(self):
		for rows in ([], "nonsense", [{"room_type": "STD"}] * 201):
			with self.subTest(rows=str(rows)[:40]), self.assertRaises(frappe.ValidationError):
				rates.bulk_update(P, rows)
		out = rates.bulk_update(P, [{"room_type": "STD", "start_date": d(1), "end_date": d(1),
		                             "price": 1, "colour": "red"}])
		self.assertIn("colour", out["errors"][0]["error"])

	def test_the_front_desk_cannot_bulk_update_and_a_revenue_manager_can(self):
		ensure_user(DESK, ["Front Desk"])
		ensure_user(MANAGER, ["Revenue Manager"])
		row = [{"room_type": "STD", "start_date": d(1), "end_date": d(1), "price": 1100, "stop_sell": 1}]
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- the role under test
		with self.assertRaises(frappe.PermissionError):
			rates.bulk_update(P, row)
		frappe.set_user(MANAGER)  # nosemgrep: frappe-setuser -- the role under test
		self.assertTrue(rates.bulk_update(P, row)["ok"])
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- check what was saved
		self.assertEqual((self.seasons(), self.restrictions()), (1, 1))


class SyncIssuesTest(AuditTestCase):
	properties = (P,)

	def setUp(self):
		super().setUp()
		make_property(P, business_date=TODAY)
		self.conn = frappe.get_doc({"doctype": "Channel Manager Connection", "property": P,
		                            "provider": "AioSell", "active": 1,
		                            "external_property_id": "ut-bulk"}).insert(ignore_permissions=True).name
		# Error Log rows commit on their own and outlive the test's rollback; a
		# reused connection name would read an earlier run's errors
		frappe.db.delete("Error Log", {"method": ("like", f"%{self.conn}%")})

	def outbox(self, status, **kw):
		return frappe.get_doc({"doctype": "Channel ARI Outbox", "connection": self.conn, "property": P,
		                       "status": status, "kinds": "both", "date_from": d(0), "date_to": d(5),
		                       **kw}).insert(ignore_permissions=True)

	def test_errors_and_warnings_of_each_connection(self):
		self.assertEqual(channel_manager.sync_issues(P)["errors"], 0)
		frappe.db.set_value("Channel Manager Connection", self.conn, "last_push_status", "FAILED: 401")
		self.outbox("Failed", detail="HTTP 500", attempts=5)
		self.outbox("Sent", detail="Rejected: std 2031-03-12 (rate: too low)")
		self.outbox("Pending", attempts=2)
		frappe.log_error(title=f"ARI push failed: {self.conn}", message="boom")
		out = channel_manager.sync_issues(P)
		conn = out["connections"][0]
		self.assertEqual(sorted(e["kind"] for e in conn["errors"]),
		                 ["error_log", "last_push", "outbox_failed"])
		self.assertEqual(sorted(w["kind"] for w in conn["warnings"]),
		                 ["no_mappings", "rejected", "retrying"])
		self.assertEqual((out["errors"], out["warnings"]), (3, 3))

	def test_the_front_desk_may_read_them(self):
		ensure_user(DESK, ["Front Desk"])
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- the role under test
		self.assertEqual(len(channel_manager.sync_issues(P)["connections"]), 1)


class McpToolsTest(AuditTestCase):
	properties = ()

	def test_both_tools_are_listed_and_sync_issues_is_read_only(self):
		listed = {t["name"]: t for t in mcp_tool_list()}
		self.assertTrue(listed["channel_sync_issues"]["annotations"]["readOnlyHint"])
		self.assertFalse(BY_NAME["channel_sync_issues"].mutating)
		self.assertFalse(annotations(BY_NAME["bulk_update_rates"])["readOnlyHint"])
		self.assertEqual(listed["bulk_update_rates"]["inputSchema"]["required"], ["rows"])
		self.assertTrue(tool_allowed(BY_NAME["channel_sync_issues"], {"Front Desk"}))
		self.assertFalse(tool_allowed(BY_NAME["bulk_update_rates"], {"Front Desk"}))
		self.assertTrue(tool_allowed(BY_NAME["bulk_update_rates"], {"Revenue Manager"}))
