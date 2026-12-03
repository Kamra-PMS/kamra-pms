"""Manual TM30 XLS export; original template verified 2026-12-03. No submission."""

import re
from datetime import date, datetime
from io import BytesIO

from kamra import tm30_policy as policy

TEMPLATE_SHA256 = "92e55c3e2cc0702f00d475450a1bcc257d37fb195e4ceb417f10f21619c9e680"
SHEET = "แบบแจ้งที่พัก Inform Accom"
HEADERS = [
	"ชื่อ\nFirst Name *",
	"ชื่อกลาง\nMiddle Name",
	"นามสกุล\nLast Name",
	"เพศ\nGender *",
	"เลขหนังสือเดินทาง\nPassport No. *",
	"สัญชาติ\nNationality *",
	"วัน เดือน ปี เกิด\nBirth Date\nDD/MM/YYYY(ค.ศ. / A.D.) \nเช่น 17/06/1985 หรือ 10/00/1985 หรือ 00/00/1985",
	"วันที่แจ้งออกจากที่พัก\nCheck-out Date\nDD/MM/YYYY(ค.ศ. / A.D.) \nเช่น 14/06/2023",
	"เบอร์โทรศัพท์\nPhone No.",
]
# Exact codes extracted from the original template; historical/special codes
# are not guessed or converted to a modern nationality.
TEMPLATE_CODES = frozenset(
	"AFG AGO AIA ALB ALD AND ANT ARE ARG ARM ASM ATF ATG AUS AUT AWB AZE BDI BEL BEN BFA BGD BGR BHR BHS BIH BLR BLZ BMU BOL BRA BRB BRN BTN BVT BWA CAF CAN CCK CHE CHL CHN CIV CMR COD COG COK COL COM CPV CRI CUB CXR CYM CYP CZE DEU DIM DJI DMA DNK DOM DZA ECU EGY ERI ESP EST ETH FIN FJI FLK FRA FRO FSM FXX GAB GBN GBR GEO GHA GIB GIN GLP GMB GNB GNQ GRC GRD GRL GTM GUF GUM GUY HKG HMD HND HRV HTI HUN IDN IND IOT IRL IRN IRQ ISL ISR ITA JAM JOR JPN KAZ KEN KGZ KHM KIR KNA KOR KWT LAO LBN LBR LBY LCA LIE LKA LSO LTU LUX LVA MAC MAR MCO MDA MDG MDV MEX MHL MKD MLI MLT MMR MNE MNG MNP MOZ MRT MSR MTQ MUS MWI MYS MYT NAM NCL NER NFK NGA NIC NIU NLD NOR NPL NRU NZL OMN PAK PAN PCN PER PHL PLT PLW PNG POL PRI PRK PRT PRY PYF QAT REU RKS ROU RUS RWA SAU SCT SDN SEN SGP SGS SHN SJM SLB SLE SLV SMR SOM SPM SRB SSD STP SUR SVK SVN SWE SWZ SYC SYR TCA TCD TGO THA TJK TKL TKM TLS TMP TON TTO TUN TUR TUV TWN TZA UGA UKR UMI UNA UNO URY USA UTO UZB VAT VCT VEN VIS VNM VUT WLF WSM XXA XXB XXC XXX YEM YUG ZAF ZAR ZIM ZMB ZWE".split()
)


def nationality(value, countries):
	import pycountry

	key = policy.clean(value).casefold()
	if policy.nationality(value, countries) != "foreign":
		return None
	key = policy.ALIASES.get(key, key)
	# Exact ISO names/alpha codes only; never fuzzy matching or issuer country.
	matches = [
		country
		for country in pycountry.countries
		if key
		in {
			str(getattr(country, field, "")).casefold()
			for field in ("name", "official_name", "common_name", "alpha_2", "alpha_3")
		}
	]
	if len(matches) == 1:
		code = matches[0].alpha_3
		if code in TEMPLATE_CODES and code not in {"THA", "XXX", "XXA", "XXB", "XXC"}:
			return code
	return None


def date_text(value):
	if not value:
		return ""
	if isinstance(value, datetime):
		value = value.date()
	if not isinstance(value, date):
		value = date.fromisoformat(str(value))
	return f"{value.day:02d}/{value.month:02d}/{value.year:04d}"


def candidate(person, countries, departure=None):
	# Never split full_name or infer an occupant's given name from another guest.
	first = policy.clean(person.get("first_name"))
	gender = {"Male": "M", "Female": "F", "M": "M", "F": "F"}.get(person.get("gender"))
	code = nationality(person.get("nationality"), countries)
	errors = []
	if not first:
		errors.append("first_name_missing")
	if not gender:
		errors.append("gender_missing_or_unsupported")
	if not code:
		errors.append("nationality_code_unmapped")
	passport = policy.clean(person.get("id_number"))
	if not re.fullmatch(r"[A-Za-z0-9]+", passport):
		errors.append("passport_invalid")
	try:
		birth, checkout = date_text(person.get("date_of_birth")), date_text(departure)
	except (ValueError, TypeError):
		birth, checkout = "", ""
		errors.append("date_invalid")
	values = [
		first,
		policy.clean(person.get("middle_name")),
		policy.clean(person.get("last_name")),
		gender or "",
		passport,
		code or "",
		birth,
		checkout,
		policy.clean(person.get("phone")),
	]
	if any(any(ord(c) < 32 for c in v) for v in values):
		errors.append("invalid_text")
	return values, errors


def workbook(rows):
	import xlwt

	if not rows or len(rows) > 1000 or any(len(r) != 9 for r in rows):
		raise ValueError("tm30_official_invalid_rows")
	wb = xlwt.Workbook(encoding="utf-8")
	ws = wb.add_sheet(SHEET)
	style = xlwt.easyxf(num_format_str="@")
	for index, values in enumerate([HEADERS, *rows]):
		for col, value in enumerate(values):
			# xlwt writes Python str as BIFF LABELSST, never Formula. Literal
			# =,+,-,@ text stays exact; no altered passport or synthetic apostrophe.
			ws.write(index, col, str(value), style)
	output = BytesIO()
	wb.save(output)
	return output.getvalue()


def source_revision(key, reservation_modified, person_modified):
	import hashlib

	# No raw identity fields are hashed or disclosed. Both source documents are
	# re-read; normal Frappe edits update modified, including occupant parent saves.
	return hashlib.sha256(f"{key}|{reservation_modified}|{person_modified}".encode()).hexdigest()


def parse_confirmations(value):
	import json

	if isinstance(value, str):
		if len(value) > 1000000:
			raise ValueError("confirmation_size")
		value = json.loads(value)
	if value is None:
		return {}
	if not isinstance(value, list) or len(value) > 1000:
		raise ValueError("confirmation_shape")
	result = {}
	allowed = {"key", "revision", "first_name", "middle_name", "last_name", "gender", "confirmed"}
	for item in value:
		if not isinstance(item, dict) or set(item) - allowed or item.get("confirmed") is not True:
			raise ValueError("confirmation_shape")
		key = item.get("key")
		if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key) or key in result:
			raise ValueError("confirmation_key")
		for field in ("first_name", "middle_name", "last_name", "gender", "revision"):
			v = item.get(field, "")
			if not isinstance(v, str) or len(v) > 200 or any(ord(c) < 32 for c in v):
				raise ValueError("confirmation_text")
		result[key] = item
	return result


def confirm_person(person, confirmation, revision):
	if confirmation is None:
		return person
	if confirmation.get("revision") != revision:
		raise ValueError("confirmation_stale")
	prepared = {
		field: person.get(field)
		for field in (
			"first_name",
			"middle_name",
			"last_name",
			"gender",
			"nationality",
			"id_number",
			"date_of_birth",
			"phone",
		)
	}
	needs_name = not policy.clean(person.get("first_name"))
	needs_gender = person.get("gender") not in ("Male", "Female", "M", "F")
	if not needs_name and not needs_gender:
		raise ValueError("confirmation_unneeded")
	for field in ("first_name", "middle_name", "last_name"):
		if field in confirmation:
			if not needs_name:
				raise ValueError("confirmation_existing_name")
			prepared[field] = policy.clean(confirmation[field])
	if "gender" in confirmation:
		if not needs_gender or confirmation["gender"] not in ("M", "F"):
			raise ValueError("confirmation_gender")
		prepared["gender"] = confirmation["gender"]
	return prepared
