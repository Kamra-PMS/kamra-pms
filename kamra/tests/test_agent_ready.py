"""The booking page for search engines and AI assistants (kamra.agent_ready)."""

import json
import re
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import agent_ready


class TestAgentReady(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test
		frappe.db.set_value("Property", {"name": ["is", "set"]}, "booking_engine_enabled", 0)
		self.property = frappe.get_doc({"doctype": "Property", "property_name": "Agent Ready Inn " + frappe.generate_hash(length=8),
			"booking_engine_enabled": 1}).insert(ignore_permissions=True).name
		self.room_type = frappe.get_doc({"doctype": "Room Type", "property": self.property,
			"room_type_code": "AD", "room_type_name": "Agent Double", "base_price": 1000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": self.property,
			"room_type": self.room_type, "room_number": "101"}).insert(ignore_permissions=True)
		frappe.db.set_value("Property", self.property, {
			"booking_engine_enabled": 1, "disabled": 0, "country": "Lao PDR" if frappe.db.exists("Country", "Lao PDR") else "Samoa",
			"showcase_description": "Quiet </script><b>rooms</b>"})
		frappe.clear_document_cache("Property", self.property)
		demo = frappe.db.get_default("kamra_demo_mode")
		frappe.db.set_default("kamra_demo_mode", "0")
		self.addCleanup(frappe.db.set_default, "kamra_demo_mode", demo)

	def rpc(self, method, **params):
		reply, status = agent_ready.guest_mcp("POST", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
		self.assertEqual(status, 200)
		return reply

	def test_structured_data_is_the_hotels_own_and_cannot_break_out(self):
		script, text = agent_ready.head_and_body(self.property, False)
		self.assertEqual(script.count("</script>"), 1)
		hotel = json.loads(re.search(r">(\{.*\})</script>", script, re.S).group(1))["@graph"][0]
		self.assertNotEqual(hotel["address"]["addressCountry"], "IN")
		self.assertEqual(len(hotel["address"]["addressCountry"]), 2)
		self.assertIn("{check_in}/{check_out}/{adults}/{children}", hotel["potentialAction"]["target"]["urlTemplate"])
		self.assertNotIn("<b>", text)
		self.assertIn("Agent Double", text)

	def test_files_are_served_only_while_a_booking_page_is_live(self):
		page = agent_ready.AgentPageRenderer("llms.txt")
		self.assertTrue(page.can_render())
		self.assertFalse(agent_ready.AgentPageRenderer("other.txt").can_render())
		body = page.render().get_data(as_text=True)
		self.assertIn("Agent Ready Inn", body)
		self.assertIn("/mcp/guest", body)
		self.assertIn("/kamra/book", agent_ready.AgentPageRenderer("hotel-sitemap.xml").render().get_data(as_text=True))
		frappe.db.set_default("kamra_demo_mode", "1")      # a made-up hotel stays out of search
		self.assertFalse(agent_ready.AgentPageRenderer("llms.txt").can_render())
		frappe.db.set_default("kamra_demo_mode", "0")
		frappe.db.set_value("Property", self.property, "booking_engine_enabled", 0)
		self.assertFalse(agent_ready.AgentPageRenderer("llms.txt").can_render())

	def test_a_robots_txt_the_site_wrote_itself_stays(self):
		self.assertTrue(agent_ready.AgentPageRenderer("robots.txt").can_render())
		with patch.object(frappe.db, "get_single_value", return_value="User-agent: *\nDisallow: /"):
			self.assertFalse(agent_ready.AgentPageRenderer("robots.txt").can_render())

	def test_an_assistant_gets_live_totals_and_a_link_but_never_books(self):
		names = [t["name"] for t in self.rpc("tools/list")["result"]["tools"]]
		self.assertEqual(names, ["hotel_info", "search_stay"])
		before = frappe.db.count("Reservation")
		check_in, check_out = add_days(nowdate(), 20), add_days(nowdate(), 22)
		with patch.object(agent_ready, "assistant", return_value="claude"):
			out = self.rpc("tools/call", name="search_stay", arguments={"check_in": check_in, "check_out": check_out})
		room = out["result"]["structuredContent"]["rooms"][0]
		self.assertTrue(room["available"], out)
		self.assertGreater(room["options"][0]["total_with_tax"], 0)
		link = room["options"][0]["booking_link"]
		self.assertIn(f"/kamra/book/{check_in}/{check_out}/2/0?", link)
		self.assertIn("src=claude", link)
		self.assertEqual(frappe.db.count("Reservation"), before)

	def test_bad_calls_say_why_and_show_nothing_internal(self):
		for args in ({"check_in": "2020-01-01", "check_out": "2020-01-02"}, {"check_in": "soon", "check_out": "later"},
		             {"check_in": add_days(nowdate(), 1), "check_out": add_days(nowdate(), 2), "property": "Nope"}, {}):
			out = self.rpc("tools/call", name="search_stay", arguments=args)["result"]
			self.assertTrue(out["isError"], out)
			self.assertNotIn("Traceback", out["content"][0]["text"])
		self.assertTrue(self.rpc("tools/call", name="book", arguments={})["result"]["isError"])
		self.assertIn("error", self.rpc("resources/list"))
		self.assertEqual(agent_ready.guest_mcp("GET", None)[1], 405)
		self.assertEqual(agent_ready.guest_mcp("POST", {"jsonrpc": "2.0", "method": "notifications/initialized"}), (None, 202))

	def test_only_programs_that_say_who_they_are_are_counted(self):
		with patch("frappe.deferred_insert.deferred_insert") as put:
			agent_ready.log_read("book")      # no request, no name
			self.assertFalse(put.called)
			agent_ready.log_read("book", "chatgpt")
		self.assertEqual(put.call_args[0][1][0], {"path": "book", "source": agent_ready.READ_LOG, "medium": "chatgpt"})
		for ua, name in (("Mozilla/5.0; compatible; GPTBot/1.2", "chatgpt"), ("Claude-User/1.0", "claude"),
		                 ("Mozilla/5.0 (iPhone) Safari/604.1", None)):
			with patch.object(frappe.local, "request", frappe._dict(headers={"User-Agent": ua}), create=True):
				self.assertEqual(agent_ready.assistant(), name)

	def test_links_keep_their_tag_through_the_short_address(self):
		rules = {r["source"]: r for r in frappe.get_hooks("website_redirects")}
		for source in (r"/book$", r"/book/(.*)", r"/stay$", r"/stay/(.*)"):
			self.assertTrue(rules[source].get("forward_query_parameters"), source)
