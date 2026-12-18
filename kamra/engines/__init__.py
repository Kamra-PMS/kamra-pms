"""Built-in engines that recommend, and may act, on their own (#555).

Each engine (kamra.engines.builtin) is deterministic: no model, no price of
its own. A property sets each one to a mode:

  off        it does not run (the default)
  manual     it recommends; a person approves or rejects
  suggest    it acts when its confidence reaches the property's threshold
  autopilot  it acts, and every action is logged

Two rules hold whatever the mode (may_act): an engine that moves money never
acts below MONEY_FLOOR, and an engine that reaches a guest never acts alone.

Every recommendation is an Agent Decision (inputs, the action, the reason,
the rows it read) with a Pending row in the Agent Action Log next to it. Its
action runs through the function staff call for the same change: as the
governed agent user when the engine acts, as the person when they approve.
A guardrail, a role or a check that refuses it marks the decision Failed
and leaves everything else as it was."""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import add_to_date, flt, now_datetime, strip_html

from kamra.engines.base import MODES, Engine, Recommendation
from kamra.engines.builtin import ENGINES

KV_KEY = "agent_engines"  # Property Setting: {engine id: {mode, threshold}}
DEFAULT_THRESHOLD = 0.8
MONEY_FLOOR = 0.9  # a money engine never acts below this, whatever the threshold
DOCTYPE = "Agent Decision"


def get_engine(engine_id: str) -> Engine:
	engine = ENGINES.get(engine_id)
	if not engine:
		frappe.throw(_("Unknown engine: {0}").format(engine_id))
	return engine


def _threshold(value) -> float:
	t = flt(value)
	if not 0 <= t <= 1:
		frappe.throw(_("The confidence threshold is a number from 0 to 1."))
	return round(t, 2)


def engine_config(property: str, engine_id: str) -> dict:
	"""{mode, threshold} of one engine at a property."""
	from kamra.settings import read_kv

	saved = (read_kv(property, KV_KEY, {}) or {}).get(engine_id) or {}
	return {
		"mode": saved.get("mode") if saved.get("mode") in MODES else "off",
		"threshold": _threshold(saved.get("threshold", DEFAULT_THRESHOLD)),
	}


def set_engine_config(property: str, engine_id: str, mode: str, threshold=None) -> dict:
	"""Store one engine's mode and threshold. The caller checks the role."""
	from kamra.savings import log_action
	from kamra.settings import clear_cache, read_kv, write_kv

	engine = get_engine(engine_id)
	if mode not in MODES:
		frappe.throw(_("Mode must be one of: {0}").format(", ".join(MODES)))
	current = engine_config(property, engine_id)
	cfg = {
		"mode": mode,
		"threshold": _threshold(current["threshold"] if threshold in (None, "") else threshold),
	}
	write_kv(property, KV_KEY, {**(read_kv(property, KV_KEY, {}) or {}), engine_id: cfg})
	clear_cache(property)
	log_action(
		"engine_mode_changed",
		"Property",
		property,
		property,
		rationale=f"{engine.label}: {current['mode']} → {mode}, threshold {cfg['threshold']:.2f}",
	)
	return cfg


def act_floor(engine: Engine, threshold: float) -> float:
	"""The confidence an engine needs in suggest mode."""
	return max(threshold, MONEY_FLOOR) if engine.risk == "money" else threshold


def may_act(engine: Engine, mode: str, threshold: float, confidence: float) -> bool:
	"""May the engine carry out this recommendation without a person?"""
	if engine.risk == "guest" or mode not in ("suggest", "autopilot"):
		return False
	if engine.risk == "money" and confidence < MONEY_FLOOR:
		return False
	return mode == "autopilot" or confidence >= threshold


# ------------------------------------------------------------------ running


# a recommendation whose last record ended so is recorded again when it comes back
RETRY_STATUSES = ("Failed", "Superseded")
# but a failed one only after this long: the hourly run would otherwise add the
# same Failed row every hour
FAILED_RETRY_HOURS = 24


def paused(property: str) -> bool:
	"""The property's kill switch (Settings, Property, Built-in engines)."""
	from kamra.settings import get_setting

	return bool(get_setting(property, "agent_engines_paused"))


def _key(engine: Engine, rec: Recommendation) -> str:
	"""The same recommendation is recorded once while it stands: a rejected
	one does not come back, a superseded one may, a failed one may after
	FAILED_RETRY_HOURS, and a changed one (another room, another price) is a
	new decision."""
	digest = hashlib.sha256(json.dumps(rec.action, sort_keys=True, default=str).encode()).hexdigest()
	return f"{engine.id}:{rec.subject[:100]}:{digest[:12]}"


def _on_record(key: str) -> bool:
	"""True while this recommendation must not be recorded again: it stands,
	or it failed less than FAILED_RETRY_HOURS ago."""
	if frappe.db.exists(DOCTYPE, {"subject_key": key, "status": ("not in", RETRY_STATUSES)}):
		return True
	since = add_to_date(now_datetime(), hours=-FAILED_RETRY_HOURS)
	return bool(
		frappe.db.exists(DOCTYPE, {"subject_key": key, "status": "Failed", "decided_at": (">", since)})
	)


def _record(property: str, engine: Engine, cfg: dict, rec: Recommendation, key: str) -> str:
	from kamra.savings import log_action

	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"property": property,
			"engine": engine.id,
			"subject": rec.subject[:140],
			"subject_key": key,
			"status": "Pending",
			"mode": cfg["mode"],
			"risk": engine.risk,
			"confidence": rec.confidence,
			"reason": rec.reason,
			"source_rows": json.dumps(rec.source_rows),
			"inputs": json.dumps(rec.inputs, default=str, sort_keys=True),
			"recommendation": json.dumps(rec.action, default=str, sort_keys=True),
		}
	).insert(ignore_permissions=True)
	log = log_action(
		f"engine_{engine.id}",
		DOCTYPE,
		doc.name,
		property,
		rationale=rec.reason,
		agent_name=engine.label,
		autonomy="Suggest",
		channel="API",
		approval_status="Pending",
		after_snapshot=rec.action,
	)
	doc.db_set("action_log", log)
	return doc.name


def _supersede(property: str, engine: Engine, fresh: set[str]) -> None:
	"""Pending recommendations the engine no longer makes (the stay got a room
	by hand, the night passed, the price moved) are closed."""
	from kamra.savings import mark_rejected

	for row in frappe.get_all(
		DOCTYPE,
		fields=["name", "action_log"],
		filters={
			"property": property,
			"engine": engine.id,
			"status": "Pending",
			"subject_key": ("not in", sorted(fresh) or [""]),
		},
	):
		frappe.db.set_value(DOCTYPE, row.name, {"status": "Superseded", "decided_at": now_datetime()})
		if row.action_log:
			mark_rejected(row.action_log, None, "Superseded: no longer recommended")


def run_engine(property: str, engine_id: str) -> dict:
	"""Record what one engine recommends now at a property, and carry out
	what its mode allows. Returns counts."""
	from kamra.authz import act_as
	from kamra.install import AGENT_EMAIL

	engine = get_engine(engine_id)
	cfg = engine_config(property, engine_id)
	counts = {"recommended": 0, "executed": 0, "failed": 0}
	if cfg["mode"] == "off" or paused(property):
		return counts
	with act_as(AGENT_EMAIL):
		recs = engine.recommend(property)
	fresh = set()
	for rec in recs:
		key = _key(engine, rec)
		fresh.add(key)
		if _on_record(key):
			continue
		# one recommendation that breaks must not roll back the others: an
		# action that committed (apply_allocation does) would be left Pending
		savepoint = "adr_" + frappe.generate_hash(length=8)
		frappe.db.savepoint(savepoint)
		try:
			name = _record(property, engine, cfg, rec, key)
			counts["recommended"] += 1
			if not rec.hold and may_act(engine, cfg["mode"], cfg["threshold"], rec.confidence):
				counts["executed" if execute(name) != "Failed" else "failed"] += 1
		except Exception:
			_rollback_to(savepoint)
			frappe.log_error(f"Engine {engine.id} failed on {rec.subject} at {property}", "Agent engines")
			counts["failed"] += 1
	_supersede(property, engine, fresh)
	return counts


def run_all() -> dict:
	"""Hourly: every engine that is not off, at every property."""
	out = {}
	for property in frappe.get_all("Property", filters={"disabled": 0}, pluck="name"):
		if paused(property):
			continue
		for engine_id in ENGINES:
			if engine_config(property, engine_id)["mode"] == "off":
				continue
			try:
				out[f"{property}:{engine_id}"] = run_engine(property, engine_id)
			except Exception:
				frappe.db.rollback()
				frappe.log_error(f"Engine {engine_id} failed at {property}", "Agent engines")
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduler job: each property and engine stands on its own
	return out


# --------------------------------------------------------------- deciding


def _pending(name: str):
	doc = frappe.get_doc(DOCTYPE, name, for_update=True)
	if doc.status != "Pending":
		frappe.throw(_("This recommendation is {0}, not waiting for a decision.").format(_(doc.status)))
	return doc


def _rollback_to(savepoint: str) -> None:
	try:
		frappe.db.rollback(save_point=savepoint)
	except Exception:
		# the staff function committed (apply_allocation does) and with it
		# dropped the savepoint: what it wrote stands, as it would for staff
		frappe.logger("kamra.engines").info(f"savepoint {savepoint} gone: the action had committed")


def execute(name: str, approver: str | None = None) -> str:
	"""Carry out a Pending decision: as the governed agent user (approver
	None, the engine acting on its own) or as the approving person. Returns
	the new status: Executed, Approved or Failed."""
	from kamra.authz import act_as
	from kamra.install import AGENT_EMAIL
	from kamra.savings import mark_approved, mark_rejected

	doc = _pending(name)
	engine = get_engine(doc.engine)
	if approver is None and engine.risk == "guest":
		frappe.throw(_("A message to a guest waits for a person to approve it."))
	action = json.loads(doc.recommendation)
	savepoint = "adc_" + frappe.generate_hash(length=8)
	frappe.db.savepoint(savepoint)
	try:
		if approver:
			result = engine.apply(doc.property, action)
		else:
			with act_as(AGENT_EMAIL):
				result = engine.apply(doc.property, action)
	except Exception as exc:
		_rollback_to(savepoint)
		frappe.clear_messages()
		error = (strip_html(str(exc)) or type(exc).__name__)[:1000]
		doc.update(
			{
				"status": "Failed",
				"decided_by": approver,
				"decided_at": now_datetime(),
				"outcome": json.dumps({"error": error}),
			}
		)
		doc.save(ignore_permissions=True)
		if doc.action_log:
			mark_rejected(doc.action_log, approver, f"Failed: {error}")
		return "Failed"
	status = "Approved" if approver else "Executed"
	doc.update(
		{
			"status": status,
			"decided_by": approver,
			"decided_at": now_datetime(),
			"outcome": json.dumps(result.get("outcome"), default=str),
			"reverse_payload": json.dumps(result["reverse"], default=str) if result.get("reverse") else None,
		}
	)
	doc.save(ignore_permissions=True)
	if doc.action_log:
		if approver:
			mark_approved(doc.action_log, approver)
		else:
			frappe.db.set_value(
				"Agent Action Log",
				doc.action_log,
				{"approval_status": "Executed", "autonomy": "Full", "executed_at": now_datetime()},
			)
	return status


def reject(name: str, note: str = "") -> None:
	from kamra.savings import mark_rejected

	doc = _pending(name)
	doc.update(
		{
			"status": "Rejected",
			"decided_by": frappe.session.user,
			"decided_at": now_datetime(),
			"outcome": json.dumps({"note": note}) if note else None,
		}
	)
	doc.save(ignore_permissions=True)
	if doc.action_log:
		mark_rejected(doc.action_log, frappe.session.user, note)


def reverse(name: str) -> dict:
	"""Undo a carried-out decision through the staff function, as the
	person asking: their rights and the guardrails apply again."""
	from kamra.savings import log_action

	doc = frappe.get_doc(DOCTYPE, name, for_update=True)
	engine = get_engine(doc.engine)
	if doc.status not in ("Executed", "Approved") or not doc.reverse_payload or not engine.reverse:
		frappe.throw(_("This decision cannot be reverted."))
	result = engine.reverse(doc.property, json.loads(doc.reverse_payload))
	outcome = json.loads(doc.outcome or "null")
	# decided_by stays the person (or nobody, for the engine) who let it run
	doc.update(
		{
			"status": "Reverted",
			"outcome": json.dumps(
				{
					"done": outcome,
					"reverted": result,
					"reverted_by": frappe.session.user,
					"reverted_at": now_datetime(),
				},
				default=str,
			),
		}
	)
	doc.save(ignore_permissions=True)
	log_action(
		f"engine_{engine.id}_reverted", DOCTYPE, doc.name, doc.property, rationale=f"Reverted: {doc.reason}"
	)
	return result
