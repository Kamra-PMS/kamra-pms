import json
import os
import re
import secrets
from html import escape

import frappe
from frappe.utils import get_url, strip_html

from kamra.csrf import session_csrf_token

# The SPA owns its own routing; never cache the boot shell.
no_cache = 1


def get_context(context):
	"""Serve the built React SPA shell with the session CSRF token injected
	(staff paths only) under a Content-Security-Policy.

	The front-end is built by Vite into kamra/public/frontend (served by Frappe
	at /assets/kamra/frontend/). We read that index.html at request time — so
	asset hashes never need to be hard-coded — and inject window.csrf_token so
	the SPA can POST to whitelisted endpoints once the user is logged in.
	"""
	path = frappe.request.path if frappe.request else "/kamra"
	if path.strip("/") in ("", "index"):
		_leave_front_page()

	index_path = frappe.get_app_path("kamra", "public", "frontend", "index.html")
	if not os.path.exists(index_path):
		frappe.throw(
			frappe._(
				"Kamra front-end is not built. Run "
				"<code>cd apps/kamra/frontend && yarn install && yarn build</code> "
				"(Frappe Cloud runs this automatically on deploy)."
			),
			title="Kamra not built",
		)

	with open(index_path, encoding="utf-8") as f:  # nosemgrep: frappe-security-file-traversal -- serves the app's own built index.html from a fixed app path, not user input
		html = f.read()

	booking = bool(_BOOKING.match(path))
	# The socket.io namespace is the site name, which is not the hostname on
	# a custom domain - without it live updates silently never arrive.
	site = json.dumps(frappe.local.site).replace("<", "\\u003c")
	boot = f"document.documentElement.classList.add('js'); window.kamra_site = {site};"
	# The booking pages run the hotel's GA/Meta tags and never need the token
	# (guest calls are exempt); a staff session that opens one fetches it on
	# its first refused POST (api.ts refreshCsrfToken).
	if not booking:
		boot = f'window.csrf_token = "{session_csrf_token()}"; ' + boot
	elif frappe.session.user != "Guest":
		# a signed-in session never loads the hotel's trackers (lib/tracking.ts):
		# they could read this origin's API as that user, and staff testing the
		# page are not visitors or conversions
		boot += " window.kamra_signed_in = true;"
	nonce = secrets.token_urlsafe(16)
	frappe.local.response_headers["Content-Security-Policy"] = _csp(nonce, booking)
	# Inject before the module script so the token is set before the app boots.
	html = html.replace("</head>", f'<script nonce="{nonce}">{boot}</script></head>', 1)
	html = _with_meta(html, path)
	if booking:
		from kamra.agent_ready import log_read
		log_read(path.removeprefix("/kamra/").split("/")[0])

	context.spa_html = html
	context.no_cache = 1
	return context


def _leave_front_page():
	"""The SPA only draws under /kamra, so the bare address must go somewhere:
	staff to their desk, guests to the booking page once there are rooms to
	sell, everyone else to sign-in."""
	target = "/kamra"
	if frappe.session.user == "Guest":
		live = frappe.get_all("Property", {"booking_engine_enabled": 1, "disabled": 0}, pluck="name")
		if live and frappe.db.exists("Room", {"property": ("in", live)}):
			target = "/kamra/book"
	query = frappe.request.query_string.decode("latin-1")  # keeps ad and campaign tags
	frappe.local.flags.redirect_location = target + (f"?{query}" if query else "")
	# 302: the answer changes when rooms are added or someone signs in
	raise frappe.Redirect(302)


# Guest booking pages: GA4 and Meta Pixel load here after consent (lib/tracking.ts).
_BOOKING = re.compile(r"^/kamra/(?:book|stay)(?:/|$)")
_TRACKER_SCRIPTS = "https://www.googletagmanager.com https://connect.facebook.net"
# the optional check before a booking is sent (kamra.bot_check)
_BOT_CHECK = "https://challenges.cloudflare.com"
_TRACKER_CONNECT = (
	"https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com"
	" https://*.g.doubleclick.net https://www.google.com https://www.facebook.com https://connect.facebook.net"
)


def _csp(nonce: str, booking: bool) -> str:
	"""Scripts only from this site (the built app has no inline script; the
	boot script carries the nonce), plus the trackers on booking pages.
	Images and video come from wherever the hotel hosts them; maps embed
	Google or OpenStreetMap. Not framed by other sites: the booking page is
	linked to, not embedded."""
	script = f"'self' 'nonce-{nonce}'" + (f" {_TRACKER_SCRIPTS} {_BOT_CHECK}" if booking else "")
	connect = "'self'" + (f" {_TRACKER_CONNECT}" if booking else "")
	return "; ".join((
		"default-src 'self'",
		f"script-src {script}",
		# React style props are CSSOM (not governed); receipt/report previews
		# and rich-text descriptions carry style attributes and <style> blocks
		"style-src 'self' 'unsafe-inline'",
		"img-src 'self' data: blob: https:",
		"media-src 'self' data: blob: https:",
		"font-src 'self' data:",
		f"connect-src {connect}",
		"frame-src https://maps.google.com https://www.google.com https://www.openstreetmap.org"
		+ (f" {_BOT_CHECK}" if booking else ""),
		"worker-src 'self'",
		"manifest-src 'self'",
		"object-src 'none'",
		"base-uri 'self'",
		"frame-ancestors 'self'",
	))


# Link previews and most crawlers never run the SPA, so the guest pages get
# their title, description and image in the HTML itself. Staff screens and
# tokenized check-in links are kept out of search.
_GUEST = re.compile(r"^/(?:$|(?:kamra/)?book(?:/|$)|(?:kamra/)?stay/([^/]+))")


def _with_meta(html: str, path: str) -> str:
	match = _GUEST.match(path or "/")
	if not match:
		return html.replace("</head>", '<meta name="robots" content="noindex" /></head>', 1)
	meta = _guest_meta(match.group(1))
	if not meta:  # several hotels and none picked: the page lists them
		return html
	if meta.get("lang"):
		html = re.sub(r'<html lang="[^"]*"', f'<html lang="{escape(meta["lang"])}"', html, count=1)
	html = re.sub(r"<title>.*?</title>", f"<title>{escape(meta['title'])}</title>", html, count=1, flags=re.S)
	html = re.sub(r'<meta\s+name="description"[^>]*>', "", html, count=1, flags=re.S)
	tags = [
		f'<meta name="description" content="{escape(meta["description"])}" />',
		f'<meta property="og:title" content="{escape(meta["title"])}" />',
		f'<meta property="og:description" content="{escape(meta["description"])}" />',
		f'<meta property="og:url" content="{escape(meta["url"])}" />',
		'<meta property="og:type" content="website" />',
		f'<link rel="canonical" href="{escape(meta["url"])}" />',
	]
	if meta.get("image"):
		image = escape(get_url(meta["image"]) if meta["image"].startswith("/") else meta["image"])
		tags += [f'<meta property="og:image" content="{image}" />',
		         '<meta name="twitter:card" content="summary_large_image" />']
	html = html.replace("</head>", "".join(tags) + "</head>", 1)
	return _with_facts(html, meta)


def _with_facts(html: str, meta: dict) -> str:
	"""schema.org data and the hotel in plain text, for readers that never run
	the app. The app hides the text at once (html.js), so guests never see it."""
	from kamra.agent_ready import head_and_body
	try:
		data, text = head_and_body(meta["property"], meta["many"])
	except Exception:      # the page itself never waits on this
		frappe.log_error(title="Booking page facts for search failed")
		return html
	style = "<style>.js #kamra-plain{display:none}#kamra-plain{max-width:760px;margin:40px auto;padding:0 20px;font-family:system-ui}</style>"
	return html.replace("</head>", data + style + "</head>", 1).replace("</body>", text + "</body>", 1)


def _guest_meta(slug: str | None) -> dict | None:
	from kamra.booking_slugs import property_for_slug, resolve_public_slug

	listing = None
	try:
		if slug:
			scope = resolve_public_slug(slug)
			name = scope["property"]
			listing = scope.get("room_type_name")
		else:
			name = property_for_slug(frappe.form_dict.get("property") or "")
			if not name:
				live = frappe.get_all("Property", {"booking_engine_enabled": 1, "disabled": 0},
				                      pluck="name", limit=2)
				if len(live) != 1:
					return None
				name = live[0]
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		return None
	prop = frappe.get_cached_doc("Property", name)
	place = ", ".join(x for x in (prop.city, prop.state) if x)
	title = prop.get("meta_title") or (
		f"{prop.property_name}{', ' + place if place else ''} · Book direct")
	if listing:
		title = f"{listing} · {prop.property_name}"
	description = (prop.get("meta_description")
	               or strip_html(prop.get("showcase_description") or "").strip()
	               or f"Book {prop.property_name}{' in ' + place if place else ''} directly with the hotel.")
	from kamra.agent_ready import booking_url, live_properties
	from kamra.booking_slugs import slugify
	from kamra.languages import public_booking_language
	many = len(live_properties()) > 1
	# one address per page, whatever dates or tags the link carried
	url = (get_url(f"/kamra/stay/{slug}") if slug else
	       booking_url((prop.get("page_slug") or slugify(prop.property_name)) if many else None, dated=False))
	return {"property": name, "many": many, "url": url, "title": title, "description": " ".join(description.split())[:160],
	        "lang": public_booking_language(prop.get("booking_language")),
	        "image": prop.get("og_image") or prop.get("hero_image") or prop.get("logo_url")}
