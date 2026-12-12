"""Travigo Stay guided Full Sync pairing (System Manager).

Stay starts a pending request and opens PMS at /kamra/marketplace/stay-requests with
a short code and one-time completion secret. Approving creates a scoped
service account and posts credentials to Stay's public complete callback.
Secrets are never shown in PMS UI responses after the Stay callback succeeds.
"""

from __future__ import annotations

import json
from urllib.parse import urlparse

import frappe
import requests
from frappe import _
from frappe.utils import get_url, now_datetime

from kamra import service_accounts as sa
from kamra.authz import require_it_admin, require_perm
from kamra.savings import log_action
from kamra.service_accounts import account_for

CAP_TO_SCOPE = {
	"catalog": "stay.catalog",
	"bookings": "stay.bookings",
	"receipts": "stay.receipts",
	"addons": "stay.experiences",
	"charges": "stay.charges",
	"prepaid": "stay.prepaid",
	"vouchers": "stay.vouchers",
}

CAP_LABELS = {
	"catalog": "อ่านห้องและราคา",
	"bookings": "จอง/ยืนยัน/ยกเลิกผ่าน Stay",
	"receipts": "ลงใบเสร็จเข้า folio",
	"addons": "ซิงก์บริการเสริม",
	"charges": "ชาร์จบริการ",
	"prepaid": "เงินล่วงหน้า",
	"vouchers": "วาวเชอร์",
}

DOCTYPE = "Stay Connection"


def _connector_enabled() -> bool:
	return frappe.conf.get("stay_connector_enabled") in (True, 1)


def _complete_url() -> str:
	url = (frappe.conf.get("stay_pairing_complete_url") or "").strip()
	if not url:
		frappe.throw(_("Stay pairing complete URL is not configured."), frappe.ValidationError)
	parsed = urlparse(url)
	if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
		frappe.throw(_("Stay pairing complete URL must be public HTTPS."), frappe.ValidationError)
	return url


def _revoke_url() -> str:
	complete = _complete_url()
	if complete.endswith("/complete"):
		return complete[: -len("/complete")] + "/revoke"
	frappe.throw(_("Stay pairing revoke URL could not be derived from complete URL."), frappe.ValidationError)


def _pms_origin() -> str:
	host = (frappe.conf.get("host_name") or get_url() or "").rstrip("/")
	parsed = urlparse(host if "://" in host else "https://" + host)
	if parsed.scheme != "https" or not parsed.hostname:
		frappe.throw(_("PMS host_name must be public HTTPS for Stay pairing."), frappe.ValidationError)
	return f"{parsed.scheme}://{parsed.hostname}" + (f":{parsed.port}" if parsed.port else "")


def _parse_caps(raw) -> list[str]:
	if raw is None:
		return []
	if isinstance(raw, (list, tuple, set)):
		items = list(raw)
	else:
		text = str(raw).strip()
		if not text:
			return []
		if text.startswith("["):
			try:
				items = json.loads(text)
			except (TypeError, ValueError):
				items = text.replace(",", " ").split()
		else:
			items = text.replace(",", " ").split()
	out = []
	seen = set()
	for item in items:
		cap = str(item).strip()
		if cap in CAP_TO_SCOPE and cap not in seen:
			seen.add(cap)
			out.append(cap)
	return out


def _scopes_for(caps: list[str]) -> list[str]:
	scopes = []
	seen = set()
	for cap in caps:
		scope = CAP_TO_SCOPE[cap]
		if scope not in seen:
			seen.add(scope)
			scopes.append(scope)
	if "stay.catalog" not in scopes:
		frappe.throw(_("Stay catalog access is required."), frappe.PermissionError)
	return scopes


def _properties_with_currency() -> list[dict]:
	return frappe.get_all(
		"Property",
		filters={"disabled": 0},
		fields=["name", "property_name", "currency"],
		order_by="property_name asc",
	)


def _confirm_matches(doc, confirm_name: str | None) -> bool:
	confirm = (confirm_name or "").strip()
	return bool(confirm) and confirm in (doc.pms_property, doc.stay_property_label, doc.name)


@frappe.whitelist()
@require_it_admin
def request_context(code: str | None = None, caps: str | list | None = None,
                    currency: str | None = None, mode: str | None = None,
                    stay_property: str | None = None) -> dict:
	"""Approve screen context. Capabilities come from Stay's deep link."""
	requested = _parse_caps(caps)
	currency = (currency or "").strip().upper()
	stay_property = (stay_property or "").strip()
	mode = (mode or "").strip() or ("full_sync" if len(requested) > 1 else "read_only")
	props = _properties_with_currency()
	default = []
	if stay_property:
		default = [p["name"] for p in props if p["name"] == stay_property]
	if not default and currency:
		default = [p["name"] for p in props if (p.get("currency") or "").upper() == currency][:1]
	return {
		"connector_enabled": _connector_enabled(),
		"code": (code or "").strip(),
		"mode": mode,
		"currency": currency,
		"stay_property": stay_property,
		"requested_capabilities": [
			{"capability": c, "label": CAP_LABELS[c], "scope": CAP_TO_SCOPE[c]} for c in requested
		],
		"properties": props,
		"default_properties": default,
		"capability_labels": CAP_LABELS,
	}


def _post_stay(url: str, payload: dict) -> dict:
	try:
		resp = requests.post(url, json=payload, timeout=20, allow_redirects=False)
	except requests.RequestException:
		frappe.throw(_("Could not reach Stay to finish pairing."), frappe.ValidationError)
	if resp.status_code >= 400:
		message = ""
		try:
			body = resp.json()
			message = body.get("message") or body.get("error") or ""
		except ValueError:
			message = (resp.text or "")[:200]
		frappe.throw(
			_("Stay rejected the pairing: {0}").format(message or resp.status_code),
			frappe.ValidationError,
		)
	try:
		body = resp.json()
	except ValueError:
		return {}
	return body.get("data") or body.get("message") or body


def _post_stay_complete(payload: dict) -> dict:
	return _post_stay(_complete_url(), payload)


def _mark_revoked(doc) -> None:
	if doc.service_account and frappe.db.exists("Kamra Service Account", doc.service_account):
		sa.revoke_service_account(doc.service_account)
	doc.db_set({"status": "Revoked", "disconnect_token": ""})


@frappe.whitelist(methods=["POST"])
@require_it_admin
def approve(pair_code: str, completion_secret: str, properties: str | list,
            capabilities: str | list | None = None, currency: str | None = None,
            stay_property: str | None = None, mode: str | None = None) -> dict:
	"""Create a scoped Stay service account and complete pairing on Stay."""
	if not _connector_enabled():
		frappe.throw(_("ให้ System Manager เปิด Stay Connector ใน PMS ก่อน"), frappe.PermissionError)
	pair_code = (pair_code or "").strip()
	completion_secret = (completion_secret or "").strip()
	if not pair_code or not completion_secret:
		frappe.throw(_("Pairing code and secret are required."))
	caps = _parse_caps(capabilities)
	if not caps:
		frappe.throw(_("Pick at least one Stay capability."))
	scopes = _scopes_for(caps)
	properties = sa._parse(properties)
	if not properties:
		frappe.throw(_("Pick at least one property."))
	currency = (currency or "").strip().upper()
	rows = {p["name"]: p for p in _properties_with_currency()}
	missing = [p for p in properties if p not in rows]
	if missing:
		frappe.throw(_("Unknown property: {0}").format(", ".join(missing)))
	for name in properties:
		prop_currency = (rows[name].get("currency") or "").upper()
		if currency and prop_currency and prop_currency != currency:
			frappe.throw(_("สกุลเงินไม่ตรงกับ Stay"), frappe.PermissionError)
	mapped = stay_property if stay_property in properties else properties[0]
	if currency and (rows[mapped].get("currency") or "").upper() != currency:
		frappe.throw(_("สกุลเงินไม่ตรงกับ Stay"), frappe.PermissionError)

	existing = frappe.db.get_value(DOCTYPE, {"pair_code": pair_code, "status": "Active"}, "name")
	if existing:
		frappe.throw(_("This pairing code is already connected."))

	# Validate origin before creating an account so a bad host_name cannot orphan keys.
	origin = _pms_origin()
	account_name = f"Travigo Stay · {mapped}"
	acct = sa.create_service_account(account_name, scopes, properties)
	try:
		stay_out = _post_stay_complete({
			"pair_code": pair_code,
			"completion_secret": completion_secret,
			"base_url": origin,
			"api_key": acct["api_key"],
			"api_secret": acct["api_secret"],
			"pms_property": mapped,
			"currency": currency or rows[mapped].get("currency") or "",
			"granted_capabilities": caps,
		})
	except Exception:
		sa.revoke_service_account(acct["name"])
		raise

	disconnect_token = ""
	if isinstance(stay_out, dict):
		disconnect_token = (stay_out.get("disconnect_token") or "").strip()

	try:
		doc = frappe.get_doc({
			"doctype": DOCTYPE,
			"pair_code": pair_code,
			"status": "Active",
			"mode": (mode or "").strip() or "full_sync",
			"stay_property_label": (stay_property or "").strip(),
			"pms_property": mapped,
			"currency": currency or rows[mapped].get("currency") or "",
			"capabilities": json.dumps(caps),
			"properties": json.dumps(properties),
			"service_account": acct["name"],
			"disconnect_token": disconnect_token,
			"connected_on": now_datetime(),
		}).insert(ignore_permissions=True)
	except Exception:
		sa.revoke_service_account(acct["name"])
		raise

	log_action(
		"stay_pairing.approved", DOCTYPE, doc.name, property=mapped,
		rationale=f"Stay paired: {', '.join(caps)} at {', '.join(properties)}",
		channel="API",
	)
	return {
		"ok": True,
		"name": doc.name,
		"pms_property": mapped,
		"properties": properties,
		"capabilities": caps,
		"service_account": acct["name"],
		"status": "Active",
	}


@frappe.whitelist(methods=["POST"])
@require_it_admin
def reject(pair_code: str, completion_secret: str, reason: str | None = None) -> dict:
	"""Reject a Stay pairing request and notify Stay."""
	pair_code = (pair_code or "").strip()
	completion_secret = (completion_secret or "").strip()
	if not pair_code or not completion_secret:
		frappe.throw(_("Pairing code and secret are required."))
	_post_stay_complete({
		"pair_code": pair_code,
		"completion_secret": completion_secret,
		"rejected": True,
		"rejection_reason": (reason or "").strip() or "คำขอถูกปฏิเสธที่ PMS",
	})
	log_action(
		"stay_pairing.rejected", DOCTYPE, None,
		rationale=f"Rejected Stay pair {pair_code}",
		channel="API",
	)
	return {"ok": True, "status": "rejected"}


@frappe.whitelist()
@require_it_admin
def list_connections() -> list[dict]:
	rows = frappe.get_all(
		DOCTYPE,
		fields=["name", "pair_code", "status", "mode", "stay_property_label", "pms_property",
		        "currency", "capabilities", "properties", "service_account", "connected_on"],
		order_by="modified desc",
	)
	for row in rows:
		row["capabilities"] = _parse_caps(row.get("capabilities"))
		row["properties"] = sa._parse(row.get("properties"))
		row["capability_labels"] = [CAP_LABELS.get(c, c) for c in row["capabilities"]]
	return rows


@frappe.whitelist(methods=["POST"])
@require_it_admin
def revoke(name: str, confirm_name: str | None = None) -> dict:
	"""Revoke the Stay service account, notify Stay, and mark the local connection inactive."""
	doc = frappe.get_doc(DOCTYPE, name)
	if not _confirm_matches(doc, confirm_name):
		frappe.throw(_("Type the property name to revoke the connection."))
	token = ""
	if hasattr(doc, "get_password"):
		try:
			token = (doc.get_password("disconnect_token") or "").strip()
		except Exception:
			token = ""
	if not token:
		token = (getattr(doc, "disconnect_token", None) or "").strip()
	if token:
		try:
			_post_stay(_revoke_url(), {
				"pair_code": doc.pair_code,
				"disconnect_token": token,
			})
		except Exception:
			# Stay may already be disconnected; still revoke the local SA.
			pass
	_mark_revoked(doc)
	log_action(
		"stay_pairing.revoked", DOCTYPE, doc.name, property=doc.pms_property,
		rationale=f"Revoked Stay connection {doc.pair_code}",
		channel="API",
	)
	return {"ok": True, "name": doc.name, "status": "Revoked"}


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def revoke_self(pair_code: str | None = None) -> dict:
	"""Stay-authenticated disconnect: revoke the Stay Connection for this service account."""
	account = account_for()
	if not account or not account.enabled:
		frappe.throw(_("A Stay service account is required."), frappe.PermissionError)
	pair_code = (pair_code or "").strip()
	filters = {"service_account": account.name, "status": "Active"}
	if pair_code:
		filters["pair_code"] = pair_code
	name = frappe.db.get_value(DOCTYPE, filters, "name")
	if not name:
		frappe.throw(_("No active Stay connection for this account."), frappe.ValidationError)
	doc = frappe.get_doc(DOCTYPE, name)
	_mark_revoked(doc)
	log_action(
		"stay_pairing.revoked_by_stay", DOCTYPE, doc.name, property=doc.pms_property,
		rationale=f"Stay revoked connection {doc.pair_code}",
		channel="API",
	)
	return {"ok": True, "name": doc.name, "status": "Revoked"}
