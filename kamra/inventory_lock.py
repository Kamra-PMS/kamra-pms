"""Frappe v16 cooperative pre-save inventory lock extension.

Document._save checks freshness with a document row lock before validate or
before_validate. Those hooks are therefore too late to establish inventory
lock order. Install InventoryLockMixin with extend_doctype_class so Property
locks precede the framework save/insert path. No permission checks, version
checks or controller methods are bypassed; the caller owns the transaction.

This covers cooperative ORM save/insert, not raw SQL/db_set/delete_doc. Native
database concurrency and all non-ORM writers remain separate rollout gates.
"""

import frappe


_IDENTITY_FIELDS = {
	"Reservation": ("property", "room_type", "room"),
	"Nightly Sales Policy": ("property",),
	"Room": ("property", "room_type"),
	"Room Type": ("property",),
	"Room Block": ("property", "room"),
	"Channel Manager Connection": ("property",),
	"Channel Room Mapping": ("connection", "room_type"),
	"Apartment Lease": ("property", "room"),
	"Sellable Unit": ("property", "room_type"),
	"Group Booking": ("property",),
}


def _refuse(code):
	frappe.throw("Inventory pre-save lock refused: " + code, frappe.ValidationError)


def _identity(doctype, name, fields, *, for_update=False):
	if not name:
		return None
	row = frappe.db.get_value(doctype, name, list(fields), as_dict=True, for_update=for_update)
	return {key: row.get(key) for key in fields} if row else None


def _properties(row, dependencies, *, for_update=False):
	"""Resolve only bound identity metadata; never fetch booking/guest fields."""
	if not row:
		return set()
	properties = {row.get("property")} if row.get("property") else set()
	if row.get("connection"):
		name = row["connection"]
		prop = frappe.db.get_value("Channel Manager Connection", name, "property", for_update=for_update)
		if not prop:
			_refuse("bound_connection_missing")
		dependencies[("Channel Manager Connection", name)] = prop
		properties.add(prop)
	for field, doctype in (("room", "Room"), ("room_type", "Room Type")):
		if not row.get(field):
			continue
		key = (doctype, row[field])
		property = frappe.db.get_value(doctype, row[field], "property", for_update=for_update)
		if not property:
			_refuse("bound_inventory_missing")
		dependencies[key] = property
		properties.add(property)
	return properties


def lock_before_save(doc):
	"""Sorted old/new Property locks, then current identity verification.

	The initial identity/dependency reads are intentionally nonlocking. Once
	Properties are locked, a fresh locking read must match those hints. A
	concurrent move is refused; never acquire an unforeseen Property while
	already holding the document row. No caller-supplied flags skip this guard.
	"""
	fields = _IDENTITY_FIELDS.get(doc.doctype)
	if not fields:
		_refuse("unsupported_doctype")
	requested = {key: doc.get(key) for key in fields}
	old = _identity(doc.doctype, doc.get("name"), fields)
	dependencies = {}
	properties = _properties(requested, dependencies) | _properties(old, dependencies)
	if not properties:
		_refuse("property_missing")
	for property in sorted(properties):
		if not frappe.db.get_value("Property", property, "name", for_update=True):
			_refuse("property_missing")
	# These are current reads, not a repeatable-read transaction snapshot.
	current = _identity(doc.doctype, doc.get("name"), fields, for_update=True)
	if current != old:
		_refuse("identity_changed_retry")
	for (doctype, name), observed_property in sorted(dependencies.items()):
		current_property = frappe.db.get_value(doctype, name, "property", for_update=True)
		if current_property != observed_property or current_property not in properties:
			_refuse("bound_identity_changed_retry")
	# Moving a live policy's booking into legacy inventory cannot evade its
	# guard. Both old and requested Properties are already locked in order.
	if doc.doctype == "Reservation" and current and current.get("property") != requested.get("property"):
		from kamra.nightly_quota import enabled
		if enabled(current.get("property")) or enabled(requested.get("property")):
			_refuse("property_change_unsupported")
	return frozenset(properties)


class InventoryLockMixin:
	"""Use through the supported v16+ extend_doctype_class hook."""

	def _save(self, *args, **kwargs):
		lock_before_save(self)
		return super()._save(*args, **kwargs)

	def insert(self, *args, **kwargs):
		# _save dispatches new documents to self.insert. Rechecking here is
		# intentional and safe; direct insert callers receive the same guard.
		lock_before_save(self)
		return super().insert(*args, **kwargs)
