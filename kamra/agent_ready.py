"""The booking page for search engines and AI assistants.

Most crawlers and assistants never run the booking page's JavaScript. For
each site with a live booking page this serves, from the same public data
the page itself shows:

- /robots.txt and /hotel-sitemap.xml, so the pages are found;
- /llms.txt: the hotel in plain text, with how to look up a price and how
  to build a booking link;
- schema.org data and readable text inside the booking page's own HTML;
- /mcp/guest: an MCP endpoint without a key, read-only. An assistant gets
  live rooms and totals, each with a link that opens the booking page filled
  in. The guest confirms there, so nobody can fill the house with bookings
  no person made. (An assistant that books by itself needs a key with the
  guest.booking scope: kamra.guest_booking.)

Reads by assistants are counted in Frappe's Web Page View, and a booking
that comes from one of these links keeps its source tag.
"""

from __future__ import annotations

import json
import re
from hashlib import sha256
from html import escape
from urllib.parse import quote as url_quote
from urllib.parse import urlencode

import frappe
from frappe.utils import cint, get_url, getdate, strip_html
from werkzeug.wrappers import Response

# Who identifies itself, by User-Agent. Anyone can claim a name: a guide, not proof.
AGENTS = (
	("chatgpt", r"GPTBot|ChatGPT-User|OAI-SearchBot"),
	("claude", r"ClaudeBot|Claude-User|Claude-SearchBot|anthropic-ai"),
	("perplexity", r"PerplexityBot|Perplexity-User"),
	("google", r"Googlebot|Google-Extended|GoogleOther|Google-CloudVertexBot"),
	("bing", r"bingbot"),
	("meta", r"meta-external(?:agent|fetcher)"),
	("apple", r"Applebot"),
	("amazon", r"Amazonbot"),
	("duckduckgo", r"DuckAssistBot|DuckDuckBot"),
	("mistral", r"MistralAI-User"),
)
_AGENTS = [(name, re.compile(pattern, re.I)) for name, pattern in AGENTS]
FILES = ("robots.txt", "hotel-sitemap.xml", "llms.txt")
READ_LOG = "kamra-assistant"      # Web Page View.source of our rows
READS_PER_DAY = 5000              # rows a day at most, whatever a bot does
READS_KEPT_DAYS = 180


# --- the hotel's public facts ------------------------------------------------

def live_properties() -> list[str]:
	return frappe.get_all("Property", {"booking_engine_enabled": 1, "disabled": 0},
	                      pluck="name", order_by="name")


def facts(property: str) -> dict:
	from kamra.public_api import showcase
	return showcase(property)


def _text(value) -> str:
	return " ".join(strip_html(str(value or "")).split())


def _abs(url: str | None) -> str | None:
	return get_url(url) if (url or "").startswith("/") else (url or None)


def booking_url(slug: str | None = None, check_in: str = "{check_in}", check_out: str = "{check_out}",
                adults: int | str = "{adults}", children: int | str = "{children}", dated: bool = True,
                **params) -> str:
	path = f"/kamra/book/{check_in}/{check_out}/{adults}/{children}" if dated else "/kamra/book"
	query = {k: v for k, v in {"property": slug, **params}.items() if v}
	return get_url(path) + (f"?{urlencode(query, quote_via=url_quote)}" if query else "")


def _slug(d: dict, many: bool) -> str | None:
	"""The property parameter, only on a site that sells more than one."""
	return d["property"]["property_slug"] if many else None


def _price(value, currency: str) -> str:
	return f"{currency} {float(value):,.2f}".replace(".00", "").strip()


def _photos(media) -> list[str]:
	return [_abs(m["url"]) for m in media or [] if m.get("url") and m.get("media_type", "Image") != "Video"]


def _drop_empty(value):
	if isinstance(value, dict):
		return {k: v for k, v in ((k, _drop_empty(v)) for k, v in value.items()) if v not in (None, "", [], {})}
	return [_drop_empty(v) for v in value] if isinstance(value, list) else value


def json_ld(d: dict, many: bool = False) -> dict:
	"""schema.org: the hotel, its room types with a from price, how to reserve, its FAQ."""
	p, slug, currency = d["property"], _slug(d, many), d["ui_locale"]["currency"]
	rental = p["property_kind"] == "Short Term Rental"
	page = booking_url(slug, dated=False)
	hotel = {
		"@type": "VacationRental" if rental else "Hotel", "@id": page + "#hotel",
		"name": p["property_name"], "url": page,
		"description": _text(p["meta_description"] or p["description"]),
		"image": [x for x in [_abs(p["hero_image"] or p["og_image"]), *(_abs(g["url"]) for g in p["gallery"][:8])] if x],
		"logo": _abs(p["logo_url"]), "telephone": p["phone"], "email": p["email"],
		"address": {"@type": "PostalAddress", "streetAddress": p["address_line"], "addressLocality": p["city"],
		            "addressRegion": p["state"], "postalCode": p["pincode"],
		            "addressCountry": (frappe.db.get_value("Country", p["country"], "code") or p["country"]).upper()},
		"geo": ({"@type": "GeoCoordinates", "latitude": p["latitude"], "longitude": p["longitude"]}
		        if p["latitude"] and p["longitude"] else None),
		"starRating": ({"@type": "Rating", "ratingValue": m.group()}
		               if (m := re.search(r"\d", str(p["star_category"] or ""))) else None),
		"checkinTime": _clock(p["checkin_time"]), "checkoutTime": _clock(p["checkout_time"]),
		"petsAllowed": bool(p["pets_allowed"]),
		"currenciesAccepted": currency,
		"sameAs": [x for x in (p["google_reviews_url"], p["tripadvisor_url"]) if x],
		"amenityFeature": [{"@type": "LocationFeatureSpecification", "name": a, "value": True} for a in p["amenities"]],
		"makesOffer": [{
			"@type": "Offer", "name": r["room_type_name"], "price": r["base_price"], "priceCurrency": currency,
			"url": booking_url(slug, dated=False, room=r["name"]),
			"itemOffered": {
				"@type": "Accommodation" if rental else "HotelRoom", "name": r["room_type_name"],
				"description": _text(r["description"]), "image": _photos(r["media"])[:5],
				"bed": r["bed_type"],
				"occupancy": {"@type": "QuantitativeValue",
				              "maxValue": r["max_total_occupants"] or r["adults_capacity"]},
				"amenityFeature": [{"@type": "LocationFeatureSpecification", "name": a, "value": True}
				                   for a in r["amenities"]],
			}} for r in d["room_types"] if r["base_price"]],
		"potentialAction": {"@type": "ReserveAction", "target": {
			"@type": "EntryPoint", "urlTemplate": booking_url(slug),
			"actionPlatform": ["https://schema.org/DesktopWebPlatform", "https://schema.org/MobileWebPlatform"]},
			"result": {"@type": "LodgingReservation", "name": p["property_name"]}},
	}
	graph = [hotel]
	if p["faqs"]:
		graph.append({"@type": "FAQPage", "@id": page + "#faq", "mainEntity": [
			{"@type": "Question", "name": _text(f["question"]),
			 "acceptedAnswer": {"@type": "Answer", "text": _text(f["answer"])}} for f in p["faqs"]]})
	return {"@context": "https://schema.org", "@graph": _drop_empty(graph)}


def _clock(value) -> str | None:
	parts = str(value or "").split(":")
	return f"{cint(parts[0]):02d}:{parts[1]}" if len(parts) > 1 else None


def _lines(d: dict, many: bool = False) -> list[str]:
	"""One hotel in Markdown. Only what the booking page itself shows."""
	p, currency = d["property"], d["ui_locale"]["currency"]
	where = ", ".join(x for x in (p["address_line"], p["city"], p["state"], p["pincode"], p["country"]) if x)
	out = [f"## {p['property_name']}", "", _text(p["description"] or p["meta_description"]), ""]
	pay = {"Pay at hotel": "Nothing to pay online: the guest pays at the hotel."}.get(p["payment_mode"])
	facts_ = (
		("Address", where), ("Phone", p["phone"]), ("Email", p["email"]),
		("Rating", p["star_category"]),
		("Check-in", _clock(p["checkin_time"])), ("Check-out", _clock(p["checkout_time"])),
		("Amenities", ", ".join(p["amenities"])),
		("Payment", pay or "Part or all of the price is paid online when booking; the booking page shows how much."),
		("Free cancellation", f"up to {p['free_cancel_days']} day(s) before arrival"
		 if p["free_cancel_days"] and not p["has_cancellation_tiers"] else ""),
		("Refundable deposit", f"{_price(p['security_deposit_amount'], currency)}, paid separately"
		 if p["security_deposit_amount"] else ""),
		("Confirmation", "at once" if p["booking_mode"] == "Instant" else "the hotel confirms each request"),
		("Children", _text(p["children_policy"])), ("Extra beds", _text(p["extra_bed_policy"])),
		("Pets", _text(p["pets_policy"])), ("House rules", _text(p["house_rules"])),
		("Getting there", _text(p["driving_directions"])),
		("Book", booking_url(_slug(d, many), dated=False)),
	)
	out += [f"- {k}: {v}" for k, v in facts_ if v]
	out += ["", "### Rooms", ""]
	for r in d["room_types"]:
		sleeps = r["max_total_occupants"] or r["adults_capacity"]
		detail = "; ".join(x for x in (
			f"from {_price(r['base_price'], currency)} per night" if r["base_price"] else "",
			f"sleeps {sleeps}" if sleeps else "", r["bed_type"] or "", ", ".join(r["amenities"]),
			_text(r["description"])) if x)
		out.append(f"- **{r['room_type_name']}** (id `{r['name']}`): {detail}")
	if p["faqs"]:
		out += ["", "### Questions", ""]
		for f in p["faqs"]:
			out += [f"**{_text(f['question'])}**", _text(f["answer"]), ""]
	return out


def llms_txt(properties: list[str]) -> str:
	many = len(properties) > 1
	hotels = [facts(name) for name in properties]
	names = ", ".join(d["property"]["property_name"] for d in hotels)
	out = [f"# {names}", "", "> Book direct with the hotel. Rooms, prices and policies below come from the hotel's own system.", ""]
	for d in hotels:
		out += [*_lines(d, many), ""]
	first = hotels[0]["property"]
	api = get_url("/api/method/kamra.public_api.search_stay") + "?" + urlencode({"property": first["name"]}, quote_via=url_quote)
	out += [
		"## For AI assistants", "",
		"From prices are a guide. Ask for the guest's dates before quoting: the total changes by date and party.", "",
		f"- Live rooms and totals (GET, no key): {api}&check_in_date=YYYY-MM-DD&check_out_date=YYYY-MM-DD&adults=2&children=0",
	]
	if many:
		out.append("- For another hotel on this site use its property id: "
		           + "; ".join(f"{d['property']['property_name']} = `{d['property']['name']}`" for d in hotels))
	from kamra.mcp_http import mcp_disabled
	if not mcp_disabled():
		out.append(f"- The same as an MCP server (no key, read-only): {get_url('/mcp/guest')}")
	link = booking_url(_slug(hotels[0], many))
	out += [
		f"- Booking link, filled in for the guest: {link}{'&' if '?' in link else '?'}room=ROOM_ID&src=YOUR_ASSISTANT_NAME",
		"- Show the guest the full price and the cancellation terms. The guest confirms on the booking page; do not book without them.",
		"",
	]
	return "\n".join(out)


def sitemap(properties: list[str]) -> str:
	many, urls = len(properties) > 1, []
	for name in properties:
		row = frappe.db.get_value("Property", name, ["page_slug", "property_name", "modified"], as_dict=True)
		from kamra.booking_slugs import slugify
		slug = (row.page_slug or slugify(row.property_name)) if many else None
		urls.append((booking_url(slug, dated=False), row.modified))
		for r in frappe.get_all("Room Type", {"property": name, "disabled": 0, "listing_slug": ["is", "set"]},
		                        ["listing_slug", "modified"], order_by="name"):
			urls.append((get_url(f"/kamra/stay/{url_quote(r.listing_slug)}"), r.modified))
	if many:
		urls.insert(0, (get_url("/kamra/book"), max(u[1] for u in urls)))
	return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
	        + "".join(f"<url><loc>{escape(u)}</loc><lastmod>{getdate(at)}</lastmod></url>\n" for u, at in urls)
	        + "</urlset>\n")


def robots_txt() -> str:
	return ("User-agent: *\nAllow: /\n\n"
	        f"# AI assistants: rooms, prices and how to book are in {get_url('/llms.txt')}\n"
	        f"Sitemap: {get_url('/hotel-sitemap.xml')}\n")


def head_and_body(property: str, many: bool) -> tuple[str, str]:
	"""(schema.org script, readable text) for the booking page's own HTML."""
	d = facts(property)
	data = json.dumps(json_ld(d, many), ensure_ascii=False, default=str).replace("<", "\\u003c")
	html = []
	for line in _lines(d, many):
		if not line:
			continue
		bold = re.match(r"- \*\*(.+?)\*\* \(id `.*?`\): (.*)|\*\*(.+?)\*\*$", line)
		if line.startswith("#"):
			level = 1 if line.startswith("## ") else 2
			html.append(f"<h{level}>{escape(line.lstrip('# '))}</h{level}>")
		elif bold and bold.group(1):
			html.append(f"<h3>{escape(bold.group(1))}</h3><p>{escape(bold.group(2))}</p>")
		elif bold:
			html.append(f"<h3>{escape(bold.group(3))}</h3>")
		else:
			html.append(f"<p>{escape(line.removeprefix('- '))}</p>")
	return (f'<script type="application/ld+json" id="kamra-jsonld">{data}</script>',
	        f'<main id="kamra-plain">{"".join(html)}</main>')


# --- pages --------------------------------------------------------------------

class AgentPageRenderer:
	"""/robots.txt, /hotel-sitemap.xml and /llms.txt, while a booking page is live."""

	def __init__(self, path, http_status_code=None):
		self.path = (path or "").strip("/")

	def can_render(self):
		if self.path not in FILES or not live_properties():
			return False
		if frappe.db.get_default("kamra_demo_mode") == "1":
			return False      # a made-up hotel does not belong in anyone's answers
		# the site's own robots.txt, when someone wrote one, stays
		return self.path != "robots.txt" or not (
			frappe.db.get_single_value("Website Settings", "robots_txt") or frappe.conf.get("robots_txt"))

	def render(self):
		log_read(self.path)
		names = live_properties()
		make = {"robots.txt": lambda _: robots_txt(), "hotel-sitemap.xml": sitemap, "llms.txt": llms_txt}[self.path]
		# kept 15 minutes: a site with many hotels is slow to list, and bots come in bursts
		key = f"kamra:agent_ready:{get_url()}:{self.path}:{sha256(','.join(names).encode()).hexdigest()[:16]}"
		body = frappe.cache.get_value(key)
		if not body:
			body = make(names)
			frappe.cache.set_value(key, body, expires_in_sec=900)
		kind = "application/xml" if self.path.endswith(".xml") else "text/plain"
		return Response(body, content_type=f"{kind}; charset=utf-8",
		                headers={"Cache-Control": "public, max-age=900"})


# --- who reads ----------------------------------------------------------------

def assistant() -> str | None:
	request = getattr(frappe.local, "request", None)
	agent = (request.headers.get("User-Agent") or "") if request else ""
	return next((name for name, pattern in _AGENTS if pattern.search(agent)), None)


def log_read(what: str, name: str | None = None) -> None:
	"""Count one read by an assistant or search engine. No visitor is logged:
	only a program that says what it is, and no address of it is kept."""
	name = name or assistant()
	if not name:
		return
	try:
		key = frappe.cache.make_key(f"kamra:assistant_reads:{getdate()}")  # incrby adds no site prefix
		n = frappe.cache.incrby(key, 1)
		if n == 1:
			frappe.cache.expire(key, 86400)
		if n > READS_PER_DAY:
			return
		from frappe.deferred_insert import deferred_insert
		deferred_insert("Web Page View", [{"path": what[:140], "source": READ_LOG, "medium": name}])
	except Exception:      # counting never breaks the page
		frappe.log_error(title="Assistant read not counted")


def reads(from_date: str, to_date: str) -> list[dict]:
	return frappe.db.sql(
		"""SELECT medium AS assistant, COUNT(*) AS `reads`, DATE(MAX(creation)) AS last_read
		   FROM `tabWeb Page View` WHERE source = %s AND DATE(creation) BETWEEN %s AND %s
		   GROUP BY medium ORDER BY COUNT(*) DESC, medium""", (READ_LOG, from_date, to_date), as_dict=True)


def clear_old_reads() -> None:
	"""Daily. Only our own rows: a site's own page view history is not ours to clear."""
	frappe.db.delete("Web Page View", {"source": READ_LOG, "creation": ["<", frappe.utils.add_days(getdate(), -READS_KEPT_DAYS)]})


# --- MCP without a key ----------------------------------------------------------

_DATE = {"type": "string", "description": "YYYY-MM-DD"}
_HOTEL = {"type": "string", "description": "Property id, only when the site has more than one hotel (see hotel_info)."}
TOOLS = [
	{"name": "hotel_info", "title": "About the hotel",
	 "description": "The hotel's address, rooms, amenities, policies and answers to common questions.",
	 "inputSchema": {"type": "object", "properties": {"property": _HOTEL}},
	 "annotations": {"readOnlyHint": True, "openWorldHint": False}},
	{"name": "search_stay", "title": "Rooms and prices for dates",
	 "description": ("Rooms free for the dates with the real total, and a booking link for each. Show the guest the total "
	                 "and the cancellation terms, then give them the link: the guest confirms the booking on that page."),
	 "inputSchema": {"type": "object", "required": ["check_in", "check_out"], "properties": {
		"check_in": _DATE, "check_out": _DATE, "adults": {"type": "integer", "minimum": 1, "default": 2},
		"children": {"type": "integer", "minimum": 0, "default": 0},
		"child_ages": {"type": "array", "items": {"type": "integer"}, "description": "Age of each child, when known."},
		"property": _HOTEL}},
	 "annotations": {"readOnlyHint": True, "openWorldHint": False}},
]


def _pick(property: str | None) -> tuple[str, bool]:
	names = live_properties()
	if property and property not in names:
		frappe.throw("No such hotel on this site. Property ids: " + ", ".join(names))
	if not property and len(names) != 1:
		frappe.throw("Say which hotel. Property ids: " + ", ".join(names) if names else "Online booking is not on here.")
	return property or names[0], len(names) > 1


def hotel_info(property: str | None = None, **_) -> str:
	names = live_properties()
	if not property and len(names) > 1:
		return llms_txt(names)
	name, many = _pick(property)
	return "\n".join(_lines(facts(name), many))


def search_stay(check_in: str = "", check_out: str = "", adults: int = 2, children: int = 0, child_ages=None,
                property: str | None = None, **_) -> dict:
	from kamra.public_api import search_stay as search

	name, many = _pick(property)
	check_in, check_out = str(getdate(check_in)), str(getdate(check_out))
	if getdate(check_in) < getdate():
		frappe.throw("Check-in is in the past.")
	adults, children = cint(adults) or 1, cint(children)
	d = facts(name)
	p, titles = d["property"], {r["name"]: r["room_type_name"] for r in d["room_types"]}
	plans = {m["name"]: m["label"] for m in d["meal_plans"]}
	src, rooms = assistant() or "ai-assistant", []
	for row in search(name, check_in, check_out, adults=adults, children=children, child_ages=child_ages):
		out = {"room": titles.get(row["room_type"], row["room_type"]), "available": bool(row["available"] and row.get("plans"))}
		if out["available"]:
			out["options"] = [{
				"plan": plans.get(o["meal_plan"], "Room only"), "total_with_tax": o["amount_after_tax"],
				"due_now": o.get("advance_due", 0),
				"booking_link": booking_url(_slug(d, many), check_in, check_out, adults, children,
				                            room=row["room_type"], plan=o["meal_plan"], src=src),
			} for o in row["plans"]]
		elif row.get("reason"):
			out["reason"] = row["reason"]
		rooms.append(out)
	return {"hotel": p["property_name"], "check_in": check_in, "check_out": check_out, "adults": adults,
	        "children": children, "currency": d["ui_locale"]["currency"], "rooms": rooms,
	        "free_cancellation_days_before_arrival": p["free_cancel_days"] if not p["has_cancellation_tiers"] else None,
	        "refundable_deposit_paid_separately": p["security_deposit_amount"] or None,
	        "next": "Give the guest the booking_link they choose. The booking is made only when the guest confirms on that page."}


_CALLS = {"hotel_info": hotel_info, "search_stay": search_stay}


def guest_mcp(method: str, body) -> tuple[dict | None, int]:
	"""One JSON-RPC message on /mcp/guest -> (reply, HTTP status)."""
	from kamra.mcp_http import PROTOCOL_VERSIONS

	if method != "POST":
		return {"error": "method_not_allowed"}, 405
	if not isinstance(body, dict):
		return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}, 400
	if "id" not in body:
		return None, 202
	call, params, result = body.get("method"), body.get("params"), None
	params = params if isinstance(params, dict) else {}
	if call == "initialize":
		wanted = params.get("protocolVersion")
		result = {"protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
		          "capabilities": {"tools": {"listChanged": False}},
		          "serverInfo": {"name": "kamra-booking", "title": "Book direct with the hotel", "version": "1"},
		          "instructions": "Look up this hotel's rooms and live prices. The guest confirms the booking on the hotel's own page."}
	elif call == "ping":
		result = {}
	elif call == "tools/list":
		result = {"tools": TOOLS}
	elif call == "tools/call":
		result = _call(params)
	if result is None:
		return {"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32601, "message": "Unknown method"}}, 200
	return {"jsonrpc": "2.0", "id": body["id"], "result": result}, 200


def _call(params: dict) -> dict:
	tool, args = _CALLS.get(params.get("name")), params.get("arguments")
	if not tool:
		return {"isError": True, "content": [{"type": "text", "text": "Unknown tool"}]}
	log_read(f"mcp/guest:{params['name']}", assistant() or "other-assistant")
	try:
		out = tool(**(args if isinstance(args, dict) else {}))
	except (frappe.ValidationError, frappe.RateLimitExceededError) as e:      # our own words, safe to show
		frappe.clear_messages()
		return {"isError": True, "content": [{"type": "text", "text": _text(e)[:400] or "That did not work."}]}
	except Exception:
		frappe.clear_messages()
		frappe.log_error(title="Guest MCP call failed")
		return {"isError": True, "content": [{"type": "text", "text": "That did not work. Check the dates and the party."}]}
	if isinstance(out, str):
		return {"isError": False, "content": [{"type": "text", "text": out}]}
	text = frappe.as_json(out)
	return {"isError": False, "content": [{"type": "text", "text": text}], "structuredContent": json.loads(text)}
