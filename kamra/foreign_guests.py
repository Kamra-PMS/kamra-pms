"""The report a country wants on each foreign guest (India: Form III, the old
Form C). The country pack says what is asked and how the form prints
(FOREIGN_GUEST_FORM); this module asks it at the desk and in online check-in,
keeps the answers on the stay and fills in one form per foreign guest. A
country whose pack has no form never sees any of it.

The answers are the party's, asked once per stay: people in one booking
travel together. The passport and visa are each person's own."""

import frappe
from frappe import _
from frappe.utils import add_days, cstr, now_datetime

from kamra.activity import log_row
from kamra.authz import require_perm
from kamra.localization import (
	default_nationality,
	foreign_guest_form,
	home_country_iso3,
	is_foreign_national,
	pack_for,
	validate_visa_type,
	visa_labels,
)

ONLINE_OFF, ONLINE_REQUIRED = "Off", "Required"
VISA_KEYS = ("visa_type", "visa_number")


def answers(res) -> dict:
	try:
		out = frappe.parse_json(res.get("foreign_guest_details") or "{}")
	except ValueError:
		out = {}
	return out if isinstance(out, dict) else {}


def _text(value) -> str:
	raw = "".join(ch if ch.isprintable() else " " for ch in cstr(value))
	return " ".join(raw.split())[:140]


def _parsed(raw) -> dict:
	if isinstance(raw, str):
		try:
			raw = frappe.parse_json(raw or "{}")
		except ValueError:
			raw = None
	if not isinstance(raw, dict):
		frappe.throw(_("Please check the travel details."))
	return raw


def clean(form: dict, raw) -> dict:
	"""Only what the form asks, one line each, an option only from its list."""
	raw, out = _parsed(raw), {}
	for f in form["fields"]:
		if f["key"] not in raw:
			continue
		value = _text(raw[f["key"]])
		if value and f.get("options") and value not in f["options"]:
			frappe.throw(_("Pick one of the choices for {0}.").format(_(f["label"])))
		out[f["key"]] = value
	return out


def store(res, form: dict, raw) -> bool:
	"""Merge new answers into the stay's. db.set_value: a save would copy the
	guest's travel into the booking history, which more roles can open."""
	before = answers(res)
	after = {k: v for k, v in {**before, **clean(form, raw)}.items() if v}
	if after == before:
		return False
	value = frappe.as_json(after, indent=None) if after else None
	frappe.db.set_value("Reservation", res.name, "foreign_guest_details", value)
	res.foreign_guest_details = value
	return True


def desk_block(res) -> dict | None:
	"""The questions and what is answered, for the guided check-in."""
	form = foreign_guest_form(pack_for(res.property))
	if not form:
		return None
	return {k: form[k] for k in ("title", "subtitle", "fields")} | {"answers": answers(res)}


# ── online check-in ──────────────────────────────────────────────────────

def _online_mode(property: str) -> str:
	from kamra.settings import get_setting
	return get_setting(property, "precheckin_foreign_details") or "Optional"


def online_block(property: str) -> dict | None:
	"""What the public page asks a foreign guest, or None. Questions only:
	nothing already on file is sent to the link."""
	pack = pack_for(property)
	form, mode = foreign_guest_form(pack), _online_mode(property)
	if not form or mode == ONLINE_OFF:
		return None
	visa = visa_labels(pack)
	return {
		"required": mode == ONLINE_REQUIRED,
		"home_nationality": [x for x in (default_nationality(pack), home_country_iso3(pack)) if x],
		"visa_types": visa["types"], "visa_section": visa["section"],
		"visa_number_label": visa["number"], "fields": form["fields"],
	}


def read_online(property: str, nationality: str, raw) -> tuple[dict, dict]:
	"""(visa, answers) a foreign guest typed online, checked before anything
	is written. Empty for a local guest, a country without a form, or a
	property that does not ask."""
	pack = pack_for(property)
	form, mode = foreign_guest_form(pack), _online_mode(property)
	if not form or mode == ONLINE_OFF or not is_foreign_national(pack, nationality):
		return {}, {}
	raw = _parsed(raw)
	visa = {k: _text(raw.get(k)) for k in VISA_KEYS}
	validate_visa_type(property, visa["visa_type"])
	given = clean(form, raw)
	if mode == ONLINE_REQUIRED:
		labels = {"visa_type": _("Visa type"), "visa_number": _(visa_labels(pack)["number"])}
		missing = [labels[k] for k in VISA_KEYS if not visa[k]]
		missing += [_(f["label"]) for f in form["fields"] if f.get("required") and not given.get(f["key"])]
		if missing:
			frappe.throw(_("Still needed: {0}").format(", ".join(missing)))
	return {k: v for k, v in visa.items() if v}, given


# ── how long the numbers stay ────────────────────────────────────────────

def keeps_number(property: str, nationality: str | None) -> bool:
	"""Must this guest's passport and visa numbers outlive check-out? The
	report is a record the law keeps (India: a year), so Verify & Discard
	leaves them to mask_old_numbers. Photos are still deleted at check-out."""
	pack = pack_for(property)
	return bool((foreign_guest_form(pack) or {}).get("keep_days")) \
		and is_foreign_national(pack, nationality)


def mask_old_numbers() -> int:
	"""Daily: on Verify & Discard, cut the numbers kept for the report to their
	last 4 digits once the country's period is over."""
	from kamra.api import _mask_stay_numbers
	done = 0
	for prop in frappe.get_all("Property", filters={"id_retention": "Verify & Discard"}, pluck="name"):
		days = (foreign_guest_form(pack_for(prop)) or {}).get("keep_days")
		if not days:
			continue
		until = add_days(now_datetime(), -days)
		# ponytail: looks back 60 days, so up to that long an outage is caught up;
		# masking a masked number changes nothing
		for name in frappe.get_all("Reservation", pluck="name", filters={
				"property": prop, "status": "Checked Out",
				"actual_check_out": ("between", [add_days(until, -60), until])}):
			res = frappe.get_doc("Reservation", name)
			# the profile is shared: a later stay still needs its number
			later = frappe.db.exists("Reservation", {
				"guest": res.guest, "name": ("!=", name),
				"status": ("not in", ("Cancelled", "No Show")), "check_out_date": (">", until)})
			_mask_stay_numbers(res, profile=not later)
			done += 1
	return done


# ── the form ─────────────────────────────────────────────────────────────

def _when(value) -> tuple[str, str]:
	"""(date, time) of a datetime, blank where it has not happened."""
	return (str(value)[:10], str(value)[11:16]) if value else ("", "")


def _people(res, pack) -> list[dict]:
	"""Every foreign guest on the stay: the main guest, then the register."""
	from kamra.api import _registration_guest
	main = _registration_guest(res, frappe.get_doc("Guest", res.guest))
	arrived = _when(res.get("actual_check_in"))
	if not arrived[0]:
		arrived = (str(res.check_in_date), "")
	left = _when(res.get("actual_check_out"))
	rows = [{**main, "row": "", "signature": res.get("precheckin_signature")}]
	rows += [{**o.as_dict(), "row": o.name} for o in res.get("occupants") or []]
	out = []
	for p in rows:
		if not is_foreign_national(pack, p.get("nationality")):
			continue
		own_in, own_out = _when(p.get("arrived_at")), _when(p.get("left_at"))
		on, at = own_in if own_in[0] else arrived
		off, off_at = own_out if own_out[0] else left
		out.append({
			"row": p["row"], "full_name": p.get("full_name"), "nationality": p.get("nationality"),
			"passport_number": p.get("id_number") if p.get("id_type") == "Passport" else "",
			"visa_type": p.get("visa_type"), "visa_number": p.get("visa_number"),
			"phone": p.get("phone"), "email": p.get("email"), "signature": p.get("signature"),
			"arrival_date": on, "arrival_time": at, "departure_date": off, "departure_time": off_at,
		})
	return out


def report(res) -> dict | None:
	"""The filled forms, one per foreign guest, or None when the country has
	no form or nobody on the stay is foreign."""
	pack = pack_for(res.property)
	form = foreign_guest_form(pack)
	people = _people(res, pack) if form else []
	if not people:
		return None
	prop = frappe.get_cached_doc("Property", res.property)
	given = answers(res)
	shared = {
		**given, "premises_phone": prop.phone,
		"premises": ", ".join(x for x in (prop.property_name, prop.address_line, prop.city,
		                                  prop.state, prop.pincode) if x),
	}
	missing = [f["label"] for f in form["fields"] if f.get("required") and not given.get(f["key"])]
	forms = []
	for p in people:
		values = {**shared, **p}
		gaps = [label for key, label in (("passport_number", "Passport number"),
		                                 ("visa_number", visa_labels(pack)["number"]))
		        if not p[key]]
		missing += [g for g in gaps if g not in missing]
		forms.append({
			"row": p["row"], "full_name": p["full_name"], "signature": p["signature"],
			"visa_type": p["visa_type"] or "", "visa_number": p["visa_number"] or "",
			"sections": [{"title": title, "rows": [{"label": label, "value": values.get(key) or ""}
			                                       for label, key in rows]}
			             for title, rows in form["print"]],
		})
	return {
		**{k: form[k] for k in ("title", "subtitle", "hint", "fields")},
		"reservation": res.name, "answers": given, "missing": missing,
		"visa_types": visa_labels(pack)["types"], "forms": forms,
	}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def foreign_guest_report(reservation: str):
	"""The country's report on foreign guests (India: Form III), filled in
	from the stay, one form per foreign guest, ready to print or copy to the
	government portal. None when the stay has no foreign guest or the country
	has no such form."""
	return report(frappe.get_doc("Reservation", reservation))


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def save_foreign_guest_details(reservation: str, answers=None, visas=None):
	"""Save the report's travel answers for the stay, and each foreign
	guest's visa. visas = {occupant row, or "" for the main guest:
	{visa_type, visa_number}}. Only what is passed changes; an empty visa
	number keeps the one on file."""
	res = frappe.get_doc("Reservation", reservation)
	form = foreign_guest_form(pack_for(res.property))
	if not form:
		frappe.throw(_("This property's country has no report on foreign guests."))
	if res.status not in ("Confirmed", "Checked In", "Checked Out"):
		frappe.throw(_("This booking is no longer active."))
	changed = store(res, form, answers or {})
	rows = {o.name for o in res.get("occupants") or []}
	for row, visa in _parsed(visas or {}).items():
		visa = _parsed(visa)
		if row and row not in rows:
			frappe.throw(_("The guest list changed since you opened it. Reload and save again."))
		new = {}
		if "visa_type" in visa:
			new["visa_type"] = _text(visa["visa_type"])
			validate_visa_type(res.property, new["visa_type"])
		number = _text(visa.get("visa_number"))
		if number and "•" not in number:
			new["visa_number"] = number
		if not new:
			continue
		if row:
			frappe.db.set_value("Stay Occupant", row, new)
		else:
			_save_main_visa(res, new)
		changed = True
	if changed:
		# never the answers themselves: the activity log is read widely
		log_row("foreign_guest_details", "Reservation", res.name, res.property,
		        f"{form['title']} details updated")
	return report(frappe.get_doc("Reservation", reservation))


def _save_main_visa(res, visa: dict) -> None:
	"""On the profile, and on the stay-only answers where there are any: the
	card and the form show those first."""
	frappe.db.set_value("Guest", res.guest, visa)
	from kamra.checkin import _stay_details
	mine = _stay_details(res)
	if mine:
		frappe.db.set_value("Reservation", res.name, "precheckin_details",
		                    frappe.as_json({**mine, **visa}, indent=None), update_modified=False)
