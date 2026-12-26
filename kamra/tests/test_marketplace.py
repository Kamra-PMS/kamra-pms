"""Marketplace: cards say what is true, integration requests reach the hub
(and queue when it can't be reached), and HeyKoala is a listed app."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from kamra import apps, marketplace, public_api
from kamra.authz import act_as

HOME = "TEST MKT Home"
ADMIN = "mkt.admin@test.local"
KEY = "test-mkt-pms-bridge"
TITLE = "Test MKT PMS bridge"


def _property(name: str) -> str:
	if not frappe.db.exists("Property", name):
		frappe.get_doc({"doctype": "Property", "property_name": name}).insert(
			ignore_permissions=True)
	return name


def _user(email: str, *roles: str) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc({
			"doctype": "User", "email": email, "first_name": "Mkt", "enabled": 1,
			"user_type": "System User", "send_welcome_email": 0,
			"roles": [{"role": r} for r in roles],
		}).insert(ignore_permissions=True)
	return email


def _card(cats, name):
	for cat in cats:
		for card in cat["cards"]:
			if card["name"] == name:
				return card
	return None


def _hub(method, body):
	"""The hub in-process: kamrapms.com runs the same public_api."""
	with patch.dict(frappe.conf, {"kamra_hosting_enquiry": 1}):
		return getattr(public_api, method)(**body)


def _down(method, body):
	raise ConnectionError("hub unreachable")


class TestMarketplace(IntegrationTestCase):
	def setUp(self):
		self.prop = _property(HOME)
		_user(ADMIN, "Hotel Admin")
		frappe.db.set_default(marketplace.SEND_OFF_KEY, "0")
		frappe.cache().delete_value(apps.CATALOG_CACHE)
		self.enqueued = []
		self.patches = [patch.object(frappe, "enqueue",
		                             lambda *a, **kw: self.enqueued.append(kw.get("name")))]
		for p in self.patches:
			p.start()

	def tearDown(self):
		for p in self.patches:
			p.stop()
		marketplace.use_transport(None)
		frappe.db.delete("Integration Request", {"integration": ["like", "test-mkt%"]})
		frappe.db.delete("Hosting Enquiry", {"integration": ["like", "test-mkt%"]})
		frappe.db.delete("MCP OAuth Grant", {"client": "test-mkt"})
		frappe.db.delete("Channel Provider Connection", {"property": HOME})
		frappe.db.set_default(marketplace.SEND_OFF_KEY, "0")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the hub endpoint commits; undo its rows

	# --- cleanup ----------------------------------------------------------------

	def test_cards_say_what_is_true(self):
		with act_as(ADMIN):
			cats = marketplace.registry(self.prop)
		self.assertEqual(_card(cats, "ERPNext bridge")["status"], "included")
		self.assertEqual(_card(cats, "India")["detail"], "Built in")
		enterprise = _card(cats, "Kamra Enterprise")
		self.assertNotIn("HeyKoala", enterprise["blurb"])

	def test_kamra_apps_follow_settings_and_the_cloud_plan(self):
		with act_as(ADMIN):
			cats = marketplace.registry(self.prop)
		self.assertEqual(_card(cats, "Banquets & Groups")["status"], "included")
		self.assertEqual(_card(cats, "Booking Engine")["status"], "included")
		self.assertEqual(_card(cats, "Phones")["status"], "included")  # self-hosted: every app
		names = [c["name"] for cat in cats for c in cat["cards"]]
		self.assertNotIn("Kamra Agent", names)  # it is under Bring your own AI
		# the hub writes a comma-separated string; a JSON list in site_config must work too
		for allowed in ("front-desk,finance", ["front-desk", "finance"]):
			with patch.dict(frappe.local.conf, {"kamra_allowed_modules": allowed}), \
			     act_as(ADMIN):
				cats = marketplace.registry(self.prop)
			self.assertEqual(_card(cats, "Finance")["status"], "included")
			locked = _card(cats, "Banquets & Groups")
			self.assertEqual(locked["status"], "locked")
			self.assertTrue(locked["url"].startswith("https://"))
			phones = _card(cats, "Phones")
			self.assertEqual(phones["status"], "locked")
			self.assertTrue(phones["url"].startswith("https://"))
		with patch.dict(frappe.local.conf, {"kamra_allowed_modules": "front-desk,finance,phones"}), \
		     act_as(ADMIN):
			cats = marketplace.registry(self.prop)
		self.assertEqual(_card(cats, "Phones")["status"], "included")
		self.assertEqual(_card(cats, "Finance")["status"], "included")

	def test_connect_claude_needs_a_real_mcp_session(self):
		frappe.db.set_value("User", ADMIN, "api_key", "test-mkt-key")
		with act_as(ADMIN):
			self.assertEqual(_card(marketplace.registry(self.prop), "Connect Claude (MCP)")["status"],
			                 "available")
		grant = frappe.get_doc({
			"doctype": "MCP OAuth Grant", "user": ADMIN, "property": self.prop,
			"client": "test-mkt", "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
			"scope": "kamra", "revoked": 0}).insert(ignore_permissions=True, ignore_links=True)
		with act_as(ADMIN):
			self.assertEqual(_card(marketplace.registry(self.prop), "Connect Claude (MCP)")["status"],
			                 "available")  # authorised but never used
		grant.db_set("last_used", frappe.utils.now_datetime())
		with act_as(ADMIN):
			self.assertEqual(_card(marketplace.registry(self.prop), "Connect Claude (MCP)")["status"],
			                 "connected")

	# --- HeyKoala ----------------------------------------------------------------

	def test_heykoala_is_a_connected_app_from_the_bundled_list(self):
		bundled = apps.bundled_catalog()
		if not bundled:
			self.skipTest("marketplace/apps.json is not shipped on this bench")
		hk = next(a for a in bundled if a["app_id"] == "heykoala")
		self.assertFalse(hk["verified"])
		self.assertEqual(hk["by"], "HeyKoala")
		with act_as(ADMIN):
			card = _card(marketplace.registry(self.prop), "HeyKoala")
		self.assertEqual(card["kind"], "app")
		self.assertFalse(card["verified"])
		self.assertEqual(card["status"], "available")

	def test_connect_heykoala_still_works(self):
		with act_as(ADMIN):
			out = marketplace.connect_heykoala(self.prop, "WhatsApp", "+15550001111")
		self.assertTrue(out["webhook_secret"])
		self.assertTrue(out["webhook_url"].endswith("kamra.agents_channels.messaging_webhook"))

	# --- requests become leads --------------------------------------------------

	def test_a_request_reaches_the_hub_and_a_second_hotel_adds_a_vote(self):
		marketplace.use_transport(_hub)
		with act_as(ADMIN):
			out = marketplace.request_integration(self.prop, TITLE, vendor="Acme", why="Night audit",
			                                      urgency="Now", would_pay="Yes")
		self.assertTrue(out["sending"])
		self.assertEqual(self.enqueued, [out["name"]])
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "integration_request", "reference_name": out["name"]}))
		self.assertTrue(marketplace.send_request(out["name"]))
		row = frappe.get_doc("Integration Request", out["name"])
		self.assertEqual((row.sent, row.votes, row.hub_status), (1, 1, "Received"))
		lead = frappe.get_doc("Hosting Enquiry", row.hub_ref)
		self.assertEqual((lead.interest, lead.integration), ("Integration request", KEY))
		self.assertIn("Vendor: Acme", lead.message)

		# the same hotel asking again is not a second vote
		self.assertEqual(_hub("integration_request", marketplace._payload(row))["votes"], 1)
		# another hotel asks for the same thing: a vote
		other = {**marketplace._payload(row), "install_id": "test-mkt-other-install"}
		self.assertEqual(_hub("integration_request", other)["votes"], 2)
		# the maintainer plans it; the next sync brings both back to the card
		frappe.db.set_value("Hosting Enquiry", row.hub_ref, "request_status", "Planned")
		marketplace.sync_requests()
		with act_as(ADMIN):
			card = _card(marketplace.registry(self.prop), TITLE)
		self.assertEqual(card["request"]["votes"], 2)
		self.assertEqual(card["request"]["status"], "Planned")
		self.assertTrue(card["request"]["mine"])

	def test_an_unreachable_hub_queues_and_retries(self):
		marketplace.use_transport(_down)
		with act_as(ADMIN):
			name = marketplace.request_integration(self.prop, TITLE)["name"]
		self.assertFalse(marketplace.send_request(name))
		row = frappe.get_doc("Integration Request", name)
		self.assertEqual((row.sent, row.attempts), (0, 1))
		self.assertIn("unreachable", row.last_error)
		marketplace.use_transport(_hub)
		marketplace.sync_requests()
		self.assertEqual(frappe.db.get_value("Integration Request", name, "sent"), 1)

	def test_sending_off_keeps_it_here_and_offers_a_github_issue(self):
		marketplace.use_transport(_hub)
		with act_as(ADMIN):
			self.assertFalse(marketplace.set_request_sending(0)["sending"])
			out = marketplace.request_integration(self.prop, TITLE, vendor="Acme")
		self.assertFalse(out["sending"])
		self.assertIn("github.com/Kamra-PMS/kamra-pms/issues/new", out["github_url"])
		self.assertIn("integration-request", out["github_url"])
		self.assertEqual(self.enqueued, [])
		marketplace.sync_requests()
		self.assertFalse(marketplace.send_request(out["name"]))
		self.assertEqual(frappe.db.get_value("Integration Request", out["name"], "sent"), 0)

	def test_enterprise_enquiries_go_to_the_hub_too(self):
		with act_as(ADMIN):
			marketplace.enterprise_enquiry(self.prop, "Test MKT Enterprise", note="Quote")
		row = frappe.db.get_value("Integration Request", {"integration": "test-mkt-enterprise"},
		                          ["kind", "why"], as_dict=True)
		self.assertEqual((row.kind, row.why), ("Enquiry", "Quote"))

	def test_hub_endpoints_are_closed_on_a_hotel_site(self):
		with patch.dict(frappe.conf, {"kamra_hosting_enquiry": 0}):
			self.assertRaises(frappe.DoesNotExistError, public_api.integration_status, [KEY])
