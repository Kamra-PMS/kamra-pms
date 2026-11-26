"""Pure rules for preparing Thai R.R.4 registers for a manager's manual upload.

This module makes no network requests and generates no official workbook. An
official template and matching versioned codebooks have not been verified, so
the production export gate deliberately stays closed. The lifecycle helpers
operate on snapshots, which also makes their behaviour testable without DOPA
or a database. Callers remain responsible for property-scoped authorization,
transactions, persistent revision checks, and protecting personal information.
"""

from __future__ import annotations

import copy
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

THAILAND_TIMEZONE = ZoneInfo("Asia/Bangkok")
OFFICIAL_EXPORT_ENABLED = False


class RR4PolicyError(ValueError):
	"""A safe error containing an internal code, never the supplied field value."""

	def __init__(self, code: str, message: str, *, field: str | None = None):
		super().__init__(message)
		self.code = code
		self.field = field


def export_gate() -> dict[str, Any]:
	"""There is intentionally no caller-controlled switch for official export."""
	return {
		"enabled": False,
		"code": "official_template_unverified",
		"message": "Official export is unavailable until the current DOPA template and codebooks are verified.",
		"reasons": [
			"The current official DOPA Excel template has not been verified.",
			"Matching versioned country, nationality and occupation codebooks have not been verified.",
		],
		"requirements": [
			"current_official_excel_template",
			"verified_template_version_and_checksum",
			"matching_official_country_nationality_and_occupation_codebooks",
			"reviewed_column_mapping_and_local_mock_validation",
		],
	}


def assert_official_export_available() -> None:
	# Do not derive this from settings, request parameters, or a manager's role.
	raise RR4PolicyError("official_template_unverified", export_gate()["message"])


def authorize_action(action: str, permissions: Iterable[str]) -> None:
	"""Check capabilities supplied by a trusted server adapter, never a client."""
	required = {
		"preview": "view", "prepare": "edit", "edit": "edit", "correct": "edit",
		"export": "manage", "confirm": "manage", "reject": "manage",
	}.get(action)
	if required is None or required not in set(permissions):
		raise RR4PolicyError("permission_denied", "This action is not permitted.")


def _day(value: str | date) -> date:
	try:
		if isinstance(value, datetime):
			raise ValueError
		if isinstance(value, date):
			return value
		if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
			raise ValueError
		return date.fromisoformat(value)
	except (TypeError, ValueError):
		raise RR4PolicyError("invalid_date", "A valid calendar date is required.") from None


def _instant(value: str | datetime, *, field: str = "check_in") -> datetime:
	try:
		parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
		if parsed.tzinfo is None or parsed.utcoffset() is None:
			raise ValueError
		return parsed.astimezone(THAILAND_TIMEZONE)
	except (AttributeError, TypeError, ValueError, OverflowError):
		raise RR4PolicyError("invalid_timestamp", "An actual timestamp with its timezone is required.", field=field) from None


def normalize_check_in_date(value: str | datetime) -> str:
	"""Use the real local arrival date, never a financial business date."""
	return _instant(value).date().isoformat()


_PERSON_TEXT_FIELDS = (
	"registration_id", "property", "reservation", "full_name", "identity_type",
	"identity_number", "nationality", "room", "current_address", "current_country",
	"occupation", "arrived_from", "arrived_from_country", "departing_to",
	"departing_to_country",
)
_EDITABLE_PERSON_FIELDS = frozenset(_PERSON_TEXT_FIELDS) - {"registration_id", "property", "reservation"}
_EDITABLE_PERSON_FIELDS |= {"check_in"}
_ACCEPTED = frozenset({"accepted", "manager_confirmed_accepted"})
_KNOWN_ROW_STATUSES = frozenset({"draft", "correction_draft", "exported", "rejected"}) | _ACCEPTED


def _status(value: Any) -> str:
	return re.sub(r"[\s-]+", "_", str(value or "").strip().lower())


def _issue(field: str, code: str, message: str) -> dict[str, str]:
	return {"field": field, "code": code, "message": message}


def _valid_revision(value: Any) -> bool:
	return isinstance(value, int) and not isinstance(value, bool) and value > 0


def validate_person(person: Mapping[str, Any]) -> list[dict[str, str]]:
	"""Validate the confirmed field checklist without inventing workbook codes.

	This is preparation readiness, not proof of identity or a current DOPA schema.
	No birth date is synthesized from age, no country/occupation is defaulted, and
	no national identity or passport number is exposed in validation messages.
	"""
	issues = []
	for field in _PERSON_TEXT_FIELDS:
		value = person.get(field)
		if not isinstance(value, str) or not value.strip():
			issues.append(_issue(field, "required", "This information is required."))
		elif any(ord(character) < 32 for character in value):
			issues.append(_issue(field, "invalid_control_character", "Remove unsupported control characters."))
		elif field not in {"registration_id", "property", "reservation"} and value.lstrip().startswith(("=", "+", "-", "@")):
			issues.append(_issue(field, "unsafe_spreadsheet_text", "Review text that a spreadsheet could interpret as a formula."))
	if not _valid_revision(person.get("revision")):
		issues.append(_issue("revision", "invalid_revision", "A valid record revision is required."))
	try:
		_instant(person.get("check_in"))
	except RR4PolicyError:
		issues.append(_issue("check_in", "invalid_timestamp", "Record the actual check-in time and timezone."))
	identity = person.get("identity_number")
	if isinstance(identity, str) and identity.strip():
		number = identity.strip()
		# Verify & Discard retains the last four characters. Those cannot be used
		# as an identifier; this is an app retention check, not a passport format.
		if len(number) <= 4 or re.search(r"[\*•●…]|[xX]{2,}", number):
			issues.append(_issue("identity_number", "identity_redacted_or_incomplete", "The full identity document number is unavailable."))
		kind = _status(person.get("identity_type"))
		if kind in {"thai_id", "thai_id_card", "thai_national_id", "thai_national_identity_card"} and not re.fullmatch(r"[0-9]{13}", number):
			issues.append(_issue("identity_number", "thai_identity_length", "A Thai national identity number must contain 13 digits."))
	return issues


def _ledger_rows(ledger: Iterable[Mapping[str, Any]] | Mapping[str, Any]) -> list[dict[str, Any]]:
	if isinstance(ledger, Mapping):
		entries = []
		for registration_id, value in ledger.items():
			values = value if isinstance(value, list) else [value]
			for entry in values:
				if not isinstance(entry, Mapping):
					raise RR4PolicyError("invalid_ledger", "The register history could not be verified.")
				entries.append({"registration_id": registration_id, **entry})
	else:
		try:
			entries = list(ledger)
		except TypeError:
			raise RR4PolicyError("invalid_ledger", "The register history could not be verified.") from None
	for entry in entries:
		if not isinstance(entry, Mapping) or not isinstance(entry.get("registration_id"), str) or not entry["registration_id"].strip() or _status(entry.get("status")) not in _KNOWN_ROW_STATUSES:
			raise RR4PolicyError("invalid_ledger", "The register history could not be verified.")
		if not _valid_revision(entry.get("revision")):
			raise RR4PolicyError("invalid_ledger", "The register history could not be verified.")
	return [dict(entry) for entry in entries]


def prepare_preview(
	rows: Iterable[Mapping[str, Any]],
	property: str,
	start: str | date,
	end: str | date,
	ledger: Iterable[Mapping[str, Any]] | Mapping[str, Any] = (),
) -> dict[str, Any]:
	"""Prepare authorized real-person rows; never add people from booking counts.

	Rows with no usable check-in timestamp remain visible as incomplete instead of
	being silently omitted. The database adapter must enforce property access and
	pass only the actual registrants relevant to this preparation request.
	"""
	first, last = _day(start), _day(end)
	if first > last:
		raise RR4PolicyError("invalid_date_range", "The start date must not follow the end date.")
	if not isinstance(property, str) or not property.strip():
		raise RR4PolicyError("property_required", "Select a property.")
	try:
		sources = list(rows)
	except TypeError:
		raise RR4PolicyError("invalid_records", "The registration records could not be read.") from None
	if any(not isinstance(row, Mapping) or row.get("property") != property for row in sources):
		raise RR4PolicyError("property_scope", "The requested register contains an inaccessible property.")
	history = _ledger_rows(ledger)
	if any(entry.get("property", property) != property for entry in history):
		raise RR4PolicyError("property_scope", "The requested register contains an inaccessible property.")
	ids = [row.get("registration_id") for row in sources if isinstance(row.get("registration_id"), str)]
	duplicates = {value for value, count in Counter(ids).items() if value and count > 1}
	counts = dict.fromkeys(("total", "ready", "incomplete", "accepted", "awaiting_outcome", "duplicate", "rejected", "eligible"), 0)
	prepared = []
	for source in sources:
		try:
			local_date = _instant(source.get("check_in")).date()
		except RR4PolicyError:
			local_date = None
		if local_date is not None and not first <= local_date <= last:
			continue
		row = copy.deepcopy(dict(source))
		issues = validate_person(row)
		entries = [entry for entry in history if entry["registration_id"] == row.get("registration_id")]
		eligibility = "incomplete" if issues else "ready"
		if isinstance(row.get("registration_id"), str) and row["registration_id"] in duplicates:
			eligibility = "duplicate"
			issues.append(_issue("registration_id", "duplicate_registration", "Resolve the duplicate registration before preparing it."))
		if any(_status(entry["status"]) == "exported" for entry in entries):
			eligibility = "awaiting_outcome"
		if any(_status(entry["status"]) in _ACCEPTED for entry in entries):
			eligibility = "accepted"
		elif eligibility not in {"awaiting_outcome", "duplicate"}:
			rejected = [entry["revision"] for entry in entries if _status(entry["status"]) == "rejected"]
			if rejected:
				previous = max(rejected)
				if not _valid_revision(row.get("revision")) or row["revision"] <= previous or row.get("correction_of_revision") != previous:
					eligibility = "rejected"
					issues.append(_issue("revision", "correction_required", "Create an explicit correction linked to the rejected revision."))
		row.update({
			"local_date": local_date.isoformat() if local_date else None,
			"readiness": {"ready": not issues, "issues": issues},
			"eligibility": eligibility,
			"eligible": eligibility == "ready",
		})
		prepared.append(row)
		counts["total"] += 1
		counts[eligibility] += 1
		counts["eligible"] += int(row["eligible"])
	return {
		"property": property, "start_date": first.isoformat(), "end_date": last.isoformat(),
		"rows": prepared, "counts": counts, "export_gate": export_gate(),
	}


def _check_revision(record: Mapping[str, Any], expected_revision: int) -> None:
	if not _valid_revision(expected_revision) or not _valid_revision(record.get("revision")) or record["revision"] != expected_revision:
		raise RR4PolicyError("revision_conflict", "This record changed. Refresh it before continuing.")


def transition_rows(
	batch: Mapping[str, Any],
	outcomes: Iterable[Mapping[str, Any]],
	expected_revision: int,
	permissions: Iterable[str] = (),
) -> dict[str, Any]:
	"""Record a manager's reported outcomes, not an acknowledgement from DOPA.

	Only rows actually exported may receive a first outcome. Accepted and rejected
	snapshots are immutable. Repeating an already recorded identical outcome with
	the current revision is a no-op; a stale revision is always refused. Callers
	must lock and persist this operation atomically.
	"""
	authorize_action("confirm", permissions)
	_check_revision(batch, expected_revision)
	if _status(batch.get("status")) not in {"exported", "partially_confirmed", "manager_confirmed_accepted", "rejected"}:
		raise RR4PolicyError("batch_not_exported", "Only an exported batch can receive an upload outcome.")
	result = copy.deepcopy(dict(batch))
	rows = result.get("rows")
	if not isinstance(rows, list) or not rows:
		raise RR4PolicyError("invalid_batch", "The exported batch snapshot could not be verified.")
	by_id = {}
	for row in rows:
		if not isinstance(row, dict) or not isinstance(row.get("registration_id"), str) or not row["registration_id"].strip() or not _valid_revision(row.get("revision")):
			raise RR4PolicyError("invalid_batch", "The exported batch snapshot could not be verified.")
		if row["registration_id"] in by_id or _status(row.get("status")) not in {"exported", "rejected", *_ACCEPTED}:
			raise RR4PolicyError("invalid_batch", "The exported batch snapshot could not be verified.")
		by_id[row["registration_id"]] = row
	try:
		requested = list(outcomes)
	except TypeError:
		raise RR4PolicyError("invalid_outcome", "An upload outcome is invalid.") from None
	if not requested:
		raise RR4PolicyError("outcome_required", "Select the exported records and their outcomes.")
	seen = set()
	changed = False
	for outcome in requested:
		if not isinstance(outcome, Mapping):
			raise RR4PolicyError("invalid_outcome", "An upload outcome is invalid.")
		registration_id = outcome.get("registration_id")
		if not isinstance(registration_id, str) or registration_id not in by_id:
			raise RR4PolicyError("unknown_registration", "An outcome does not belong to this exported batch.")
		if registration_id in seen:
			raise RR4PolicyError("duplicate_outcome", "Record each upload outcome only once.")
		seen.add(registration_id)
		status = _status(outcome.get("status"))
		if status in _ACCEPTED:
			status = "manager_confirmed_accepted"
		if status not in {"manager_confirmed_accepted", "rejected"}:
			raise RR4PolicyError("invalid_outcome", "Select an accepted or rejected outcome.")
		reason = outcome.get("reason_code")
		if status == "rejected" and (not isinstance(reason, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", reason)):
			raise RR4PolicyError("rejection_reason_required", "Select an internal reason code for the rejection.")
		row = by_id[registration_id]
		previous = _status(row["status"])
		if previous in _ACCEPTED:
			previous = "manager_confirmed_accepted"
		if previous != "exported":
			if previous != status or (status == "rejected" and row.get("reason_code") != reason):
				raise RR4PolicyError("outcome_immutable", "A recorded upload outcome cannot be changed.")
			continue
		row["status"] = status
		if status == "rejected":
			row["reason_code"] = reason
		changed = True
	if not changed:
		return result
	states = {_status(row["status"]) for row in rows}
	if states <= _ACCEPTED:
		result["status"] = "manager_confirmed_accepted"
	elif states == {"rejected"}:
		result["status"] = "rejected"
	else:
		result["status"] = "partially_confirmed"
	result["revision"] = batch["revision"] + 1
	return result


def correction_revision(
	row: Mapping[str, Any],
	changes: Mapping[str, Any],
	expected_revision: int,
) -> dict[str, Any]:
	"""Create a linked correction of a rejection without rewriting its snapshot."""
	_check_revision(row, expected_revision)
	if _status(row.get("status")) != "rejected":
		raise RR4PolicyError("correction_requires_rejection", "Only a rejected record can create a correction.")
	if not isinstance(changes, Mapping) or not changes or set(changes) - _EDITABLE_PERSON_FIELDS:
		raise RR4PolicyError("invalid_correction", "Only registration details can be corrected.")
	if all(row.get(key) == value for key, value in changes.items()):
		raise RR4PolicyError("correction_unchanged", "Change the rejected details before creating a correction.")
	result = copy.deepcopy(dict(row))
	result.update(copy.deepcopy(dict(changes)))
	result.update({
		"revision": row["revision"] + 1,
		"status": "correction_draft",
		"correction_of_revision": row["revision"],
	})
	result.pop("reason_code", None)
	for field in ("readiness", "eligible", "eligibility", "local_date"):
		result.pop(field, None)
	return result


def cadence(
	check_in: str | datetime,
	now: str | datetime,
	*,
	rr3_recorded_at: str | datetime | None = None,
	rr4_completed_at: str | datetime | None = None,
	registrar_due_at: str | datetime | None = None,
) -> dict[str, Any]:
	"""Keep recording reminders distinct from delivery to the hotel registrar.

	Hotel Act sections 35 and 36 distinguish immediate R.R.3 recording, R.R.4
	completion within 24 hours, and weekly delivery of daily registers. A registrar
	may notify a specific delivery period. No weekday, rolling seven-day deadline,
	or automatic submission is invented here.
	"""
	arrival, current = _instant(check_in), _instant(now, field="now")
	completion_due = arrival + timedelta(hours=24)
	rr3_recorded = _instant(rr3_recorded_at, field="rr3_recorded_at") if rr3_recorded_at else None
	rr4_completed = _instant(rr4_completed_at, field="rr4_completed_at") if rr4_completed_at else None
	if rr3_recorded and rr3_recorded < arrival:
		raise RR4PolicyError("invalid_recording_timestamp", "A recording timestamp cannot precede actual check-in.")
	if rr4_completed and rr4_completed < arrival:
		raise RR4PolicyError("invalid_recording_timestamp", "A recording timestamp cannot precede actual check-in.")
	if (rr3_recorded and rr3_recorded > current) or (rr4_completed and rr4_completed > current):
		raise RR4PolicyError("invalid_recording_timestamp", "A recording timestamp cannot be in the future.")
	if rr4_completed:
		recording_state = "completed_on_time" if rr4_completed <= completion_due else "completed_late"
	else:
		recording_state = "overdue" if current > completion_due else "pending"
	delivery_due = _instant(registrar_due_at, field="registrar_due_at") if registrar_due_at else None
	return {
		"local_check_in_date": arrival.date().isoformat(),
		"rr3": {"required_at": arrival.isoformat(), "basis": "immediately_at_check_in", "recorded": rr3_recorded is not None},
		"rr4_recording": {"due_at": completion_due.isoformat(), "basis": "within_24_hours_of_registration", "state": recording_state},
		"delivery": {
			"basis": "registrar_specific" if delivery_due else "weekly_or_registrar_specific",
			"due_at": delivery_due.isoformat() if delivery_due else None,
			"state": ("overdue" if current > delivery_due else "scheduled") if delivery_due else "period_not_configured",
		},
	}
