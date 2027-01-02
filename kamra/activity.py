"""The activity log's record keeper: setup, price and profile edits.

A Kamra action (void a charge, move a room) writes its own row with
savings.log_action, where it knows the reason. An edit of a record has no
such place: the Setup screens save through Frappe's own document API, and
an administrator can edit the same record in Desk. This module hears every
document save (hooks.doc_events["*"]) and writes one row saying what changed
from what to what, when either

- the record is one of LOGGED: setup and small records that no action of
  Kamra's logs, whichever way they are saved; or
- the save is a plain edit (authz.generic_edit), of any Kamra record.

Rows are named after the record: discount_voucher_added, menu_item_changed,
room_type_deleted. An action that saves a record on LOGGED and writes its own
row (an import) wraps the save in quiet(). Actions on bookings, bills, tills
and orders write their own rows with log_row, or with record() when the row
is simply what changed on the document they saved.

What is personal or secret never reaches the row: a phone, an ID number or an
API key is only named ("Phone changed"), and so is long text.
"""

from __future__ import annotations

import re
from contextlib import contextmanager

import frappe
from frappe.utils import cint, cstr, flt

TYPED = 500  # characters of a typed reason or note a row keeps

LOGGED = frozenset({
	"Banquet Dish", "Banquet Event Template", "Banquet Menu", "Banquet Package",
	"Banquet Service Item", "Cashier Terminal", "Corporate Account", "Exchange Rate",
	"Experience Session", "Hurdle Rate", "Ingredient", "Kamra Custom Report", "Laundry Rate",
	"Menu Item", "Menu Modifier Group", "POS Table Reservation", "Recreation Booking",
	"Recreation Customer", "Recreation Facility", "Recreation Plan", "Recreation Therapist",
	"Recreation Treatment", "Revenue Budget", "Room Asset Item", "Room Enquiry",
	"SOP Template", "Turnaway", "Unit Owner", "Vendor",
})
# logs, queues and per-user state: a row about them says nothing
SKIPPED = frozenset({
	"Agent Action Log", "Channel ARI Outbox", "Channel ARI State", "Copilot Conversation",
	"Kamra Notification", "Kamra Notification Read", "Kamra Push Subscription",
	"Outbound Webhook Delivery", "Print Job", "Ticket Event",
})
# a person's profile: the row names the fields, never what is in them
PERSONAL = frozenset({"Guest", "Recreation Customer"})
_PRIVATE = re.compile(
	r"(?:^|_)(?:url|phone|mobile|whatsapp|email|contact|address|password|secret|token|key|pin|"
	r"id_number|visa|passport|iban|recipients?|birth|signature)(?:s?)(?:_|$)")
_LONG = ("Text", "Small Text", "Long Text", "Text Editor", "Code", "JSON", "HTML Editor",
         "Markdown Editor", "Attach", "Attach Image", "Signature", "Geolocation")
_FILES_OF = ("Folio", "Guest", "Reservation")
# a record without a property of its own hangs from one of these
_PARENTS = ("outlet", "connection", "folio", "reservation", "venue", "room", "room_type")


@contextmanager
def quiet():
	"""The caller writes one row for everything it saves in here."""
	was = frappe.flags.kamra_activity_quiet
	frappe.flags.kamra_activity_quiet = True
	try:
		yield
	finally:
		frappe.flags.kamra_activity_quiet = was


def _heard(doc) -> bool:
	flags = frappe.flags
	if (doc.doctype in SKIPPED or flags.kamra_activity_quiet or flags.in_install
			or flags.in_migrate or flags.in_patch or doc.meta.istable or doc.meta.module != "Kamra"):
		return False
	from kamra.authz import generic_edit
	# a scheduled job (the daily exchange rates) is not somebody's change
	return generic_edit() or (doc.doctype in LOGGED and not getattr(frappe.local, "job", None))


def on_update(doc, method=None):
	if doc.doctype == "File":
		_file_row(doc, "added")
	elif _heard(doc):
		record(doc)


def on_trash(doc, method=None):
	if doc.doctype == "File":
		_file_row(doc, "removed")
		return
	if doc.meta.module != "Kamra" or doc.meta.istable or doc.doctype in SKIPPED:
		return
	base = frappe.scrub(doc.doctype)
	# Frappe refuses to delete a record another one points at. This module's own
	# rows must not be what blocks it: they keep its name in their text.
	mine = {"reference_doctype": doc.doctype, "reference_name": doc.name}
	# read first: an update that finds nothing would still lock what it looked at
	if rows := frappe.get_all("Agent Action Log", filters=mine, pluck="name", limit=0):
		frappe.db.set_value("Agent Action Log", {"name": ("in", rows)},
			{"reference_doctype": None, "reference_name": None}, update_modified=False)
	if _heard(doc):
		try:
			text = _said(doc, _facts(doc))
		except frappe.QueryDeadlockError:
			raise
		except Exception:
			frappe.log_error(title=f"Activity log: what was deleted from {doc.doctype}")
			text = doc.name
		_write(f"{base}_deleted", None, None, property_of(doc), text)


def record(doc, note: str | None = None) -> None:
	"""One row for the save `doc` has just been through: what was added, or
	what changed, and the note typed with it. Nothing changed: no row."""
	base = frappe.scrub(doc.doctype)
	before = doc.get_doc_before_save()
	try:
		if before is None:
			action, what, old, new = f"{base}_added", _facts(doc), None, None
		else:
			action = f"{base}_changed"
			what, old, new = _changes(before, doc)
			if not what:
				return
	except frappe.QueryDeadlockError:
		raise  # the transaction is gone: the save has to be tried again
	except Exception:
		# the edit itself went through: say so, without the detail
		frappe.log_error(title=f"Activity log: what changed on {doc.doctype}")
		action, what, old, new = f"{base}_changed", [], None, None
	_write(action, doc.doctype, doc.name, property_of(doc),
	       _said(doc, what)[:1400] + noted(note), old, new)


def log_row(action: str, doctype: str, name: str, property: str | None, text: str,
            reason: str | None = None) -> None:
	"""An action's own row: what was done, then the reason somebody typed."""
	_write(action, doctype, name, property, text[:1400] + noted(reason, "Reason"))


def noted(text: str | None, label: str = "Note") -> str:
	"""What somebody typed, to put behind what was done. Empty when nothing was."""
	text = cstr(text).strip()[:TYPED]
	return f". {label}: {text}" if text else ""


def picked(code: str | None, typed: str | None) -> str:
	"""A reason picked from the list, with what was typed beside it."""
	return ": ".join(filter(None, [cstr(code).strip(), cstr(typed).strip()[:TYPED]]))


def _write(action, doctype, name, property, text, old=None, new=None):
	from kamra.api import agent_channel
	from kamra.savings import log_action
	log_action(action, doctype, name, property, rationale=text[:2000],
	           channel=agent_channel() or "Desk", before_snapshot=old or None,
	           after_snapshot=new or None)


def room_number(room: str | None) -> str:
	"""The number on the door."""
	return (room and frappe.db.get_value("Room", room, "room_number")) or cstr(room)


def number_rooms(rows: list, field: str = "room", to: str | None = None) -> list:
	"""Rows holding a room's ID in `field`: put the number on its door there, or in `to`."""
	ids = list({r.get(field) for r in rows if r.get(field)})
	numbers = dict(frappe.get_all("Room", filters={"name": ("in", ids)},
	                              fields=["name", "room_number"], as_list=True)) if ids else {}
	for r in rows:
		r[to or field] = numbers.get(r.get(field)) or r.get(field) or None
	return rows


def title_of(doc) -> str:
	"""What staff call the record, with its number if that says more. Empty
	for a record that has neither: only its facts can tell which one it is."""
	title = cstr(doc.get_title() or doc.name).strip()
	number = _bare(doc.name, doc.get("property"))
	if title == doc.name:
		return "" if doc.meta.autoname in (None, "", "hash") else number
	return title if number in ("", title) or doc.doctype in PERSONAL or doc.meta.autoname in (None, "", "hash") \
		else f"{title} ({number})"


def _said(doc, what: list[str]) -> str:
	title = title_of(doc)
	if not title and doc.get_doc_before_save() and what:
		title = ", ".join(_facts(doc)[:2])  # the rate for USD, not a random name
	return ": ".join(filter(None, [title, ", ".join(what)])) or doc.name


def _bare(name, property) -> str:
	"""Many names start with the hotel's: "Sea View-DLX" is DLX to its staff."""
	return cstr(name).removeprefix(f"{property}-") if property else cstr(name)


def property_of(doc) -> str | None:
	"""The property a record belongs to: its own, or that of the outlet, room
	or bill it hangs from. None for what the whole chain shares."""
	if doc.doctype == "Property":
		return doc.name
	if doc.get("property"):
		return doc.property
	for field in _PARENTS:
		df = doc.meta.get_field(field)
		if df and df.fieldtype == "Link" and doc.get(field) and frappe.get_meta(df.options).has_field("property"):
			return frappe.db.get_value(df.options, doc.get(field), "property")
	return None


def _named_only(doc, df) -> bool:
	"""Whether the row only says that the field changed."""
	return (doc.doctype in PERSONAL or df.fieldtype == "Password" or df.fieldtype in _LONG
	        or bool(_PRIVATE.search(df.fieldname)))


def _shown(df, value, property) -> str:
	if df.fieldtype == "Check":
		return "yes" if cint(value) else "no"
	if value in (None, ""):
		return "none"
	if df.fieldtype == "Currency":
		from kamra.localization import amount_text
		return amount_text(property, value)
	if df.fieldtype in ("Float", "Percent"):
		return f"{flt(value):,.10g}"
	if df.fieldtype == "Link":
		title = frappe.get_meta(df.options).title_field
		text = (title and frappe.db.get_value(df.options, value, title)) or _bare(value, property)
	else:
		text = _bare(value, property)
	text = cstr(text)
	return text if len(text) <= 80 else text[:79] + "…"


def _fields(doc):
	# a read-only field is worked out by the code, not typed by anyone
	return [df for df in doc.meta.fields
	        if df.fieldname != "property" and df.fieldtype not in frappe.model.no_value_fields
	        and not df.get("is_virtual") and (not df.read_only or df.fieldname == "status")]


def _facts(doc) -> list[str]:
	"""What a new record says: its list view, its reason and its figures."""
	prop = property_of(doc)
	said = {cstr(doc.get_title()), cstr(doc.name)}
	return [f"{df.label} {_shown(df, doc.get(df.fieldname), prop)}" for df in _fields(doc)
	        if (df.in_list_view or df.fieldname == "reason" or df.fieldtype in ("Currency", "Float", "Percent"))
	        and doc.get(df.fieldname) and not _named_only(doc, df) and cstr(doc.get(df.fieldname)) not in said]


def _changes(before, doc) -> tuple[list[str], dict, dict]:
	what, old, new = [], {}, {}
	prop = property_of(doc)
	for df in _fields(doc):
		if not _differs(df, before.get(df.fieldname), doc.get(df.fieldname)):
			continue
		if _named_only(doc, df):
			what.append(f"{df.label} changed")
			continue
		was, now = (_shown(df, d.get(df.fieldname), prop) for d in (before, doc))
		what.append(f"{df.label} {was} → {now}")
		old[df.fieldname], new[df.fieldname] = was, now
	for df in doc.meta.get_table_fields():
		if rows := _row_changes(df, before.get(df.fieldname) or [], doc.get(df.fieldname) or [], prop):
			what.append(f"{df.label or frappe.unscrub(df.fieldname)}: {rows}")
	return what, old, new


def _differs(df, was, now) -> bool:
	if df.fieldtype in ("Int", "Check"):
		return cint(was) != cint(now)
	if df.fieldtype in ("Float", "Currency", "Percent"):
		return abs(flt(was) - flt(now)) > 1e-9
	if df.fieldtype in ("Date", "Datetime", "Time"):
		if not was or not now:
			return bool(was) != bool(now)
		if df.fieldtype == "Date":
			return frappe.utils.getdate(was) != frappe.utils.getdate(now)
		if df.fieldtype == "Datetime":
			return frappe.utils.get_datetime(was) != frappe.utils.get_datetime(now)
		return frappe.utils.to_timedelta(cstr(was)) != frappe.utils.to_timedelta(cstr(now))
	return cstr(was) != cstr(now)


def _row_changes(df, was, now, prop) -> str:
	"""A table compared by what its rows say: many screens send the whole list
	again, so row names say nothing."""
	def rows(docs):
		out = []
		for d in docs:
			facts = [f for f in _fields(d) if not _named_only(d, f) and d.get(f.fieldname)]
			out.append(" ".join(_shown(f, d.get(f.fieldname), prop) for f in facts[:6]) or "a row")
		return out
	old, new = rows(was), rows(now)
	gone, came = list(old), []
	for r in new:
		if r in gone:
			gone.remove(r)
		else:
			came.append(r)
	bits = [f"+ {r}" for r in came[:5]] + [f"- {r}" for r in gone[:5]]
	more = max(len(came) - 5, 0) + max(len(gone) - 5, 0)
	return "; ".join(bits) + (f"; and {more} more" if more else "")


def _file_row(doc, verb: str) -> None:
	"""A document put on, or taken off, a bill, a guest or a booking by hand.
	Kamra's own uploads (an ID scan) write their own row."""
	if doc.attached_to_doctype not in _FILES_OF or not doc.attached_to_name:
		return
	if verb == "added" and doc.get_doc_before_save():
		return
	request = getattr(frappe.local, "request", None)
	path = cstr(getattr(request, "path", ""))
	if not (path.endswith("/upload_file") if verb == "added" else "/File/" in path):
		return
	_write(f"document_{verb}", doc.attached_to_doctype, doc.attached_to_name,
	       frappe.db.get_value(doc.attached_to_doctype, doc.attached_to_name, "property")
	       if doc.attached_to_doctype != "Guest" else None, cstr(doc.file_name))
