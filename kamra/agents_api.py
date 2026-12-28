"""The activity ledger API - every action anyone took, human or AI - and the
built-in engines' decisions (kamra.engines, #555).

The ledger is the shared audit log (Agent Action Log) that records human
actions and any connected AI's actions alike. An engine's recommendation is
an Agent Decision linked to its ledger row; people review them here."""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import cint

from kamra.authz import require_perm


@frappe.whitelist()
@require_perm("Agent Action Log", "view_activity")
def activity_feed(property: str | None = None, actor_kind: str | None = None,
                  action_type: str | None = None, limit: int = 50,
                  start: int = 0) -> list[dict]:
	"""The one ledger: every action anyone took - human or AI - newest first.
	actor_kind filters to "human" or "agent". A row of the whole chain (a guest
	profile, say) has no property: who may see every property sees it under
	each of them."""
	conds, params = [], {"limit": min(int(limit), 200), "start": int(start)}
	from kamra.authz import restricted_properties
	allowed = restricted_properties()
	if property:
		conds.append("property = %(property)s" if allowed is not None
		             else "(property = %(property)s OR COALESCE(property, '') = '')")
		params["property"] = property
	elif allowed is not None:
		conds.append("property IN %(allowed)s")
		params["allowed"] = tuple(sorted(allowed)) or ("",)
	if actor_kind == "agent":
		conds.append("COALESCE(agent_name, '') != ''")
	elif actor_kind == "human":
		conds.append("COALESCE(agent_name, '') = ''")
	if action_type:
		conds.append("action_type = %(action_type)s")
		params["action_type"] = action_type
	where = ("WHERE " + " AND ".join(conds)) if conds else ""
	return frappe.db.sql(f"""  # nosemgrep: frappe-sql-format-injection -- values are parameterized; interpolated text is a constant or whitelisted identifier, not user input
		SELECT name, creation, actor, agent_name, action_type, action_channel,
		       approval_status, autonomy, approver, reference_doctype,
		       reference_name, rationale, minutes_saved, executed_at
		FROM `tabAgent Action Log`
		{where}
		ORDER BY creation DESC
		LIMIT %(limit)s OFFSET %(start)s
	""", params, as_dict=True)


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
			return frappe.parse_json(v)
		except Exception:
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
                   user: str | None = None) -> list[dict]:
	"""Who signed in to and out of Kamra, newest first: Frappe's own Login /
	Logout records (Activity Log), limited to this property's staff. Only
	what Frappe already stores is shown - who, when, in or out, and whether
	the attempt worked. IP addresses are left out."""
	from kamra.authz import assert_property_access
	assert_property_access(property)
	staff = _property_staff(property)
	if user:
		staff = [u for u in staff if u == user]
	if not staff:
		return []
	rows = frappe.get_all(
		"Activity Log",
		filters={"operation": ("in", ("Login", "Logout")), "user": ("in", staff)},
		fields=["name", "creation", "user", "full_name", "operation", "status"],
		order_by="creation desc",
		limit_start=int(start), limit_page_length=min(int(limit), 200),
		ignore_permissions=True,
	)
	return [{
		"name": r.name, "creation": str(r.creation), "user": r.user,
		"full_name": r.full_name or r.user, "operation": r.operation,
		"status": r.status or "Success",
	} for r in rows]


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
