"""Property-scoped apartment operations with office approval and inspection.

Urgency changes queue order only. These records never approve expenditure,
create accounts payable, pay anyone or send notifications. Tenant/public
intake remains closed until a verified lease identity mapping exists.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar

import frappe
from frappe import _
from frappe.utils import now_datetime

from kamra.authz import require_perm
from kamra.apartment_access import assert_property_access, can_approve, permitted_properties


DOCTYPE = "Apartment Work Order"
STATUSES = ("PendingApproval", "Approved", "Assigned", "InProgress", "ReadyForInspection", "Closed", "Rejected")
KINDS = ("issue", "cleaning")
PRIORITIES = ("normal", "high", "urgent")
_CONTEXT = ContextVar("kamra_apartment_work_order", default=None)
_FIELDS = ["name", "lease", "property", "room", "kind", "title", "description", "priority", "status",
	"requested_by", "requested_at", "approved_by", "approved_at", "approval_reason", "assigned_to",
	"assigned_by", "assigned_at", "work_note", "evidence", "inspected_by", "inspected_at", "inspection_note",
	"expense_request_reference", "history", "idempotency_key", "request_hash"]
_IDENTITY = ("lease", "property", "room", "kind", "title", "description", "priority", "requested_by",
	"requested_at", "idempotency_key", "request_hash")


def _text(value, label, limit=1000, *, required=True):
	if value is None and not required:
		return ""
	if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
		frappe.throw(_("{0} is required and must be at most {1} characters.").format(label, limit))
	return value.strip()


def _digest(value):
	return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str,
		ensure_ascii=True).encode()).hexdigest()


def _staff(user=None):
	user = user or frappe.session.user
	row = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
	if (not user or user == "Guest" or not row or not row.enabled or row.user_type != "System User"
			or "Kamra Agent" in frappe.get_roles(user)):
		frappe.throw(_("An enabled staff account is required. Tenant portal intake is not enabled."), frappe.PermissionError)
	return user


def _is_ops(property, user=None):
	user = _staff(user)
	return can_approve("operations", property, user)


def can_approve_finance(property, user=None):
	"""A role matrix only; this module has no financial approval endpoint."""
	user = _staff(user)
	return can_approve("finance", property, user)


def _require_ops(property):
	assert_property_access(property)
	if not _is_ops(property):
		frappe.throw(_("Front Desk, Hotel Admin or Finance must approve apartment operations."), frappe.PermissionError)


def _lease(lease, *, lock=False):
	from kamra.apartment import _locked_lease
	if lock:
		return _locked_lease(lease)
	doc = frappe.get_doc("Apartment Lease", lease)
	assert_property_access(doc.property)
	return doc


def _locked_order(order):
	property = frappe.db.get_value(DOCTYPE, order, "property")
	if not property:
		frappe.throw(_("Apartment work order not found."), frappe.DoesNotExistError)
	assert_property_access(property)
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
	lock_property_for_inventory(property)
	doc = frappe.get_doc(DOCTYPE, order, for_update=True)
	lease = _lease(doc.lease, lock=True)
	if doc.property != property or lease.property != property:
		frappe.throw(_("Work order and lease property must match."), frappe.PermissionError)
	from kamra.apartment import _room
	_room(property, doc.room, for_update=True)
	return doc, lease


def _eligible_assignee(property, user, kind):
	_staff(user)
	if property not in permitted_properties(user):
		frappe.throw(_("The assignee cannot work at this property."), frappe.PermissionError)
	if kind == "cleaning":
		qualified = frappe.has_permission("Housekeeping Task", "do_housekeeping", user=user, ignore_share_permissions=True)
	else:
		qualified = frappe.has_permission("Service Ticket", "work_requests", user=user, ignore_share_permissions=True)
	if not qualified:
		frappe.throw(_("Select active service staff or housekeeping staff qualified for this work."), frappe.PermissionError)
	return user


def _assignees(property):
	rows = frappe.get_all("User", filters={"enabled": 1, "user_type": "System User"},
		fields=["name", "full_name"], order_by="full_name asc", limit_page_length=500)
	result = []
	for row in rows:
		kinds = []
		for kind in KINDS:
			try:
				_eligible_assignee(property, row.name, kind)
			except frappe.PermissionError:
				continue
			kinds.append(kind)
		if kinds:
			result.append({"name": row.name, "full_name": row.full_name or row.name, "kinds": kinds})
	return result


def _orders(lease, *, current=False):
	filters = {"lease": lease.name, "property": lease.property}
	if current:
		return frappe.db.get_values(DOCTYPE, filters, _FIELDS, as_dict=True,
			order_by="creation asc, name asc", for_update=True)
	return frappe.get_all(DOCTYPE, filters=filters, fields=_FIELDS, order_by="creation asc, name asc")


def _history(doc):
	value = doc.get("history") or "[]"
	rows = json.loads(value) if isinstance(value, str) else value
	if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
		frappe.throw(_("Work order history is invalid."))
	return rows


def _event(doc, action, note="", **values):
	rows = _history(doc)
	rows.append({"action": action, "by": frappe.session.user, "at": str(now_datetime()),
		"status": doc.status, "note": note, **values})
	doc.history = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _snapshot(doc):
	return {field: str(doc.get(field) or "") for field in _FIELDS if field != "name"}


@contextmanager
def _managed(doc):
	token = _CONTEXT.set(_snapshot(doc))
	try:
		yield
	finally:
		_CONTEXT.reset(token)


def _save(doc, *, insert=False):
	with _managed(doc):
		if insert:
			doc.insert(ignore_permissions=True)
		else:
			doc.save(ignore_permissions=True)


def _present_rows(rows, property, user, ops):
	orders = []
	from kamra.apartment import _room
	for source in rows:
		row = dict(source)
		if row["property"] != property:
			frappe.throw(_("Work order property does not match the requested queue."), frappe.PermissionError)
		if not ops and row["assigned_to"] != user and row["requested_by"] != user:
			continue
		row["room_number"] = _room(property, row["room"]).room_number
		row["history"] = _history(row)
		for key in ("requested_at", "approved_at", "assigned_at", "inspected_at"):
			row[key] = str(row[key]) if row.get(key) else None
		for key in ("idempotency_key", "request_hash"):
			row.pop(key, None)
		row["can_update"] = row.get("assigned_to") == user and row["status"] in ("Assigned", "InProgress")
		orders.append(row)
	priority = {"urgent": 0, "high": 1, "normal": 2}
	orders.sort(key=lambda row: (row["status"] in ("Closed", "Rejected"), priority[row["priority"]], row["requested_at"]))
	return orders


def _envelope(lease, *, current=False):
	user = _staff()
	assert_property_access(lease.property)
	ops = _is_ops(lease.property, user)
	rows = _orders(lease, current=current)
	orders = _present_rows(rows, lease.property, user, ops)
	problem = _handover_problem(lease, rows) if ops else ""
	return {"lease": lease.name, "orders": orders,
		"capabilities": {"can_request": ops and lease.status != "Closed", "can_approve_ops": ops, "can_approve_finance": can_approve_finance(lease.property, user),
			"can_assign": ops, "can_inspect": ops},
		"assignees": _assignees(lease.property) if ops else [],
		"handover_blocked": bool(problem), "handover_message": problem}


@frappe.whitelist()
@require_perm(DOCTYPE, "read", scope={"lease": "Apartment Lease"})
def list_orders(lease: str):
	return _envelope(_lease(lease))


@frappe.whitelist()
@require_perm(DOCTYPE, "read")
def list_my_orders(property: str):
	"""Worker queue: no Apartment Lease read permission or financial data."""
	user = _staff()
	assert_property_access(property)
	ops = _is_ops(property, user)
	filters = {"property": property}
	options = {} if ops else {"or_filters": [["assigned_to", "=", user], ["requested_by", "=", user]]}
	rows = frappe.get_all(DOCTYPE, filters=filters, fields=_FIELDS,
		order_by="creation asc, name asc", **options)
	return {"property": property, "orders": _present_rows(rows, property, user, ops),
		"capabilities": {"can_request": False, "can_approve_ops": ops,
			"can_approve_finance": can_approve_finance(property, user), "can_assign": ops, "can_inspect": ops},
		"assignees": _assignees(property) if ops else [], "handover_blocked": False, "handover_message": ""}


def work_order_query_conditions(user=None, doctype=None):
	"""Protect generic Desk/REST lists as well as our explicit service reads."""
	user = user or frappe.session.user
	allowed = permitted_properties(user)
	if not allowed:
		return "1=0"
	try:
		_staff(user)
	except frappe.PermissionError:
		return "1=0"
	props = ", ".join(frappe.db.escape(value) for value in sorted(allowed))
	condition = f"`tabApartment Work Order`.`property` IN ({props})"
	if not any(can_approve("operations", property, user) for property in allowed):
		who = frappe.db.escape(user)
		condition += f" AND (`tabApartment Work Order`.`assigned_to` = {who} OR `tabApartment Work Order`.`requested_by` = {who})"
	return condition


def work_order_has_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	property = doc.get("property")
	if property not in permitted_properties(user):
		return False
	try:
		_staff(user)
	except frappe.PermissionError:
		return False
	return can_approve("operations", property, user) or user in (doc.get("assigned_to"), doc.get("requested_by"))


@frappe.whitelist(methods=["POST"])
@require_perm(DOCTYPE, "write", scope={"lease": "Apartment Lease"})
def create_order(lease: str, kind: str, title: str, description: str, priority="normal", idempotency_key=None):
	_require_ops(_lease(lease).property)
	if kind not in KINDS or priority not in PRIORITIES:
		frappe.throw(_("Select issue or cleaning and a valid priority."))
	key = _text(idempotency_key, _("Request key"), 128)
	if len(key) < 8:
		frappe.throw(_("Request key must contain at least eight characters."))
	values = {"kind": kind, "title": _text(title, _("Title"), 140),
		"description": _text(description, _("Description"), 2000), "priority": priority}
	from kamra.apartment import _atomic, _room
	with _atomic():
		doc = _lease(lease, lock=True)
		if doc.status == "Closed":
			frappe.throw(_("This lease has completed handover. Use the property's room work queue."))
		key = _digest([doc.name, key])
		request_hash = _digest([doc.name, values])
		prior = next((row for row in _orders(doc, current=True) if row.idempotency_key == key), None)
		if prior:
			if prior.request_hash != request_hash:
				frappe.throw(_("This request key already belongs to a different work request."))
			return _envelope(doc, current=True)
		_room(doc.property, doc.room, for_update=True)
		order = frappe.get_doc({"doctype": DOCTYPE, **values, "lease": doc.name,
			"property": doc.property, "room": doc.room, "status": "PendingApproval",
			"requested_by": frappe.session.user, "requested_at": now_datetime(),
			"idempotency_key": key, "request_hash": request_hash, "history": "[]"})
		_event(order, "request", values["description"])
		_save(order, insert=True)
		return _envelope(doc, current=True)


@frappe.whitelist(methods=["POST"])
@require_perm(DOCTYPE, "write", scope={"order": DOCTYPE})
def approve_order(order: str, decision: str, reason: str, expense_request_reference=""):
	reason = _text(reason, _("Approval reason"), 1000)
	reference = _text(expense_request_reference, _("External expense request reference"), 140, required=False)
	if decision not in ("approve", "reject"):
		frappe.throw(_("Choose approve or reject."))
	from kamra.apartment import _atomic
	with _atomic():
		doc, lease = _locked_order(order)
		_require_ops(doc.property)
		target = "Approved" if decision == "approve" else "Rejected"
		if doc.status == target and doc.approval_reason == reason and (doc.expense_request_reference or "") == reference:
			return _envelope(lease, current=True)
		if doc.status != "PendingApproval":
			frappe.throw(_("Only a pending request can be approved or rejected."))
		doc.status, doc.approval_reason = target, reason
		doc.approved_by, doc.approved_at = frappe.session.user, now_datetime()
		doc.expense_request_reference = reference
		_event(doc, decision, reason, expense_request_reference=reference)
		_save(doc)
		return _envelope(lease, current=True)


@frappe.whitelist(methods=["POST"])
@require_perm(DOCTYPE, "write", scope={"order": DOCTYPE})
def assign_order(order: str, assignee: str):
	from kamra.apartment import _atomic
	with _atomic():
		doc, lease = _locked_order(order)
		_require_ops(doc.property)
		_eligible_assignee(doc.property, assignee, doc.kind)
		if doc.status == "Assigned" and doc.assigned_to == assignee:
			return _envelope(lease, current=True)
		if doc.status not in ("Approved", "Assigned", "InProgress"):
			frappe.throw(_("Office approval is required before staff assignment."))
		doc.status, doc.assigned_to = "Assigned", assignee
		doc.assigned_by, doc.assigned_at = frappe.session.user, now_datetime()
		doc.work_note, doc.evidence = "", ""
		_event(doc, "assign", assignee=assignee)
		_save(doc)
		return _envelope(lease, current=True)


@frappe.whitelist(methods=["POST"])
@require_perm(DOCTYPE, "write", scope={"order": DOCTYPE})
def update_order(order: str, status: str, note: str, evidence=""):
	user = _staff()
	note = _text(note, _("Work note"), 2000)
	evidence = _text(evidence, _("Evidence reference"), 1000, required=False)
	if status not in ("InProgress", "ReadyForInspection"):
		frappe.throw(_("Assigned staff may start work or submit it for inspection."))
	from kamra.apartment import _atomic
	with _atomic():
		doc, lease = _locked_order(order)
		if doc.assigned_to != user:
			frappe.throw(_("Only the assigned staff member may update this work order."), frappe.PermissionError)
		_eligible_assignee(doc.property, user, doc.kind)
		if doc.status == status and doc.work_note == note and (doc.evidence or "") == evidence:
			return _envelope(lease, current=True)
		if (status == "InProgress" and doc.status != "Assigned") or (status == "ReadyForInspection" and doc.status != "InProgress"):
			frappe.throw(_("Start assigned work before submitting it for inspection."))
		if status == "ReadyForInspection" and not evidence:
			frappe.throw(_("A completion evidence reference is required before inspection."))
		doc.status, doc.work_note, doc.evidence = status, note, evidence
		_event(doc, "work", note, evidence=evidence)
		_save(doc)
		return _envelope(lease, current=True)


@frappe.whitelist(methods=["POST"])
@require_perm(DOCTYPE, "write", scope={"order": DOCTYPE})
def inspect_order(order: str, decision: str, note: str):
	note = _text(note, _("Inspection note"), 2000)
	if decision not in ("close", "rework"):
		frappe.throw(_("Choose close or return for rework."))
	from kamra.apartment import _atomic
	with _atomic():
		doc, lease = _locked_order(order)
		_require_ops(doc.property)
		if doc.status == "Closed" and decision == "close" and doc.inspection_note == note:
			return _envelope(lease, current=True)
		last = _history(doc)[-1]
		if (doc.status == "Assigned" and decision == "rework" and last.get("action") == "inspect"
				and last.get("decision") == "rework" and doc.inspection_note == note):
			return _envelope(lease, current=True)
		if doc.status != "ReadyForInspection" or not doc.evidence:
			frappe.throw(_("Completed work with evidence must await staff inspection."))
		doc.status = "Closed" if decision == "close" else "Assigned"
		doc.inspected_by, doc.inspected_at, doc.inspection_note = frappe.session.user, now_datetime(), note
		_event(doc, "inspect", note, decision=decision, evidence=doc.evidence)
		if decision == "rework":
			doc.work_note, doc.evidence = "", ""
		_save(doc)
		return _envelope(lease, current=True)


def validate_order(doc):
	"""Managed transitions and append-only audit; generic REST writes fail closed."""
	if not _CONTEXT.get() or _CONTEXT.get() != _snapshot(doc):
		frappe.throw(_("Use the Apartment work queue to manage work orders."), frappe.PermissionError)
	_staff()
	assert_property_access(doc.property)
	lease = _lease(doc.lease, lock=True)
	if lease.property != doc.property or doc.status not in STATUSES or doc.kind not in KINDS or doc.priority not in PRIORITIES:
		frappe.throw(_("Invalid apartment work order scope or status."), frappe.PermissionError)
	from kamra.apartment import _room, lease_segments
	_room(doc.property, doc.room, for_update=True)
	if doc.room not in {segment["room"] for segment in lease_segments(lease)}:
		frappe.throw(_("Work order unit must belong to this lease's occupancy history."), frappe.PermissionError)
	old = doc.get_doc_before_save()
	rows = _history(doc)
	if not old:
		if doc.status != "PendingApproval" or len(rows) != 1 or rows[0]["action"] != "request":
			frappe.throw(_("New requests must await office approval."))
	else:
		if any(str(old.get(key) or "") != str(doc.get(key) or "") for key in _IDENTITY):
			frappe.throw(_("Work request identity cannot be rewritten."))
		previous = _history(old)
		if len(rows) != len(previous) + 1 or rows[:-1] != previous:
			frappe.throw(_("Work order history is append-only."))


def _handover_problem(lease, rows):
	if any(row.status not in ("Closed", "Rejected") for row in rows):
		return _("Review and finish all apartment work orders before handover.")
	close_date = str(lease.get("close_date") or "")
	if not close_date or close_date <= str(lease.start_date):
		return ""
	closed_on = str(lease.get("closed_on") or "")
	if not closed_on:
		return _("Record the tenant move-out audit before verifying cleaning for handover.")
	cleaned = any(row.kind == "cleaning" and row.room == lease.room and row.status == "Closed"
		and row.inspected_by and row.evidence and str(row.inspected_at or "") >= closed_on for row in rows)
	if not cleaned:
		return _("A cleaning work order for this unit must be completed and inspected after move-out before handover.")
	return ""


def assert_handover_ready(lease):
	"""Caller holds the Property/lease lock; only inspected work clears a hold."""
	assert_property_access(lease.property)
	problem = _handover_problem(lease, _orders(lease, current=True))
	if problem:
		frappe.throw(problem)
