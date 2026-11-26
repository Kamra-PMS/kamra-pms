"""Opt-in PMS-only nightly quotas. No provider HTTP, writes or auto-assignment.

Every read is current and Property-first locked, including availability reads.
The caller owns the transaction; this module never commits. Enabled policies
with missing pilot authority or unsupported liabilities close new admission.
"""

import frappe

from kamra import quota_math as math

POLICY = "Nightly Sales Policy"
PILOT_KEY = "nightly_sales_pilot_properties"
_FIELDS = "name, property, room_type, room, check_in_date, check_out_date, status, inventory_purpose"


def _lock_property(property, *, wait=True):
	options = {"for_update": True}
	if not wait:
		# Frappe delete_doc already owns the document row before on_trash.
		# NOWAIT refuses contention rather than waiting in inverted order.
		options["wait"] = False
	if not property or not frappe.db.get_value("Property", property, "name", **options):
		raise math.QuotaError("property_missing")


def _table(doctype):
	return frappe.db.table_exists(doctype)


def _policy(property):
	_lock_property(property)
	if not _table(POLICY):
		return None
	rows = frappe.db.sql("""SELECT name, enabled, global_limit FROM `tabNightly Sales Policy`
		WHERE property=%s ORDER BY name LIMIT 2 FOR UPDATE""", (property,), as_dict=True)
	if len(rows) > 1:
		raise math.QuotaError("duplicate_policy")
	if not rows or not rows[0].get("enabled"):
		return None
	row = dict(rows[0])
	types = frappe.db.sql("""SELECT room_type, nightly_limit FROM `tabNightly Sales Type Quota`
		WHERE parent=%s AND parenttype='Nightly Sales Policy' ORDER BY idx FOR UPDATE""",
		(row["name"],), as_dict=True)
	overrides = frappe.db.sql("""SELECT scope, room_type, from_date, to_date, nightly_limit
		FROM `tabNightly Sales Override` WHERE parent=%s AND parenttype='Nightly Sales Policy'
		ORDER BY idx FOR UPDATE""", (row["name"],), as_dict=True)
	row["types"] = {r["room_type"]: _limit(r["nightly_limit"]) for r in types}
	if len(row["types"]) != len(types):
		raise math.QuotaError("duplicate_type_quota")
	row["global_limit"] = _limit(row["global_limit"])
	row["overrides"] = [dict(r, nightly_limit=_limit(r["nightly_limit"])) for r in overrides]
	_validate_overrides(row["overrides"])
	return row


def enabled(property):
	"""An enabled persisted policy stays enabled even if the server gate closes."""
	return bool(_policy(property))


def _limit(value):
	try:
		value_int = int(value)
		if float(value) != value_int or not 0 <= value_int <= 60:
			raise ValueError
	except (TypeError, ValueError, OverflowError):
		raise math.QuotaError("invalid_limit") from None
	return value_int


def _validate_overrides(rows):
	seen = []
	for row in rows:
		start, end = math.day(row["from_date"]), math.day(row["to_date"])
		if end <= start or (end - start).days > math.MAX_DAYS:
			raise math.QuotaError("invalid_override_dates")
		if row.get("scope") not in ("Global", "Type"):
			raise math.QuotaError("invalid_override_scope")
		if (row["scope"] == "Type") != bool(row.get("room_type")):
			raise math.QuotaError("invalid_override_type")
		key = (row["scope"], row.get("room_type") or "")
		if any(old_key == key and math.overlaps((start, end), window) for old_key, window in seen):
			raise math.QuotaError("overlapping_overrides")
		seen.append((key, (start, end)))


def _assert_safe(property):
	allowed = frappe.conf.get(PILOT_KEY, [])
	if not isinstance(allowed, (list, tuple)) or property not in allowed or "*" in allowed:
		raise math.QuotaError("pilot_not_authorized")
	_assert_save_extensions()
	if _table("Channel Manager Connection") and frappe.db.sql("""SELECT name
		FROM `tabChannel Manager Connection` WHERE property=%s AND active=1 LIMIT 1 FOR UPDATE""",
		(property,)):
		raise math.QuotaError("active_channel_manager_unsupported")
	if _table("Sellable Unit"):
		units = frappe.db.sql("""SELECT name, room_type, unit_kind FROM `tabSellable Unit`
			WHERE property=%s AND is_active=1 ORDER BY name FOR UPDATE""", (property,), as_dict=True)
		if any(u["unit_kind"] != "individual" for u in units):
			raise math.QuotaError("hybrid_inventory_unsupported")
		if units:
			members = frappe.db.sql("""SELECT m.parent, m.room, r.room_type, r.property AS room_property
				FROM `tabSellable Unit Room` m INNER JOIN `tabSellable Unit` u ON u.name=m.parent
				LEFT JOIN `tabRoom` r ON r.name=m.room
				WHERE u.property=%s AND u.is_active=1 ORDER BY m.name FOR UPDATE""", (property,), as_dict=True)
			seen_rooms = set()
			for unit in units:
				own = [m for m in members if m["parent"] == unit["name"]]
				if (len(own) != 1 or not own[0]["room"] or own[0]["room"] in seen_rooms
				    or own[0]["room_property"] != property or own[0]["room_type"] != unit["room_type"]):
					raise math.QuotaError("individual_inventory_mapping_unsupported")
				seen_rooms.add(own[0]["room"])
	if _table("Group Booking"):
		released = "AND released_on IS NULL" if frappe.db.has_column("Group Booking", "released_on") else ""
		if frappe.db.sql("""SELECT name FROM `tabGroup Booking` WHERE property=%s
			AND status='Confirmed' AND check_out_date>CURRENT_DATE
			AND COALESCE(cutoff_date,check_in_date)>=CURRENT_DATE
			""" + released + " LIMIT 1 FOR UPDATE", (property,)):
			raise math.QuotaError("group_allotment_unsupported")
	if _table("Beds24 Booking State") and frappe.db.sql("""SELECT name FROM `tabBeds24 Booking State`
		WHERE property=%s AND review_required=1 LIMIT 1 FOR UPDATE""", (property,)):
		raise math.QuotaError("unresolved_channel_liability")
	if _table("Beds24 Booking Inbox") and frappe.db.sql("""SELECT name FROM `tabBeds24 Booking Inbox`
		WHERE property=%s AND status IN ('Pending','Retry','NeedsReview') LIMIT 1 FOR UPDATE""", (property,)):
		raise math.QuotaError("unresolved_channel_liability")


def _assert_save_extensions():
	"""Resolved runtime controllers, not hook text, must carry the pre-lock.

	Frappe custom=1 controllers can return before applying extensions. This
	gate therefore remains necessary even with the correct declared hooks.
	It proves presence only; cooperative execution still needs native tests.
	"""
	try:
		from frappe.model.document import get_controller
		from kamra.inventory_lock import InventoryLockMixin, _IDENTITY_FIELDS
	except ImportError:
		raise math.QuotaError("inventory_lock_extension_unavailable") from None
	for doctype in _IDENTITY_FIELDS:
		try:
			controller = get_controller(doctype)
		except Exception:
			raise math.QuotaError("inventory_lock_controller_unavailable") from None
		if not isinstance(controller, type) or not issubclass(controller, InventoryLockMixin):
			raise math.QuotaError("inventory_lock_extension_missing")


def _snapshot(property):
	reservations = frappe.db.sql("""SELECT name, property, room_type, room,
		check_in_date, check_out_date, status, inventory_purpose FROM `tabReservation`
		WHERE property=%s AND status IN ('Confirmed', 'Checked In', 'Held', 'Pending Payment')
		ORDER BY name LIMIT 2001 FOR UPDATE""",
		(property,), as_dict=True)
	rooms = frappe.db.sql("""SELECT name, room_type, housekeeping_status FROM `tabRoom`
		WHERE property=%s ORDER BY name LIMIT 1001 FOR UPDATE""", (property,), as_dict=True)
	if len(reservations) > math.MAX_RESERVATIONS or len(rooms) > math.MAX_ROOMS:
		raise math.QuotaError("snapshot_bound_exceeded")
	blocks = frappe.db.sql("""SELECT b.room, b.from_date, b.to_date, b.block_status
		FROM `tabRoom Block` b INNER JOIN `tabRoom` r ON r.name=b.room
		WHERE r.property=%s AND b.block_status='Active' ORDER BY b.name LIMIT 4001 FOR UPDATE""",
		(property,), as_dict=True) if _table("Room Block") else []
	if len(blocks) > 4000:
		raise math.QuotaError("block_bound_exceeded")
	return reservations, rooms, blocks


def _candidate(doc):
	row = {key: doc.get(key) for key in _FIELDS.replace(" ", "").split(",")}
	row["name"] = row["name"] or "__nightly_quota_candidate__"
	return row


def _previous(doc):
	if not doc.get("name") or doc.is_new():
		return None
	rows = frappe.db.sql("""SELECT name, property, room_type, room, check_in_date,
	                     check_out_date, status, inventory_purpose FROM `tabReservation`
	                     WHERE name=%s FOR UPDATE""",
	                     (doc.name,), as_dict=True)
	if not rows:
		raise math.QuotaError("reservation_missing")
	if rows[0]["property"] != doc.property:
		raise math.QuotaError("property_change_unsupported")
	return rows[0]


def _reduction(candidate, previous):
	if candidate.get("status") not in math.LIVE:
		return True
	if not previous or previous.get("status") not in math.LIVE:
		return False
	if any(candidate.get(k) != previous.get(k) for k in ("room_type", "room")):
		return False
	if math.purpose(candidate) != math.purpose(previous):
		return False
	a, b = math.span(candidate), math.span(previous)
	return a[0] >= b[0] and a[1] <= b[1]


def _resident_permission(candidate, previous, rooms=None):
	new_purpose = math.purpose(candidate)
	old_purpose = math.purpose(previous) if previous else "Nightly"
	if new_purpose == "Resident" or old_purpose == "Resident":
		if (not previous or new_purpose != old_purpose) and not set(frappe.get_roles()).intersection(
			{"System Manager", "Administrator"}):
			raise math.QuotaError("resident_requires_it_admin")
	if new_purpose == "Resident" and candidate.get("status") in math.LIVE and not candidate.get("room"):
		raise math.QuotaError("resident_requires_room")
	if new_purpose == "Resident" and rooms is not None and candidate.get("status") in math.LIVE:
		if not any(r["name"] == candidate.get("room") and r["room_type"] == candidate.get("room_type") for r in rooms):
			raise math.QuotaError("resident_room_type_mismatch")


def _refuse(exc):
	from kamra.kamra.doctype.reservation.reservation import InventoryRefused
	frappe.throw("Nightly sales admission refused: " + exc.code, InventoryRefused)


def validate_reservation(doc):
	"""True when enabled guard ran; false preserves the exact legacy path."""
	try:
		policy = _policy(doc.property)
		if not policy:
			# A move out of an enabled property must not escape through legacy.
			hint = None
			if doc.get("name") and not doc.is_new():
				hint = frappe.db.get_value("Reservation", doc.name, ["property", "inventory_purpose"],
				                           as_dict=True, for_update=True)
				if hint and hint.property != doc.property and _policy(hint.property):
					raise math.QuotaError("property_change_unsupported")
			# This new explicit classification must never become a quota
			# exemption seeded by an unprivileged user before activation.
			candidate = _candidate(doc)
			if math.purpose(candidate) == "Resident" or (hint and math.purpose(hint) == "Resident"):
				previous = _previous(doc)
				_resident_permission(candidate, previous)
				if math.purpose(candidate) == "Resident" and candidate.get("status") in math.LIVE:
					bound = frappe.db.get_value("Room", candidate.get("room"), ["property", "room_type"],
					                            as_dict=True, for_update=True)
					if not bound or bound.property != doc.property or bound.room_type != doc.room_type:
						raise math.QuotaError("resident_room_type_mismatch")
			return False
		candidate, previous = _candidate(doc), _previous(doc)
		_resident_permission(candidate, previous)
		# Emergency closure must not prevent cancellation, replay or shortening.
		if _reduction(candidate, previous):
			return True
		_assert_safe(doc.property)
		if frappe.db.get_value("Room Type", doc.room_type, "property", for_update=True) != doc.property:
			raise math.QuotaError("room_type_property_mismatch")
		rows, rooms, blocks = _snapshot(doc.property)
		_resident_permission(candidate, previous, rooms)
		math.check_business(policy, candidate, rows, previous)
		math.check_physical(candidate, rooms, rows, blocks)
		return True
	except math.QuotaError as exc:
		_refuse(exc)


def _read(property):
	policy = _policy(property)
	if not policy:
		return None
	_assert_safe(property)
	return (policy, *_snapshot(property))


def eligible_rooms(property, room_type, check_in_date, check_out_date, exclude=None):
	"""Physical full-stay choices; no public endpoint or room assignment."""
	try:
		snapshot = _read(property)
		if snapshot is None:
			return set()
		_, rows, rooms, blocks = snapshot
		candidate = dict(room_type=room_type, check_in_date=check_in_date, check_out_date=check_out_date)
		return math.eligible(candidate, rooms, rows, blocks, exclude)
	except math.QuotaError:
		return set()


def remaining(property, room_type, date, exclude=None):
	"""Global/type/physical nightly residual. None legacy; zero unsafe pilot."""
	try:
		snapshot = _read(property)
		if snapshot is None:
			return None
		policy, rows, rooms, blocks = snapshot
		start = math.day(date)
		if room_type is None:
			free = 0
			for rt in {r["room_type"] for r in rooms}:
				candidate = dict(room_type=rt, check_in_date=start,
				                 check_out_date=start + math.timedelta(days=1))
				free += len(math.eligible(candidate, rooms, rows, blocks, exclude))
			unassigned = sum(r.get("name") != exclude and not r.get("room")
			                 and math.span(r)[0] <= start < math.span(r)[1] for r in rows)
			global_cap, _ = math.cap(policy, None, start)
			global_used, _ = math.business_counts(rows, None, start, exclude)
			return max(0, min(global_cap - global_used, free - unassigned))
		candidate = dict(room_type=room_type, check_in_date=start,
		                 check_out_date=start + math.timedelta(days=1))
		free = len(math.eligible(candidate, rooms, rows, blocks, exclude))
		unassigned = sum(r.get("name") != exclude and not r.get("room") and r["room_type"] == room_type
		                 and math.span(r)[0] <= start < math.span(r)[1] for r in rows)
		return max(0, min(math.remaining_business(policy, room_type, start, rows, exclude), free - unassigned))
	except math.QuotaError:
		return 0


def can_admit(property, room_type, check_in_date, check_out_date, exclude=None):
	try:
		if room_type is None:
			return False
		snapshot = _read(property)
		if snapshot is None:
			return True
		policy, rows, rooms, blocks = snapshot
		candidate = dict(name=exclude or "__nightly_quota_candidate__", status="Confirmed",
		                 inventory_purpose="Nightly", room_type=room_type, room=None,
		                 check_in_date=check_in_date, check_out_date=check_out_date)
		math.check_business(policy, candidate, rows)
		math.check_physical(candidate, rooms, rows, blocks)
		return True
	except math.QuotaError:
		return False


def assert_publication_allowed(property):
	"""All provider publication is unsupported during this local-only pilot."""
	if enabled(property):
		frappe.throw("Nightly quota pilot does not permit channel publication.", frappe.ValidationError)


def validate_policy(doc):
	"""IT-only configuration with Property-first serial activation checks."""
	if not set(frappe.get_roles()).intersection({"System Manager", "Administrator"}):
		frappe.throw("Nightly Sales Policy requires IT administration.", frappe.PermissionError)
	try:
		_lock_property(doc.property)
		was_enabled = False
		if not doc.is_new():
			previous = frappe.db.get_value(POLICY, doc.name, ["property", "enabled"], as_dict=True, for_update=True)
			if not previous or previous.property != doc.property:
				raise math.QuotaError("policy_property_immutable")
			was_enabled = bool(previous.enabled)
		if was_enabled and not doc.enabled and _has_live(doc.property):
			raise math.QuotaError("live_inventory_prevents_policy_disable")
		_limit(doc.global_limit)
		seen = set()
		for row in doc.get("type_quotas") or []:
			if not row.room_type or row.room_type in seen:
				raise math.QuotaError("duplicate_type_quota")
			seen.add(row.room_type)
			_limit(row.nightly_limit)
			if frappe.db.get_value("Room Type", row.room_type, "property", for_update=True) != doc.property:
				raise math.QuotaError("room_type_property_mismatch")
		overrides = [dict(scope=r.scope, room_type=r.room_type, from_date=r.from_date,
		                  to_date=r.to_date, nightly_limit=_limit(r.nightly_limit)) for r in doc.get("overrides") or []]
		_validate_overrides(overrides)
		for row in overrides:
			if row["scope"] == "Type" and row["room_type"] not in seen:
				raise math.QuotaError("override_requires_base_type")
		if doc.enabled:
			old_policy = _policy(doc.property) if was_enabled else None
			new_policy = {"global_limit": _limit(doc.global_limit),
			              "types": {r.room_type: _limit(r.nightly_limit) for r in doc.get("type_quotas") or []},
			              "overrides": overrides}
			# A removed gate or new unresolved liability must not prevent an
			# IT operator from freezing sales. Only pointwise non-increases
			# may bypass safety checks; every activation/increase checks them.
			if not old_policy or not _conservative_change(old_policy, new_policy):
				_assert_safe(doc.property)
			# Lowering limits (including emergency zero) is permitted after
			# activation: existing consumption is grandfathered, new is closed.
			if not was_enabled:
				_validate_existing(doc, overrides)
	except math.QuotaError as exc:
		frappe.throw("Nightly Sales Policy refused: " + exc.code, frappe.ValidationError)


def _conservative_change(old, new):
	types = set(old["types"]) | set(new["types"])
	if new["global_limit"] > old["global_limit"] or any(
		new["types"].get(rt, 0) > old["types"].get(rt, 0) for rt in types):
		return False
	# Piecewise constant caps change only at these inclusive/exclusive bounds.
	boundaries = {math.day(r[k]) for policy in (old, new) for r in policy["overrides"]
	              for k in ("from_date", "to_date")}
	for date in boundaries:
		if math.cap(new, None, date)[0] > math.cap(old, None, date)[0]:
			return False
		if any(math.cap(new, rt, date)[1] > math.cap(old, rt, date)[1] for rt in types):
			return False
	return True


def _has_live(property):
	return bool(frappe.db.sql("""SELECT name FROM `tabReservation` WHERE property=%s
		AND status IN ('Confirmed', 'Checked In', 'Held', 'Pending Payment')
		LIMIT 1 FOR UPDATE""", (property,)))


def guard_policy_delete(doc):
	_lock_property(doc.property, wait=False)
	stored = frappe.db.get_value(POLICY, doc.name, "enabled", for_update=True)
	if stored or _has_live(doc.property):
		frappe.throw("Nightly Sales Policy cannot be deleted while enabled or holding LIVE inventory.")
	if not set(frappe.get_roles()).intersection({"System Manager", "Administrator"}):
		frappe.throw("Nightly Sales Policy requires IT administration.", frappe.PermissionError)


def guard_inventory_mutation(doc, method=None):
	"""Freeze pilot physical/configuration inputs until a safe migration exists.

	Hooks run before validation/deletion on Room, Room Type, Room Block,
	Sellable Unit, Group Booking and Channel Manager Connection. Hints are
	read without locking, then every relevant Property is locked before the
	current document row. Unknown identity is refused, never exempted.
	"""
	def property_of(row):
		if row.get("property"):
			return row.get("property")
		if row.get("room"):
			return frappe.db.get_value("Room", row.get("room"), "property")
		if row.get("room_type"):
			return frappe.db.get_value("Room Type", row.get("room_type"), "property")
		return None

	properties = {property_of(doc)}
	old = None
	if doc.get("name") and not doc.is_new():
		old = frappe.db.get_value(doc.doctype, doc.name, "*", as_dict=True)
		if old:
			properties.add(property_of(old))
	properties.discard(None)
	for property in sorted(properties):
		_lock_property(property, wait=method not in ("on_trash", "before_trash"))
	if old:
		current = frappe.db.get_value(doc.doctype, doc.name, "*", as_dict=True, for_update=True)
		if current and property_of(current) not in properties:
			frappe.throw("Inventory identity changed; retry the operation.", frappe.ValidationError)
		old = current
	# Check-in/housekeeping changes such as Clean -> Occupied are routine.
	# Only crossing Out of Order changes physical capacity.
	if doc.doctype == "Room" and old and method not in ("before_trash", "on_trash"):
		same_identity = all(doc.get(k) == old.get(k) for k in ("property", "room_type"))
		same_oos = (doc.get("housekeeping_status") == "Out of Order") == (old.get("housekeeping_status") == "Out of Order")
		if same_identity and same_oos:
			return
	for property in sorted(properties):
		if enabled(property):
			frappe.throw("Nightly quota pilot freezes physical inventory and channel/group configuration changes.",
			             frappe.ValidationError)


def _validate_existing(doc, overrides):
	"""Activation/edit may not certify an already unsafe LIVE inventory state."""
	rows, rooms, blocks = _snapshot(doc.property)
	policy = {"global_limit": _limit(doc.global_limit),
	          "types": {r.room_type: _limit(r.nightly_limit) for r in doc.get("type_quotas") or []},
	          "overrides": overrides}
	dates = set()
	for row in rows:
		_resident_permission(row, row, rooms)
		dates.update(math.nights(row))
		if len(dates) > math.MAX_DAYS:
			raise math.QuotaError("window_bound_exceeded")
		math.check_physical(row, rooms, rows, blocks)
	for date in dates:
		global_cap, _ = math.cap(policy, None, date)
		global_used, _ = math.business_counts(rows, None, date)
		if global_used > global_cap:
			raise math.QuotaError("existing_global_quota_exceeded")
		for rt in {r["room_type"] for r in rows}:
			_, type_cap = math.cap(policy, rt, date)
			_, type_used = math.business_counts(rows, rt, date)
			if type_used > type_cap:
				raise math.QuotaError("existing_type_quota_exceeded")
