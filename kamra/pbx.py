"""Hotel phones (PBX) - the seam a phone system plugs into, and what Kamra
does with it. Kamra decides, the phone system obeys, and the phone system
reports back (kamra.pbx_api). Staff work in Kamra's Phones screens
(kamra.phones); docs/hotel-phones.md has the design.

A connector subclasses PbxAdapter, registers itself, and the property picks
it on its Phone System record:

    class AcmeAdapter(PbxAdapter):
        key = "acme"
        label = "Acme PBX"

        def apply_room(self, line: RoomLine) -> PbxResult: ...
        def apply_extension(self, line: ExtensionLine) -> PbxResult: ...
        def ring_wakeup(self, ring: WakeupRing) -> PbxResult: ...

    # in your app's hooks.py
    kamra_pbx_adapters = {"acme": "acme_kamra.pbx.AcmeAdapter"}

Rules for a connector, as for door locks (kamra.door_lock):
    - it is called after Kamra has decided; it never changes a stay;
    - it gets what a phone needs (number, name to show, call permission),
      never guest contact details or documents;
    - credentials live on the property's Phone System record (encrypted);
    - a failure returns PbxResult(ok=False, message=...) and never raises
      into the stay.

The meanings follow the PMS-to-PBX practice most hotel phone systems speak
(Oracle Hospitality FIAS): a room's call permission is a level 0-3
(internal only, local, national, all calls), wake-up results are answered,
busy, no answer or failed, and do not disturb and message waiting belong to
the room while a stay is in it.
"""

from __future__ import annotations

import socket
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, getdate

DEFAULT_ADAPTER = "none"
SYSTEM = "Phone System"
EXTENSION = "Phone Extension"
WAKEUP = "Wake-up Call"

# a stay's call permission: the label staff see, and the level a phone system gets
LEVELS = ("Internal only", "Local", "National", "International")
VACANT = LEVELS[0]
ROOM_TO_ROOM = ("Same booking", "Allow", "Deny")
CALLER_NAME = ("Guest name", "Room number")
# what the phone system reports for a wake-up attempt; FIAS WA: OK, BY, NR, UR
WAKEUP_RESULTS = {"answered": "Answered", "busy": "Busy", "no_answer": "No answer", "failed": "Failed"}
OPEN_WAKEUP = ("Pending", "Calling")


@dataclass(frozen=True)
class RoomLine:
	"""A room's whole phone state. Applying it twice changes nothing."""
	property: str
	extension: str
	room: str
	room_number: str
	occupied: bool
	display_name: str
	level: int  # 0 internal only .. 3 international
	dnd: bool = False
	message_waiting: bool = False
	reset: bool = False  # a new stay (or none): clear voicemail and the call list
	room_group: str = ""  # rooms of one booking share it (room-to-room "Same booking")
	room_to_room: str = ROOM_TO_ROOM[0]
	secret: str = ""  # the extension's SIP password, for a phone system that makes the account


@dataclass(frozen=True)
class ExtensionLine:
	"""A staff, department or service number (not a guest room)."""
	property: str
	extension: str
	kind: str  # Staff | Department | Service
	display_name: str
	level: int = 3
	members: tuple = ()  # a department's extensions, in ring order
	ring_strategy: str = "Ring all"
	secret: str = ""
	enabled: bool = True


@dataclass(frozen=True)
class PropertyLine:
	"""What applies to every phone of the property."""
	property: str
	emergency_numbers: tuple
	room_to_room: str


@dataclass(frozen=True)
class WakeupRing:
	property: str
	wakeup: str  # the Wake-up Call id; the phone system reports the result with it
	extension: str
	guest_name: str
	ring_seconds: int
	attempt: int


@dataclass
class PbxResult:
	ok: bool
	adapter: str
	message: str = ""
	data: dict = field(default_factory=dict)


class PbxAdapter(ABC):
	"""Base class every phone-system connector implements. `system` is the
	property's Phone System record (None for the built-in adapter)."""

	key: str = ""
	label: str = ""

	def __init__(self, system=None):
		self.system = system

	@abstractmethod
	def apply_room(self, line: RoomLine) -> PbxResult:
		"""Give the room's extension this state."""

	@abstractmethod
	def apply_extension(self, line: ExtensionLine) -> PbxResult:
		"""Make or update a staff, department or service number."""

	@abstractmethod
	def ring_wakeup(self, ring: WakeupRing) -> PbxResult:
		"""Start one wake-up attempt; the result comes back through
		kamra.pbx_api.wakeup_result."""

	def remove_extension(self, property: str, extension: str) -> PbxResult:
		return PbxResult(True, self.key)

	def apply_property(self, line: PropertyLine) -> PbxResult:
		return PbxResult(True, self.key)

	def status(self, property: str) -> dict:
		"""Optional: {extension: {"online": bool, "in_call": bool}}."""
		return {}

	def health(self, property: str) -> PbxResult:
		return PbxResult(True, self.key)

	def started_at(self, property: str) -> str:
		"""Optional: when the phone system last started; a change means it
		lost what Kamra gave it, and Kamra gives it everything again."""
		return ""

	@classmethod  # noqa: B027 - optional for a connector
	def check_system(cls, system) -> None:
		"""Optional: called when the property's Phone System is saved;
		frappe.throw for a setting this connector can't use safely."""


class NoneAdapter(PbxAdapter):
	"""No phone system connected: Kamra keeps the records and sends nothing."""

	key = "none"
	label = "None (no phone system connected)"

	def apply_room(self, line):
		return PbxResult(True, self.key, "No phone system connected.")

	def apply_extension(self, line):
		return PbxResult(True, self.key, "No phone system connected.")

	def ring_wakeup(self, ring):
		return PbxResult(False, self.key, "No phone system connected: make this wake-up call by hand.")


_BUILTIN: dict[str, type[PbxAdapter]] = {NoneAdapter.key: NoneAdapter}


def registered_adapters() -> dict[str, type[PbxAdapter]]:
	"""Built-in adapters (none, asterisk) plus every app's `kamra_pbx_adapters` hook."""
	from kamra.pbx_asterisk import AsteriskAdapter
	out = dict(_BUILTIN)
	out[AsteriskAdapter.key] = AsteriskAdapter
	hooks = frappe.get_hooks("kamra_pbx_adapters") or {}
	# dict hooks merge across apps as {key: [path, ...]}; the last app wins
	for key, paths in (hooks.items() if isinstance(hooks, dict) else []):
		path = paths[-1] if isinstance(paths, (list, tuple)) else paths
		try:
			cls = frappe.get_attr(path)
		except Exception:
			frappe.log_error(title=f"Phone system adapter {key} failed to load")
			continue
		if isinstance(cls, type) and issubclass(cls, PbxAdapter):
			out[key] = cls
	return out


def private_allowed() -> bool:
	"""Site config kamra_pbx_allow_private: the phone system is on this
	server's own network, as on a server at the hotel. Without it, as on a
	cloud server, a private address is refused like an internal one."""
	return bool(cint(frappe.conf.get("kamra_pbx_allow_private")))


def url_problem(url: str, resolve: bool = True) -> str | None:
	"""Why the phone system's address can't be used, or None. It is http(s)
	with no login, ? or # in it (the connector adds the path), and its host
	is not this server, link-local or a cloud metadata service, nor private
	unless private_allowed(). resolve=False checks the form alone; every
	connect is checked again (kamra.webhooks._guarded_adapter), since DNS
	can change."""
	from kamra.webhooks import _ip_blocked
	url = (url or "").strip()
	try:
		parts = urlsplit(url)
		port = parts.port
	except ValueError:
		return _("The phone system's address is not a valid URL.")
	if parts.scheme not in ("http", "https") or not parts.hostname:
		return _("The phone system's address starts with http:// or https:// and names a host.")
	if parts.username or parts.password:
		return _("Put the phone system's user and password in their own fields, not in the address.")
	if "?" in url or "#" in url:
		return _("The phone system's address can't have a ? or # in it.")
	if not resolve:
		return None
	try:
		infos = socket.getaddrinfo(parts.hostname, port or (443 if parts.scheme == "https" else 80),
		                           proto=socket.IPPROTO_TCP)
	except (socket.gaierror, UnicodeError):
		return _("The phone system's host {0} can't be found.").format(parts.hostname)
	addrs = {info[4][0] for info in infos}
	if not addrs:
		return _("The phone system's host {0} can't be found.").format(parts.hostname)
	if any(_ip_blocked(a, private_ok=True) for a in addrs):
		return _("Kamra doesn't call that address: it is this server, link-local, a cloud metadata service or "
		         "reserved.")
	if any(_ip_blocked(a, private_allowed()) for a in addrs):
		return _("The phone system's address is on a private network. On a server at the hotel, site config "
		         "kamra_pbx_allow_private set to 1 allows it.")
	return None


def system_for(property: str | None):
	"""The property's enabled Phone System record, or None."""
	if not property:
		return None
	name = frappe.db.get_value(SYSTEM, {"property": property, "enabled": 1}, "name")
	return frappe.get_doc(SYSTEM, name) if name else None


def get_adapter(property: str | None) -> PbxAdapter:
	"""The adapter the property chose; the built-in one when unset or unknown."""
	system = system_for(property)
	key = (system.adapter if system else "") or DEFAULT_ADAPTER
	cls = registered_adapters().get(key) or NoneAdapter
	return cls(system)


def _call(property: str, what: str, fn) -> PbxResult:
	"""Run one adapter call; a fault comes back as a result, never raised."""
	adapter = get_adapter(property)
	try:
		result = fn(adapter)
	except Exception as exc:
		frappe.log_error(title=f"Phone system: {what} failed")
		result = PbxResult(False, adapter.key, f"{what} failed: {exc}"[:400])
	if not isinstance(result, PbxResult):
		result = PbxResult(False, adapter.key, f"{what}: the connector returned nothing")
	return result


# --- settings ------------------------------------------------------------------------------------

def setting(property: str, key: str, default=None):
	from kamra.settings import get_setting
	val = get_setting(property, key, default)
	return default if val in (None, "") else val


def default_level(property: str) -> str:
	val = setting(property, "phone_default_permission", LEVELS[-1])
	return val if val in LEVELS else LEVELS[-1]


def emergency_numbers(property: str) -> tuple:
	raw = str(setting(property, "phone_emergency_numbers", "") or "")
	return tuple(n for n in (p.strip() for p in raw.replace(";", ",").split(",")) if n)


def level_of(label: str | None) -> int:
	return LEVELS.index(label) if label in LEVELS else 0


def property_line(property: str) -> PropertyLine:
	policy = setting(property, "phone_room_to_room", ROOM_TO_ROOM[0])
	return PropertyLine(property, emergency_numbers(property), policy if policy in ROOM_TO_ROOM else ROOM_TO_ROOM[0])


# --- rooms ---------------------------------------------------------------------------------------

def _stay_in(property: str, room: str):
	rows = frappe.get_all("Reservation", filters={"property": property, "room": room, "status": "Checked In"},
	                      fields=["name", "guest_name", "group_booking"], order_by="actual_check_in desc", limit=1)
	return rows[0] if rows else None


def _room_number(room: str) -> str:
	return frappe.db.get_value("Room", room, "room_number") or room


def room_line(ext, stay, reset: bool) -> RoomLine:
	"""The RoomLine of a Room extension for `stay` (None: vacant)."""
	number = _room_number(ext.room)
	by_room = setting(ext.property, "phone_caller_name", CALLER_NAME[0]) == "Room number"
	name = ext.guest_name if stay and ext.guest_name and not by_room else f"Room {number}"
	policy = property_line(ext.property).room_to_room
	return RoomLine(
		property=ext.property, extension=ext.extension, room=ext.room, room_number=number,
		occupied=bool(stay), display_name=name[:60],
		level=level_of(ext.call_permission) if stay else 0,
		dnd=bool(stay and ext.dnd), message_waiting=bool(stay and ext.message_waiting), reset=reset,
		room_group=(stay.group_booking or stay.name) if stay else "", room_to_room=policy,
		secret=ext.get_password("sip_password", raise_exception=False) or "")


def sync_room(property: str, room: str) -> PbxResult | None:
	"""Bring a room's extension in line with the stay in it now, and give
	the phone system the result. Idempotent; the one writer of a room
	extension's stay fields."""
	name = frappe.db.get_value(EXTENSION, {"property": property, "kind": "Room", "room": room, "enabled": 1}, "name")
	if not name:
		return None
	ext = frappe.get_doc(EXTENSION, name)
	stay = _stay_in(property, room)
	reset = (stay.name if stay else None) != (ext.reservation or None)
	if reset:
		ext.reservation = stay.name if stay else None
		ext.guest_name = stay.guest_name if stay else None
		ext.call_permission = default_level(property) if stay else VACANT
		ext.dnd = 0
		ext.message_waiting = 0
	elif stay:
		ext.guest_name = stay.guest_name
	line = room_line(ext, stay, reset)
	result = _call(property, f"Room {line.room_number}", lambda a: a.apply_room(line))
	_stamp(ext, result)
	return result


def _stamp(ext, result: PbxResult):
	ext.last_applied_at = frappe.utils.now_datetime()
	ext.apply_ok = 1 if result.ok else 0
	ext.apply_message = (result.message or "")[:400]
	ext.flags.kamra_pbx_sync = True  # the controller does not queue a second apply
	ext.save(ignore_permissions=True)


def sync_extension(property: str, extension_name: str) -> PbxResult | None:
	"""Apply one extension of any kind."""
	ext = frappe.get_doc(EXTENSION, extension_name)
	if ext.kind == "Room":
		return sync_room(property, ext.room) if ext.room and ext.enabled else None
	line = ExtensionLine(
		property=property, extension=ext.extension, kind=ext.kind,
		display_name=(ext.label or ext.extension)[:60], level=level_of(ext.call_permission or LEVELS[-1]),
		members=tuple(m.extension for m in (ext.members or []) if m.extension),
		ring_strategy=ext.ring_strategy or "Ring all",
		secret=ext.get_password("sip_password", raise_exception=False) or "", enabled=bool(ext.enabled))
	result = _call(property, f"Extension {ext.extension}", lambda a: a.apply_extension(line))
	_stamp(ext, result)
	return result


def enqueue_room(property: str, room: str):
	frappe.enqueue("kamra.pbx.sync_room", queue="short", property=property, room=room,
	               enqueue_after_commit=True, job_id=f"kamra-pbx-room-{property}-{room}", deduplicate=True)


def enqueue_extension(property: str, extension_name: str):
	frappe.enqueue("kamra.pbx.sync_extension", queue="short", property=property, extension_name=extension_name,
	               enqueue_after_commit=True, job_id=f"kamra-pbx-ext-{extension_name}", deduplicate=True)


def resync(property: str) -> dict:
	"""Give the phone system everything again: the property's rules, then
	every extension. Kamra is the master copy."""
	results = {"property": _call(property, "Property settings", lambda a: a.apply_property(property_line(property)))}
	for row in frappe.get_all(EXTENSION, filters={"property": property}, fields=["name", "extension"],
	                          order_by="extension asc"):
		results[row.extension] = sync_extension(property, row.name)
	failed = [k for k, r in results.items() if r is not None and not r.ok]
	system = system_for(property)
	if system:
		system.db_set({"last_sync_at": frappe.utils.now_datetime(), "last_sync_ok": 0 if failed else 1,
		               "last_error": "; ".join(f"{k}: {results[k].message}" for k in failed)[:1000]})
	return {"applied": len(results), "failed": failed}


def on_reservation_update(doc, method=None):
	"""Reservation on_update: a stay coming into a room, leaving it, moving
	or being renamed reaches the room's phone (after commit, in the
	background). Leaving cancels the stay's open wake-up calls."""
	before = doc.get_doc_before_save()
	was_in = bool(before and before.status == "Checked In" and before.room)
	now_in = bool(doc.status == "Checked In" and doc.room)
	if not was_in and not now_in:
		return
	changed = (not before or before.status != doc.status or before.room != doc.room
	           or before.guest_name != doc.guest_name)
	if not changed:
		return
	if was_in and not now_in:
		cancel_wakeups(doc.name, "The guest left the room.")
	if not frappe.db.exists(SYSTEM, {"property": doc.property, "enabled": 1}):
		return
	rooms = {before.room} if was_in else set()
	if now_in:
		rooms.add(doc.room)
	for room in rooms:
		enqueue_room(doc.property, room)


# --- wake-up calls -------------------------------------------------------------------------------

def cancel_wakeups(reservation: str, note: str):
	for name in frappe.get_all(WAKEUP, filters={"reservation": reservation, "status": ("in", OPEN_WAKEUP)},
	                           pluck="name"):
		frappe.db.set_value(WAKEUP, name, {"status": "Cancelled", "result_note": note, "alert": 0})


def run_due_wakeups():
	"""Every minute: ring the wake-up calls that are due, at each property's
	own clock. A property's fault never stops another's calls."""
	for property in frappe.get_all(SYSTEM, filters={"enabled": 1}, pluck="property"):
		try:
			ring_due(property)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduler job: each property's calls stand on their own
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Wake-up calls failed for {property}")


def ring_due(property: str):
	from kamra.no_show import property_now
	now = property_now(property)
	ring_seconds = cint(setting(property, "phone_wakeup_ring_seconds", 30)) or 30
	# an attempt the phone system never reported on counts as not answered
	stale = add_to_date(now, seconds=-(ring_seconds + 180))
	for name in frappe.get_all(WAKEUP, filters={"property": property, "status": "Calling",
	                                            "last_attempt_at": ("<", stale)}, pluck="name"):
		record_result(name, "no_answer", "The phone system did not report this attempt.")
	for name in frappe.get_all(WAKEUP, filters={"property": property, "status": "Pending",
	                                            "next_attempt_at": ("<=", now)},
	                           order_by="next_attempt_at asc", pluck="name"):
		ring_one(name, now, ring_seconds)


def ring_one(name: str, now, ring_seconds: int):
	w = frappe.get_doc(WAKEUP, name)
	stay = frappe.db.get_value("Reservation", w.reservation, ["status", "room", "guest_name"], as_dict=True)
	if not stay or stay.status != "Checked In" or not stay.room:
		w.db_set({"status": "Cancelled", "result_note": "The guest is not in house."})
		return
	ext = frappe.db.get_value(EXTENSION, {"property": w.property, "kind": "Room", "room": stay.room, "enabled": 1},
	                          "extension")
	if not ext:
		w.db_set({"status": "Failed", "alert": 1, "result_note": "The room has no phone extension."})
		_tell_desk(w)
		return
	attempt = cint(w.attempts) + 1
	w.db_set({"status": "Calling", "attempts": attempt, "last_attempt_at": now, "room": stay.room,
	          "extension": ext})
	ring = WakeupRing(w.property, w.name, ext, stay.guest_name or "", ring_seconds, attempt)
	result = _call(w.property, "Wake-up call", lambda a: a.ring_wakeup(ring))
	if not result.ok:
		record_result(w.name, "failed", result.message)


def record_result(name: str, result: str, note: str = ""):
	"""The outcome of one attempt. Answered ends it (a daily call books the
	next day); anything else tries again after the set interval until the
	attempts run out, then the call is failed and the desk is told."""
	w = frappe.get_doc(WAKEUP, name)
	if w.status not in OPEN_WAKEUP:
		return w
	status = WAKEUP_RESULTS.get(result, "Failed")
	if status == "Answered":
		w.db_set({"status": "Answered", "result_note": note[:400], "alert": 0})
		_book_next_day(w)
		return w
	attempts_allowed = cint(w.max_attempts) or 1
	if cint(w.attempts) < attempts_allowed:
		from kamra.no_show import property_now
		retry = cint(w.retry_minutes) or 5
		w.db_set({"status": "Pending", "next_attempt_at": add_to_date(property_now(w.property), minutes=retry),
		          "result_note": f"{status}; trying again in {retry} min. {note}".strip()[:400]})
		return w
	w.db_set({"status": status, "alert": 1, "result_note": note[:400]})
	_tell_desk(w)
	return w


def _book_next_day(w):
	if w.repeat != "Daily until check-out":
		return
	next_at = add_to_date(get_datetime(w.wake_at), days=1)
	departure = frappe.db.get_value("Reservation", w.reservation, "check_out_date")
	if departure and getdate(next_at) > getdate(departure):
		return
	frappe.get_doc({
		"doctype": WAKEUP, "property": w.property, "reservation": w.reservation, "room": w.room,
		"guest_name": w.guest_name, "wake_at": next_at, "next_attempt_at": next_at, "repeat": w.repeat,
		"status": "Pending", "max_attempts": w.max_attempts, "retry_minutes": w.retry_minutes,
		"source": w.source, "note": w.note,
	}).insert(ignore_permissions=True)


def _tell_desk(w):
	from kamra.notifications import record, room_no
	record(w.property, "phones", f"Wake-up call not answered: room {room_no(w.room)} ({w.guest_name or ''})",
	       doctype=WAKEUP, name=w.name, route="/phones/wakeups")


def reconcile():
	"""Every ten minutes: a phone system that restarted gets everything
	again, so nothing Kamra gave it is lost."""
	for property in frappe.get_all(SYSTEM, filters={"enabled": 1}, pluck="property"):
		try:
			system = system_for(property)
			started = get_adapter(property).started_at(property) or ""
			if started and started != (system.started_at or ""):
				resync(property)
				system.db_set("started_at", started)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduler job: each property stands on its own
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Phone system check failed for {property}")
