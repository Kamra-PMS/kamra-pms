"""Fail-closed tenant and immutable credential scope for Beds24.

PMS Company owns hotels; Corporate Account is guest billing and is not a
tenant. These checks deliberately do not inherit the legacy permissive
``kamra_strict_property_scope = 0`` behaviour. No helper reads a password.
"""

from __future__ import annotations

import hashlib
import json

import frappe

CONNECTION = "Channel Manager Connection"
COMPANY = "PMS Company"
SCOPE_FIELDS = ("company", "property", "provider", "external_property_id")
SECRET_FIELDS = ("api_key", "beds24_refresh_token", "webhook_secret")
DEDICATED_RECORDS = ("Beds24 Booking Inbox", "Beds24 Booking State", "Beds24 Poll State", "Beds24 DEV Snapshot")
CONDITIONAL_RECORDS = ("Channel Room Mapping", "Channel ARI State", "Channel ARI Outbox")
SCOPED_RECORDS = (*DEDICATED_RECORDS, *CONDITIONAL_RECORDS)
PROPERTY_RECORDS = (*DEDICATED_RECORDS, "Channel ARI Outbox")


class AllocationTargetConflict(frappe.PermissionError):
	"""An explicit pool cannot share its remote property with another binding."""


def _allocation_remote_id(value):
	text = str(value or "").strip()
	if not text or not text.isascii() or not text.isdecimal():
		return None
	return text.lstrip("0") or None


def allocation_target_key(external_property_id):
	"""Canonical positive ASCII remote property identity; no tenant fields."""
	target = _allocation_remote_id(external_property_id)
	return hashlib.sha256(target.encode("ascii")).hexdigest() if target else None


def sync_allocation_target_key(doc):
	"""Server-owned derived metadata; never accept a client-supplied key."""
	key = allocation_target_key(_value(doc, "external_property_id")) if _value(doc, "provider") == "Beds24" else None
	setter = getattr(doc, "set", None)
	if callable(setter):
		setter("beds24_target_key", key)
	elif isinstance(doc, dict):
		doc["beds24_target_key"] = key
	else:
		setattr(doc, "beds24_target_key", key)
	return key


def _allocation_target_index():
	index = frappe.db.get_column_index("tabChannel Manager Connection", "beds24_target_key")
	name = _value(index, "Key_name") if index else None
	if name not in ("beds24_target_key", "beds24_target_key_index"):
		frappe.throw("The allocation target index is unavailable. Complete the metadata migration before continuing.", AllocationTargetConflict)
	return name


_TARGET_QUERIES = {
	"beds24_target_key": """SELECT name, external_property_id, inventory_scope
		FROM `tabChannel Manager Connection` FORCE INDEX (`beds24_target_key`)
		WHERE beds24_target_key=%s ORDER BY name FOR UPDATE""",
	"beds24_target_key_index": """SELECT name, external_property_id, inventory_scope
		FROM `tabChannel Manager Connection` FORCE INDEX (`beds24_target_key_index`)
		WHERE beds24_target_key=%s ORDER BY name FOR UPDATE""",
}


def assert_allocation_target_exclusive(conn):
	"""Current-read remote single-writer gate, not user/network authorization.

	Call after the caller's Property -> current CMC locks, before mutation or
	HTTP. Pending configuration is checked against saved bindings too. Other
	bindings count even while inactive; retirement/history migration is outside
	this feature. Conflicting row-lock/deadlock errors propagate fail-closed.
	"""
	if _value(conn, "provider") != "Beds24":
		return
	explicit = _value(conn, "inventory_scope") == "Explicit Daily Rooms"
	target = _allocation_remote_id(_value(conn, "external_property_id"))
	if target is None:
		if explicit:
			frappe.throw("Explicit daily allocation requires a positive numeric Beds24 Property ID.", AllocationTargetConflict)
		return  # preserve the existing all-Legacy validation/transport path
	key = allocation_target_key(target)
	if _value(conn, "beds24_target_key") != key:
		frappe.throw("Allocation target metadata is unavailable or stale. Reload after completing the metadata migration.", AllocationTargetConflict)
	name = _value(conn, "name")
	stored = frappe.db.get_value(CONNECTION, name,
		["provider", "external_property_id", "beds24_target_key"], as_dict=True, for_update=True) if name else None
	if stored:
		stored_key = allocation_target_key(_value(stored, "external_property_id")) if _value(stored, "provider") == "Beds24" else None
		if _value(stored, "beds24_target_key") != stored_key:
			frappe.throw("Stored allocation target metadata requires migration before this binding can be used.", AllocationTargetConflict)
	# Force an exact indexed equality lookup. A missing/unknown index refuses
	# admission instead of falling back to a table-wide locking expression.
	index = _allocation_target_index()
	rows = frappe.db.sql(_TARGET_QUERIES[index], (key,), as_dict=True)
	bindings = [row for row in rows if _allocation_remote_id(_value(row, "external_property_id")) == target]
	if not explicit and not any(_value(row, "inventory_scope") == "Explicit Daily Rooms" for row in bindings):
		return
	# The proposed current document counts once whether it is already saved,
	# being changed, or is a brand-new connection with a generated draft name.
	if any(_value(row, "name") != name for row in bindings):
		frappe.throw("An explicit Beds24 allocation requires an exclusive remote property binding. Resolve duplicate bindings before continuing.", AllocationTargetConflict)


def _value(doc, field):
	return doc.get(field) if hasattr(doc, "get") else getattr(doc, field, None)


def _deny(message="Beds24 connection scope is not authorized."):
	frappe.throw(message, frappe.PermissionError)


def _user(user=None):
	return user or frappe.session.user


def _is_it_admin(user=None):
	user = _user(user)
	return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def _grants(user, doctype):
	# Explicit grants are required even if Frappe would normally give an
	# unscoped Hotel Admin all records. Read the grant rows, never secrets.
	rows = frappe.get_all("User Permission", filters={"user": user, "allow": doctype},
	                      fields=["for_value", "applicable_for", "apply_to_all_doctypes"])
	return {_value(row, "for_value") for row in rows
	        if _value(row, "for_value") and (_value(row, "apply_to_all_doctypes")
	            or _value(row, "applicable_for") in (None, "", CONNECTION))}


def _scope(doc):
	return tuple(str(_value(doc, field) or "").strip() for field in SCOPE_FIELDS)


def _seal(doc):
	return hashlib.sha256(json.dumps(["beds24-scope-v1", *_scope(doc)],
	                                separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def _stored(doc):
	name = _value(doc, "name")
	if not name:
		return None
	return frappe.db.get_value(CONNECTION, name,
	                           [*SCOPE_FIELDS, "beds24_scope_binding"], as_dict=True)


def _assert_binding_fields(doc):
	company, prop, provider, external_id = _scope(doc)
	if provider != "Beds24" or not company or not prop or not external_id.isdecimal() \
			or int(external_id) <= 0:
		_deny("Beds24 requires a Company, Property and positive Beds24 Property ID.")
	company_row = frappe.db.get_value(COMPANY, company, ["name", "disabled"], as_dict=True)
	property_row = frappe.db.get_value("Property", prop, ["company", "disabled"], as_dict=True)
	if not company_row or _value(company_row, "disabled") or not property_row \
			or _value(property_row, "disabled") or _value(property_row, "company") != company:
		_deny("Beds24 Company and Property binding is missing, disabled or mismatched.")
	return company, prop


def assert_connection_binding(conn):
	"""Check only persisted scope, suitable *before* public webhook auth.

	This is not user authorization and must not authorize a network call or
	booking mutation by itself. A webhook must authenticate separately and
	queue work; the worker uses ``assert_connection_scope(background=True)``.
	"""
	company, prop = _assert_binding_fields(conn)
	stored = _stored(conn)
	if not stored or _scope(stored) != _scope(conn):
		_deny("Beds24 connection no longer matches its saved scope.")
	binding = _value(stored, "beds24_scope_binding")
	if not binding or binding != _seal(stored):
		_deny("Save a securely scoped Beds24 connection before using its credentials.")
	return company, prop


def _assert_staff(company, prop, user=None):
	user = _user(user)
	if _is_it_admin(user):
		return
	if user == "Guest" or "Hotel Admin" not in frappe.get_roles(user) \
			or company not in _grants(user, COMPANY) or prop not in _grants(user, "Property"):
		_deny()


def assert_connection_scope(conn, user=None, background=False):
	"""Guard before password reads and requests, including every refresh.

	Only server jobs in a non-HTTP context may bypass staff grants. The
	boolean is passed by internal workers, never accepted from endpoint input.
	Public webhook handlers must use ``assert_connection_binding`` instead.
	"""
	company, prop = assert_connection_binding(conn)
	if background:
		if getattr(frappe.local, "request", None):
			_deny("Beds24 background access is unavailable in an HTTP request.")
		# Frappe execute_job sets local.job. A bench console, staff or Guest
		# session does not acquire worker privileges from this boolean alone.
		if not getattr(frappe.local, "job", None):
			_deny("Beds24 background access requires a trusted server job.")
		return
	_assert_staff(company, prop, user)


def _has_stored_secret(name):
	if not name:
		return False
	# __Auth stores Frappe Password fields encrypted. Query only presence;
	# neither encrypted nor decrypted credential values are loaded here.
	return bool(frappe.db.sql("""SELECT `name` FROM `__Auth`
		WHERE `doctype`=%s AND `name`=%s AND `encrypted`=1
		AND `fieldname` IN (%s, %s, %s) LIMIT 1""", (CONNECTION, name, *SECRET_FIELDS)))


def validate_connection(doc, method=None):
	"""Protect generic REST/Desk saves, not just Kamra's custom endpoint."""
	old = _stored(doc)
	if _value(doc, "provider") != "Beds24" and (not old or _value(old, "provider") != "Beds24"):
		return
	if not _is_it_admin():
		_deny("Only an IT administrator can create or update Beds24 connections.")
	old_binding = _value(old, "beds24_scope_binding") if old else None
	if old_binding and (old_binding != _seal(old) or old_binding != _seal(doc)):
		_deny("A credential-bound Beds24 connection cannot be reassigned. Create a new connection.")
	if old and _scope(old) != _scope(doc):
		if _has_stored_secret(_value(doc, "name")):
			_deny("Clear legacy credentials before assigning a new Beds24 connection scope.")
		if _value(old, "company") != _value(doc, "company") and not _is_it_admin():
			_deny("Only an IT administrator can change a connection's Company.")
	company, prop = _assert_binding_fields(doc)
	_assert_staff(company, prop)
	sync_allocation_target_key(doc)
	# The server owns this field: ignore attempts to replace or erase the
	# seal through raw REST. Seal before Frappe writes Password fields.
	doc.beds24_scope_binding = old_binding or _seal(doc)


def validate_property_company(doc, method=None):
	"""Company assignment is explicit and IT managed; never guess a backfill."""
	old = None if doc.is_new() else frappe.db.get_value("Property", doc.name, "company")
	company = _value(doc, "company")
	if (old or "") == (company or ""):
		return
	if not _is_it_admin():
		_deny("Only an IT administrator can assign a Property's Company.")
	if company and not frappe.db.exists(COMPANY, {"name": company, "disabled": 0}):
		_deny("Assign an enabled PMS Company.")
	if not doc.is_new() and frappe.db.exists(CONNECTION, {"provider": "Beds24", "property": doc.name}):
		_deny("A Property with Beds24 connections cannot be reassigned to another Company.")


def assert_property_rename_allowed(old_name):
	if frappe.db.exists(CONNECTION, {"provider": "Beds24", "property": old_name}):
		_deny("A Property with Beds24 connections cannot be renamed or merged.")


def assert_mapping_scope(doc):
	"""Authorize both old and proposed targets before map save/delete.

	Checking only the new link would allow stealing another tenant's mapping
	by moving it into an owned connection. Non-Beds24 providers keep their
	existing generic property guards.
	"""
	connections = {_value(doc, "connection")}
	if not doc.is_new():
		connections.add(frappe.db.get_value("Channel Room Mapping", doc.name, "connection"))
	for name in connections - {None, ""}:
		conn = frappe.get_doc(CONNECTION, name)
		if _value(conn, "provider") == "Beds24":
			assert_connection_scope(conn)


def company_query_conditions(user=None, doctype=None):
	user = _user(user)
	if _is_it_admin(user):
		return ""
	allowed = _grants(user, COMPANY)
	if user == "Guest" or "Hotel Admin" not in frappe.get_roles(user) or not allowed:
		return "1=0"
	values = ", ".join(frappe.db.escape(v) for v in sorted(allowed))
	return f"`tabPMS Company`.`name` IN ({values})"


def company_has_permission(doc, ptype=None, user=None, debug=False):
	user = _user(user)
	if _is_it_admin(user):
		return True
	return (ptype in (None, "read", "select", "report") and "Hotel Admin" in frappe.get_roles(user)
	        and _value(doc, "name") in _grants(user, COMPANY))


def connection_has_permission(doc, ptype=None, user=None, debug=False):
	"""Combine with existing generic property permissions for other providers."""
	if _value(doc, "provider") != "Beds24":
		return True
	if ptype in ("create", "write", "delete", "import", "share", "configure") and not _is_it_admin(user):
		return False
	try:
		company, prop = _assert_binding_fields(doc)
		_assert_staff(company, prop, user)
		return True
	except frappe.PermissionError:
		return False


def connection_query_conditions(user=None, doctype=None):
	user = _user(user)
	if _is_it_admin(user):
		return ""
	companies, properties = _grants(user, COMPANY), _grants(user, "Property")
	table = "`tabChannel Manager Connection`"
	other = f"COALESCE({table}.`provider`, '') != 'Beds24'"
	if user == "Guest" or "Hotel Admin" not in frappe.get_roles(user) or not companies or not properties:
		return other
	company_values = ", ".join(frappe.db.escape(v) for v in sorted(companies))
	property_values = ", ".join(frappe.db.escape(v) for v in sorted(properties))
	return (f"({other} OR ({table}.`company` IN ({company_values})"
	        f" AND {table}.`property` IN ({property_values})"
	        f" AND EXISTS (SELECT 1 FROM `tabProperty` p JOIN `tabPMS Company` c"
	        f" ON c.`name`=p.`company` WHERE p.`name`={table}.`property`"
	        f" AND p.`company`={table}.`company` AND p.`disabled`=0 AND c.`disabled`=0)))")


def record_has_permission(doc, ptype=None, user=None, debug=False):
	"""Metadata reads inherit both grants from their exact connection.

	Frappe controller hooks can deny only; DocPerm still determines which
	roles and operations are allowed. A copied Property/company on a metadata
	row cannot grant access to a connection belonging to a different tenant.
	"""
	if _value(doc, "doctype") not in SCOPED_RECORDS:
		return False
	row = frappe.db.get_value(CONNECTION, _value(doc, "connection"),
	                          [*SCOPE_FIELDS, "beds24_scope_binding"], as_dict=True)
	if not row:
		return False
	if _value(row, "provider") != "Beds24":
		return _value(doc, "doctype") in CONDITIONAL_RECORDS
	if (_value(doc, "doctype") in PROPERTY_RECORDS and _value(doc, "property") != _value(row, "property")) \
			or (_value(doc, "doctype") == "Beds24 DEV Snapshot"
			    and _value(doc, "company") != _value(row, "company")):
		return False
	try:
		company, prop = _assert_binding_fields(row)
		_assert_staff(company, prop, user)
		return True
	except frappe.PermissionError:
		return False


def record_query_conditions(user=None, doctype=None):
	# Doctype is interpolated only after a fixed allowlist. All identifiers
	# are source constants and all User Permission values are SQL escaped.
	if doctype not in SCOPED_RECORDS:
		return "1=0"
	user = _user(user)
	table = f"`tab{doctype}`"
	company_clause = f" AND {table}.`company`=cn.`company`" if doctype == "Beds24 DEV Snapshot" else ""
	property_clause = f" AND {table}.`property`=cn.`property`" if doctype in PROPERTY_RECORDS else ""
	other = (f"EXISTS (SELECT 1 FROM `tabChannel Manager Connection` other_cn"
	         f" WHERE other_cn.`name`={table}.`connection` AND COALESCE(other_cn.`provider`, '')!='Beds24')") \
		if doctype in CONDITIONAL_RECORDS else "1=0"
	grant_clause = ""
	if not _is_it_admin(user):
		companies, properties = _grants(user, COMPANY), _grants(user, "Property")
		if user == "Guest" or "Hotel Admin" not in frappe.get_roles(user) or not companies or not properties:
			return other
		company_values = ", ".join(frappe.db.escape(v) for v in sorted(companies))
		property_values = ", ".join(frappe.db.escape(v) for v in sorted(properties))
		grant_clause = f" AND cn.`company` IN ({company_values}) AND cn.`property` IN ({property_values})"
	return (f"({other} OR EXISTS (SELECT 1 FROM `tabChannel Manager Connection` cn"
	        f" JOIN `tabProperty` p ON p.`name`=cn.`property`"
	        f" JOIN `tabPMS Company` c ON c.`name`=cn.`company`"
	        f" WHERE cn.`name`={table}.`connection` AND cn.`provider`='Beds24'"
	        f" AND p.`company`=cn.`company`{property_clause}"
	        f" AND p.`disabled`=0 AND c.`disabled`=0{company_clause}{grant_clause}))")
