"""Stay-owned add-on snapshots in Experiences, never a second selling catalog."""

from __future__ import annotations

import json
import unicodedata
from contextlib import contextmanager
from hashlib import sha256

import frappe

from kamra.authz import require_perm
from kamra.service_accounts import account_for
from kamra.stay_booking import _atomic, _integer, _lock, _uuid
from kamra.stay_connector import _property, _stamp

_WRITE_TOKEN = object()


@contextmanager
def _writing():
	previous = frappe.flags.get("stay_experience_write_token")
	frappe.flags.stay_experience_write_token = _WRITE_TOKEN
	try:
		yield
	finally:
		frappe.flags.stay_experience_write_token = previous


def assert_writer():
	if frappe.flags.get("stay_experience_write_token") is not _WRITE_TOKEN:
		frappe.throw(
			"This Experience is managed in Travigo Stay. Sync changes from Stay.", frappe.PermissionError
		)


def _text(value, limit, required=True):
	if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
		frappe.throw("Stay add-on text is invalid.")
	if any(unicodedata.category(c).startswith("C") and c not in "\n\t" for c in value):
		frappe.throw("Stay add-on text contains control characters.")
	return value


def _rows(items):
	if isinstance(items, str):
		items = json.loads(items)
	if not isinstance(items, list) or len(items) > 500:
		frappe.throw("Send a complete bounded add-on snapshot.")
	rows, seen = [], set()
	for item in items:
		if not isinstance(item, dict) or set(item) != {
			"source_id",
			"name",
			"description",
			"unit",
			"amount_minor",
			"active",
		}:
			frappe.throw("Unexpected Stay add-on fields.")
		source = _uuid(item["source_id"])
		if source in seen or type(item["active"]) is not bool:
			frappe.throw("Duplicate source or invalid active state.")
		seen.add(source)
		rows.append(
			dict(
				source_id=source,
				name=_text(item["name"], 140),
				description=_text(item["description"], 1000, False),
				unit=_text(item["unit"], 80),
				amount_minor=_integer(item["amount_minor"]),
				active=item["active"],
			)
		)
	return sorted(rows, key=lambda row: row["source_id"])


def _result(doc):
	return {
		**_stamp(),
		"property": doc.property,
		"source_scope": doc.source_scope,
		"revision": int(doc.revision),
		"request_digest": doc.request_digest,
		"currency": doc.currency,
		"count": int(doc.item_count),
		"status": "projected",
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def sync(property: str, source_scope: str, revision, currency: str, items):
	prop = _property(property, "stay.experiences")
	if frappe.conf.get("stay_connector_experiences_enabled") not in (True, 1):
		frappe.throw("Stay Experience sync is disabled.", frappe.PermissionError)
	source_scope, revision = _uuid(source_scope), _integer(revision)
	if revision < 1 or currency != prop.currency or currency != "THB":
		frappe.throw("A positive revision and supported property currency are required.")
	rows = _rows(items)
	payload = dict(
		property=property, source_scope=source_scope, revision=revision, currency=currency, items=rows
	)
	digest = sha256(
		json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
	).hexdigest()
	user = account_for().user
	name = sha256(property.encode()).hexdigest()
	with _atomic(), _writing():
		_lock(property)
		exists = frappe.db.exists("Stay Experience Snapshot", name)
		if exists:
			doc = frappe.get_doc("Stay Experience Snapshot", name, for_update=True)
			if doc.source_scope != source_scope or doc.account_user != user or doc.currency != currency:
				frappe.throw(
					"This PMS property already belongs to another Stay source.", frappe.PermissionError
				)
			if revision < int(doc.revision) or (
				revision == int(doc.revision) and digest != doc.request_digest
			):
				frappe.throw("Stale or changed Stay snapshot; reconcile the original revision.")
			if revision == int(doc.revision):
				return _result(doc)
		else:
			doc = frappe.get_doc(
				dict(
					doctype="Stay Experience Snapshot",
					name=name,
					property=property,
					source_scope=source_scope,
					account_user=user,
					currency=currency,
				)
			)
		doc.update(dict(revision=revision, request_digest=digest, item_count=len(rows)))
		if exists:
			doc.save(ignore_permissions=True)
		else:
			doc.insert(ignore_permissions=True)
		present = set()
		for row in rows:
			key = sha256((name + "\0" + row["source_id"]).encode()).hexdigest()
			known = frappe.db.exists("Experience", key)
			exp = (
				frappe.get_doc("Experience", key, for_update=True)
				if known
				else frappe.get_doc(dict(doctype="Experience", name=key))
			)
			if known and (
				exp.property != property
				or exp.stay_snapshot != name
				or exp.stay_source_id != row["source_id"]
			):
				frappe.throw("Experience source ownership changed.")
			# The regular Experience price is not used: Stay owns base prices,
			# units and sellability; mapped charges use configured PMS tax. These rows cannot enter PMS's public booking basket.
			exp.update(
				dict(
					property=property,
					experience_name=row["name"],
					category="Other",
					description=row["description"],
					price=0,
					gst_rate=0,
					disabled=1,
					show_on_booking_page=0,
					stay_snapshot=name,
					stay_source_id=row["source_id"],
					stay_amount_minor=row["amount_minor"],
					stay_currency=currency,
					stay_unit=row["unit"],
					stay_source_active=int(row["active"]),
					stay_price_display=f"{currency} {row['amount_minor'] / 100:.2f} / {row['unit']}",
					stay_source="Travigo Stay",
					stay_revision=revision,
				)
			)
			if known:
				exp.save(ignore_permissions=True)
			else:
				exp.insert(ignore_permissions=True)
			present.add(key)
		for old in frappe.get_all("Experience", filters={"stay_snapshot": name}, pluck="name"):
			if old not in present:
				exp = frappe.get_doc("Experience", old, for_update=True)
				exp.stay_source_active = 0
				exp.stay_revision = revision
				exp.save(ignore_permissions=True)
		return _result(doc)
