"""Property-scoped, off-by-default TTLock timed PIN provisioning and delivery.

The PMS is the authority. No endpoint accepts a code, lock ID, time window,
recipient address or a model assertion of identity. Provider calls run only in
server jobs after commit. Uncertain side effects are never replayed blindly.
"""

from __future__ import annotations

import json
import re
import secrets
import time

import frappe

from kamra.authz import assert_property_access
from kamra.door_lock import DoorLockAdapter, KeyResult
from kamra.ttlock_cloud import (
	Client,
	HttpTransport,
	ProviderRefused,
	ProviderUnknown,
	refresh_access_token,
)
from kamra.ttlock_policy import PinDenied, identity, in_window, stay_window, validate_guest

CONNECTION = "TTLock Connection"
STATE = "TTLock Guest PIN"
TERMINAL = ("Revoked", "Expired", "Cancelled", "Failed")
SCOPE = "guest.pin_delivery"
_STAFF_ISSUE = object()


def mark_staff_issue(doc):
	# Identity cannot be forged by a JSON Document.flags value from a client.
	doc.flags.ttlock_staff_issue = _STAFF_ISSUE


def _now():
	return int(time.time() * 1000)


def _audit(property, reservation, outcome):
	from kamra.savings import log_action

	# Fixed outcomes only; no proof, channel address, code, credential or exception.
	log_action("ttlock_pin", "Reservation", reservation, property, rationale=outcome, channel="API")


def _property(property):
	prop = frappe.get_doc("Property", property)
	if (
		prop.get("disabled")
		or not prop.get("company")
		or frappe.db.get_value("PMS Company", prop.company, "disabled") != 0
	):
		raise PinDenied("property_not_authorized")
	return prop


def _connection(property):
	name = frappe.db.get_value(CONNECTION, {"property": property}, "name")
	if not name:
		raise PinDenied("integration_not_configured")
	conn = frappe.get_doc(CONNECTION, name)
	if conn.company != _property(property).company:
		raise PinDenied("tenant_mismatch")
	return conn


def _staff(property):
	assert_property_access(property)
	user = frappe.session.user
	if user == "Guest" or not frappe.has_permission(
		"Reservation", "check_in_out", ignore_share_permissions=True
	):
		raise PinDenied("staff_not_authorized")
	if user != "Administrator" and "System Manager" not in frappe.get_roles(user):
		# Do not inherit the optional legacy unscoped-property fallback.
		if not frappe.db.exists(
			"User Permission",
			{"user": user, "allow": "Property", "for_value": property, "apply_to_all_doctypes": 1},
		):
			raise PinDenied("staff_not_authorized")


def _enabled(conn):
	return frappe.conf.get("kamra_ttlock_live_enabled") in (True, 1) and bool(conn.enabled)


def _spec(res, conn):
	prop = _property(res.property)
	from kamra.settings import get_setting

	if (
		conn.property != res.property
		or conn.company != prop.company
		or not _enabled(conn)
		or get_setting(res.property, "door_lock_adapter") != "ttlock"
	):
		raise PinDenied("integration_disabled")
	matches = [m for m in conn.mappings if m.room == res.room and m.verified]
	if len(matches) != 1 or frappe.db.get_value("Room", res.room, "property") != res.property:
		raise PinDenied("room_not_mapped")
	start, end = stay_window(res.as_dict(), prop.as_dict(), frappe.utils.get_system_timezone())
	return {
		"company": conn.company,
		"property": res.property,
		"reservation": res.name,
		"connection": conn.name,
		"room": res.room,
		"lock_id": str(matches[0].lock_id),
		"start_ms": start,
		"end_ms": end,
		"guest": res.guest,
		"check_in_stamp": str(res.actual_check_in),
	}


def _state_name(spec, generation=0):
	gen = int(generation or 0)
	if gen > 0:
		return identity("ttlock-stay-v1", *(spec[k] for k in sorted(spec)), gen)
	return identity("ttlock-stay-v1", *(spec[k] for k in sorted(spec)))


def _next_generation(reservation):
	gens = frappe.get_all(STATE, filters={"reservation": reservation}, pluck="generation")
	return max((int(g or 0) for g in gens), default=0) + 1


def _latest_row_name(res, conn, spec):
	rows = frappe.get_all(
		STATE,
		filters={"reservation": res.name, "status": ["in", ("Queued", "Active")]},
		fields=["name", "generation", "revocation_requested"],
	)
	best = None
	best_gen = -1
	for item in rows:
		if item.get("revocation_requested"):
			continue
		gen = int(item.get("generation") or 0)
		if item.get("name") == _state_name(spec, gen) and gen > best_gen:
			best = item["name"]
			best_gen = gen
	return best


def _matches(row, res, conn):
	try:
		return not row.revocation_requested and row.name == _state_name(
			_spec(res, conn), int(row.get("generation") or 0)
		)
	except PinDenied:
		return False


def _reservation_lock(reservation):
	# The same DB row is locked by a staff status/room edit. Keep it locked
	# across each provider side effect, then commit the resulting journal state.
	frappe.db.sql("SELECT name FROM `tabReservation` WHERE name=%s FOR UPDATE", (reservation,))
	return frappe.get_doc("Reservation", reservation)


def _schedule(reservation):
	frappe.enqueue(
		"kamra.ttlock.process_reservation", reservation=reservation, queue="short", enqueue_after_commit=True
	)


def _queue(res):
	conn = _connection(res.property)
	spec = _spec(res, conn)
	if _now() >= spec["end_ms"] or spec["start_ms"] > _now() + 60000:
		raise PinDenied("outside_stay_window")
	name = _state_name(spec)
	if not frappe.db.exists(STATE, name):
		frappe.get_doc(
			{
				"doctype": STATE,
				"dedupe_key": name,
				**spec,
				"status": "Queued",
				"authorized_by": frappe.session.user,
			}
		).insert(ignore_permissions=True)
	_schedule(res.name)
	return name


def on_reservation_change(doc, method=None):
	"""Revocation observes all saved status/room/time changes, even non-UI paths.

	Only the existing authorized staff entry points set the issuance marker.
	The marker is a server Document flag, never a request argument or DB field.
	"""
	rows = frappe.get_all(
		STATE, filters={"reservation": doc.name, "status": ["not in", TERMINAL]}, pluck="name"
	)
	if rows:
		_schedule(doc.name)
	if doc.flags.pop("ttlock_staff_issue", None) is _STAFF_ISSUE:
		try:
			_staff(doc.property)
			_queue(doc)
		except PinDenied:
			# Off/unconfigured stays keep normal check-in behaviour. No PIN is implied.
			pass


class TTLockAdapter(DoorLockAdapter):
	key = "ttlock"
	label = "TTLock Cloud timed PIN"
	supports_mobile_keys = False

	def issue_key(self, request):
		try:
			_staff(request.property)
			res = _reservation_lock(request.reservation)
			if res.property != request.property or res.room != request.room:
				raise PinDenied("stay_not_authorized")
			_queue(res)  # Recompute every field from persisted PMS state.
			return KeyResult(
				ok=True, adapter=self.key, message="PIN provisioning queued; delivery is separately verified."
			)
		except Exception:
			return KeyResult(
				ok=False, adapter=self.key, message="PIN unavailable; check the TTLock integration status."
			)

	def revoke_keys(self, property, reservation, room):
		try:
			_staff(property)
			res = _reservation_lock(reservation)
			if res.property != property:
				raise PinDenied("tenant_mismatch")
			for name in frappe.get_all(
				STATE,
				filters={
					"property": property,
					"reservation": reservation,
					"room": room,
					"status": ["not in", TERMINAL],
				},
				pluck="name",
			):
				frappe.db.set_value(STATE, name, "revocation_requested", 1)
			_schedule(reservation)
			return KeyResult(
				ok=False, adapter=self.key, message="Revocation queued; access is not yet confirmed revoked."
			)
		except Exception:
			return KeyResult(ok=False, adapter=self.key, message="Revocation needs staff attention.")


def _bridge():
	paths = frappe.get_hooks("kamra_guest_pin_bridge") or []
	if len(paths) != 1:
		raise PinDenied("verified_delivery_unavailable")
	# Installed server code only; no request-supplied import path or URL.
	return frappe.get_attr(paths[0])()


def _service(company, property):
	if not (frappe.get_request_header("Authorization") or "").startswith("token "):
		raise PinDenied("service_not_authorized")
	conn = _connection(property)
	if company != conn.company or not _enabled(conn):
		raise PinDenied("service_not_authorized")
	_assert_service_user(conn, frappe.session.user)
	return conn


def _assert_service_user(conn, user):
	from kamra.authz import restricted_properties
	from kamra.service_accounts import _parse, account_for

	account = account_for(user)
	if (
		not account
		or not account.enabled
		or SCOPE not in _parse(account.scopes)
		or frappe.db.get_value("User", user, "enabled") != 1
		or conn.property not in (restricted_properties(user) or set())
		or conn.service_user != user
	):
		raise PinDenied("service_not_authorized")


def _throttle(property, reservation):
	for key, limit, seconds in (
		(identity(frappe.session.user), 60, 3600),
		(identity(property, reservation), 5, 600),
	):
		key = "kamra:ttlock:request:" + key
		count = frappe.cache.incrby(key, 1)
		if count == 1:
			frappe.cache.expire(key, seconds)
		if count > limit:
			raise PinDenied("rate_limited")


@frappe.whitelist(methods=["POST"])
def request_guest_pin_delivery(company: str, property: str, reservation: str, request_id: str):
	"""Request delivery to a separately verified guest channel; returns outcome only.

	Requires scoped service API authentication and an opaque guest proof in
	X-Kamra-Guest-Proof. The proof must originate outside model context. Missing
	server verification/delivery infrastructure denies the request. No minting.
	"""
	frappe.db.savepoint("ttlock_delivery_request")
	try:
		_throttle(property, reservation)
		conn = _service(company, property)
		if not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", request_id or ""):
			raise PinDenied("invalid_request")
		res = _reservation_lock(reservation)
		if res.property != property:
			raise PinDenied("stay_not_authorized")
		spec = _spec(res, conn)
		in_window(spec["start_ms"], spec["end_ms"], _now())
		bridge = _bridge()
		proof = frappe.get_request_header("X-Kamra-Guest-Proof")
		if not proof or len(proof) > 8192:
			raise PinDenied("guest_not_verified")
		claims = bridge.verify(proof=proof, service_user=frappe.session.user)
		validate_guest(
			claims,
			company=company,
			property=property,
			reservation=reservation,
			guest=res.guest,
			service_user=frappe.session.user,
			now_ms=_now(),
		)
		name = _latest_row_name(res, conn, spec)
		if not name:
			name = _state_name(spec)
			if not frappe.db.exists(STATE, name):
				raise PinDenied("staff_provisioning_required")
		row = frappe.get_doc(STATE, name)
		if row.status not in ("Queued", "Active") or row.revocation_requested:
			raise PinDenied("pin_not_available")
		if row.delivery_status:
			if row.binding_ref != claims["binding_ref"] or row.channel_ref != claims["channel_ref"]:
				raise PinDenied("delivery_binding_changed")
			outcome = {"Delivered": "delivered", "Requested": "pending", "Sending": "pending"}.get(
				row.delivery_status, "needs_staff"
			)
		else:
			row.update(
				{
					"delivery_status": "Requested",
					"delivery_request": identity(request_id),
					"binding_ref": claims["binding_ref"],
					"channel_ref": claims["channel_ref"],
					"service_user": frappe.session.user,
				}
			)
			row.save(ignore_permissions=True)
			_schedule(reservation)
			outcome = "pending"
		_audit(property, reservation, "delivery_" + outcome)
		return {"outcome": outcome}
	except Exception:
		# Deliberately indistinguishable denial: no booking discovery or raw errors.
		frappe.db.rollback(save_point="ttlock_delivery_request")
		_audit(None, None, "delivery_denied")
		return {"outcome": "denied"}


request_guest_pin_delivery._kamra_roles = frozenset({"Kamra Service Account"})


@frappe.whitelist(methods=["POST"])
def request_guest_pin_reset(company: str, property: str, reservation: str, request_id: str):
	frappe.db.savepoint("ttlock_reset_request")
	try:
		_throttle(property, reservation)
		conn = _service(company, property)
		if not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", request_id or ""):
			raise PinDenied("invalid_request")
		res = _reservation_lock(reservation)
		if res.property != property:
			raise PinDenied("stay_not_authorized")
		spec = _spec(res, conn)
		in_window(spec["start_ms"], spec["end_ms"], _now())
		bridge = _bridge()
		proof = frappe.get_request_header("X-Kamra-Guest-Proof")
		if not proof or len(proof) > 8192:
			raise PinDenied("guest_not_verified")
		claims = bridge.verify(proof=proof, service_user=frappe.session.user)
		validate_guest(
			claims,
			company=company,
			property=property,
			reservation=reservation,
			guest=res.guest,
			service_user=frappe.session.user,
			now_ms=_now(),
		)
		req_hash = identity(request_id)
		existing_by_req = frappe.get_all(
			STATE,
			filters={"reservation": reservation, "delivery_request": req_hash},
			pluck="name",
			limit_page_length=1,
		)
		if existing_by_req:
			row = frappe.get_doc(STATE, existing_by_req[0])
			if row.binding_ref != claims["binding_ref"] or row.channel_ref != claims["channel_ref"]:
				raise PinDenied("delivery_binding_changed")
			outcome = {"Delivered": "delivered", "Requested": "pending", "Sending": "pending"}.get(
				row.delivery_status, "needs_staff"
			)
			_audit(property, reservation, "reset_" + outcome)
			return {"outcome": outcome}
		existing = frappe.get_all(
			STATE,
			filters={"reservation": reservation},
			fields=["name", "status", "authorized_by", "generation"],
		)
		if not existing:
			raise PinDenied("staff_provisioning_required")
		if any(r.get("status") in ("Adding", "Revoking", "IssueUnknown", "RevokeUnknown") for r in existing):
			_audit(property, reservation, "reset_needs_staff")
			return {"outcome": "needs_staff"}
		authorized_by = next((r.get("authorized_by") for r in existing if r.get("authorized_by")), None)
		if not authorized_by:
			raise PinDenied("staff_provisioning_required")
		for r in existing:
			if r.get("status") not in TERMINAL:
				frappe.db.set_value(STATE, r["name"], "revocation_requested", 1)
		gen = max((int(r.get("generation") or 0) for r in existing), default=0) + 1
		name = _state_name(spec, gen)
		frappe.get_doc(
			{
				"doctype": STATE,
				"dedupe_key": name,
				**spec,
				"generation": gen,
				"status": "Queued",
				"authorized_by": authorized_by,
				"delivery_status": "Requested",
				"delivery_request": req_hash,
				"binding_ref": claims["binding_ref"],
				"channel_ref": claims["channel_ref"],
				"service_user": frappe.session.user,
			}
		).insert(ignore_permissions=True)
		_schedule(reservation)
		_audit(property, reservation, "reset_pending")
		return {"outcome": "pending"}
	except Exception:
		frappe.db.rollback(save_point="ttlock_reset_request")
		_audit(None, None, "reset_denied")
		return {"outcome": "denied"}


request_guest_pin_reset._kamra_roles = frozenset({"Kamra Service Account"})


@frappe.whitelist(methods=["POST"])
def staff_reset_guest_pin(property: str, reservation: str):
	_staff(property)
	res = _reservation_lock(reservation)
	if res.property != property:
		raise PinDenied("stay_not_authorized")
	conn = _connection(property)
	spec = _spec(res, conn)
	if _now() >= spec["end_ms"] or spec["start_ms"] > _now() + 60000:
		raise PinDenied("outside_stay_window")
	existing = frappe.get_all(
		STATE,
		filters={"reservation": reservation},
		fields=["name", "status", "generation"],
	)
	if any(r.get("status") in ("Adding", "Revoking", "IssueUnknown", "RevokeUnknown") for r in existing):
		frappe.throw("Resolve unknown TTLock credential outcomes before resetting this PIN.")
	for r in existing:
		if r.get("status") not in TERMINAL:
			frappe.db.set_value(STATE, r["name"], "revocation_requested", 1)
	gen = max((int(r.get("generation") or 0) for r in existing), default=0) + 1
	name = _state_name(spec, gen)
	frappe.get_doc(
		{
			"doctype": STATE,
			"dedupe_key": name,
			**spec,
			"generation": gen,
			"status": "Queued",
			"authorized_by": frappe.session.user,
		}
	).insert(ignore_permissions=True)
	_schedule(reservation)
	_audit(property, reservation, "staff_reset_queued")
	return {"ok": True, "status": "Queued", "generation": gen}


@frappe.whitelist()
def get_reservation_pin_status(property: str, reservation: str):
	_staff(property)
	rows = frappe.get_all(
		STATE,
		filters={"property": property, "reservation": reservation},
		fields=["room", "status", "delivery_status", "generation", "start_ms", "end_ms"],
		order_by="generation desc, modified desc",
		limit_page_length=5,
	)
	return {"property": property, "reservation": reservation, "states": rows}


def _persist(row, **values):
	row.update(values)
	row.save(ignore_permissions=True)
	if "pin" in values:
		row.pin = "********"  # Do not keep plaintext on a printable Document.
		if not values["pin"]:
			frappe.db.sql(
				"DELETE FROM `__Auth` WHERE doctype=%s AND name=%s AND fieldname=%s", (STATE, row.name, "pin")
			)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- worker-only durable intent/result before external side effects


def _client(conn):
	client_id, token = conn.get_password("client_id"), conn.get_password("access_token")
	if int(conn.token_expires_ms or 0) <= _now():
		client_secret = conn.get_password("client_secret")
		refresh_tok = conn.get_password("refresh_token")
		if not client_id or not client_secret or not refresh_tok:
			raise ProviderRefused("token_expired")
		refreshed = refresh_access_token(
			conn.region, client_id, client_secret, refresh_tok, HttpTransport(), _now()
		)
		conn.access_token = refreshed["access_token"]
		conn.refresh_token = refreshed["refresh_token"]
		conn.token_expires_ms = str(refreshed["token_expires_ms"])
		conn.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persist rotated OAuth token before provider call
		token = refreshed["access_token"]
	if not client_id or not token:
		raise ProviderRefused("credentials_missing")
	return Client(conn.region, client_id, token, HttpTransport())


def _revoke(row, conn):
	if not row.provider_id:
		_persist(row, status="IssueUnknown")
		return
	_persist(row, status="Revoking")
	_reservation_lock(row.reservation)
	try:
		_client(conn).delete(row.lock_id, row.provider_id, _now())
		_persist(row, status="Revoked", pin="", delivery_status="Denied")
	except ProviderRefused:
		_persist(row, status="RevokePending")
	except Exception:
		_persist(row, status="RevokeUnknown")
	_audit(row.property, row.reservation, "revocation_" + row.status.lower())


def _issue(row, conn):
	# Other credentials for this stay must be terminal before replacement.
	others = frappe.get_all(
		STATE,
		filters={
			"reservation": row.reservation,
			"name": ["!=", row.name],
			"status": ["not in", (*TERMINAL, "Queued")],
		},
		pluck="name",
	)
	if others:
		return
	code = str(secrets.randbelow(90000000) + 10000000)
	_persist(row, status="Adding", pin=code)
	res = _reservation_lock(row.reservation)
	row.reload()
	conn = _connection(row.property)
	if not _matches(row, res, conn) or _now() >= int(row.end_ms):
		_persist(row, status="Cancelled", pin="")
		return
	try:
		provider_id = _client(conn).add(
			row.lock_id, code, row.start_ms, row.end_ms, "PMS-" + row.name[:16], _now()
		)
		_persist(row, status="Active", provider_id=provider_id)
	except ProviderRefused:
		_persist(row, status="Failed", pin="")
	except Exception:
		_persist(row, status="IssueUnknown")
	_audit(row.property, row.reservation, "provision_" + row.status.lower())


def _deliver(row, conn):
	# Persist intent before delivery. A crash/timeout must not send a second PIN.
	_persist(row, delivery_status="Sending")
	res = _reservation_lock(row.reservation)
	row.reload()
	conn = _connection(row.property)
	try:
		if not _matches(row, res, conn):
			raise PinDenied("stay_changed")
		in_window(row.start_ms, row.end_ms, _now())
		_assert_service_user(conn, row.service_user)
		bridge = _bridge()
		claims = bridge.resolve(company=row.company, binding_ref=row.binding_ref, service_user=row.service_user)
		validate_guest(
			claims,
			company=row.company,
			property=row.property,
			reservation=row.reservation,
			guest=res.guest,
			service_user=row.service_user,
			now_ms=_now(),
		)
		if claims["channel_ref"] != row.channel_ref or claims["binding_ref"] != row.binding_ref:
			raise PinDenied("guest_not_verified")
		# Delivery implementation must recheck ownership and be idempotent on
		# this opaque key. The model/tool has no access to this method or value.
		if (
			bridge.deliver(
				company=row.company,
				binding_ref=row.binding_ref,
				pin=row.get_password("pin"),
				idempotency_key=row.name + ":" + row.delivery_request,
			)
			is not True
		):
			raise RuntimeError
		_persist(row, delivery_status="Delivered")
	except PinDenied:
		_persist(row, delivery_status="Denied")
	except Exception:
		_persist(row, delivery_status="Unknown")
	_audit(row.property, row.reservation, "delivery_" + row.delivery_status.lower())


def process_reservation(reservation):
	if getattr(frappe.local, "request", None) or not getattr(frappe.local, "job", None):
		return
	try:
		_process(reservation)
	except Exception:
		frappe.db.rollback()
		frappe.log_error(
			message="TTLock worker needs review; inspect integration status.", title="TTLock worker"
		)


def _process(reservation):
	# A paused worker stays local-only for its entire run, even if the flag changes.
	local_only = frappe.conf.get("kamra_ttlock_live_enabled") not in (True, 1)
	with frappe.cache.lock("kamra:ttlock:stay:" + identity(reservation), timeout=120, blocking_timeout=1):
		res = _reservation_lock(reservation)
		rows = [
			frappe.get_doc(STATE, name)
			for name in frappe.get_all(
				STATE, filters={"reservation": reservation, "status": ["not in", TERMINAL]}, pluck="name"
			)
		]
		# Revoke old room/time credentials before issuing their replacement.
		for row in sorted(rows, key=lambda r: r.status == "Queued"):
			res = _reservation_lock(reservation)
			row.reload()
			if local_only:
				# Keep provider/delivery outcomes exactly as recorded for reconciliation.
				# No connection, credentials or delivery bridge are read on this path.
				if _now() >= int(row.end_ms) and row.pin:
					_persist(row, pin="")
				continue
			conn = frappe.get_doc(CONNECTION, row.connection)
			if conn.company != row.company or conn.property != row.property:
				continue
			if row.status in ("Adding", "Revoking"):
				_persist(row, status="IssueUnknown" if row.status == "Adding" else "RevokeUnknown")
				continue
			if row.status in ("IssueUnknown", "RevokeUnknown"):
				if _now() >= int(row.end_ms) and row.pin:
					_persist(row, pin="", delivery_status="Denied")
				continue  # Needs reconciliation; never recreate or claim revoked.
			if _now() >= int(row.end_ms):
				_persist(row, status="Expired", pin="", delivery_status="Denied")
				continue
			matches = _matches(row, res, conn)
			if row.status == "Queued":
				if matches:
					_issue(row, conn)
				else:
					_persist(row, status="Cancelled", pin="")
			elif not matches or row.status == "RevokePending":
				_revoke(row, conn)
			if row.status == "Active" and row.delivery_status == "Requested":
				_deliver(row, conn)
			elif row.delivery_status == "Sending":
				_persist(row, delivery_status="Unknown")


def sweep():
	"""Queue recovery when live, or only expired local secrets during a pause."""
	filters = {"status": ["not in", TERMINAL]}
	if frappe.conf.get("kamra_ttlock_live_enabled") not in (True, 1):
		filters.update({"end_ms": ["<=", _now()], "pin": ["is", "set"]})
	for reservation in frappe.get_all(
		STATE,
		filters=filters,
		pluck="reservation",
		distinct=True,
		limit_page_length=200,
	):
		_schedule(reservation)


def deny_raw_record(doc=None, ptype=None, user=None, **kwargs):
	return False


def protect_reservation_delete(doc, method=None):
	if frappe.db.exists(STATE, {"reservation": doc.name, "status": ["not in", TERMINAL]}):
		frappe.throw("Resolve outstanding TTLock credentials before deleting this reservation.")


def no_raw_records(user=None, doctype=None):
	return "1=0"


LOCK_RECORD_MAX = 500


def _ack(text="success"):
	# TTLock treats the raw body "success" as the acknowledgement.
	frappe.response["filename"] = "ttlock-ack.txt"
	frappe.response["filecontent"] = text.encode("ascii")
	frappe.response["type"] = "binary"


@frappe.whitelist(allow_guest=True, methods=["POST"])
def lock_record_callback():
	"""TTLock Lock Records Notify (form POST from the Open Platform callback URL).

	Public and unsigned by TTLock, so every field is untrusted. Only the lock ID
	and aggregate counts are used; no username, passcode, card or record payload
	is stored or logged. Unknown locks are acknowledged without effect so TTLock
	does not retry them indefinitely.
	"""
	form = frappe.form_dict or {}
	if str(form.get("notifyType") or "") != "1":
		_ack()
		return
	lock_id = str(form.get("lockId") or "")
	if not lock_id.isdecimal() or not 0 < int(lock_id) < 2**63 or len(lock_id) > 18:
		frappe.throw("Invalid lock record notification.", frappe.ValidationError)
	try:
		records = json.loads(form.get("records") or "[]")
	except (TypeError, ValueError):
		frappe.throw("Invalid lock record notification.", frappe.ValidationError)
	if not isinstance(records, list) or len(records) > LOCK_RECORD_MAX:
		frappe.throw("Invalid lock record notification.", frappe.ValidationError)
	owners = frappe.db.sql(
		"""SELECT c.property, c.company FROM `tabTTLock Room Mapping` m
		JOIN `tabTTLock Connection` c ON c.name=m.parent
		WHERE c.region IN ('EU', 'TTHOTEL-EU') AND c.enabled=1 AND m.lock_id=%s LIMIT 2""",
		(str(int(lock_id)),),
		as_dict=True,
	)
	from kamra.savings import log_action

	if len(owners) != 1:
		log_action("ttlock_lock_record", None, None, None, rationale="unknown_lock", channel="API")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- acknowledge only after the audit row is durable
		_ack()
		return
	owner = owners[0]
	ok = sum(1 for r in records if isinstance(r, dict) and str(r.get("success")) == "1")
	log_action(
		"ttlock_lock_record",
		"Property",
		owner["property"],
		owner["property"],
		rationale=f"records={len(records)} success={ok}",
		channel="API",
	)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- acknowledge only after the audit row is durable
	_ack()

