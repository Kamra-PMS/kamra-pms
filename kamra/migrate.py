"""Migration importers - move a hotel off eZee / Cloudbeds / anything
with a CSV export, without hand-editing the file to match our columns.

The mapper recognises each vendor's header names (synonyms), detects the
date convention (eZee exports day-first, Cloudbeds month-first), resolves
room types by code or name, and maps their status vocabulary onto ours.
`preview_import` shows exactly what would happen - mapping, issues, row
counts - before `run_import` writes anything. History rows (checked-out /
cancelled / no-show) are stored as records, not re-run through live-
booking validation, so importing last year's register can't trip the
overbooking guard.
"""

import csv as csvmod
import hashlib
import io
import re

import frappe
from frappe import _

from kamra.authz import require_perm

# who a header column really is, whatever the vendor called it
SYNONYMS = {
	"guest_name": ["guest name", "guest", "name", "customer name",
	               "full name", "guest full name", "primary guest",
	               "customer"],
	# systems that split the name; used when there is no full-name column
	"first_name": ["first name", "guest first name", "firstname"],
	"last_name": ["last name", "guest last name", "surname"],
	"phone": ["phone", "mobile", "mobile no", "mobile number",
	          "phone number", "contact", "contact no", "contact number"],
	"email": ["email", "e-mail", "email id", "guest email", "email address"],
	"room_type": ["room type", "room type code", "room category",
	              "accommodation type", "room type name", "category",
	              "rate type", "listing", "listing name"],
	"check_in": ["check in", "check-in", "checkin", "check in date",
	             "checkin date", "arrival", "arrival date", "from date",
	             "start date", "date from"],
	"check_out": ["check out", "check-out", "checkout", "check out date",
	              "checkout date", "departure", "departure date", "to date",
	              "end date", "date to"],
	"adults": ["adults", "adult", "no of adults", "# of adults", "pax",
	           "persons"],
	"children": ["children", "child", "kids", "no of children",
	             "no of child", "# of children"],
	"amount_after_tax": ["grand total", "total amount", "total", "amount",
	                     "booking amount", "amount after tax", "net amount",
	                     "total charges", "total revenue", "earnings"],
	"status": ["status", "reservation status", "booking status",
	           "res status"],
	"channel": ["channel", "source", "business source", "booking source",
	            "ota", "market source", "market segment"],
	# the old system's own number: makes a re-run skip what's already in,
	# and lets the opening-balance file point at the stay
	"reservation_no": ["reservation no", "reservation number", "res no",
	                   "reservation id", "booking id", "booking no",
	                   "booking number", "confirmation no",
	                   "confirmation number", "confirmation code"],
	# in-house guests need their room to check in
	"room": ["room", "room no", "room number"],
}
REQUIRED = ("guest_name", "room_type", "check_in", "check_out")

STATUS_MAP = {
	"confirmed": "Confirmed", "booked": "Confirmed", "reserved": "Confirmed",
	"guaranteed": "Confirmed", "new": "Confirmed",
	"checkedin": "Checked In", "inhouse": "Checked In",
	"arrived": "Checked In",
	"checkedout": "Checked Out", "departed": "Checked Out",
	"completed": "Checked Out", "checkout": "Checked Out",
	"cancelled": "Cancelled", "canceled": "Cancelled", "void": "Cancelled",
	"noshow": "No Show",
	# Airbnb's reservations export
	"currentlyhosting": "Checked In", "pastguest": "Checked Out",
}
HISTORY = ("Checked Out", "Cancelled", "No Show")

MONTHS = {m: i + 1 for i, m in enumerate(
	["jan", "feb", "mar", "apr", "may", "jun",
	 "jul", "aug", "sep", "oct", "nov", "dec"])}


def _norm(s: str) -> str:
	return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# Names that mean the field only when no better column is there: a file with
# both "Customer" and "Guest Name" books under the guest.
LAST_RESORT = {"customer", "listing", "listingname", "earnings", "confirmationcode"}


def _map_headers(headers, synonyms=None):
	mapping, used = {}, set()
	headers = sorted(headers, key=lambda h: _norm(h) in LAST_RESORT)
	for canon, alts in (synonyms or SYNONYMS).items():
		keys = {_norm(a) for a in alts}
		for h in headers:
			if h not in used and _norm(h) in keys:
				mapping[canon] = h
				used.add(h)
				break
	return mapping


def _status(raw: str) -> str | None:
	"""Our status for the old system's word. Blank is a live booking; None
	means we don't know the word, and the row must not be guessed live."""
	key = _norm(raw)
	if not key:
		return "Confirmed"
	if key.startswith(("cancelled", "canceled")):  # "Cancelled by guest"
		return "Cancelled"
	return STATUS_MAP.get(key)


# one separator before exactly three digits: 1.250 is 1250 or 1.25
_LONE = re.compile(r"[1-9]\d{0,2}([.,])\d{3}")


def file_amounts(values, digits: int):
	"""parse_amount for one file's amounts, reading a lone 1.250 as the rest
	of the file does: a 980,50 in it makes the comma the decimal, so 1.250 is
	1250. A file that does not say goes by the hotel's currency (`digits`):
	only one with three decimals (a dinar) has 1.250 as one and a quarter."""
	marks = set()
	for v in values:
		seps = [c for c in v or "" if c in ".,"]
		n = "".join(re.findall(r"[\d.,]", v or "")).strip(".,")
		if not seps or _LONE.fullmatch(n):
			continue
		last = max(n.rfind("."), n.rfind(","))
		if last < 0:
			continue
		if n.count(n[last]) == 1:
			# 1.250,50 and 980,5 and 0.500 and 1250.000: the last one is the
			# decimal; 12,50,000 or 1.250.000 has it twice, a thousands mark
			marks.add(n[last])
		elif len(set(re.sub(r"\d", "", n))) == 1:
			marks.add("," if n[last] == "." else ".")
	mark = marks.pop() if len(marks) == 1 else "." if digits == 3 else ""
	return lambda v: parse_amount(v, mark)


def parse_amount(v: str, mark: str | None = None):
	"""A money cell as a float, None if blank. Reads both conventions:
	1,250.50 and 1.250,50 (also 1 250,50 and 1'250.50), a currency before or
	after, and a minus or brackets for negative. Raises ValueError rather
	than guess at anything else.

	With both separators the last one is the decimal. A lone comma before
	exactly three digits is a thousands comma (1,250) and a lone dot a decimal
	point, so a dinar's 12.345 survives, unless the file's own decimal `mark`
	is given (file_amounts; "" = neither)."""
	v = (v or "").strip()
	if not v:
		return None
	bad = ValueError(f"unreadable amount '{v}'")
	v = re.sub(r"/[-=]$", "", v)  # 5,000/- as written in India is not a minus
	v = re.sub(r"^([-(\s]*)([.,]\d)", r"\g<1>0\2", v)  # .50
	numbers = re.findall(r"\d(?:[\d.,'\u2019\s]*\d)?", v)
	if len(numbers) != 1:
		raise bad
	n = re.sub(r"['\u2019\s]", "", numbers[0])
	dot, comma = n.rfind("."), n.rfind(",")
	if mark is not None and _LONE.fullmatch(n):
		decimal = mark if mark and mark in n else None
	elif dot >= 0 and comma >= 0:
		decimal = "." if dot > comma else ","
	elif comma >= 0:
		decimal = None if re.fullmatch(r"[1-9]\d{0,2}(,\d{2,3})*,\d{3}", n) else ","
	else:
		decimal = None if re.fullmatch(r"\d{1,3}(\.\d{3}){2,}", n) else "."
	if decimal is None:
		n = re.sub(r"[.,]", "", n)
	else:
		n = n.replace("," if decimal == "." else ".", "").replace(decimal, ".")
	if n.count(".") > 1:
		raise bad
	negative = "-" in v or (v.startswith("(") and v.endswith(")"))
	return -float(n) if negative else float(n)


def _parse_csv(text: str):
	text = (text or "").lstrip("﻿")
	try:
		dialect = csvmod.Sniffer().sniff(text[:2048], delimiters=",;\t")
	except Exception:
		dialect = csvmod.excel
	rows = [r for r in csvmod.reader(io.StringIO(text), dialect)
	        if any(c.strip() for c in r)]
	if len(rows) < 2:
		frappe.throw(_("The CSV needs a header row and at least one "
		              "data row."))
	headers = [c.strip() for c in rows[0]]
	return headers, [
		{headers[i]: (r[i].strip() if i < len(r) else "")
		 for i in range(len(headers))}
		for r in rows[1:]
	]


def _parse_date(v: str, dayfirst: bool):
	v = (v or "").strip()
	# a month in words first: cutting the time off would cut the month too
	m = re.match(r"^(\d{1,2})[ -]([A-Za-z]{3})[a-z]*[ ,-]+(\d{4}|\d{2})\b", v)
	if m:
		d, mon, y = m.groups()
	else:
		m = re.match(r"^([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})\b", v)
		if m:
			mon, d, y = m.groups()
	if m and mon.lower() in MONTHS:
		y = int(y) + 2000 if len(y) == 2 else int(y)
		return f"{y:04d}-{MONTHS[mon.lower()]:02d}-{int(d):02d}"
	v = v.split(" ")[0].split("T")[0]
	if not v:
		return None
	m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", v)
	if m:
		y, mo, d = (int(x) for x in m.groups())
		return f"{y:04d}-{mo:02d}-{d:02d}"
	m = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})$", v)
	if m:
		a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
		y = y + 2000 if y < 100 else y
		if a > 12:
			d, mo = a, b
		elif b > 12:
			d, mo = b, a
		else:
			d, mo = (a, b) if dayfirst else (b, a)
		return f"{y:04d}-{mo:02d}-{d:02d}"
	return None


def _detect_dayfirst(values) -> bool:
	"""If any date's first number exceeds 12 it must be a day (eZee style);
	if any second number does, it's month-first (Cloudbeds). India default:
	day-first."""
	for v in values:
		m = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}", (v or "").strip())
		if not m:
			continue
		if int(m.group(1)) > 12:
			return True
		if int(m.group(2)) > 12:
			return False
	return True


def _room_type_resolver(property: str):
	rts = frappe.get_all(
		"Room Type", filters={"property": property},
		fields=["name", "room_type_code", "room_type_name"])
	cache: dict = {}

	def resolve(val: str):
		key = _norm(val)
		if not key:
			return None
		if key in cache:
			return cache[key]
		found = None
		for rt in rts:
			if key in (_norm(rt.room_type_code), _norm(rt.room_type_name),
			           _norm(rt.name)):
				found = rt.name
				break
		if not found:  # "Deluxe Room" should still hit "Deluxe"
			for rt in rts:
				n = _norm(rt.room_type_name)
				if n and (n in key or key in n):
					found = rt.name
					break
		cache[key] = found
		return found

	return resolve, [rt.room_type_name for rt in rts]


def _room_resolver(property: str):
	rooms = {_norm(r.room_number): r for r in frappe.get_all(
		"Room", filters={"property": property},
		fields=["name", "room_number", "room_type"])}
	return lambda val: rooms.get(_norm(val))


def import_key(row: dict) -> str:
	"""The idempotency key an imported booking carries: the old system's
	reservation number when the file has one, else a fingerprint of the
	stay. Re-running the same file finds it and skips the row."""
	if row.get("reservation_no"):
		return f"import:{row['reservation_no']}"[:140]
	fp = "|".join(str(row.get(k) or "") for k in (
		"guest_name", "room_type", "check_in", "check_out"))
	return "import:auto:" + hashlib.sha1(fp.encode()).hexdigest()[:16]


def _normalize(property: str, csv_text: str, preset: str):
	headers, raw = _parse_csv(csv_text)
	mapping = _map_headers(headers)
	missing = [f for f in REQUIRED if f not in mapping
	           and not (f == "guest_name" and "first_name" in mapping)]
	dayfirst = (True if preset == "ezee"
	            else False if preset == "cloudbeds"
	            else _detect_dayfirst(
		[r.get(mapping.get("check_in", ""), "") for r in raw]))
	from kamra.ledger import calc_digits
	amount_of = file_amounts([r.get(mapping.get("amount_after_tax", ""), "") for r in raw],
	                         calc_digits(property))
	resolve, available = _room_type_resolver(property)
	room_of = _room_resolver(property)

	rows, issues = [], []
	if missing:
		return headers, mapping, rows, [{
			"row": 0, "guest": "",
			"error": "Couldn't find column(s) for: "
			         + ", ".join(missing)
			         + ". Rename the headers or use the generic template.",
		}], dayfirst

	for i, r in enumerate(raw, start=1):
		get = lambda f: r.get(mapping.get(f, ""), "")
		guest = get("guest_name") or " ".join(
			p for p in (get("first_name"), get("last_name")) if p)
		problems = []
		if not guest.strip():
			problems.append("no guest name")
		rt = resolve(get("room_type"))
		if not rt:
			problems.append(
				f"unknown room type '{get('room_type')}' "
				f"(have: {', '.join(available) or 'none yet'})")
		ci = _parse_date(get("check_in"), dayfirst)
		co = _parse_date(get("check_out"), dayfirst)
		if not ci or not co:
			problems.append("unreadable date(s)")
		elif co < ci:
			problems.append("check-out before check-in")
		status = _status(get("status"))
		if not status:
			problems.append(f"unknown status '{get('status')}'")
		amount = None
		if re.search(r"\d", get("amount_after_tax")):  # "-" or "n/a" is blank
			try:
				amount = amount_of(get("amount_after_tax"))
				if amount < 0:
					problems.append(f"negative total '{get('amount_after_tax')}'")
			except ValueError as e:
				problems.append(str(e))
		room = None
		if get("room").strip():
			found_room = room_of(get("room"))
			if not found_room:
				problems.append(f"unknown room '{get('room')}'")
			elif rt and found_room.room_type != rt:
				problems.append(f"room {found_room.room_number} is not a "
				                f"{get('room_type')} room")
			else:
				room = found_room.name
		if problems:
			issues.append({"row": i, "guest": guest,
			               "error": "; ".join(problems)})
			continue
		rows.append({
			"guest_name": guest.strip(),
			"phone": get("phone").strip() or None,
			"email": get("email").strip() or None,
			"room_type": rt,
			"check_in": ci, "check_out": co,
			"adults": int(re.sub(r"\D", "", get("adults") or "") or 2) or 2,
			"children": int(re.sub(r"\D", "", get("children") or "") or 0),
			"amount_after_tax": amount,
			"status": status,
			"channel": get("channel").strip() or None,
			"reservation_no": get("reservation_no").strip() or None,
			"room": room,
		})
	return headers, mapping, rows, issues, dayfirst


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def preview_import(property: str, csv_text: str, preset: str = "auto"):
	"""Dry run: how the file's columns map, which date convention was
	detected, and every row that would be skipped - nothing is written."""
	headers, mapping, rows, issues, dayfirst = _normalize(
		property, csv_text, preset)
	return {
		"headers": headers,
		"mapping": mapping,
		"unmapped": [h for h in headers if h not in mapping.values()],
		"date_format": "day-first (DD/MM)" if dayfirst else "month-first (MM/DD)",
		"ok": len(rows),
		"skipped": len(issues),
		# a re-run: these are in Kamra already and will be left alone
		"already_imported": sum(
			1 for r in rows if frappe.db.exists(
				"Reservation", {"property": property,
				                "idempotency_key": import_key(r)})),
		"issues": issues[:25],
		"sample": rows[:10],
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def run_import(property: str, csv_text: str, preset: str = "auto"):
	"""Import the file (see _run_import). Migrated stays are not new
	business, so they never reach outbound webhook subscribers."""
	was_muted = frappe.flags.kamra_mute_webhooks
	frappe.flags.kamra_mute_webhooks = True
	try:
		return _run_import(property, csv_text, preset)
	finally:
		frappe.flags.kamra_mute_webhooks = was_muted


def _run_import(property: str, csv_text: str, preset: str = "auto"):
	"""Import the file. Live rows (confirmed / in-house) go through the
	full booking validation; history rows (checked-out / cancelled /
	no-show) are stored as records with their status stamped directly, so
	guest history survives the migration.

	Re-running the same file is safe: every row carries an import key
	(the old reservation number, or a fingerprint of the stay) and a row
	already in Kamra is skipped. In-house rows need their room; they are
	checked in as carried forward - the nights before go-live were billed
	by the old system and arrive as an opening balance (kamra.golive), so
	check-in posts no one-time fees and checkout bills only Kamra's nights."""
	from kamra.api import _find_or_create_guest
	_headers, _mapping, rows, issues, _dayfirst = _normalize(
		property, csv_text, preset)

	created, history, skipped, errors = [], 0, 0, list(issues)
	for i, row in enumerate(rows, start=1):
		key = import_key(row)
		if frappe.db.exists("Reservation", {"property": property,
		                                    "idempotency_key": key}):
			skipped += 1
			continue
		sp = f"imp_{i}"
		frappe.db.savepoint(sp)
		try:
			guest = _find_or_create_guest(row["guest_name"], row["phone"],
			                              property, where="an import")
			if row["email"] and not frappe.db.get_value("Guest", guest, "email"):
				frappe.db.set_value("Guest", guest, "email", row["email"],
				                    update_modified=False)
			doc = frappe.get_doc({
				"doctype": "Reservation",
				"property": property,
				"guest": guest,
				"room_type": row["room_type"],
				"room": row.get("room"),
				"check_in_date": row["check_in"],
				"check_out_date": row["check_out"],
				"adults": row["adults"],
				"children": row["children"],
				"source": "PMS",
				"channel": row["channel"],
				"idempotency_key": key,
				"auto_price": 0 if row["amount_after_tax"] else 1,
			})
			if row["amount_after_tax"]:
				doc.amount_after_tax = row["amount_after_tax"]
			if row["status"] in HISTORY:
				# a past stay is a record, not a live booking: skip live
				# validation (overbooking guard, blacklist) and stamp the
				# final status without side effects (no folio, no HK task)
				doc.flags.ignore_validate = True
				doc.insert()
				doc.db_set("status", row["status"], update_modified=False)
				history += 1
			else:
				# an in-house guest arrived before go-live
				doc.flags.allow_past_check_in = True
				doc.insert()
				if row["status"] == "Checked In":
					doc.status = "Checked In"
					doc.flags.carried_forward = True
					doc.save()
			created.append(doc.name)
		except Exception as e:
			frappe.db.rollback(save_point=sp)
			errors.append({"row": i, "guest": row["guest_name"],
			               "error": str(e)[:160]})

	from kamra.savings import log_action
	log_action("import_bookings", "Property", property, property,
	           minutes_saved=2 * len(created),
	           rationale=f"Imported {len(created)} bookings "
	                     f"({history} history, {skipped} already in, "
	                     f"{len(errors)} skipped)",
	           channel="API")
	return {"created": len(created), "history": history,
	        "already_imported": skipped,
	        "reservations": created[:50], "errors": errors}
