"""Payment Links for folio settlement.

Lightweight by design: one REST call out, one webhook in. Which gateways a
property may use is its country pack's call (India: Razorpay, Cashfree;
Argentina: Mercado Pago);
this module decides what a link is for and posts the money, and never
speaks a gateway's API itself.
"""

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import nowdate

from kamra.authz import require_perm


def _settings(property: str):
	name = frappe.db.get_value(
		"Payment Gateway Settings", {"property": property, "enabled": 1})
	if not name:
		frappe.throw(
			"No payment gateway configured for this property. "
			"Add API keys under Payment Gateway Settings."
		)
	return frappe.get_doc("Payment Gateway Settings", name)


def create_payment_link(folio_name: str, amount: float | None = None,
                        purpose: str = "Stay bill") -> dict:
	"""A link for the folio's balance - or, before arrival, for an explicit
	amount (a booking deposit), when the folio has no charges yet."""
	from kamra import localization as loc

	folio = frappe.get_doc("Folio", folio_name)
	if folio.status == "Closed":
		frappe.throw("Folio is closed.")
	amount = float(amount) if amount else float(folio.balance or 0)
	if amount <= 0:
		frappe.throw("Nothing due on this folio.")
	pack = loc.pack_for(folio.property)
	if not loc.payment_gateways(pack):
		frappe.throw("Online payment links are not available for this property's country.")
	settings = _settings(folio.property)
	guest = frappe.get_doc("Guest", folio.guest)
	currency = frappe.get_cached_value("Property", folio.property,
	                                   "currency") or loc.default_currency(pack)

	if settings.test_mode:
		# local demo: fake link, settle via the webhook simulator
		link_id = f"plink_TEST{frappe.generate_hash(length=10)}"
		url = loc.test_gateway_link(pack, settings.gateway, link_id)
	else:
		link_id, url = loc.create_gateway_link(
			pack, settings,
			amount=amount,
			currency=currency.upper(),
			reference=folio.name,
			description=f"{purpose} {folio.name} · {folio.guest_name}",
			customer={"name": guest.full_name, "contact": guest.phone or "",
			          "email": guest.email or ""},
			notes={"folio": folio.name, "property": folio.property},
		)

	folio.db_set("payment_link_id", link_id, update_modified=False)
	folio.db_set("payment_link_url", url, update_modified=False)
	folio.db_set("payment_link_amount", amount, update_modified=False)

	from kamra.savings import log_action
	log_action("send_payment_link", "Folio", folio.name, folio.property,
	           minutes_saved=4,
	           rationale=f"{purpose} link {currency} {amount:,.0f} for {guest.full_name}",
	           channel="API")
	return {"url": url, "link_id": link_id, "amount": amount,
	        "currency": currency, "test_mode": bool(settings.test_mode)}


def settle_payment_link(folio_name: str, link_id: str, amount: float) -> bool:
	"""Post money received through a link, once per link payment. Money that
	arrives before the guest does is an Advance on the booking: it counts
	toward the deposit and confirms a held booking."""
	folio = frappe.get_doc("Folio", folio_name)
	if amount <= 0 or any(p.reference == link_id for p in folio.payments) \
			or frappe.db.exists("Folio Payment", {  # or it has since moved to another bill
				"reference": link_id, "mode": "Payment Link"}):
		return False
	res = frappe.get_doc("Reservation", folio.reservation) \
		if folio.reservation else None
	pre_arrival = bool(res and res.status in (
		"Confirmed", "Pending Payment", "Held"))
	# the folio row and the ledger land together or not at all: a failure
	# raises, so the gateway retries the event
	sp = "plink_" + frappe.generate_hash(length=8)
	frappe.db.savepoint(sp)
	folio.append("payments", {
		"posting_date": nowdate(),
		"payment_kind": "Advance" if pre_arrival else "Payment",
		"mode": "Payment Link",
		"amount": amount,
		"reference": link_id,
	})
	from kamra.folio import _recalculate
	_recalculate(folio)
	folio.save(ignore_permissions=True)
	from kamra.ledger import record_payment_ledger
	try:
		record_payment_ledger(folio, folio.payments[-1].as_dict())
	except frappe.QueryDeadlockError:
		raise  # the savepoint went with the whole transaction
	except Exception:
		frappe.db.rollback(save_point=sp)
		raise
	if pre_arrival:
		frappe.db.set_value("Reservation", res.name, "advance_paid",
		                    float(res.advance_paid or 0) + amount)
		from kamra import localization as loc
		loc.emit_fiscal_event(
			loc.pack_for(folio.property), "advance_received", "Folio", folio.name,
			property=folio.property, reference=folio.payments[-1].name,
			department="Front Office", amount=float(amount), mode="Payment Link",
			reservation=res.name, reservation_status=res.status)
		if res.status in ("Pending Payment", "Held"):
			from kamra.api import _confirm_status
			res.reload()  # the set_value above changed its modified stamp: saving the old copy is refused
			_confirm_status(res)
	from kamra.savings import log_action
	log_action("payment_received", "Folio", folio.name, folio.property,
	           minutes_saved=3,
	           rationale=f"{amount:,.0f} {'deposit ' if pre_arrival else ''}"
	                     f"auto-posted from payment link",
	           agent_name="Payments", channel="API")
	return True


# ── payment requests before arrival ──────────────────────────────────────
# Settings -> Front Desk -> Payment requests: each morning, guests arriving
# within N days who still owe something get a payment link for a share of the
# stay (the property's, or the booking source's own), once per booking
# (a Stay Message row per channel, kamra.guest_messages), and optionally one
# reminder closer to arrival. Nothing is cancelled for not paying.

def owed_before_arrival(res) -> float:
	"""What to ask the guest for now: the share of the stay not paid yet. 0
	where the OTA collected it or a company or group pays."""
	from frappe.utils import flt

	from kamra.checkin import _billing
	b = _billing(res)
	if b["payer"] not in ("Guest", "OTA, guest pays here"):
		return 0.0
	owed = max(0.0, flt(b["balance_due"], 2))
	pct = _share_to_ask(res)
	if pct >= 100:
		return owed
	from kamra.pricing import advance_amount
	return min(owed, max(0.0, flt(
		advance_amount(res.property, flt(b["stay_total"]), pct) - flt(b["advance_paid"]), 2)))


def _share_to_ask(res) -> float:
	"""The % of the stay to ask for: the booking source's own, 0 where that
	source is not asked, else the property's."""
	from frappe.utils import flt

	from kamra.booking_sources import find
	from kamra.settings import get_setting
	src = find(res.get("channel")) or find(res.get("direct_source")) or find(res.get("source")) or {}
	if src.get("payment_request") == "Do not ask":
		return 0.0
	if src.get("payment_request") == "Ask for a share":
		return flt(src.get("payment_request_pct"))
	return flt(get_setting(res.property, "payreq_pct"))


def balance_link(res) -> dict:
	"""{amount_due, payment_link} for the message: the bill's last link when
	it is unpaid and for the same amount (the other channel, the reminder),
	else a new one."""
	from kamra.folio import open_folio
	from kamra.localization import money_text
	due = owed_before_arrival(res)
	folio = open_folio(res)
	f = frappe.db.get_value("Folio", folio, ["payment_link_id", "payment_link_url", "payment_link_amount"],
	                        as_dict=True)
	paid = f.payment_link_id and frappe.db.exists(
		"Folio Payment", {"reference": f.payment_link_id, "mode": "Payment Link"})
	url = f.payment_link_url if f.payment_link_url and not paid and \
		abs(float(f.payment_link_amount or 0) - due) < 0.005 else \
		create_payment_link(folio, amount=due, purpose="Balance before arrival")["url"]
	return {"amount_due": money_text(res.property, due), "payment_link": url}


def _live_gateway(prop: str) -> bool:
	"""A gateway a guest can really pay through (not test mode)."""
	from kamra import localization as loc
	test = frappe.db.get_value("Payment Gateway Settings",
	                           {"property": prop, "enabled": 1}, "test_mode")
	return test is not None and not int(test) and bool(loc.payment_gateways(loc.pack_for(prop)))


def run_payment_requests() -> dict:
	"""09:00, every property that turned payment requests on."""
	from frappe.utils import add_days, cint, flt, getdate, nowdate

	from kamra.guest_messages import channels, send_all
	from kamra.localization import money_text
	from kamra.savings import log_action
	from kamra.settings import get_setting

	today = getdate(nowdate())
	sent = 0
	for prop in frappe.get_all("Property", filters={"disabled": 0}, pluck="name"):
		chans = channels(prop, "Payment request")
		if not chans or not _live_gateway(prop):
			continue
		days = cint(get_setting(prop, "payreq_days"))
		remind = cint(get_setting(prop, "payreq_reminder_days"))
		minimum = flt(get_setting(prop, "payreq_min_amount"))
		no_deposit_only = get_setting(prop, "payreq_bookings") == "Bookings with no deposit"
		arrivals = frappe.get_all(
			"Reservation", fields=["name", "check_in_date", "advance_paid"],
			filters={"property": prop, "status": "Confirmed",
			         "check_in_date": ("between", [today, add_days(today, max(days, remind))])})
		asked = set(frappe.get_all(
			"Stay Message", pluck="reservation",
			filters={"reservation": ("in", [r.name for r in arrivals] or [""]),
			         "event": "Payment request", "status": "Sent"}))
		for r in arrivals:
			if r.name in asked:
				event = "Payment reminder" if remind and \
					getdate(r.check_in_date) <= add_days(today, remind) else None
			elif getdate(r.check_in_date) <= add_days(today, days) and \
					not (no_deposit_only and flt(r.advance_paid) > 0):
				event = "Payment request"
			else:
				event = None
			if not event:
				continue
			due = owed_before_arrival(frappe.get_doc("Reservation", r.name))
			if due <= 0 or due < minimum:
				continue
			n = send_all(r.name, event, chans)
			if n:
				log_action("payment_request", "Reservation", r.name, prop,
				           minutes_saved=3, agent_name="Payments", channel="API",
				           rationale=f"{event}: {money_text(prop, due)} sent to the guest")
				sent += n
	return {"processed": sent}


def payment_requests_sent(reservation: str) -> list[dict]:
	"""[{event, on}]: when the guest was asked, and reminded, for the deposit
	panel on the reservation."""
	first = {}
	for m in frappe.get_all(
			"Stay Message", fields=["event", "creation"], order_by="creation asc",
			filters={"reservation": reservation, "status": "Sent",
			         "event": ("in", ["Payment request", "Payment reminder"])}):
		first.setdefault(m.event, str(m.creation)[:10])
	return [{"event": e, "on": d} for e, d in first.items()]


def handle_webhook(gateway: str, payload: bytes, headers: dict,
                   query: dict | None = None) -> dict:
	"""Settle a gateway's "link paid" event. Idempotent: a retried event
	never posts the same payment twice. A bad signature raises."""
	from kamra import localization as loc

	paid = loc.parse_payment_webhook(gateway, payload, headers, _settings, query)
	if not paid:
		return {"ignored": True}
	if paid["folio"].startswith("VB:"):
		from kamra.banquet_ops import settle_term_link
		posted = settle_term_link(paid["folio"], paid["link_id"], paid["amount"])
		return {"ok": True, "function": paid["folio"][3:].partition(":")[0], "posted": posted}
	posted = settle_payment_link(paid["folio"], paid["link_id"], paid["amount"])
	return {"ok": True, "folio": paid["folio"], "posted": posted}


def _webhook(gateway: str) -> dict:
	headers = {k.lower(): v for k, v in (frappe.request.headers or {}).items()}
	out = handle_webhook(gateway, frappe.request.get_data() or b"{}", headers,
	                     (frappe.request.args or {}))
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return out


@frappe.whitelist(allow_guest=True, methods=["POST"])
def razorpay_webhook():
	"""Razorpay calls this on payment_link.paid. Point the webhook at
	/api/method/kamra.payments.razorpay_webhook"""
	return _webhook("Razorpay")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def cashfree_webhook():
	"""Cashfree posts here for every link (set per link as notify_url)."""
	return _webhook("Cashfree")


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=1200, seconds=3600)
def mercado_pago_webhook():
	"""Mercado Pago calls this on its "order" event. Set this address in the
	application's Webhooks page:
	/api/method/kamra.payments.mercado_pago_webhook"""
	return _webhook("Mercado Pago")


@frappe.whitelist()
@require_perm("Folio", "audit_voids")
def gateway_info(property: str, gateway: str = "") -> dict:
	"""What the Payments settings card shows beside the keys: where the
	gateway reports payments, and where to open an account."""
	from kamra import localization as loc

	pack = loc.pack_for(property)
	if not gateway:
		gateway = frappe.db.get_value("Payment Gateway Settings",
		                              {"property": property}, "gateway") \
			or (loc.payment_gateways(pack) or [""])[0]
	return loc.gateway_info(pack, gateway)
