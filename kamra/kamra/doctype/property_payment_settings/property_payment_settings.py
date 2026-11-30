import re

import frappe
from frappe.model.document import Document


def normalize_promptpay_id(raw: str | None) -> str:
	return re.sub(r"[^0-9]", "", str(raw or ""))


def validate_promptpay_id(digits: str) -> None:
	if len(digits) == 10 and digits.startswith("0"):
		return
	if len(digits) in (13, 15):
		return
	frappe.throw(
		frappe._(
			"PromptPay ID must be a 10-digit Thai mobile number, 13-digit National/Tax ID, or 15-digit e-Wallet ID."
		)
	)


class PropertyPaymentSettings(Document):
	def validate(self):
		if self.promptpay_id:
			self.promptpay_id = normalize_promptpay_id(self.promptpay_id)
		if self.promptpay_enabled:
			if not self.promptpay_id:
				frappe.throw(frappe._("PromptPay ID is required when PromptPay QR is enabled."))
			validate_promptpay_id(self.promptpay_id)
		elif self.promptpay_id:
			validate_promptpay_id(self.promptpay_id)

		if self.bank_transfer_enabled:
			missing = []
			if not (self.bank_name or "").strip():
				missing.append(frappe._("Bank Name"))
			if not (self.bank_account_name or "").strip():
				missing.append(frappe._("Account Name"))
			if not (self.bank_account_number or "").strip():
				missing.append(frappe._("Account Number"))
			if missing:
				frappe.throw(
					frappe._("Bank Transfer requires: {0}.").format(", ".join(missing))
				)

		if self.kshop_enabled:
			if not (self.kshop_qr_payload or "").strip() and not (self.kshop_qr_image or "").strip():
				frappe.throw(
					frappe._("Upload a K SHOP QR image or provide a decoded QR payload when K SHOP QR is enabled.")
				)
