"""The Kamra Marketplace: what's in your plan, and what you can plug in.

Card kinds, each with its own install model - never conflated:

  module     a Kamra app that ships in this codebase, open and included
             (no install, no lock).
  connector  a live integration backed by a config row (a channel, a payment
             gateway, an AI key) - the card connects/configures it here.
  custom     built for a hotel on request; the card files an enquiry.
  link       points at docs or issues (the "Your country" pack card).
  enterprise the one Kamra Enterprise card: a quote enquiry, and Connect
             through the Connected apps pairing flow.
  app        a connected app from the app catalog (kamra.apps.catalog), made
             by another company and connected through scopes and pairing.

Requests: a hotel asks for an integration it can't find, or says "me too"
on one others asked for. Each one is an Integration Request here (with a
copy in the Activity log), sent to the hub's enquiry API
(kamra.public_api.integration_request on kamrapms.com) and retried by
sync_requests until it lands. Owners can turn sending off; then a request
opens a prefilled GitHub issue instead.
"""

import re
from urllib.parse import urlencode

import frappe
from frappe import _

from kamra.activity import log_row
from kamra.authz import require_perm

DOCS_COUNTRY_PACK = "https://kamrapms.com/docs/write-a-country-pack"
DOCS_SUBMIT_APP = "https://kamrapms.com/docs/submit-an-app"
APP_SUBMISSIONS = ("https://github.com/Kamra-PMS/kamra-pms/issues"
                   "?q=label%3Aapp-submission")
COUNTRY_PACK_ISSUES = ("https://github.com/Kamra-PMS/kamra-pms/issues"
                       "?q=is%3Aopen+label%3Acountry-pack")
NEW_ISSUE = "https://github.com/Kamra-PMS/kamra-pms/issues/new"

# the hub that takes requests: site config kamra_marketplace_hub (a Kamra
# site's address) overrides kamrapms.com, for staging and tests
HUB_KEY = "kamra_marketplace_hub"
DEFAULT_HUB = "https://kamrapms.com/api/v1"
SEND_OFF_KEY = "kamra_marketplace_requests_off"
TIMEOUT = 8
MAX_ATTEMPTS = 50  # ponytail: ~12 hours of 15-minute retries, then it stays in the list
URGENCY = ("Now", "This quarter", "Later")
WOULD_PAY = ("Yes", "Maybe", "No")


@frappe.whitelist()
@require_perm("Property", "configure")
def registry(property: str):
	"""Everything on offer, grouped, with this property's live status."""
	ai = frappe.db.get_value(
		"AI Assistant Settings", {"property": property}, "enabled")
	from kamra import localization as loc

	pay = frappe.db.get_value(
		"Payment Gateway Settings", {"property": property},
		["enabled", "gateway"], as_dict=True) or {}
	gateways = loc.payment_gateways(loc.pack_for(property))
	# Connected means a real MCP session used it, not that an API key exists
	mcp_used = bool(frappe.db.exists("MCP OAuth Grant", {
		"user": frappe.session.user, "revoked": 0, "last_used": ["is", "set"]}))

	cats = [
		{
			"category": "Kamra apps",
			"blurb": "The parts of your PMS. Self-hosted, every one is "
			         "included; on Kamra Cloud, your plan decides which run.",
			"cards": _app_modules(),
		},
		{
			"category": "Guest messaging (WhatsApp)",
			"blurb": "WhatsApp is the guest channel in India, Southeast Asia "
			         "and the Gulf. The Meta Cloud API integration is open "
			         "source and included: bring your own number.",
			"cards": [
				_module("WhatsApp (Meta Cloud API)",
				        "Booking confirmations, self check-in links, payment "
				        "requests and a desk-side guest thread on your own "
				        "WhatsApp Business number. Meta bills you directly "
				        "per conversation; Kamra adds nothing.",
				        detail="Included, bring your own number"),
			],
		},
		{
			"category": "Distribution",
			"blurb": "Sync rates and availability across OTAs through the "
			         "channel manager you already use.",
			"cards": [
				_module("Channex.io",
				        "Two-way OTA sync (Booking.com, Agoda, Expedia, "
				        "Airbnb). Bring your own Channex account, self-"
				        "serve. Map rooms, paste an API key, push.",
				        detail="Included, bring your own account"),
				_module("Nestiz",
				        "Two-way OTA sync set up from Kamra itself. Bring your "
				        "own Nestiz key: Kamra creates the rooms there and "
				        "connects Booking.com, Airbnb and others.",
				        detail="Included, bring your own account"),
				_module("STAAH",
				        "Adapter ready; activates with STAAH connectivity-"
				        "partner credentials.", detail="Partner activation"),
				_module("AioSell",
				        "Adapter ready; activates with AioSell PMS-connect "
				        "credentials.", detail="Partner activation"),
				_custom("Other channel managers",
				        "SiteMinder, RateGain and others plug into the same "
				        "open provider seam. We build it as a custom "
				        "integration on request, scoped per property."),
			],
		},
		{
			"category": "Bring your own AI",
			"blurb": "Kamra ships the governed tools + MCP; you bring the "
			         "intelligence. Connect Claude Desktop over MCP, or power "
			         "the in-app Agent with any OpenAI-compatible key "
			         "(OpenAI, Gemini, Groq, OpenRouter, Ollama…).",
			"cards": [
				_connector("Connect Claude (MCP)", "claude",
				           "Claude the app acts as you over hosted MCP, "
				           "not an Anthropic API key in Settings. Role limits "
				           "and the Activity Log still apply.",
				           action="route", route="/assistant",
				           status="connected" if mcp_used else "available",
				           detail="Your connector" if mcp_used else None),
				_connector("Bring your own model", "openai",
				           "In-app Kamra Agent: pick OpenAI, Gemini, Groq, "
				           "OpenRouter or Ollama, paste a key, Test connection.",
				           action="route", route="/settings",
				           status="connected" if ai else "configure"),
			],
		},
		{
			"category": "Payments",
			"blurb": "Take deposits and settle bills online. The gateways on "
			         "offer come with your country pack.",
			"cards": [
				_connector(g, g.lower(),
				           f"Payment links for balances and advances, paid "
				           f"into your own {g} account.",
				           action="route", route="/settings",
				           status="connected" if pay.get("enabled")
				           and pay.get("gateway") == g else "configure")
				for g in gateways
			] or [
				_module("Online payment links",
				        "No gateway in your country pack yet. Take "
				        "payments at the desk.", planned=True),
			],
		},
		{
			"category": "Accounting",
			"blurb": "Push closed folios to your books. Kamra keeps the "
			         "front office, your ledger keeps compliance.",
			"cards": [
				_connector("Accounting export", "export",
				           "Download closed invoices as Tally, Zoho or ERPNext "
				           "import files: your books, your ledger.",
				           action="route", route="/accounting-export",
				           status="available"),
				_module("ERPNext bridge",
				        "Posts each business date's revenue, supplier bills and "
				        "payments to ERPNext on the same site. Set it up in "
				        "Settings, Finance, ERPNext books."),
			],
		},
		{
			"category": "Country packs",
			"blurb": "Tax, invoicing and government filing for where you "
			         "operate. Built in: Kamra uses the pack for your "
			         "property's country.",
			"cards": [
				_module("India", "GST slabs, SAC, GSTIN, GSTR-1. "
				        "Razorpay and Cashfree payment links.",
				        detail="Built in"),
				_module("Indonesia",
				        "PB1/PBJT regional hotel tax (flat, per-region rate), "
				        "NPWP on invoices, Rupiah. Community-contributed.",
				        detail="Built in"),
				_module("Thailand",
				        "7% VAT, Thai tax invoice labels, Baht.",
				        detail="Built in"),
				_module("Laos",
				        "10% VAT, TIN on the invoice, kip.",
				        detail="Built in"),
				_module("Malaysia",
				        "SST 8% rooms / 6% F&B, SST registration no., "
				        "Ringgit. Tourism Tax as folio line.",
				        detail="Built in"),
				_module("Philippines",
				        "12% VAT on rooms and hotel F&B, TIN on the invoice, "
				        "peso. GCash and Maya book as card.",
				        detail="Built in"),
				_module("United Arab Emirates",
				        "5% VAT, TRN tax invoices, Dirham. Municipality "
				        "fee & Tourism Dirham as folio lines.",
				        detail="Built in"),
				_module("Saudi Arabia",
				        "15% VAT, ZATCA Phase 1 e-invoices with QR, "
				        "Riyal. Municipality fee as a folio line.",
				        detail="Built in"),
				_module("Brazil",
				        "Municipal ISS on rooms and F&B (5% default, set "
				        "per room type), CNPJ or CPF on invoices, Real.",
				        detail="Built in"),
				_module("Argentina",
				        "21% IVA, CUIT on the bill, peso. Mercado Pago "
				        "payment links. No ARCA e-invoicing yet.",
				        detail="Built in"),
				_module("Nicaragua",
				        "15% IVA, Córdoba, hotel invoice wording in "
				        "Spanish and English. INTUR levy as a folio line.",
				        detail="Built in"),
				_module("Samoa",
				        "15% VAGST, TIN on the invoice, tala.",
				        detail="Built in"),
				_module("Germany",
				        "7% MwSt on lodging / 19% on F&B and services, "
				        "USt-IdNr., Euro. City tax as a folio line. "
				        "Community-requested.",
				        detail="Built in"),
				_module("China",
				        "Alipay and WeChat Pay at the desk and POS, Yuan.",
				        detail="Built in"),
				_link("Your country",
				      "Not listed yet? A country pack is one Python file. "
				      "Follow the guide, or pick up an open country pack "
				      "issue.",
				      [("Country pack guide", DOCS_COUNTRY_PACK),
				       ("Open country pack issues", COUNTRY_PACK_ISSUES)]),
			],
		},
		{
			"category": "Build for Kamra",
			"blurb": "Apps and integrations from other makers, reviewed "
			         "before they are listed.",
			"cards": [
				_link("Your app",
				      "Built an app that connects to Kamra? Submit it: we "
				      "review its scopes and how it handles hotel data, "
				      "then list it here.",
				      [("Submit an app", DOCS_SUBMIT_APP),
				       ("App submissions", APP_SUBMISSIONS)]),
			],
		},
		{
			"category": "Connected apps",
			"blurb": "Apps by other companies that connect to your Kamra. "
			         "You approve what each one may see, then pair it.",
			"cards": _app_cards(),
		},
		{
			"category": "Kamra Enterprise",
			"blurb": "A separate paid program that connects to your Kamra "
			         "over the public API. Community stays free and "
			         "complete for running a hotel.",
			"cards": [
				{"kind": "enterprise", "name": "Kamra Enterprise",
				 "blurb": "Owner and MD reporting, audit statements, Pro "
				          "Agent and tools for chains. Contact us for a quote.",
				 "status": "on_request", "action": "pair"},
			],
		},
	]
	return _with_requests(property, [c for c in cats if c["cards"]])


# the Kamra apps, named as in Settings (kamra.settings.MODULES)
APP_BLURBS = {
	"front-desk": "Reservations, arrivals, the desk.",
	"housekeeping": "Room board and the phone app.",
	"operations": "Guest requests and shifts.",
	"fnb": "Outlets, table map, running bills, thermal KOT, kitchen display.",
	"events": "Banquets, blocks and pickup.",
	"revenue": "Rates, seasons, offers, partners.",
	"finance": "Folios, invoices, night audit.",
	"booking-engine": "Your public booking page, with online payment.",
	"phones": "Calls from rooms, wake-up calls and call charges. Needs a phone system.",
}


def _app_modules():
	"""One card per Kamra app. On Kamra Cloud, an app outside the plan is
	locked, with the link where the owner unlocks it."""
	from kamra.api import plan_lock
	from kamra.settings import MODULES

	names = {m.id: m.title for m in MODULES}
	lock = plan_lock()
	cards = []
	for mid, blurb in APP_BLURBS.items():
		card = _module(names.get(mid, mid), blurb)
		if mid in lock["locked"]:
			card.update(status="locked", url=lock["unlock_url"])
		cards.append(card)
	return cards


def _module(name, blurb, planned=False, detail=None):
	return {"kind": "module", "name": name, "blurb": blurb,
	        "status": "planned" if planned else "included", "detail": detail}


def _connector(name, key, blurb, action=None, route=None, channel=None,
               status="available", detail=None, connection=None):
	return {"kind": "connector", "name": name, "key": key, "blurb": blurb,
	        "action": action, "route": route, "channel": channel,
	        "status": status, "detail": detail, "connection": connection}


def _custom(name, blurb):
	"""Built for a hotel on request; the card files an enquiry."""
	return {"kind": "custom", "name": name, "blurb": blurb,
	        "status": "on_request"}


def _link(name, blurb, links):
	return {"kind": "link", "name": name, "blurb": blurb, "status": "help_wanted",
	        "links": [{"label": lbl, "href": href} for lbl, href in links]}


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def connect_heykoala(property: str, channel: str, phone_number: str):
	"""Wire a HeyKoala Voice/WhatsApp channel to this property. Creates (or
	revives) the Channel Provider Connection, mints an inbound webhook secret,
	and returns the URLs + secret ONCE so they can be pasted into HeyKoala.

	Deprecated: HeyKoala is now a connected app in the Marketplace (see
	marketplace/apps.json), connected through scopes and pairing like any
	other app. Kept unchanged as a public API contract for current users."""
	if channel not in ("Voice", "WhatsApp"):
		frappe.throw("Channel must be Voice or WhatsApp.")
	if not (phone_number or "").strip():
		frappe.throw("A phone number is required.")
	secret = frappe.generate_hash(length=32)
	existing = frappe.db.get_value(
		"Channel Provider Connection",
		{"property": property, "provider": "HeyKoala", "channel": channel})
	doc = frappe.get_doc("Channel Provider Connection", existing) if existing \
		else frappe.new_doc("Channel Provider Connection")
	doc.property = property
	doc.provider = "HeyKoala"
	doc.channel = channel
	doc.phone_number = phone_number.strip()
	doc.active = 1
	doc.webhook_secret = secret
	doc.save(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional

	from kamra.savings import log_action
	log_action("channel_connected", "Channel Provider Connection", doc.name,
	           property, rationale=f"HeyKoala {channel} on {phone_number}")

	base = frappe.utils.get_url()
	method = ("voice_webhook" if channel == "Voice" else "messaging_webhook")
	return {
		"connection": doc.name,
		"channel": channel,
		"phone_number": doc.phone_number,
		"webhook_url": f"{base}/api/method/kamra.agents_channels.{method}",
		"webhook_secret": secret,
		"signature_header": "X-Kamra-Signature",
		"signature_note": "HMAC-SHA256 of the JSON body (keys sorted), hex, "
		                  "sent in the X-Kamra-Signature header.",
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Channel Manager Connection", "configure")
def disconnect_channel(connection: str):
	"""Switch off a Channel Provider Connection. Kamra Enterprise drives guest
	AI channels now; kept unchanged as a public API contract."""
	frappe.db.set_value("Channel Provider Connection", connection, "active", 0)
	log_row("channel_disconnected", "Channel Provider Connection", connection, None, f"{connection} switched off")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def enterprise_enquiry(property: str, item: str, note: str = "",
                       contact: str = ""):
	"""Register interest in Kamra Enterprise or a custom integration. The
	method name is kept for API compatibility. Lands in the Activity log and
	goes to the Kamra team like an integration request - no obligation, no
	auto-provision."""
	from kamra.savings import log_action
	log_action("enterprise_enquiry", "Property", property, property,
	           rationale=f"{item} - {note or 'requested'} "
	                     f"({contact or frappe.session.user})")
	_queue(property, item, "Enquiry", why=note, contact=contact)
	return {"ok": True}


# --- connected apps -------------------------------------------------------------------


def _app_cards() -> list[dict]:
	from kamra import apps

	status = dict(frappe.get_all("Kamra App", fields=["name", "status"], as_list=True))
	cards = []
	for a in apps.catalog():
		state = status.get(a["app_id"])
		cards.append({
			"kind": "app", "name": a["name"], "blurb": a["blurb"], "key": a["app_id"],
			"url": a["url"], "icon": a["icon"], "by": a.get("by") or "",
			"verified": a.get("verified", True),
			"status": {"Paired": "connected", "Pending": "pending"}.get(state, "available"),
		})
	return cards


# --- integration requests -------------------------------------------------------------


def integration_key(name: str) -> str:
	"""One key per integration, so two hotels asking for "Mews" or "mews "
	count as one request with two votes."""
	return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:80]


def sending_on() -> bool:
	return frappe.db.get_default(SEND_OFF_KEY) != "1"


def _github_issue(title: str, why: str = "", vendor: str = "") -> str:
	body = "\n\n".join(x for x in (
		f"**Integration:** {title}", vendor and f"**Vendor:** {vendor}",
		why and f"**Why:** {why}") if x)
	return NEW_ISSUE + "?" + urlencode({
		"title": f"Integration request: {title}", "body": body,
		"labels": "integration-request"})


def _with_requests(property: str, cats: list[dict]) -> list[dict]:
	"""Each card gets what this install asked for it: votes and status from
	the hub, and whether this property asked. Requests that match no card
	get a card of their own, so the hotel can see where they stand."""
	rows = frappe.get_all(
		"Integration Request", filters={"kind": ["!=", "Enquiry"]},
		fields=["integration", "title", "property", "sent", "hub_status", "votes"],
		order_by="creation asc")
	asked = {}
	for r in rows:
		a = asked.setdefault(r.integration, {"title": r.title, "votes": 0, "status": None,
		                                     "mine": False})
		a["votes"] = max(a["votes"], r.votes or 0)
		a["status"] = r.hub_status or a["status"] or ("Received" if r.sent else "Waiting")
		a["mine"] = a["mine"] or r.property == property
	seen = set()
	for cat in cats:
		for card in cat["cards"]:
			key = integration_key(card["name"])
			if key in asked:
				card["request"] = asked[key]
				seen.add(key)
	extra = [{"kind": "request", "name": a["title"] or key, "blurb": "",
	          "status": "requested", "request": a}
	         for key, a in asked.items() if key not in seen]
	if extra:
		cats.append({"category": "Your integration requests",
		             "blurb": "What you asked for that isn't in the Marketplace yet.",
		             "cards": extra})
	return cats


def _queue(property: str, title: str, kind: str, vendor: str = "", why: str = "",
           urgency: str = "", would_pay: str = "", contact: str = ""):
	"""One Integration Request, sent right after commit (and retried by
	sync_requests). The same property asking again keeps its first row."""
	key = integration_key(title)
	if not key:
		frappe.throw(_("Say which integration you need."))
	name = frappe.db.get_value("Integration Request",
	                           {"integration": key, "property": property, "kind": kind})
	if name and kind != "Enquiry":
		return frappe.get_doc("Integration Request", name)
	doc = frappe.get_doc({
		"doctype": "Integration Request", "integration": key, "title": title.strip()[:140],
		"kind": kind, "property": property, "contact": (contact or "").strip()[:140]
		or frappe.session.user, "vendor": (vendor or "").strip()[:140],
		"why": (why or "").strip()[:1000],
		"urgency": urgency if urgency in URGENCY else "",
		"would_pay": would_pay if would_pay in WOULD_PAY else "",
	}).insert(ignore_permissions=True)
	if sending_on():
		frappe.enqueue("kamra.marketplace.send_request", name=doc.name,
		               enqueue_after_commit=True)
	return doc


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def request_integration(property: str, title: str, vendor: str = "", why: str = "",
                        urgency: str = "", would_pay: str = "", vote: int | str = 0):
	"""Ask for an integration Kamra doesn't have, or say "me too" (vote=1)
	on one other hotels asked for. With sending off, nothing leaves the
	site: the answer carries a prefilled GitHub issue to open instead."""
	from kamra.savings import log_action

	kind = "Vote" if frappe.utils.cint(vote) else "Request"
	doc = _queue(property, title, kind, vendor=vendor, why=why, urgency=urgency,
	             would_pay=would_pay)
	log_action("integration_request", "Integration Request", doc.name, property,
	           rationale=f"{kind}: {doc.title}" + (f" ({doc.vendor})" if doc.vendor else ""))
	out = {"ok": True, "name": doc.name, "integration": doc.integration,
	       "sending": sending_on()}
	if not out["sending"]:
		out["github_url"] = _github_issue(doc.title, doc.why, doc.vendor)
	return out


@frappe.whitelist()
@require_perm("Property", "configure")
def request_sending() -> dict:
	"""Whether requests go to the Kamra team, and what they carry."""
	return {"sending": sending_on(), "hub": _hub()}


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def set_request_sending(enabled: int | str = 1) -> dict:
	"""The owner's switch: off keeps requests on this site (a GitHub issue
	link instead)."""
	from kamra.savings import log_action

	on = bool(frappe.utils.cint(enabled))
	frappe.db.set_default(SEND_OFF_KEY, "0" if on else "1")
	log_action("integration_request_sending", rationale=f"Sending requests {'on' if on else 'off'}")
	return request_sending()


# --- the hub client -------------------------------------------------------------------

_transport = {"fn": None}


def use_transport(fn=None):
	"""Tests swap in an in-process hub: callable(method, body) -> message."""
	_transport["fn"] = fn


def _hub() -> str:
	return (frappe.conf.get(HUB_KEY) or DEFAULT_HUB).rstrip("/")


def _post(method: str, body: dict):
	if _transport["fn"]:
		return _transport["fn"](method, body)
	import requests

	# the hub address comes from site config, which only the server's owner edits
	r = requests.post(f"{_hub()}/method/kamra.public_api.{method}", json=body,
	                  timeout=TIMEOUT)
	r.raise_for_status()
	return r.json().get("message")


def _payload(doc) -> dict:
	from kamra import __version__
	from kamra.telemetry import install_id

	user = frappe.db.get_value("User", {"name": doc.contact}, ["full_name", "email"],
	                           as_dict=True) or {}
	prop = frappe.db.get_value("Property", doc.property, ["property_name", "country"],
	                           as_dict=True) or {}
	return {
		"integration": doc.integration, "title": doc.title, "kind": doc.kind,
		"install_id": install_id(), "vendor": doc.vendor, "why": doc.why,
		"urgency": doc.urgency, "would_pay": doc.would_pay,
		"full_name": user.get("full_name") or doc.contact,
		"email": user.get("email") or doc.contact,
		"property_name": prop.get("property_name") or doc.property,
		"country": prop.get("country") or "",
		"plan": frappe.conf.get("kamra_plan") or "Community", "version": __version__,
	}


def send_request(name: str) -> bool:
	"""Send one request to the hub. True when it landed; a failure is kept
	on the row and sync_requests tries again."""
	doc = frappe.get_doc("Integration Request", name)
	if doc.sent or not sending_on():
		return bool(doc.sent)
	try:
		reply = _post("integration_request", _payload(doc)) or {}
	except Exception as e:
		frappe.db.set_value("Integration Request", name, {
			"attempts": (doc.attempts or 0) + 1, "last_error": str(e)[:500]},
			update_modified=False)
		return False
	frappe.db.set_value("Integration Request", name, {
		"sent": 1, "sent_on": frappe.utils.now_datetime(), "last_error": "",
		"hub_ref": str(reply.get("ref") or "")[:140],
		"hub_status": str(reply.get("status") or "Received")[:40],
		"votes": frappe.utils.cint(reply.get("votes"))}, update_modified=False)
	return True


def sync_requests():
	"""Scheduler (every 15 minutes): send what didn't land, then bring the
	votes and status of what did up to date."""
	if not sending_on():
		return
	for name in frappe.get_all("Integration Request",
	                           filters={"sent": 0, "attempts": ["<", MAX_ATTEMPTS]},
	                           pluck="name", limit=50):
		send_request(name)
	keys = list({r for r in frappe.get_all(
		"Integration Request", filters={"sent": 1, "kind": ["!=", "Enquiry"]},
		pluck="integration")})[:100]
	if not keys:
		return
	try:
		summary = _post("integration_status", {"integrations": keys}) or {}
	except Exception:
		return  # next tick
	for key, s in summary.items():
		frappe.db.set_value("Integration Request", {"integration": key, "sent": 1}, {
			"votes": frappe.utils.cint(s.get("votes")),
			"hub_status": str(s.get("status") or "")[:40]}, update_modified=False)
