"""The activity ledger API - every action anyone took, human or AI - and the
built-in engines' decisions (kamra.engines, #555).

The ledger is the shared audit log (Agent Action Log) that records human
actions and any connected AI's actions alike. An engine's recommendation is
an Agent Decision linked to its ledger row; people review them here."""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate

from kamra.activity import room_number
from kamra.authz import require_perm


# What a ledger row belongs to: a bill, housekeeping task, laundry, restaurant
# order or ticket leads to its booking, and a booking to its guest and room.
_LEDGER_LINKS = """
	LEFT JOIN `tabFolio` f ON l.reference_doctype = 'Folio' AND f.name = l.reference_name
	LEFT JOIN `tabHousekeeping Task` hk
		ON l.reference_doctype = 'Housekeeping Task' AND hk.name = l.reference_name
	LEFT JOIN `tabLaundry Order` lo
		ON l.reference_doctype = 'Laundry Order' AND lo.name = l.reference_name
	LEFT JOIN `tabPOS Order` po
		ON l.reference_doctype = 'POS Order' AND po.name = l.reference_name
	LEFT JOIN `tabService Ticket` st
		ON l.reference_doctype = 'Service Ticket' AND st.name = l.reference_name
	LEFT JOIN `tabReservation` r ON r.name = IF(l.reference_doctype = 'Reservation',
		l.reference_name,
		COALESCE(f.reservation, hk.reservation, lo.reservation, po.reservation, st.reservation))
	LEFT JOIN `tabRoom` rm ON rm.name = IF(l.reference_doctype = 'Room',
		l.reference_name, COALESCE(hk.room, lo.room, po.room, st.room, r.room))
"""
_LEDGER_GUEST = "COALESCE(r.guest_name, f.guest_name, lo.guest_name, st.guest_name)"
# everything the search looks in, as the screen words it
_LEDGER_TEXT = f"""CONCAT_WS(' ', l.agent_name, IF(COALESCE(l.agent_name, '') = '', l.actor, NULL),
	REPLACE(l.action_type, '_', ' '), l.action_type, l.rationale, l.reference_name,
	l.approval_status, l.approver, r.name, {_LEDGER_GUEST},
	COALESCE(r.group_booking, f.group_booking), CONCAT('room ', rm.room_number))"""
_SIGN_IN_TEXT = """CONCAT_WS(' ', user, full_name,
	CASE WHEN COALESCE(status, 'Success') != 'Success' THEN 'sign-in failed'
	     WHEN operation = 'Login' THEN 'signed in' ELSE 'signed out' END)"""


def _search_conds(text: str, creation: str, q: str | None, from_date: str | None,
                  to_date: str | None, params: dict) -> list[str]:
	"""Conditions for a typed search and a date range. Every word must appear
	somewhere in `text`; both days are included whole. `text` and `creation`
	are SQL from this module; what the user typed only goes into `params`."""
	conds = []
	for i, word in enumerate((q or "").split()[:10]):
		for special in ("\\", "%", "_"):  # typed wildcards are plain text
			word = word.replace(special, "\\" + special)
		params[f"word{i}"] = f"%{word}%"
		conds.append(f"{text} LIKE %(word{i})s")
	if from_date:
		conds.append(f"{creation} >= %(from_date)s")
		params["from_date"] = getdate(from_date)
	if to_date:
		conds.append(f"{creation} < %(before)s")
		params["before"] = add_days(getdate(to_date), 1)
	return conds


@frappe.whitelist()
@require_perm("Agent Action Log", "view_activity")
def activity_feed(property: str | None = None, actor_kind: str | None = None,
                  action_type: str | None = None, limit: int = 50,
                  start: int = 0, q: str | None = None,
                  from_date: str | None = None, to_date: str | None = None,
                  actor: str | None = None, agent_name: str | None = None) -> list[dict]:
	"""The one ledger: every action anyone took - human or AI - newest first.
	actor_kind filters to "human" or "agent"; actor (a user) or agent_name to
	one of them. q searches every column, and the booking, guest and room a row
	belongs to. from_date and to_date are both included. A row of the whole
	chain (a guest profile, say) has no property: who may see every property
	sees it under each of them."""
	conds, params = [], {"limit": min(int(limit), 200), "start": int(start)}
	from kamra.authz import restricted_properties
	allowed = restricted_properties()
	if property:
		conds.append("l.property = %(property)s" if allowed is not None
		             else "(l.property = %(property)s OR COALESCE(l.property, '') = '')")
		params["property"] = property
	elif allowed is not None:
		conds.append("l.property IN %(allowed)s")
		params["allowed"] = tuple(sorted(allowed)) or ("",)
	if agent_name:
		conds.append("l.agent_name = %(agent_name)s")
		params["agent_name"] = agent_name
	elif actor_kind == "agent":
		conds.append("COALESCE(l.agent_name, '') != ''")
	elif actor_kind == "human" or actor:
		conds.append("COALESCE(l.agent_name, '') = ''")
	if actor:
		conds.append("l.actor = %(actor)s")
		params["actor"] = actor
	if action_type:
		conds.append("l.action_type = %(action_type)s")
		params["action_type"] = action_type
	conds += _search_conds(_LEDGER_TEXT, "l.creation", q, from_date, to_date, params)
	where = ("WHERE " + " AND ".join(conds)) if conds else ""
	return frappe.db.sql(f"""  # nosemgrep: frappe-sql-format-injection -- values are parameterized; interpolated text is a constant or whitelisted identifier, not user input
		SELECT l.name, l.creation, l.actor, l.agent_name, l.action_type, l.action_channel,
		       l.approval_status, l.autonomy, l.approver, l.reference_doctype,
		       l.reference_name, l.rationale, l.minutes_saved, l.executed_at,
		       r.name AS booking, {_LEDGER_GUEST} AS booking_guest,
		       rm.room_number AS booking_room
		FROM `tabAgent Action Log` l
		{_LEDGER_LINKS}
		{where}
		ORDER BY l.creation DESC
		LIMIT %(limit)s OFFSET %(start)s
	""", params, as_dict=True)


@frappe.whitelist()
@require_perm("Agent Action Log", "view_activity")
def activity_people(property: str) -> list[dict]:
	"""Everyone in this property's ledger, for the activity log's person
	filter: a user as actor, or an AI or Kamra routine as agent_name."""
	from kamra.authz import restricted_properties
	# the same rows activity_feed shows: those of the whole chain too
	mine = "l.property = %(property)s" if restricted_properties() is not None \
		else "(l.property = %(property)s OR COALESCE(l.property, '') = '')"
	return frappe.db.sql(f"""  # nosemgrep: frappe-sql-format-injection -- one of two constants above; the value is parameterized
		SELECT DISTINCT IF(COALESCE(l.agent_name, '') = '', l.actor, NULL) AS actor,
		       NULLIF(l.agent_name, '') AS agent_name,
		       IF(COALESCE(l.agent_name, '') = '', u.full_name, NULL) AS full_name
		FROM `tabAgent Action Log` l
		LEFT JOIN `tabUser` u ON u.name = l.actor
		WHERE {mine}
		  AND (COALESCE(l.agent_name, '') != '' OR COALESCE(l.actor, '') != '')
		ORDER BY agent_name, actor
	""", {"property": property}, as_dict=True)


@frappe.whitelist()
@require_perm("Agent Action Log", "view_activity", scope={"name": "Agent Action Log"})
def activity_detail(name: str) -> dict:
	"""Everything one ledger row knows — including the before/after
	snapshots that are too heavy for the feed."""
	doc = frappe.get_doc("Agent Action Log", name)

	def _json(v):
		if not v:
			return None
		try:
			v = frappe.parse_json(v)
		except Exception:
			return v
		# a room move keeps the rooms' IDs; people read the number on the door
		if doc.action_type == "room_move" and isinstance(v, dict) and v.get("room"):
			v["room"] = room_number(v["room"])
		return v

	return {
		"name": doc.name,
		"creation": doc.creation,
		"executed_at": doc.executed_at,
		"property": doc.property,
		"actor": doc.actor,
		"agent_name": doc.agent_name,
		"action_type": doc.action_type,
		"action_channel": doc.action_channel,
		"autonomy": doc.autonomy,
		"approval_status": doc.approval_status,
		"approver": doc.approver,
		"reference_doctype": doc.reference_doctype,
		"reference_name": doc.reference_name,
		"rationale": doc.rationale,
		"minutes_saved": doc.minutes_saved,
		"before_snapshot": _json(doc.before_snapshot),
		"after_snapshot": _json(doc.after_snapshot),
	}


def _property_staff(property: str) -> list[str]:
	"""Users with a Kamra role who can reach this property (unrestricted,
	or given it as a User Permission) - the people on its staff list."""
	from kamra.staff import NEVER_LISTED, role_names
	users = set(frappe.get_all(
		"Has Role", filters={"role": ("in", role_names()), "parenttype": "User"},
		pluck="parent")) - set(NEVER_LISTED)
	if not users:
		return []
	perms: dict[str, set] = {}
	for p in frappe.get_all("User Permission",
	                        filters={"user": ("in", list(users)), "allow": "Property"},
	                        fields=["user", "for_value"]):
		perms.setdefault(p.user, set()).add(p.for_value)
	return sorted(u for u in users if u not in perms or property in perms[u])


@frappe.whitelist()
@require_perm("Agent Action Log", "view_sign_ins")
def staff_sign_ins(property: str, limit: int = 50, start: int = 0,
                   user: str | None = None, q: str | None = None,
                   from_date: str | None = None, to_date: str | None = None) -> list[dict]:
	"""Who signed in to and out of Kamra, newest first: Frappe's own Login /
	Logout records (Activity Log), limited to this property's staff. Only
	what Frappe already stores is shown - who, when, in or out, and whether
	the attempt worked. IP addresses are left out. q searches the person and
	what happened; from_date and to_date are both included."""
	from kamra.authz import assert_property_access
	assert_property_access(property)
	staff = _property_staff(property)
	if user:
		staff = [u for u in staff if u == user]
	if not staff:
		return []
	params = {"staff": tuple(staff), "limit": min(int(limit), 200), "start": int(start)}
	conds = ["operation IN ('Login', 'Logout')", "user IN %(staff)s"]
	conds += _search_conds(_SIGN_IN_TEXT, "creation", q, from_date, to_date, params)
	rows = frappe.db.sql(f"""  # nosemgrep: frappe-sql-format-injection -- values are parameterized; interpolated text is a constant from this module, not user input
		SELECT name, creation, user, full_name, operation, status
		FROM `tabActivity Log`
		WHERE {" AND ".join(conds)}
		ORDER BY creation DESC
		LIMIT %(limit)s OFFSET %(start)s
	""", params, as_dict=True)
	return [{
		"name": r.name, "creation": str(r.creation), "user": r.user,
		"full_name": r.full_name or r.user, "operation": r.operation,
		"status": r.status or "Success",
	} for r in rows]



@frappe.whitelist()
@require_perm("Agent Action Log", "view_sign_ins")
def sign_in_people(property: str) -> list[dict]:
	"""This property's staff, for the sign-ins person filter."""
	from kamra.authz import assert_property_access
	assert_property_access(property)
	return frappe.get_all(
		"User", filters={"name": ("in", _property_staff(property) or [""])},
		fields=["name as user", "full_name"], order_by="full_name asc",
		ignore_permissions=True)


# --------------------------------------------------------------- engines (#555)

_DECISION_FIELDS = ("name", "creation", "property", "engine", "subject", "status", "mode",
                    "risk", "confidence", "reason", "source_rows", "inputs", "recommendation",
                    "outcome", "reverse_payload", "action_log", "decided_by", "decided_at")
_JSON_FIELDS = ("source_rows", "inputs", "recommendation", "outcome")
# people who decide; an AI's own identity never approves its engines' work
_HUMAN_ROLES = {"Hotel Admin", "Front Desk", "Revenue Manager", "Finance", "System Manager"}


def _decision_row(row: dict) -> dict:
	from kamra.engines import ENGINES

	out = {k: row.get(k) for k in _DECISION_FIELDS if k != "reverse_payload"}
	for k in _JSON_FIELDS:
		try:
			out[k] = json.loads(row.get(k) or "null")
		except ValueError:
			out[k] = None
	engine = ENGINES.get(row.get("engine"))
	out["engine_label"] = engine.label if engine else row.get("engine")
	out["reversible"] = bool(engine and engine.reverse and row.get("reverse_payload")
	                         and row.get("status") in ("Executed", "Approved"))
	return out


def _refuse_agent_identity() -> None:
	from kamra.install import AGENT_EMAIL

	roles = set(frappe.get_roles())
	if frappe.session.user == AGENT_EMAIL or ("Kamra Agent" in roles and not roles & _HUMAN_ROLES):
		frappe.throw(_("A person decides on an engine's recommendation, not an AI agent."),
		             frappe.PermissionError)


def _refuse_money_without_rates(decision: str) -> None:
	"""Approving or undoing a price is setting a rate: checked here, so a
	refusal leaves the decision as it was instead of marking it Failed."""
	from kamra.rates import _can_set_rates

	if frappe.db.get_value("Agent Decision", decision, "risk") == "money" and not _can_set_rates():
		frappe.throw(_("Only someone who may set rates decides on a price."), frappe.PermissionError)


@frappe.whitelist()
@require_perm("Agent Decision", "view_decisions")
def engine_settings(property: str) -> dict:
	"""Every built-in engine with its mode and threshold at this property."""
	from kamra.engines import ENGINES, MONEY_FLOOR, act_floor, engine_config

	engines = []
	for engine in ENGINES.values():
		cfg = engine_config(property, engine.id)
		engines.append({"id": engine.id, "label": engine.label, "risk": engine.risk,
		                "description": engine.description, "reversible": bool(engine.reverse),
		                **cfg, "acts_from": act_floor(engine, cfg["threshold"])})
	return {"engines": engines, "money_floor": MONEY_FLOOR,
	        "can_configure": bool(frappe.has_permission("Agent Decision", "configure_engines",
	                                                    ignore_share_permissions=True))}


@frappe.whitelist(methods=["POST"])
@require_perm("Agent Decision", "configure_engines")
def set_engine_mode(property: str, engine: str, mode: str, threshold: float | None = None) -> dict:
	"""Set one engine's mode (off, manual, suggest or autopilot) and its
	confidence threshold (0 to 1) for suggest mode."""
	from kamra.engines import set_engine_config

	return set_engine_config(property, engine, mode, threshold)


@frappe.whitelist()
@require_perm("Agent Decision", "view_decisions")
def decisions(property: str, status: str | None = "Pending", engine: str | None = None,
              limit: int = 50, start: int = 0) -> list[dict]:
	"""The engines' decisions at a property, newest first: by default those
	waiting for a person. status "All" (or empty) lists every status."""
	filters = {"property": property}
	if status and status != "All":
		filters["status"] = status
	if engine:
		filters["engine"] = engine
	rows = frappe.get_all("Agent Decision", filters=filters, fields=list(_DECISION_FIELDS),
	                      order_by="creation desc", limit_start=cint(start),
	                      limit_page_length=min(cint(limit) or 50, 200))
	return [_decision_row(r) for r in rows]


@frappe.whitelist()
@require_perm("Agent Decision", "view_decisions")
def decision_detail(decision: str) -> dict:
	"""One decision: inputs, the action, the reason, the rows it read, and
	what became of it."""
	row = frappe.db.get_value("Agent Decision", decision, list(_DECISION_FIELDS), as_dict=True)
	if not row:
		frappe.throw(_("Decision {0} not found").format(decision), frappe.DoesNotExistError)
	return _decision_row(row)


@frappe.whitelist(methods=["POST"])
@require_perm("Agent Decision", "decide")
def run_engines(property: str, engine: str | None = None) -> dict:
	"""Ask the engines that are not off for their recommendations now, and
	let each act as far as its mode allows."""
	from kamra.engines import ENGINES, engine_config, get_engine, run_engine

	_refuse_agent_identity()
	ids = [get_engine(engine).id] if engine else list(ENGINES)
	return {i: run_engine(property, i) for i in ids if engine_config(property, i)["mode"] != "off"}


@frappe.whitelist(methods=["POST"])
@require_perm("Agent Decision", "decide")
def decide(decision: str, approve: int = 1, note: str = "") -> dict:
	"""Approve (carry it out now, under your own rights) or reject
	(approve=0) a pending recommendation."""
	from kamra import engines

	_refuse_agent_identity()
	if cint(approve):
		_refuse_money_without_rates(decision)
		engines.execute(decision, approver=frappe.session.user)
	else:
		engines.reject(decision, note)
	return decision_detail(decision)


@frappe.whitelist(methods=["POST"])
@require_perm("Agent Decision", "decide")
def reverse_decision(decision: str) -> dict:
	"""Undo a carried-out decision, where its action allows it (a night's
	price, put back while nobody has changed it since)."""
	from kamra import engines

	_refuse_agent_identity()
	_refuse_money_without_rates(decision)
	engines.reverse(decision)
	return decision_detail(decision)
