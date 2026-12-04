"""Owned Stay add-on classification and canonical PMS tax quotes.

Stay remains the base-price master. This module maps to existing PMS income
categories and runs the established folio calculator; no supply/payment is
posted by these endpoints, and no public Experience price is enabled.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from hashlib import sha256

import frappe

from kamra.authz import act_as, require_perm
from kamra.service_accounts import account_for
from kamra.stay_booking import _atomic, _integer, _lock, _minor, _uuid
from kamra.stay_connector import _property, _stamp

_MAPPING_TOKEN = object()


def assert_mapping_writer():
	if frappe.flags.get("stay_tax_mapping_token") is not _MAPPING_TOKEN:
		frappe.throw("Map Stay add-ons through the scoped integration.", frappe.PermissionError)


@contextmanager
def _mapping_writer():
	previous = frappe.flags.get("stay_tax_mapping_token")
	frappe.flags.stay_tax_mapping_token = _MAPPING_TOKEN
	try:
		yield
	finally:
		frappe.flags.stay_tax_mapping_token = previous


def _authorized(property):
	prop = _property(property, "stay.experiences")
	if frappe.conf.get("stay_connector_charges_enabled") not in (True, 1):
		frappe.throw("Stay add-on charge preparation is disabled.", frappe.PermissionError)
	if prop.currency != "THB":
		frappe.throw("Supported property home currency is required.")
	return prop, account_for().user


def _owned(property, user, source_scope, source_id):
	scope, source = _uuid(source_scope), _uuid(source_id)
	snapshot = frappe.get_doc(
		"Stay Experience Snapshot", sha256(property.encode()).hexdigest(), for_update=True
	)
	if snapshot.property != property or snapshot.account_user != user or snapshot.source_scope != scope:
		frappe.throw("Stay catalog is outside this connection.", frappe.PermissionError)
	name = sha256((snapshot.name + "\0" + source).encode()).hexdigest()
	exp = frappe.get_doc("Experience", name, for_update=True)
	if (
		exp.property != property
		or exp.stay_snapshot != snapshot.name
		or exp.stay_source_id != source
		or exp.stay_currency != snapshot.currency
		or snapshot.currency != "THB"
	):
		frappe.throw("Stay Experience source identity changed.", frappe.PermissionError)
	return snapshot, exp


def _category(property, name):
	# Existing canonical category validation admits only active incidental
	# revenue at this property/global scope, never rooms/payments/adjustments.
	from kamra.counter_income import _category as canonical_category

	return canonical_category(name, property)


def _mapping_result(doc, snapshot, exp):
	return {
		**_stamp(),
		"property": doc.property,
		"source_scope": snapshot.source_scope,
		"source_id": exp.stay_source_id,
		"income_category": doc.income_category,
		"revision": int(doc.revision),
		"request_digest": doc.request_digest,
	}


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def categories(property: str):
	_authorized(property)
	from kamra.counter_income import counter_income_categories
	from kamra.public_api import GUEST_AGENT

	with act_as(GUEST_AGENT):
		result = counter_income_categories(property)
	return {
		**_stamp(),
		"property": property,
		"currency": result["currency"],
		"categories": [
			{key: row[key] for key in ("name", "description", "charge_type", "default_tax_rate")}
			for row in result["rows"]
		],
	}


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def mappings(property: str, source_scope: str):
	_, user = _authorized(property)
	scope = _uuid(source_scope)
	snapshot = frappe.get_doc("Stay Experience Snapshot", sha256(property.encode()).hexdigest())
	if snapshot.account_user != user or snapshot.source_scope != scope or snapshot.property != property:
		frappe.throw("Stay catalog is outside this connection.", frappe.PermissionError)
	rows = frappe.get_all(
		"Stay Experience Tax Mapping",
		filters={"property": property, "account_user": user, "snapshot": snapshot.name},
		fields=["experience", "income_category", "revision", "request_digest"],
		limit_page_length=501,
	)
	if len(rows) > 500:
		frappe.throw("Bounded mapping list exceeded.")
	out = []
	for row in rows:
		exp = frappe.get_doc("Experience", row.experience)
		if exp.property != property or exp.stay_snapshot != snapshot.name:
			frappe.throw("Mapped Experience ownership changed.")
		out.append(
			{
				"source_id": exp.stay_source_id,
				"income_category": row.income_category,
				"revision": int(row.revision),
				"request_digest": row.request_digest,
			}
		)
	return {**_stamp(), "property": property, "source_scope": scope, "items": out}


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def map_category(property: str, source_scope: str, source_id: str, income_category: str, revision):
	_, user = _authorized(property)
	revision = _integer(revision)
	if (
		revision < 1
		or not isinstance(income_category, str)
		or not income_category
		or len(income_category) > 140
	):
		frappe.throw("Explicit income category and positive mapping revision required.")
	with _atomic(), _mapping_writer():
		_lock(property)
		snapshot, exp = _owned(property, user, source_scope, source_id)
		_category(property, income_category)
		payload = {
			"property": property,
			"source_scope": snapshot.source_scope,
			"source_id": exp.stay_source_id,
			"income_category": income_category,
			"revision": revision,
		}
		digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
		exists = frappe.db.exists("Stay Experience Tax Mapping", exp.name)
		if exists:
			doc = frappe.get_doc("Stay Experience Tax Mapping", exp.name, for_update=True)
			if doc.property != property or doc.account_user != user or doc.snapshot != snapshot.name:
				frappe.throw("Stay classification owner changed.", frappe.PermissionError)
			if revision == int(doc.revision) and digest == doc.request_digest:
				return _mapping_result(doc, snapshot, exp)
			if revision <= int(doc.revision):
				frappe.throw("Stale or changed mapping replay.")
		else:
			doc = frappe.get_doc(
				dict(
					doctype="Stay Experience Tax Mapping",
					property=property,
					account_user=user,
					snapshot=snapshot.name,
					experience=exp.name,
				)
			)
		doc.update(dict(income_category=income_category, revision=revision, request_digest=digest))
		if exists:
			doc.save(ignore_permissions=True)
		else:
			doc.insert(ignore_permissions=True)
		return _mapping_result(doc, snapshot, exp)


def _quote(property, user, source_scope, source_id, revision, quantity):
	snapshot, exp = _owned(property, user, source_scope, source_id)
	revision, quantity = _integer(revision), _integer(quantity, 50)
	if (
		revision != int(snapshot.revision)
		or int(exp.stay_revision) != revision
		or not exp.stay_source_active
		or quantity < 1
		or int(exp.stay_amount_minor) <= 0
	):
		frappe.throw("Fresh active Stay source and positive bounded quantity required.")
	mapping = frappe.get_doc("Stay Experience Tax Mapping", exp.name, for_update=True)
	if mapping.property != property or mapping.account_user != user or mapping.snapshot != snapshot.name:
		frappe.throw("Stay classification is outside this connection.", frappe.PermissionError)
	code = _category(property, mapping.income_category)
	from kamra.api import _check_charge_amount_and_tax, _resolve_charge_gst
	from kamra.counter_income import _rate, _recalculate_counter

	amount_minor = int(exp.stay_amount_minor) * quantity
	if amount_minor > 2147483647:
		frappe.throw("Add-on amount exceeds supported bounds.")
	base = amount_minor / 100
	rate = _rate(
		_resolve_charge_gst(
			property,
			code.charge_type,
			exp.experience_name,
			int(code.is_alcohol or 0),
			float(_rate(code.default_tax_rate or 0)),
		)
	)
	_check_charge_amount_and_tax(property, base, rate)
	# The existing Counter calculator supplies the same half-up-cent policy
	# that the canonical standalone writer uses. This document is never saved.
	draft = frappe.get_doc(dict(doctype="Folio", property=property, folio_type="Counter"))
	draft.append("charges", dict(qty=1, amount=base, rate=base, gst_rate=float(rate)))
	_recalculate_counter(draft)
	values = {
		"property": property,
		"source_scope": snapshot.source_scope,
		"source_id": exp.stay_source_id,
		"source_revision": revision,
		"mapping_revision": int(mapping.revision),
		"quantity": quantity,
		"income_category": code.name,
		"charge_type": code.charge_type,
		"is_alcohol": int(code.is_alcohol or 0),
		"currency": snapshot.currency,
		"base_amount_minor": amount_minor,
		"tax_rate": format(rate, "f"),
		"tax_amount_minor": _minor(draft.tax_total),
		"amount_minor": _minor(draft.grand_total),
		"tax_basis": "pms_adds_tax",
		"name": exp.experience_name,
		"unit": exp.stay_unit,
	}
	values["request_digest"] = sha256(
		json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
	).hexdigest()
	return {**_stamp(), **values}


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def quote(property: str, source_scope: str, source_id: str, revision, quantity=1):
	_, user = _authorized(property)
	return _quote(property, user, source_scope, source_id, revision, quantity)
