"""Thailand RR4 preparation. No portal credentials, network client or live filing.

The official workbook and matching codebooks are not verified yet. Export is
therefore a server-side closed gate. A draft is never evidence of submission.
"""

import hashlib
import json
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime

from kamra.authz import assert_property_access, require_perm
from kamra.rr4_models import internal_write
from kamra.rr4_policy import export_gate, validate_person

REG = "RR4 Registration"
BATCH = "RR4 Export Batch"
SCHEDULE = "RR4 Schedule"
PERSON_FIELDS = (
	"full_name", "identity_type", "identity_number", "nationality", "room", "check_in",
	"current_address", "current_country", "occupation", "arrived_from", "arrived_from_country",
	"departing_to", "departing_to_country",
)
EDITABLE_FIELDS = set(PERSON_FIELDS) - {"room", "check_in"}
REASONS = {"missing_data", "invalid_data", "duplicate", "other"}
FIELD_LABELS = {
	"full_name": "ชื่อผู้พัก", "identity_type": "ประเภทเอกสาร", "identity_number": "เลขเอกสาร",
	"nationality": "สัญชาติ", "room": "ห้องพัก", "check_in": "เวลาเข้าพักจริง",
	"current_address": "ที่อยู่ปัจจุบัน", "current_country": "ประเทศที่อยู่ปัจจุบัน",
	"occupation": "อาชีพ", "arrived_from": "สถานที่ที่เดินทางมา",
	"arrived_from_country": "ประเทศที่เดินทางมา", "departing_to": "สถานที่ที่จะเดินทางไป",
	"departing_to_country": "ประเทศที่จะเดินทางไป",
}


def _fail(message, kind=None):
	frappe.throw(message, kind or frappe.ValidationError)


def _json(value, expected):
	value = frappe.parse_json(value) if isinstance(value, str) else value
	if not isinstance(value, expected):
		_fail("รูปแบบข้อมูลไม่ถูกต้อง")
	return value


def _no_store():
	# Frappe v16 process_response applies response_headers to the real HTTP
	# response; putting a 'headers' key in the JSON response would not do so.
	if getattr(frappe.local, "response_headers", None) is None:
		frappe.local.response_headers = {}
	frappe.local.response_headers["Cache-Control"] = "no-store, private"
	frappe.local.response_headers["Pragma"] = "no-cache"


def _property(property):
	if not isinstance(property, str) or not property:
		_fail("กรุณาเลือกโรงแรม")
	assert_property_access(property)
	from kamra.localization import pack_for
	if not getattr(pack_for(property), "RR4_REGISTER", False):
		_fail("ทะเบียน ร.ร.4 ใช้สำหรับโรงแรมในประเทศไทย")
	_no_store()
	return property


def _lock_property(property):
	# One serialization point for preparation, edits, results and corrections.
	# This also prevents two requests claiming the same person for export.
	if not frappe.db.sql("SELECT name FROM `tabProperty` WHERE name=%s FOR UPDATE", (property,)):
		_fail("ไม่พบโรงแรม")


def _record(doctype, name, lock=False):
	if not isinstance(name, str) or not name or len(name) > 140:
		_fail("รหัสรายการไม่ถูกต้อง")
	doc = frappe.get_doc(doctype, name)
	_property(doc.property)
	if lock:
		_lock_property(doc.property)
		doc = frappe.get_doc(doctype, name, for_update=True)
		_property(doc.property)
	return doc


def _revision(doc, expected):
	if isinstance(expected, bool) or str(expected) != str(cint(doc.revision)):
		_fail("รายการเปลี่ยนแปลงแล้ว กรุณาโหลดใหม่ก่อนทำต่อ", frappe.TimestampMismatchError)


def _save(doc, new=False):
	with internal_write():
		return doc.insert(ignore_permissions=True) if new else doc.save(ignore_permissions=True)


def _audit(action, doc, count=1):
	from kamra.savings import log_action
	# Opaque references and counts only. Never names, IDs, field values or user reasons.
	log_action(action, doc.doctype, doc.name, doc.property,
	           rationale=f"RR4 register action; records={int(count)}")


def _aware(value, property):
	dt = get_datetime(value)
	if dt.tzinfo is None:
		# Reservation timestamps are site-local Frappe Datetime values, not business dates.
		zone = frappe.db.get_single_value("System Settings", "time_zone") or "UTC"
		dt = dt.replace(tzinfo=ZoneInfo(zone))
	return dt.astimezone(ZoneInfo("Asia/Bangkok"))


def _set_time(doc):
	try:
		dt = datetime.fromisoformat(str(doc.check_in).replace("Z", "+00:00"))
		if dt.tzinfo is None:
			raise ValueError
		dt = dt.astimezone(ZoneInfo("Asia/Bangkok"))
	except (ValueError, TypeError):
		_fail("กรุณาระบุเวลาเข้าพักจริงพร้อมเขตเวลา")
	doc.check_in = dt.isoformat()
	doc.check_in_date = dt.date()
	doc.completion_due_at = (dt + timedelta(hours=24)).isoformat()


def _dates(start_date, end_date):
	try:
		start, end = getdate(start_date), getdate(end_date)
	except (ValueError, TypeError):
		_fail("ช่วงวันที่ไม่ถูกต้อง")
	if not start_date or not end_date or start > end or (end - start).days > 366:
		_fail("เลือกช่วงวันไม่เกิน 367 วัน")
	return start, end


def _can(doctype, ptype):
	return bool(frappe.has_permission(doctype, ptype, ignore_share_permissions=True))


def _mask(value):
	value = str(value or "")
	return "•" * max(4, len(value) - 4) + value[-4:] if value else ""


def _person(doc):
	return {**{f: doc.get(f) or "" for f in PERSON_FIELDS},
	        "registration_id": doc.registration_id, "revision": cint(doc.revision),
	        "property": doc.property, "reservation": doc.reservation}


def _public_row(doc, full=False):
	row = {**_person(doc), "name": doc.name, "state": doc.state,
	       "source_key": doc.source_key, "source_present": bool(doc.source_present),
	       "completion_due_at": doc.completion_due_at,
	       "correction_of_revision": doc.correction_of_revision}
	issues = list(validate_person(_person(doc)))
	for issue in issues:
		label = FIELD_LABELS.get(issue["field"], "ข้อมูลทะเบียน")
		issue["message"] = {
			"required": f"ยังไม่ระบุ{label}",
			"invalid_control_character": f"กรุณาตรวจอักขระพิเศษใน{label}",
			"unsafe_spreadsheet_text": f"กรุณาตรวจ{label}ที่อาจถูกอ่านเป็นสูตรใน Excel",
			"identity_redacted_or_incomplete": "ไม่มีเลขเอกสารฉบับเต็ม ข้อมูลที่ปิดบังไว้ใช้ยื่นไม่ได้",
			"thai_identity_length": "เลขบัตรประชาชนไทยต้องเป็นตัวเลข 13 หลัก",
			"invalid_timestamp": "กรุณาตรวจเวลาเข้าพักจริงและเขตเวลา",
		}.get(issue["code"], f"กรุณาตรวจ{label}")
	if not doc.source_present or not _is_actual(doc):
		row["source_present"] = False
		issues.append({"field": "check_in", "code": "source_unavailable",
		               "message": "ไม่พบผู้พักที่เข้าพักจริงแล้ว กรุณาตรวจการเช็กอินและรายชื่อ"})
	if doc.pii_erased:
		issues.append({"field": "identity_number", "code": "privacy_erased",
		               "message": "ข้อมูลถูกลบตามนโยบายความเป็นส่วนตัว"})
	row["errors"] = issues
	row["completion_overdue"] = bool(issues and doc.completion_due_at and
		_aware(now_datetime(), doc.property) > datetime.fromisoformat(doc.completion_due_at))
	if not full:
		row["identity_number"] = _mask(row["identity_number"])
		for field in ("current_address", "arrived_from", "departing_to"):
			row[field] = ""
	return row


def _batch(doc):
	rows = []
	for item in doc.rows:
		reg = frappe.get_doc(REG, item.registration)
		if reg.property != doc.property:
			_fail("รายการในรอบไม่ตรงกับโรงแรม", frappe.PermissionError)
		# A correction must not make an old rejected batch display new personal
		# details under its original revision. Keep that historical view opaque.
		current_revision = cint(reg.revision) == cint(item.registration_revision)
		rows.append({"registration": item.registration, "registration_id": item.registration_id,
		             "revision": item.registration_revision, "outcome": item.outcome,
		             "reason_code": item.reason_code,
		             "full_name": reg.full_name if current_revision else "ฉบับก่อนแก้ไข",
		             "room": reg.room if current_revision else "",
		             "check_in": reg.check_in if current_revision else "",
		             "details_changed": not current_revision})
	return {"name": doc.name, "property": doc.property, "status": doc.status,
	        "revision": cint(doc.revision), "start_date": str(doc.start_date),
	        "end_date": str(doc.end_date), "created_at": str(doc.creation), "rows": rows,
	        "exported_at": str(doc.exported_at) if doc.exported_at else None}


def _schedule(property):
	name = frappe.db.get_value(SCHEDULE, {"property": property}, "name")
	if not name:
		return {"mode": "weekly", "instruction": "ส่งสำเนาทะเบียนรายวันทุกสัปดาห์ หรือตามระยะที่นายทะเบียนแจ้ง",
		        "due_at": None, "revision": 0}
	doc = frappe.get_doc(SCHEDULE, name)
	return {"mode": doc.mode, "instruction": doc.instruction, "due_at": doc.due_at,
	        "revision": cint(doc.revision)}


@frappe.whitelist(methods=["POST"])
@require_perm("RR4 Registration", "view_register")
def get_register(property: str, start_date: str, end_date: str):
	_property(property)
	start, end = _dates(start_date, end_date)
	names = frappe.get_all(REG, filters={"property": property,
		"check_in_date": ["between", [start, end]]}, pluck="name", limit_page_length=2001)
	if len(names) > 2000:
		_fail("รายการมากเกินไป กรุณาเลือกช่วงวันที่สั้นลง")
	rows = [_public_row(frappe.get_doc(REG, n)) for n in names]
	batch_names = frappe.get_all(BATCH, filters={"property": property,
		"start_date": ["<=", end], "end_date": [">=", start]},
		pluck="name", order_by="creation desc", limit_page_length=100)
	return {"property": property, "start_date": str(start), "end_date": str(end), "rows": rows,
	        "batches": [_batch(frappe.get_doc(BATCH, n)) for n in batch_names],
	        "export_gate": {**export_gate(), "allowed": False, "reasons": [
	            "ยังไม่มีไฟล์เทมเพลต Excel ฉบับปัจจุบันของกรมที่ตรวจยืนยันแล้ว",
	            "ยังไม่มีตารางรหัสประเทศ สัญชาติ และอาชีพที่ยืนยันว่าตรงรุ่น"]},
	        "schedule": _schedule(property),
	        "capabilities": {"can_edit": _can(REG, "edit_register"),
	                         "can_manage": _can(BATCH, "manage_batches"),
	                         "can_configure_schedule": _can(SCHEDULE, "configure_schedule")},
	        "summary": {"total": len(rows), "ready": sum(not r["errors"] and r["state"] == "draft" for r in rows)}}


@frappe.whitelist(methods=["POST"])
@require_perm("RR4 Registration", "view_register", scope={"name": REG})
def get_registration(name: str):
	return _public_row(_record(REG, name), full=True)


@frappe.whitelist(methods=["POST"])
@require_perm("RR4 Registration", "edit_register", scope={"name": REG})
def save_registration(name: str, expected_revision, values):
	doc = _record(REG, name, lock=True)
	_revision(doc, expected_revision)
	if doc.state != "draft" or doc.pii_erased:
		_fail("แก้ไขได้เฉพาะฉบับร่าง หากถูกปฏิเสธให้สร้างฉบับแก้ไขก่อน")
	values = _json(values, dict)
	if set(values) - EDITABLE_FIELDS:
		_fail("มีช่องข้อมูลที่ไม่อนุญาตให้แก้ไข")
	for field, value in values.items():
		if not isinstance(value, str) or len(value) > (1000 if field == "current_address" else 250):
			_fail("ข้อมูลยาวเกินไปหรือชนิดข้อมูลไม่ถูกต้อง")
		if field == "identity_number" and "•" in value:
			continue  # a list's masked number never overwrites the retained value
		doc.set(field, value.strip())
	_set_time(doc)
	doc.revision = cint(doc.revision) + 1
	_save(doc)
	_audit("rr4_draft_updated", doc)
	return _public_row(doc, full=True)


def _is_actual(reg):
	res = frappe.get_doc("Reservation", reg.reservation)
	if res.property != reg.property or res.status not in ("Checked In", "Checked Out") or not res.actual_check_in:
		return False
	if _aware(res.actual_check_in, reg.property) > _aware(now_datetime(), reg.property):
		return False
	if str(reg.source_key or "").startswith("primary:"):
		return reg.source_key == f"primary:{res.guest}" and bool(res.guest) and (
			_aware(res.actual_check_in, reg.property) == _aware(reg.check_in, reg.property))
	return any(o.get("rr4_registration_key") == reg.source_key and o.get("arrived_at")
	           and _aware(o.arrived_at, reg.property) <= _aware(now_datetime(), reg.property)
	           and _aware(o.arrived_at, reg.property) == _aware(reg.check_in, reg.property)
	           for o in res.get("occupants") or [])


def _sync(res, date_range=None):
	_property(res.property)
	# Serialize with ordinary check-in / guest-register writes as well.
	frappe.db.sql("SELECT name FROM `tabReservation` WHERE name=%s FOR UPDATE", (res.name,))
	# Checkout already holds the reservation before privacy scrubbing locks
	# its property. Keep that same order to avoid a reservation/property cycle.
	res = frappe.get_doc("Reservation", res.name, for_update=True)
	_property(res.property)
	_lock_property(res.property)
	if res.status not in ("Checked In", "Checked Out") or not res.actual_check_in:
		_fail("เตรียมทะเบียนได้เมื่อมีผู้พักเช็กอินจริงแล้วเท่านั้น")
	# A later visit may refill the shared Guest profile. Never copy those new
	# details back into an older stay whose documents were already discarded.
	discarded = bool(res.get("id_document_discarded")) or (
		res.status == "Checked Out" and frappe.db.get_value(
			"Property", res.property, "id_retention") == "Verify & Discard")
	room = frappe.db.get_value("Room", res.room, "room_number") or res.room or ""
	sources = []
	if res.guest:
		guest = frappe.get_doc("Guest", res.guest)
		sources.append((f"primary:{res.guest}", guest, res.actual_check_in))
	for occupant in res.get("occupants") or []:
		if not occupant.full_name or not occupant.get("arrived_at"):
			continue
		if not occupant.get("rr4_registration_key"):
			occupant.rr4_registration_key = uuid.uuid4().hex
			frappe.db.set_value("Stay Occupant", occupant.name,
			                    "rr4_registration_key", occupant.rr4_registration_key, update_modified=False)
		sources.append((occupant.rr4_registration_key, occupant, occupant.arrived_at))
	created, actual = [], set()
	for key, source, arrived in sources:
		if _aware(arrived, res.property) > _aware(now_datetime(), res.property):
			continue  # scheduled arrivals are not people who have already arrived
		identity = hashlib.sha256(f"{res.property}\0{res.name}\0{key}".encode()).hexdigest()
		actual.add(identity)
		if date_range and not date_range[0] <= _aware(arrived, res.property).date() <= date_range[1]:
			continue
		existing = frappe.db.get_value(REG, {"registration_id": identity}, "name", for_update=True)
		if existing:
			# Arrival time belongs to the source. Correct a draft after an undone
			# check-in or source timestamp correction, while preserving desk edits
			# and all immutable exported/accepted revisions.
			current = frappe.get_doc(REG, existing, for_update=True)
			arrival = _aware(arrived, res.property).isoformat()
			if current.state == "draft" and not current.pii_erased and current.check_in != arrival:
				current.check_in = arrival
				_set_time(current)
				current.revision = cint(current.revision) + 1
				_save(current)
				_audit("rr4_source_arrival_corrected", current)
			continue  # explicit personal edits are never overwritten by a shared Guest profile
		doc = frappe.get_doc({"doctype": REG, "property": res.property, "reservation": res.name,
			"registration_id": identity, "source_key": key, "revision": 1, "state": "draft",
			"full_name": source.get("full_name") or "", "identity_type": source.get("id_type") or "",
			"identity_number": source.get("id_number") or "", "nationality": source.get("nationality") or "",
			"room": room, "check_in": _aware(arrived, res.property).isoformat(),
			"current_address": source.get("address_line") or "", "source_present": 1})
		_set_time(doc)
		if discarded:
			for field in PERSON_FIELDS:
				if field not in ("check_in", "room"):
					doc.set(field, "")
			doc.pii_erased = 1
		_save(doc, new=True)
		created.append(doc.name)
	for name in frappe.get_all(REG, filters={"reservation": res.name, "property": res.property}, pluck="name"):
		doc = frappe.get_doc(REG, name)
		present = doc.registration_id in actual
		if bool(doc.source_present) != present:
			doc.source_present = int(present)
			_save(doc)
	if created:
		_audit("rr4_actual_guests_recorded", frappe.get_doc(REG, created[0]), len(created))
	return {"reservation": res.name, "created": len(created), "actual_people": len(actual)}


@frappe.whitelist(methods=["POST"])
@require_perm("RR4 Registration", "edit_register")
def sync_reservation(reservation: str):
	# Reservation is a known scoped argument to require_perm. Recheck after loading.
	return _sync(frappe.get_doc("Reservation", reservation))


@frappe.whitelist(methods=["POST"])
@require_perm("RR4 Registration", "edit_register")
def sync_range(property: str, start_date: str, end_date: str):
	_property(property)
	start, end = _dates(start_date, end_date)
	# Query the actual arrival times of both the primary and later occupants.
	# Convert statutory Bangkok-day boundaries into Frappe's site-local storage
	# timezone; never use a night-audit business date or scan all hotel history.
	site_zone = ZoneInfo(frappe.db.get_single_value("System Settings", "time_zone") or "UTC")
	first = datetime.combine(start, datetime.min.time(), ZoneInfo("Asia/Bangkok")).astimezone(site_zone).replace(tzinfo=None)
	last = datetime.combine(end + timedelta(days=1), datetime.min.time(), ZoneInfo("Asia/Bangkok")).astimezone(site_zone).replace(tzinfo=None)
	names = frappe.db.sql("""SELECT DISTINCT r.name FROM `tabReservation` r
		LEFT JOIN `tabStay Occupant` o ON o.parent=r.name AND o.parenttype='Reservation'
		WHERE r.property=%s AND r.status IN ('Checked In', 'Checked Out')
		AND ((r.actual_check_in >= %s AND r.actual_check_in < %s)
		 OR (o.arrived_at >= %s AND o.arrived_at < %s))
		ORDER BY r.name LIMIT 2001""", (property, first, last, first, last), as_dict=True)
	if len(names) > 2000:
		_fail("รายการมากเกินไป กรุณาเตรียมทีละการเข้าพัก")
	# Lock every source in a stable order before taking the property fence.
	# Later iterations must not wait on a checkout while holding that fence.
	for item in sorted(names, key=lambda r: r.name):
		frappe.db.sql("SELECT name FROM `tabReservation` WHERE name=%s FOR UPDATE", (item.name,))
	_lock_property(property)
	results = []
	for item in sorted(names, key=lambda r: r.name):
		res = frappe.get_doc("Reservation", item.name)
		times = [res.actual_check_in, *[o.arrived_at for o in res.get("occupants") or [] if o.get("arrived_at")]]
		if any(start <= _aware(t, property).date() <= end for t in times):
			results.append(_sync(res, date_range=(start, end)))
	return {"reservations": len(results), "created": sum(r["created"] for r in results)}


def _snapshot(reg):
	person = _person(reg)
	person.pop("revision", None)
	return hashlib.sha256(json.dumps(person, ensure_ascii=False,
		                        sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _pending(registration, except_batch=None):
	# Child rows are never a public unscoped API. Their parent must be a real
	# exported batch, not merely a prepared draft.
	rows = frappe.db.get_values("RR4 Batch Row", filters={"registration": registration},
	                           fieldname=["parent", "outcome"], as_dict=True, for_update=True)
	for row in rows:
		if row.parent == except_batch:
			continue
		status = frappe.db.get_value(BATCH, row.parent, "status", for_update=True)
		if row.outcome == "accepted" or (row.outcome == "pending" and status in ("exported", "partial")):
			return True
	return False


@frappe.whitelist(methods=["POST"])
@require_perm("RR4 Export Batch", "manage_batches")
def create_batch(property: str, start_date: str, end_date: str, registrations):
	_property(property)
	start, end = _dates(start_date, end_date)
	refs = _json(registrations, list)
	if not refs or len(refs) > 500 or any(not isinstance(r, dict) for r in refs):
		_fail("เลือกรายการระหว่าง 1 ถึง 500 คน")
	names = [r.get("name") for r in refs]
	if any(not isinstance(n, str) for n in names) or len(set(names)) != len(names):
		_fail("พบรายการซ้ำหรือรหัสไม่ถูกต้อง")
	_lock_property(property)
	rows = []
	for ref in sorted(refs, key=lambda r: r["name"]):
		reg = _record(REG, ref["name"], lock=True)
		if reg.property != property:
			_fail("รายการไม่ตรงกับโรงแรม", frappe.PermissionError)
		_revision(reg, ref.get("revision"))
		if reg.state != "draft" or reg.pii_erased or not _is_actual(reg) or _pending(reg.name):
			_fail("มีรายการที่รับแล้ว รอผล หรือไม่ได้เป็นผู้พักจริง กรุณาโหลดใหม่")
		if validate_person(_person(reg)):
			_fail("ข้อมูลผู้พักยังไม่พร้อม กรุณาตรวจช่องที่ต้องแก้ก่อนเตรียมรอบ")
		if reg.correction_of_revision:
			prior = frappe.get_all("RR4 Batch Row", filters={"registration": reg.name,
				"registration_revision": reg.correction_of_revision, "outcome": "rejected"},
				fields=["snapshot_hash"], limit_page_length=0)
			if not prior or any(r.snapshot_hash == _snapshot(reg) for r in prior):
				_fail("ฉบับแก้ไขยังไม่มีข้อมูลที่เปลี่ยนจากรายการที่ถูกปฏิเสธ")
		if not start <= getdate(reg.check_in_date) <= end:
			_fail("มีรายการอยู่นอกช่วงวันที่เลือก")
		rows.append({"registration": reg.name, "registration_id": reg.registration_id,
		             "registration_revision": reg.revision, "outcome": "pending", "snapshot_hash": _snapshot(reg)})
	# Current locking reads plus a unique selection key preserve idempotency
	# even when a request began its repeatable-read snapshot before the fence.
	selection_key = hashlib.sha256(json.dumps({"property": property, "start": str(start),
		"end": str(end), "rows": rows}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
	existing = frappe.db.get_value(BATCH, {"selection_key": selection_key}, "name", for_update=True)
	if existing:
		return _batch(frappe.get_doc(BATCH, existing, for_update=True))
	doc = frappe.get_doc({"doctype": BATCH, "property": property,
		"start_date": start, "end_date": end, "status": "draft", "revision": 1,
		"rows": rows, "selection_key": selection_key, "created_by": frappe.session.user})
	_save(doc, new=True)
	_audit("rr4_draft_prepared", doc, len(rows))
	return _batch(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("RR4 Export Batch", "manage_batches", scope={"batch": BATCH})
def export_batch(batch: str, expected_revision):
	doc = _record(BATCH, batch, lock=True)
	_revision(doc, expected_revision)
	# Deliberately unconditional: neither site config nor a client boolean can
	# turn an unverified worksheet into an official submission file.
	_fail("ยังส่งออกไฟล์กรมไม่ได้: ต้องยืนยันเทมเพลต Excel และตารางรหัสที่ตรงรุ่นก่อน")


@frappe.whitelist(methods=["POST"])
@require_perm("RR4 Export Batch", "manage_batches", scope={"batch": BATCH})
def record_result(batch: str, expected_revision, outcomes, evidence_confirmed=False):
	doc = _record(BATCH, batch, lock=True)
	_revision(doc, expected_revision)
	if evidence_confirmed not in (True, 1, "1", "true"):
		_fail("ผู้จัดการต้องตรวจหลักฐานผลรับรายการก่อนยืนยัน")
	if doc.status not in ("exported", "partial"):
		_fail("บันทึกผลได้เฉพาะรอบที่ส่งออกแล้วและยังมีรายการรอผล")
	outcomes = _json(outcomes, list)
	if not outcomes or len(outcomes) > len(doc.rows) or any(not isinstance(r, dict) for r in outcomes):
		_fail("กรุณาเลือกผลของรายการที่ต้องการยืนยัน")
	keys = [r.get("registration") for r in outcomes]
	if any(not isinstance(k, str) for k in keys) or len(set(keys)) != len(keys):
		_fail("พบผลรายการซ้ำ")
	lookup = {r.registration: r for r in doc.rows}
	changed = 0
	# Validate the entire request before applying any outcome.
	changes = []
	for result in outcomes:
		item = lookup.get(result.get("registration"))
		outcome = result.get("outcome")
		reason = result.get("reason_code") or ""
		if not item or outcome not in ("accepted", "rejected"):
			_fail("ผลรายการไม่ถูกต้อง")
		if outcome == "rejected" and reason not in REASONS:
			_fail("กรุณาเลือกประเภทเหตุผลที่ถูกปฏิเสธ")
		if item.outcome != "pending":
			if item.outcome == outcome and item.reason_code == reason:
				continue
			_fail("ผลที่ยืนยันไปแล้วไม่สามารถเปลี่ยนซ้ำได้")
		reg = _record(REG, item.registration, lock=True)
		if reg.property != doc.property:
			_fail("รายการไม่ตรงกับโรงแรม", frappe.PermissionError)
		if reg.state != "exported" or cint(reg.revision) != cint(item.registration_revision) \
			or _snapshot(reg) != item.snapshot_hash:
			_fail("ข้อมูลเปลี่ยนหลังส่งออก กรุณาตรวจรอบและหลักฐานอีกครั้ง")
		if outcome == "accepted" and (reg.pii_erased or not _is_actual(reg)):
			_fail("ไม่สามารถยืนยันรับรายการที่ไม่พบผู้พักจริงหรือถูกลบข้อมูลแล้ว")
		changes.append((item, reg, outcome, reason if outcome == "rejected" else ""))
	for item, reg, outcome, reason in changes:
		item.outcome, item.reason_code = outcome, reason
		reg.state = outcome
		_save(reg)
		changed += 1
	if changed:
		states = {r.outcome for r in doc.rows}
		doc.status = "accepted" if states == {"accepted"} else "rejected" if states == {"rejected"} else "partial"
		doc.revision = cint(doc.revision) + 1
		doc.manager_confirmed_at = now_datetime()
		_save(doc)
		_audit("rr4_manager_result_recorded", doc, changed)
	return _batch(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("RR4 Registration", "edit_register", scope={"registration": REG})
def create_correction(registration: str, expected_revision):
	doc = _record(REG, registration, lock=True)
	_revision(doc, expected_revision)
	if doc.state != "rejected" or doc.pii_erased or _pending(doc.name):
		_fail("สร้างฉบับแก้ไขได้เฉพาะรายการที่ถูกปฏิเสธและไม่มีรอบรอผล")
	doc.correction_of_revision = cint(doc.revision)
	doc.revision = cint(doc.revision) + 1
	doc.state = "draft"
	_save(doc)
	_audit("rr4_correction_started", doc)
	return _public_row(doc, full=True)


@frappe.whitelist(methods=["POST"])
@require_perm("RR4 Schedule", "configure_schedule")
def save_schedule(property: str, expected_revision, mode: str, instruction: str = "", due_at=None):
	_property(property)
	_lock_property(property)
	if mode not in ("weekly", "registrar") or not isinstance(instruction, str) or len(instruction) > 1000:
		_fail("ข้อกำหนดรอบส่งไม่ถูกต้อง")
	if mode == "registrar" and not instruction.strip():
		_fail("กรุณาระบุระยะส่งตามที่นายทะเบียนแจ้ง")
	if due_at:
		try:
			due = datetime.fromisoformat(str(due_at).replace("Z", "+00:00"))
			if due.tzinfo is None:
				raise ValueError
			due_at = due.isoformat()
		except (ValueError, TypeError):
			_fail("วันเตือนรอบส่งต้องระบุเขตเวลา")
	name = frappe.db.get_value(SCHEDULE, {"property": property}, "name", for_update=True)
	doc = frappe.get_doc(SCHEDULE, name, for_update=True) if name else frappe.get_doc({
		"doctype": SCHEDULE, "property": property, "revision": 0})
	_revision(doc, expected_revision)
	doc.mode = mode
	doc.instruction = instruction.strip() or "ส่งสำเนาทะเบียนรายวันทุกสัปดาห์"
	doc.due_at = due_at or None
	doc.revision = cint(doc.revision) + 1
	_save(doc, new=not name)
	_audit("rr4_schedule_updated", doc)
	return _schedule(property)


def scrub_reservation(reservation):
	"""Honor existing erasure / Verify & Discard rather than retaining a hidden ID copy.

	Opaque accepted/rejected outcomes survive, so an erased accepted person
	still cannot be selected for another export. No RR4 workbook exists yet.
	"""
	if not frappe.db.table_exists(REG):
		return
	names = frappe.get_all(REG, filters={"reservation": reservation}, pluck="name")
	if not names:
		return
	first = frappe.get_doc(REG, names[0])
	_lock_property(first.property)
	for name in names:
		doc = frappe.get_doc(REG, name, for_update=True)
		for field in PERSON_FIELDS:
			if field not in ("check_in", "room"):
				doc.set(field, "")
		doc.pii_erased = 1
		_save(doc)
	_audit("rr4_personal_data_cleared", first, len(names))


def protect_source_history(doc, method=None):
	"""Keep durable person keys across every Reservation write, including REST.

	A departed person stays on the register with left_at. Removing a person
	already accepted / awaiting an outcome and re-adding them must not mint a
	new identity and silently bypass the no-repeat rule.
	"""
	before = doc.get_doc_before_save()
	previous = {o.get("rr4_registration_key"): o for o in (before.get("occupants") or [])
	            if o.get("rr4_registration_key")} if before else {}
	old = set(previous)
	new = [o.get("rr4_registration_key") for o in doc.get("occupants") or []
	       if o.get("rr4_registration_key")]
	if len(set(new)) != len(new) or set(new) - old:
		_fail("รหัสผู้พักเปลี่ยนแปลง กรุณาโหลดรายชื่อใหม่")
	if not old or not frappe.db.table_exists(REG):
		return
	protected = frappe.get_all(REG, filters={"reservation": doc.name,
		"state": ["in", ["accepted", "exported"]]}, pluck="source_key", limit_page_length=0)
	if any(key in old and key not in new for key in protected):
		_fail("ผู้พักที่รับทะเบียนแล้วหรือรอผลต้องเก็บรายการเดิมไว้ ให้ระบุเวลาออกแทนการลบรายชื่อ")
	for occupant in doc.get("occupants") or []:
		key = occupant.get("rr4_registration_key")
		if key in protected and key in previous and any(
			(occupant.get(field) or "") != (previous[key].get(field) or "")
			for field in ("full_name", "id_type", "id_number")
		):
			_fail("ไม่สามารถเปลี่ยนตัวบุคคลในรายการที่รับทะเบียนแล้วหรือรอผลได้")
