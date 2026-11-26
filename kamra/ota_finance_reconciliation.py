"""Reviewed manual statement evidence over the established Folio Ledger.

Imports never post money. Explicit reviewed allocations change existing OTA
AR; this module never calls a bank, OTA, cashier, payment or accounting bridge.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
from decimal import Decimal
from urllib.parse import unquote, urlsplit

import frappe
from frappe.utils import cint, get_url, now_datetime

from kamra.authz import assert_property_access, require_perm
from kamra.business_date import get_business_date
from kamra.ota_finance_money import amount as money_text
from kamra.ota_finance_money import assert_managed, currency_for, digest, managed_write, money
from kamra.ota_finance_templates import MAX_BYTES, parse_statement

IMPORT = "OTA Statement Import"
ROW = "OTA Statement Row"
ALLOCATION = "OTA Finance Allocation"
CLAIM = "OTA Finance Claim"
SCOPE = {"statement_import": IMPORT, "claim": CLAIM, "bank_row": ROW}
MUTATE = (CLAIM, "create_claim")


def _text(value, label: str, *, limit: int = 140, multiline: bool = False) -> str:
	if multiline and isinstance(value, str):
		value = value.strip()
	if not isinstance(value, str) or not value.strip() or value != value.strip() or len(value) > limit:
		frappe.throw(f"{label} is required and must contain at most {limit} characters without surrounding whitespace.")
	if any((ord(c) < 32 and not (multiline and c in "\n\r\t")) or ord(c) == 127 for c in value):
		frappe.throw(f"{label} cannot contain control characters.")
	return value


def _lock(property: str) -> str:
	assert_property_access(property)
	if not frappe.db.get_value("Property", property, "name", for_update=True):
		frappe.throw("Property does not exist.")
	return currency_for(property, for_update=True)


def _record(doctype: str, name: str, property: str):
	doc = frappe.get_doc(doctype, name, for_update=True)
	assert_property_access(doc.property)
	if doc.property != property:
		frappe.throw("All evidence and allocations must belong to the selected property.", frappe.PermissionError)
	return doc


def _insert(doctype: str, name: str, values: dict):
	with managed_write():
		doc = frappe.get_doc({"doctype": doctype, "name": name, **values})
		doc.flags.name_set = True
		doc.insert(ignore_permissions=True)
	return doc


def _request_hash(property: str, operation: str, key: str) -> str:
	return digest({"property": property, "operation": operation, "key": _text(key, "Idempotency key")})


def _replay(doctype: str, request_hash: str, payload_hash: str):
	# Locking reads see a concurrently committed request after the property
	# lock is acquired, rather than a request's earlier repeatable-read view.
	name = frappe.db.get_value(doctype, {"request_hash": request_hash}, "name", for_update=True)
	if not name:
		return None
	doc = frappe.get_doc(doctype, name, for_update=True)
	if doc.payload_hash != payload_hash:
		frappe.throw("This idempotency key already has different details. Use a new key for a new action.")
	return doc


def _import_dict(doc) -> dict:
	return {field: doc.get(field) for field in (
		"name", "property", "kind", "template", "status", "row_count", "business_date",
		"content_hash", "imported_by", "imported_at", "reviewed_by", "reviewed_at",
		"reviewed_business_date", "review_note", "file")}


def _allocation_dict(doc) -> dict:
	out = {field: doc.get(field) for field in (
		"name", "property", "claim", "bank_row", "kind", "amount", "ledger_effect", "cash_amount",
		"currency", "business_date", "bank_date", "note", "posted_by", "posted_at", "ledger_ref", "status")}
	out["statement_rows"] = json.loads(doc.get("statement_rows") or "[]")
	return out


def _canonical_file_url(value) -> str:
	url = str(value or "")
	for _ in range(4):
		decoded = unquote(url)
		if decoded == url:
			break
		url = decoded
	# Pinned native get_full_path treats current-site URLs as local after
	# stripping this prefix. Mirror that resolution without any HTTP call.
	site_url = str(get_url())
	if site_url and "/files/" in url and url.startswith(site_url):
		url = url.split(site_url, 1)[1]
	parts = urlsplit(url)
	return posixpath.normpath(parts.path) if not parts.scheme and not parts.netloc else url


def _file_reference_urls(row) -> set[str]:
	"""Local native references, including a private basename without a URL."""
	prefix = "/private/files/" if cint(row.get("is_private")) else "/files/"
	references = set()
	for field in ("file_url", "thumbnail_url"):
		if row.get(field):
			value = _canonical_file_url(row.get(field))
			references.add(prefix + value if "/" not in value else value)
	# Native File.get_full_path falls back to file_name even when its
	# is_remote_file property is true. A slash in file_name is rejected there.
	if not row.get("file_url") and row.get("file_name") and "/" not in str(row.get("file_name")):
		references.add(prefix + str(row.get("file_name")))
	return references


def _evidence_lock_value(doctype, filters, fieldname="name"):
	"""Cross-evidence reads never wait while another File may be held."""
	try:
		return frappe.db.get_value(doctype, filters, fieldname, for_update=True, wait=False)
	except (frappe.QueryTimeoutError, frappe.QueryDeadlockError):
		frappe.throw("Statement file evidence is busy. Retry after the other operation finishes.", frappe.ValidationError)


def _locked_evidence_file(name):
	# get_doc does not expose wait=False in the pinned controller loader.
	# Acquire the exact row NOWAIT first; the subsequent current read owns it.
	_evidence_lock_value("File", name)
	return frappe.get_doc("File", name, for_update=True)


def protected_statement_file(doc, method=None) -> bool:
	"""Recognize references to financial evidence before native File effects."""
	if not frappe.db.exists("DocType", IMPORT):
		return False
	if doc.name and frappe.db.exists(IMPORT, {"file": doc.name}):
		return True
	old = doc.get_doc_before_save() if not doc.is_new() else None
	references = set()
	for row in (doc, old):
		if not row:
			continue
		if row.get("attached_to_doctype") == IMPORT:
			return True
		if row.get("content_hash"):
			references.add(("content_hash", row.get("content_hash")))
		references.update(("file_url", url) for url in _file_reference_urls(row))
		for field in ("file_url", "thumbnail_url"):
			url = row.get(field)
			if not url:
				continue
			if method == "on_trash":
				# Pinned native deletion resolves each URL by basename,
				# including thumbnails, rather than its full URL path.
				path = str(url).strip("/")
				directory, basename = posixpath.split(path)
				prefix = "/files/" if directory == "files" else "/private/files/"
				references.add(("file_url", prefix + basename))
	if (old and cint(old.get("is_private")) != cint(doc.get("is_private"))
		and not getattr(doc, "is_remote_file", False)):
		# Native privacy changes derive the physical move paths from the
		# proposed URL basename before checking the proposed URL itself.
		basename = str(doc.get("file_url") or "").split("/")[-1]
		if basename:
			for prefix in ("/private/files/", "/files/"):
				references.add(("file_url", prefix + basename))
	for field, value in sorted(references):
		# Lock every exact byte reference before inspecting its attachment.
		# Unbound sources use this same mutex during import admission; an
		# attachment-filtered lookup would not serialize a new alias writer.
		try:
			matches = frappe.db.get_values("File", {field: value},
				["name", "attached_to_doctype"], as_dict=True, for_update=True, wait=False)
		except (frappe.QueryTimeoutError, frappe.QueryDeadlockError):
			frappe.throw("Statement file evidence is busy. Retry after the other operation finishes.", frappe.ValidationError)
		for match in matches:
			if match.attached_to_doctype == IMPORT or frappe.db.exists(IMPORT, {"file": match.name}):
				return True
	return False


def protect_statement_file(doc, method=None, *args, **kwargs) -> None:
	"""File hook: original evidence and byte aliases cannot widen access."""
	if protected_statement_file(doc, method):
		if method in ("save_file", "write_file"):
			frappe.throw("Original statement bytes cannot be overwritten.", frappe.PermissionError)
		if method in ("on_trash", "before_rename"):
			frappe.throw("Original statement files cannot be deleted or renamed.", frappe.PermissionError)
		assert_managed(doc)


def protect_statement_share(doc, method=None) -> None:
	"""Reject sharing protected statement bytes before a DocShare write."""
	old = doc.get_doc_before_save() if not doc.is_new() else None
	targets = {
		(row.get("share_doctype"), row.get("share_name"))
		for row in (doc, old) if row
	}
	for doctype, name in sorted(targets, key=lambda target: str(target)):
		if doctype != "File" or not name:
			continue
		# The import and every cooperative share writer lock the same File.
		# A busy share fails immediately; a retry reads its current attachment.
		file = _locked_evidence_file(name)
		if protected_statement_file(file):
			frappe.throw("Original statement files and their aliases cannot be shared.", frappe.PermissionError)


def _assert_source_unshared(doc) -> None:
	"""A previously shared upload is not private financial evidence."""
	if _evidence_lock_value("DocShare", {
		"share_doctype": "File", "share_name": doc.name,
	}):
		frappe.throw("This private file is already shared. Remove its shares before importing financial evidence.", frappe.PermissionError)


def _private_content(property: str, file: str) -> tuple[bytes, object]:
	doc = _locked_evidence_file(file)
	doc.check_permission("read")
	if not cint(doc.is_private) or not (doc.file_url or "").startswith("/private/files/") or _canonical_file_url(doc.file_url) != doc.file_url:
		frappe.throw("Only locally stored private statement files are supported.", frappe.PermissionError)
	if doc.attached_to_doctype or doc.attached_to_name:
		if doc.attached_to_doctype != IMPORT or not doc.attached_to_name:
			frappe.throw("Upload an unattached private statement file; files attached elsewhere cannot be imported.", frappe.PermissionError)
		statement = _record(IMPORT, doc.attached_to_name, property)
		if statement.file != doc.name:
			frappe.throw("The private source file does not match this statement.", frappe.PermissionError)
	elif doc.owner != frappe.session.user:
		frappe.throw("Import only your own unattached private upload.", frappe.PermissionError)
	_assert_source_unshared(doc)
	if cint(doc.file_size) > MAX_BYTES:
		frappe.throw("Statements may not exceed 1 MiB.")
	# A current locking read includes established dot-path aliases whose
	# stored spelling/hash differs. Admission is a manual, bounded CSV
	# operation; NOWAIT prevents inversions with another source/alias owner.
	try:
		# Raw-prefix filters miss blank-URL basenames and encoded leading
		# slashes. Lock every possible native reference before canonical checks.
		candidates = frappe.db.sql("""SELECT name, file_url, content_hash, file_name,
			thumbnail_url, is_private FROM `tabFile` WHERE name!=%s AND
			(COALESCE(file_url, '')!='' OR COALESCE(thumbnail_url, '')!=''
			OR COALESCE(file_name, '')!='' OR content_hash=%s) FOR UPDATE NOWAIT""",
			(doc.name, doc.get("content_hash")), as_dict=True)
	except (frappe.QueryTimeoutError, frappe.QueryDeadlockError):
		frappe.throw("Statement file evidence is busy. Retry after the other operation finishes.", frappe.ValidationError)
	aliases = [row for row in candidates
		if doc.file_url in _file_reference_urls(row)
		or (doc.get("content_hash") and row.content_hash == doc.content_hash)]
	if aliases:
		frappe.throw("This private file has another File alias. Remove the duplicate attachment before importing financial evidence.")
	content = doc.get_content()
	if isinstance(content, str):
		content = content.encode("utf-8")
	if not isinstance(content, bytes) or not content or len(content) > MAX_BYTES:
		frappe.throw("Upload a nonempty CSV no larger than 1 MiB.")
	if doc.attached_to_doctype == IMPORT and hashlib.sha256(content).hexdigest() != statement.content_hash:
		frappe.throw("The original statement file changed; Finance must review the evidence.")
	return content, doc


@frappe.whitelist(methods=["POST"])
@require_perm(*MUTATE)
@require_perm(IMPORT, "read")
def upload_statement(property: str):
	"""Store a private owner-only upload without Property write permission."""
	_lock(property)
	upload = frappe.request.files.get("file") if frappe.request else None
	if not upload or not (upload.filename or "").lower().endswith(".csv"):
		frappe.throw("Choose a UTF-8 CSV statement file.")
	content = upload.stream.read(MAX_BYTES + 1)
	if not content or len(content) > MAX_BYTES:
		frappe.throw("Upload a nonempty CSV no larger than 1 MiB.")
	try:
		decoded = content.decode("utf-8-sig", errors="strict")
	except UnicodeDecodeError:
		frappe.throw("The manual statement must be UTF-8 CSV.")
	if "\x00" in decoded:
		frappe.throw("Binary statement files are not supported.")
	content_hash = hashlib.sha256(content).hexdigest()
	existing = frappe.db.get_value(IMPORT, {"property": property, "content_hash": content_hash}, "name", for_update=True)
	if existing:
		statement = _record(IMPORT, existing, property)
		_original, doc = _private_content(property, statement.file)
		return {"file": doc.name, "file_name": doc.file_name, "size": len(content)}
	from frappe.utils.file_manager import get_content_hash, save_file
	filename = f"ota-statement-{content_hash[:20]}.csv"
	# Native File storage may append its own hash suffix to file_name, so
	# the requested filename is not a durable upload identity. Its native
	# content hash is metadata for finding candidates only; actual bytes
	# must still agree with this workflow's SHA-256 before reuse.
	# Normalize both NULL and empty native attachment fields explicitly.
	# The property lock serializes this endpoint's retry/check/write path.
	candidates = frappe.db.sql("""SELECT name FROM `tabFile`
		WHERE owner=%s AND is_private=1 AND content_hash=%s
		  AND COALESCE(attached_to_doctype, '')='' AND COALESCE(attached_to_name, '')=''
		ORDER BY creation, name LIMIT 1 FOR UPDATE""",
		(frappe.session.user, get_content_hash(content)), as_dict=True)
	if candidates:
		previous, doc = _private_content(property, candidates[0].name)
		if hashlib.sha256(previous).hexdigest() != content_hash:
			frappe.throw("The pending private upload does not match these bytes. Review its evidence.")
		return {"file": doc.name, "file_name": doc.file_name, "size": len(content)}
	doc = save_file(filename, content, None, None, is_private=1)
	return {"file": doc.name, "file_name": doc.file_name, "size": len(content)}


@frappe.whitelist(methods=["POST"])
@require_perm(*MUTATE)
def import_statement(property: str, kind: str, file: str, template: str, idempotency_key: str):
	"""Preserve immutable evidence and queue review; this posts no money."""
	currency = _lock(property)
	bd = str(get_business_date(property))
	content, source = _private_content(property, file)
	content_hash = hashlib.sha256(content).hexdigest()
	request_hash = _request_hash(property, "import", idempotency_key)
	payload_hash = digest({"property": property, "kind": kind, "file": file,
	                       "template": template, "content_hash": content_hash})
	previous = _replay(IMPORT, request_hash, payload_hash)
	if previous:
		return {**_import_dict(previous), "duplicate": True}
	try:
		rows = parse_statement(content, kind=kind, template=template, currency=currency, latest_date=bd)
	except ValueError as exc:
		frappe.throw(str(exc))
	identity = digest({"property": property, "kind": kind, "content_hash": content_hash})
	name = f"OTASI-{identity[:40]}"
	if frappe.db.get_value(IMPORT, name, "name", for_update=True):
		_record(IMPORT, name, property)
		# Only the original accepted request key may return success on a
		# replay. A new key must not receive an unrecorded success that could
		# later be reused with different bytes.
		frappe.throw(f"This content was already imported as {name}. Review the existing statement.")
	if source.attached_to_doctype:
		frappe.throw("This original file is already bound to another import; review its existing statement.")
	prepared = []
	for row in rows:
		external = row["source_ref"] if kind == "Bank" else row["row_id"]
		fingerprint = digest({"property": property, "kind": kind, "external": external})
		row_name = f"OTASR-{fingerprint[:40]}"
		if frappe.db.get_value(ROW, row_name, "name", for_update=True):
			frappe.throw("A statement source reference was already imported. Review the existing evidence instead.")
		prepared.append((row_name, {**row, "fingerprint": fingerprint}))
	savepoint = "ota_import_" + request_hash[:16]
	frappe.db.savepoint(savepoint)
	try:
		doc = _insert(IMPORT, name, {
			"property": property, "kind": kind, "template": template, "file": file,
			"content_hash": content_hash, "request_hash": request_hash, "payload_hash": payload_hash,
			"business_date": bd, "status": "Pending Review", "row_count": len(rows),
			"imported_by": frappe.session.user, "imported_at": now_datetime(),
		})
		for row_name, row in prepared:
			_insert(ROW, row_name, {"property": property, "statement_import": name, "kind": kind, **row})
		with managed_write():
			source.attached_to_doctype, source.attached_to_name = IMPORT, name
			# File.owner is set-only-once in the ORM. Save the managed binding
			# with its original owner, then transfer custody atomically under
			# the File lock. imported_by retains the original upload owner.
			source.save(ignore_permissions=True)
			frappe.db.set_value("File", source.name, "owner", "Administrator", update_modified=False)
		return {**_import_dict(doc), "duplicate": False}
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		raise


@frappe.whitelist(methods=["POST"])
@require_perm(*MUTATE, scope=SCOPE)
def review_import(property: str, statement_import: str, approve: int, note: str):
	"""One permanent review decision; posted evidence cannot be rewritten."""
	_lock(property)
	if str(approve) not in ("0", "1"):
		frappe.throw("Choose approve or reject explicitly.")
	note = _text(note, "Review note", limit=1000, multiline=True)
	frappe.db.get_value(IMPORT, statement_import, "name", for_update=True)
	doc = _record(IMPORT, statement_import, property)
	if doc.status != "Pending Review":
		frappe.throw("This statement was already reviewed. Review decisions are immutable.")
	with managed_write():
		doc.status = "Approved" if cint(approve) else "Rejected"
		doc.reviewed_by, doc.reviewed_at = frappe.session.user, now_datetime()
		doc.reviewed_business_date = str(get_business_date(property))
		doc.review_note = note
		doc.save(ignore_permissions=True)
	return _import_dict(doc)


def _allocations(property: str, *, for_update: bool = False) -> list:
	if for_update:
		# Property lock serializes writers; a locking read also avoids stale
		# snapshots established by authorization checks before that lock.
		return frappe.db.sql("""SELECT * FROM `tabOTA Finance Allocation`
			WHERE property=%s AND status='Posted' ORDER BY name FOR UPDATE""", property, as_dict=True)
	return frappe.get_all(ALLOCATION, filters={"property": property, "status": "Posted"},
	                      fields=["*"], order_by="posted_at asc, name asc", limit_page_length=0)


def _used(rows: list) -> tuple[dict, dict]:
	bank, statement = {}, {}
	for allocation in rows:
		if allocation.get("bank_row"):
			key = allocation["bank_row"]
			bank[key] = bank.get(key, Decimal(0)) + abs(money(allocation["cash_amount"], signed=True))
		parts = allocation.get("statement_rows") or "[]"
		for part in json.loads(parts) if isinstance(parts, str) else parts:
			key = part["row"]
			statement[key] = statement.get(key, Decimal(0)) + money(part["amount"])
	return bank, statement


def _approved_row(property: str, name: str, currency: str):
	frappe.db.get_value(ROW, name, "name", for_update=True)
	row = _record(ROW, name, property)
	frappe.db.get_value(IMPORT, row.statement_import, "name", for_update=True)
	statement = _record(IMPORT, row.statement_import, property)
	if statement.status != "Approved":
		frappe.throw("Review and approve every source statement before allocating it.")
	if row.currency != currency:
		frappe.throw("Evidence currency must match the property; FX is unsupported.")
	if str(row.posting_date) > str(get_business_date(property)):
		frappe.throw("Evidence is dated after the property's business date.")
	return row


def _parts(raw) -> list[dict]:
	try:
		parts = json.loads(raw) if isinstance(raw, str) else raw
	except (ValueError, TypeError):
		frappe.throw("Statement rows must be a JSON list of row and amount allocations.")
	if not isinstance(parts, list) or not parts or len(parts) > 2000:
		frappe.throw("Choose between 1 and 2000 Agoda statement rows.")
	out, seen = [], set()
	for part in parts:
		if not isinstance(part, dict) or set(part) != {"row", "amount"}:
			frappe.throw("Each statement allocation needs exactly row and amount.")
		name = _text(part["row"], "Statement row")
		value = money(part["amount"])
		if not value or name in seen:
			frappe.throw("Statement amounts must be positive and rows cannot repeat.")
		seen.add(name)
		out.append({"row": name, "amount": money_text(value)})
	return sorted(out, key=lambda p: p["row"])


@frappe.whitelist(methods=["POST"])
@require_perm(*MUTATE, scope=SCOPE)
def allocate(property: str, claim: str, bank_row: str | None = None, statement_rows=None,
             amount=None, kind: str = "Payout", note: str = "", idempotency_key: str = ""):
	"""Post reviewed evidence, never a transfer. Payout/Refund use positive
	amounts; signed Adjustment increases AR and signed Offset reduces AR.
	"""
	currency = _lock(property)
	if kind not in ("Payout", "Refund", "Adjustment", "Offset"):
		frappe.throw("Unsupported allocation kind.")
	value = money(amount, signed=kind in ("Adjustment", "Offset"))
	if not value:
		frappe.throw("Allocation amount must be nonzero.")
	note = _text(note, "Allocation review note", limit=1000, multiline=True)
	parts = _parts(statement_rows)
	frappe.db.get_value(CLAIM, claim, "name", for_update=True)
	doc = _record(CLAIM, claim, property)
	if doc.collection_mode != "Agoda Collect" or doc.currency != currency:
		frappe.throw("Only an Agoda Collect receivable in the property currency can be allocated.")
	request_hash = _request_hash(property, "allocation", idempotency_key)
	payload_hash = digest({"property": property, "claim": claim, "bank_row": bank_row or None,
	                       "statement_rows": parts, "amount": money_text(value, signed=True), "kind": kind, "note": note})
	previous = _replay(ALLOCATION, request_hash, payload_hash)
	if previous:
		return {**_allocation_dict(previous), "idempotent_replay": True}
	allocations = _allocations(property, for_update=True)
	bank_used, statement_used = _used(allocations)
	prior = [a for a in allocations if a["claim"] == claim]
	ledger_effect = -value if kind in ("Refund", "Adjustment") else value
	cash_effect = ledger_effect if kind in ("Payout", "Refund") else Decimal(0)
	outstanding = money(doc.expected_amount) - sum((money(a["ledger_effect"], signed=True) for a in prior), Decimal(0))
	if ledger_effect > outstanding:
		frappe.throw("This allocation exceeds the claim's outstanding AR balance.")
	money_text(outstanding - ledger_effect)  # keep aggregate AR within the supported exact range
	# The existing ledger remains the authority. No hidden direct posting or
	# missing source record may be silently netted into this workflow.
	ledger_rows = frappe.db.sql("""SELECT debit, credit FROM `tabFolio Ledger Entry`
		WHERE property=%s AND folio=%s AND ledger='AR' FOR UPDATE""", (property, doc.folio), as_dict=True)
	ledger_balance = sum((money(r.debit) - money(r.credit) for r in ledger_rows), Decimal(0))
	if ledger_balance != outstanding:
		frappe.throw("The OTA claim does not agree with the established AR ledger. Review its source postings.")
	if kind == "Refund":
		received = sum((money(a["cash_amount"], signed=True) for a in prior), Decimal(0))
		if value > received:
			frappe.throw("A refund cannot exceed the amount previously received for this claim.")
	if sum((money(p["amount"]) for p in parts), Decimal(0)) != abs(value):
		frappe.throw("Agoda row allocations must exactly equal the allocation amount.")
	bank_date = None
	if kind in ("Payout", "Refund"):
		if not bank_row:
			frappe.throw("Choose approved bank evidence for a payout or refund.")
		bank = _approved_row(property, bank_row, currency)
		if bank.kind != "Bank" or bank.entry_kind != ("Credit" if kind == "Payout" else "Debit"):
			frappe.throw("The bank evidence direction does not match this payout/refund.")
		if abs(cash_effect) + bank_used.get(bank.name, Decimal(0)) > abs(money(bank.signed_amount, signed=True)):
			frappe.throw("The bank row has insufficient unallocated funds.")
		bank_date = str(bank.posting_date)
	elif bank_row:
		frappe.throw("Adjustments and offsets are noncash; do not attach bank evidence.")
	for part in parts:
		row = _approved_row(property, part["row"], currency)
		if row.kind != "Agoda" or row.booking_ref != doc.source_ref or row.entry_kind != kind:
			frappe.throw("Agoda evidence must match this booking and allocation kind exactly.")
		evidence = money(row.signed_amount, signed=True)
		expected_positive = kind == "Payout" or kind in ("Adjustment", "Offset") and value > 0
		if (evidence > 0) != expected_positive:
			frappe.throw("The statement amount direction does not match this allocation.")
		if money(part["amount"]) + statement_used.get(row.name, Decimal(0)) > abs(evidence):
			frappe.throw("An Agoda statement row has insufficient unallocated amount.")
	name, bd = f"OTAFA-{request_hash[:40]}", str(get_business_date(property))
	savepoint = "ota_alloc_" + request_hash[:16]
	frappe.db.savepoint(savepoint)
	try:
		from kamra.ledger import write_ledger_entry
		ledger_ref = write_ledger_entry(
			property=property, folio=doc.folio, ledger="AR",
			debit=float(-ledger_effect) if ledger_effect < 0 else 0,
			credit=float(ledger_effect) if ledger_effect > 0 else 0,
			description=f"Reviewed OTA {kind.lower()}", source_doctype=ALLOCATION, source_name=name,
			business_date=bd,
		)
		allocation = _insert(ALLOCATION, name, {
			"property": property, "claim": claim, "bank_row": bank_row or None,
			"statement_rows": json.dumps(parts, separators=(",", ":")), "kind": kind,
			"amount": money_text(value, signed=True), "ledger_effect": money_text(ledger_effect, signed=True),
			"cash_amount": money_text(cash_effect, signed=True), "currency": currency,
			"business_date": bd, "bank_date": bank_date, "note": note,
			"request_hash": request_hash, "payload_hash": payload_hash, "status": "Posted",
			"posted_by": frappe.session.user, "posted_at": now_datetime(), "ledger_ref": ledger_ref,
		})
		return _allocation_dict(allocation)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		raise


@frappe.whitelist()
@require_perm(CLAIM, "read")
@require_perm(IMPORT, "read")
@require_perm(ROW, "read")
@require_perm(ALLOCATION, "read")
def list_statements(property: str):
	assert_property_access(property)
	imports = frappe.get_all(IMPORT, filters={"property": property}, fields=["*"], order_by="imported_at desc, name asc", limit_page_length=0)
	by_import = {i["name"]: i for i in imports}
	allocations = _allocations(property)
	bank_used, statement_used = _used(allocations)
	allocation_counts, claim_sets = {}, {}
	for allocation in allocations:
		parts = allocation.get("statement_rows") or "[]"
		parts = json.loads(parts) if isinstance(parts, str) else parts
		references = [part["row"] for part in parts]
		if allocation.get("bank_row"):
			references.append(allocation["bank_row"])
		for reference in references:
			allocation_counts[reference] = allocation_counts.get(reference, 0) + 1
			claim_sets.setdefault(reference, set()).add(allocation["claim"])
	rows = frappe.get_all(ROW, filters={"property": property}, fields=["*"], order_by="posting_date desc, name asc", limit_page_length=0)
	for row in rows:
		total = abs(money(row["signed_amount"], signed=True))
		used = (bank_used if row["kind"] == "Bank" else statement_used).get(row["name"], Decimal(0))
		state = by_import[row["statement_import"]]["status"]
		row["allocated_amount"], row["remaining_amount"] = money_text(used), money_text(total - used)
		row["allocation_count"] = allocation_counts.get(row["name"], 0)
		row["claim_count"] = len(claim_sets.get(row["name"], set()))
		row["batch"] = row["kind"] == "Bank" and row["claim_count"] > 1
		row["status"] = "Review" if state == "Pending Review" else "Rejected" if state == "Rejected" else "Unmatched" if not used else "Matched" if used == total else "Partial"
	return {"imports": [_import_dict(frappe._dict(i)) for i in imports], "rows": rows,
	        "allocations": [_allocation_dict(frappe._dict(a)) for a in allocations]}
