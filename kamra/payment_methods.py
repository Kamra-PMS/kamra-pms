"""Property local payment methods: Bank Transfer, PromptPay Dynamic QR, and K SHOP QR."""

from __future__ import annotations

import json
import re

import frappe

from kamra.authz import ADMIN, require_roles

FIELDS = (
	"bank_transfer_enabled",
	"bank_name",
	"bank_account_name",
	"bank_account_number",
	"bank_branch",
	"promptpay_enabled",
	"promptpay_id",
	"promptpay_account_name",
	"kshop_enabled",
	"kshop_label",
	"kshop_qr_image",
	"kshop_qr_payload",
)

CHECK_FIELDS = {"bank_transfer_enabled", "promptpay_enabled", "kshop_enabled"}


def _tlv(tag: str, value: str) -> str:
	return f"{tag}{len(value):02d}{value}"


def _crc16_ccitt(data: str) -> str:
	crc = 0xFFFF
	for b in data.encode("utf-8"):
		crc ^= b << 8
		for _ in range(8):
			if crc & 0x8000:
				crc = ((crc << 1) ^ 0x1021) & 0xFFFF
			else:
				crc = (crc << 1) & 0xFFFF
	return f"{crc:04X}"


def build_promptpay_payload(promptpay_id: str, amount: float | None = None) -> str:
	"""Build a standard Thai QR Payment (EMVCo MPM) PromptPay payload."""
	digits = re.sub(r"[^0-9]", "", str(promptpay_id or ""))
	if len(digits) == 10 and digits.startswith("0"):
		target_tag = "01"
		target_val = "0066" + digits[1:]
	elif len(digits) == 13:
		target_tag = "02"
		target_val = digits
	elif len(digits) == 15:
		target_tag = "03"
		target_val = digits
	else:
		raise ValueError(
			"PromptPay ID must be a 10-digit Thai mobile number, 13-digit National/Tax ID, or 15-digit e-Wallet ID."
		)

	amt = float(amount) if amount is not None and amount != "" else 0.0
	if amt < 0:
		raise ValueError("Amount cannot be negative.")

	merchant_info = _tlv("00", "A000000677010111") + _tlv(target_tag, target_val)

	parts = [
		_tlv("00", "01"),
		_tlv("01", "12" if amt > 0 else "11"),
		_tlv("29", merchant_info),
		_tlv("53", "764"),
	]
	if amt > 0:
		parts.append(_tlv("54", f"{amt:.2f}"))
	parts.append(_tlv("58", "TH"))

	body = "".join(parts) + "6304"
	return body + _crc16_ccitt(body)


def mask_promptpay_id(promptpay_id: str) -> str:
	digits = re.sub(r"[^0-9]", "", str(promptpay_id or ""))
	if len(digits) == 10:
		return f"{digits[:3]}-xxx-{digits[-4:]}"
	if len(digits) == 13:
		return f"{digits[:1]}-xxxx-xxxxx-{digits[-3:]}"
	if len(digits) > 4:
		return f"{'x' * (len(digits) - 4)}{digits[-4:]}"
	return digits


def _empty_settings(property: str) -> dict:
	return {
		"name": None,
		"property": property,
		"bank_transfer_enabled": 0,
		"bank_name": "",
		"bank_account_name": "",
		"bank_account_number": "",
		"bank_branch": "",
		"promptpay_enabled": 0,
		"promptpay_id": "",
		"promptpay_account_name": "",
		"kshop_enabled": 0,
		"kshop_label": "K SHOP QR",
		"kshop_qr_image": "",
		"kshop_qr_payload": "",
	}


def _serialize(doc) -> dict:
	out = {"name": doc.name, "property": doc.property}
	for f in FIELDS:
		val = getattr(doc, f, None)
		if f in CHECK_FIELDS:
			out[f] = int(bool(val))
		else:
			out[f] = val or ""
	if not out["kshop_label"]:
		out["kshop_label"] = "K SHOP QR"
	return out


@frappe.whitelist()
def get_property_payment_settings(property: str) -> dict:
	if not property:
		frappe.throw(frappe._("Property is required."))
	name = frappe.db.get_value("Property Payment Settings", {"property": property}, "name")
	if not name:
		return _empty_settings(property)
	doc = frappe.get_doc("Property Payment Settings", name)
	return _serialize(doc)


@frappe.whitelist()
@require_roles(*ADMIN)
def save_property_payment_settings(property: str, data: dict | str) -> dict:
	if not property:
		frappe.throw(frappe._("Property is required."))
	if isinstance(data, str):
		data = json.loads(data)
	if not isinstance(data, dict):
		frappe.throw(frappe._("Invalid settings payload."))

	name = frappe.db.get_value("Property Payment Settings", {"property": property}, "name")
	if name:
		doc = frappe.get_doc("Property Payment Settings", name)
	else:
		doc = frappe.new_doc("Property Payment Settings")
		doc.property = property

	for f in FIELDS:
		if f in data:
			if f in CHECK_FIELDS:
				setattr(doc, f, 1 if data[f] else 0)
			else:
				setattr(doc, f, data[f] or "")

	doc.save()
	return _serialize(doc)


@frappe.whitelist()
def generate_promptpay_qr(
	property: str,
	amount: float | str | None = None,
	folio: str | None = None,
) -> dict:
	if not property and folio:
		property = frappe.db.get_value("Folio", folio, "property")
	if not property:
		frappe.throw(frappe._("Property is required."))

	name = frappe.db.get_value("Property Payment Settings", {"property": property}, "name")
	if not name:
		frappe.throw(frappe._("PromptPay is not configured for this property."))
	doc = frappe.get_doc("Property Payment Settings", name)
	if not doc.promptpay_enabled or not doc.promptpay_id:
		frappe.throw(frappe._("PromptPay is not enabled for this property."))

	resolved_amount: float | None = None
	if amount is not None and amount != "":
		resolved_amount = float(amount)
	elif folio:
		bal = frappe.db.get_value("Folio", folio, "balance")
		if bal and float(bal) > 0:
			resolved_amount = float(bal)

	try:
		payload = build_promptpay_payload(doc.promptpay_id, resolved_amount)
	except ValueError as e:
		frappe.throw(str(e))

	return {
		"payload": payload,
		"amount": round(resolved_amount, 2) if resolved_amount and resolved_amount > 0 else 0.0,
		"currency": "THB",
		"promptpay_id_masked": mask_promptpay_id(doc.promptpay_id),
		"account_name": doc.promptpay_account_name or doc.bank_account_name or "",
	}
