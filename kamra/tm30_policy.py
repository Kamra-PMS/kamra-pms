"""Review-only TM30 selection. No government schema, codebook or exporter.

Country matching is an internal aid, never an Immigration nationality code.
Unknown input stays unknown; passport possession does not prove nationality.
"""

import hashlib
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

BANGKOK = ZoneInfo("Asia/Bangkok")
MAX_DAYS = 31
THAI = frozenset({"thai", "thailand", "th", "tha", "ไทย", "สัญชาติไทย"})
# Common profile/MRZ spellings, resolved only when the target Country exists.
ALIASES = {
	"american": "united states",
	"usa": "united states",
	"british": "united kingdom",
	"gbr": "united kingdom",
	"chinese": "china",
	"chn": "china",
	"indian": "india",
	"ind": "india",
	"french": "france",
	"fra": "france",
	"german": "germany",
	"deu": "germany",
	"japanese": "japan",
	"jpn": "japan",
	"australian": "australia",
	"aus": "australia",
	"malaysian": "malaysia",
	"mys": "malaysia",
	"singaporean": "singapore",
	"sgp": "singapore",
	"burmese": "myanmar",
	"mmr": "myanmar",
}


def export_gate():
	return {"allowed": False, "code": "internal_review_only", "review_only": True}


def dates(start_date, end_date):
	if not all(isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) for v in (start_date, end_date)):
		raise ValueError("invalid_range")
	start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
	if start > end or end.year >= 9999 or (end - start).days >= MAX_DAYS:
		raise ValueError("invalid_range")
	return start, end


def instant(value, site_zone):
	if not value:
		raise ValueError("arrival_missing")
	value = (
		value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
	)
	if value.tzinfo is None:
		value = value.replace(tzinfo=ZoneInfo(site_zone))
	return value.astimezone(BANGKOK)


def boundaries(start, end, site_zone):
	zone = ZoneInfo(site_zone)
	return tuple(
		datetime.combine(d, time.min, BANGKOK).astimezone(zone).replace(tzinfo=None)
		for d in (start, end + timedelta(days=1))
	)


def nationality(value, countries):
	key = str(value or "").strip().casefold()
	if key in THAI:
		return "thai"
	if key and (key in countries or ALIASES.get(key) in countries):
		return "foreign"
	return "unknown"


def mask(value):
	value = str(value or "")
	return "••••" + (value[-4:] if len(value) > 4 else "") if value else ""


def clean(value):
	return str(value or "").strip()


def exclusion_reason(person, countries, *, discarded=False):
	"""Classify source data before masking. Never infer nationality from ID type.

	Resolved Country master values are review eligibility, not verified Immigration
	codes or proof of document verification. Reasons are mutually exclusive.
	"""
	if discarded:
		return "privacy_unavailable"
	nat = nationality(person.get("nationality"), countries)
	if nat == "thai":
		return "thai"
	if nat != "foreign":
		return "nationality_unknown"
	identity = clean(person.get("id_number"))
	if clean(person.get("id_type")).casefold() != "passport":
		return "passport_missing_or_redacted"
	if not identity or any(c in identity for c in "•*●") or any(ord(c) < 32 for c in identity):
		return "passport_missing_or_redacted"
	return None


def exclusion_counts():
	return {
		key: 0
		for key in ("thai", "nationality_unknown", "passport_missing_or_redacted", "privacy_unavailable")
	}


def row(property, reservation, person_key, person, arrival, room, countries, *, discarded=False, full=False):
	# Never resurrect a discarded stay from the shared Guest's later visit.
	person = {} if discarded else person
	nat = nationality(person.get("nationality"), countries)
	if exclusion_reason(person, countries, discarded=discarded):
		return None
	name, identity = clean(person.get("full_name")), clean(person.get("id_number"))
	issues = []
	if discarded:
		issues.append("privacy_unavailable")
	else:
		if nat == "unknown":
			issues.append("nationality_unknown")
		if not name:
			issues.append("name_missing")
		if clean(person.get("id_type")).casefold() != "passport":
			issues.append("passport_type_missing")
		if not identity or any(c in identity for c in "•*…"):
			issues.append("passport_missing_or_redacted")
		if any(ord(c) < 32 for c in name + identity + clean(person.get("nationality"))):
			issues.append("invalid_text")
	if not room:
		issues.append("room_missing")
	source = f"{property}\0{reservation}\0{person_key}\0{arrival.isoformat()}"
	return {
		"key": hashlib.sha256(source.encode()).hexdigest(),
		"reservation": reservation,
		"person_key": person_key,
		"name": name if full else ("••••" if name else ""),
		"passport": identity if full else mask(identity),
		"nationality": clean(person.get("nationality"))[:100] if nat != "unknown" or full else "",
		"nationality_state": nat,
		"room": room,
		"arrived_at": arrival.isoformat(),
		"issues": issues,
		"review_only": True,
	}
