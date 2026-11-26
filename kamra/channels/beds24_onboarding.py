"""Pure validation and a deterministic, non-deliverable OTA onboarding preview.

This module has no mail, HTTP or database dependency. OTA activation/mapping
remains a separate manual process; this is not an OTA provisioning API.
"""

from __future__ import annotations

import hashlib
import json
import re

MOCK_RECIPIENT = "operations@example.invalid"
CHANNEL_GUIDES = {
	"Agoda": "https://wiki.beds24.com/index.php/Agoda.com",
	"Booking.com": "https://wiki.beds24.com/index.php/PMSs:_How_to_connect_to_Beds24_and_use_Booking.com_via_API_V2",
}
_FIELDS = {"channel", "hotel_id", "contact_name", "contact_email", "contact_phone",
           "mapping_ids", "mapping_notes"}
_EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}")


class OnboardingValidationError(ValueError):
	pass


def text(value, label: str, maximum: int, *, optional=False, multiline=False) -> str:
	if value is None and optional:
		return ""
	if not isinstance(value, str) or len(value) > maximum:
		raise OnboardingValidationError(f"{label} must be text of at most {maximum} characters.")
	# Headers never contain user text. Reject control characters anyway, including
	# CR/LF in names/emails/ids, rather than normalizing header injection silently.
	if any(ord(c) < 32 and not (multiline and c == "\n") or ord(c) == 127 for c in value):
		raise OnboardingValidationError(f"{label} contains an unsupported control character.")
	value = value.strip()
	if not value and not optional:
		raise OnboardingValidationError(f"{label} is required.")
	return value


def positive_id(value, label: str) -> str:
	value = text(value, label, 20)
	if not re.fullmatch(r"[1-9][0-9]{0,19}", value):
		raise OnboardingValidationError(f"{label} must be a positive numeric ID.")
	return value


def normalize_request(payload) -> dict:
	if isinstance(payload, str):
		if len(payload) > 16000:
			raise OnboardingValidationError("The onboarding request is too large.")
		try:
			payload = json.loads(payload)
		except (TypeError, ValueError):
			raise OnboardingValidationError("The onboarding request must be a JSON object.") from None
	if not isinstance(payload, dict) or set(payload) - _FIELDS:
		raise OnboardingValidationError("The onboarding request contains unsupported fields.")
	channel = payload.get("channel")
	if not isinstance(channel, str) or channel not in CHANNEL_GUIDES:
		raise OnboardingValidationError("Choose Agoda or Booking.com.")
	email = text(payload.get("contact_email"), "Business contact email", 254)
	if not _EMAIL.fullmatch(email) or ".." in email:
		raise OnboardingValidationError("Enter one valid business contact email address.")
	phone = text(payload.get("contact_phone"), "Business contact phone", 40, optional=True)
	if phone and not re.fullmatch(r"[+0-9 ()#./-]+", phone):
		raise OnboardingValidationError("Use only phone digits and dialing punctuation.")
	mapping_ids = payload.get("mapping_ids", [])
	if (not isinstance(mapping_ids, list) or len(mapping_ids) > 100
			or any(not isinstance(v, str) for v in mapping_ids)):
		raise OnboardingValidationError("Choose at most 100 existing mappings.")
	mapping_ids = [text(v, "Mapping", 140) for v in mapping_ids]
	if len(set(mapping_ids)) != len(mapping_ids):
		raise OnboardingValidationError("A mapping may only be selected once.")
	return {
		"channel": channel,
		"hotel_id": positive_id(payload.get("hotel_id"), "OTA hotel ID"),
		"contact_name": text(payload.get("contact_name"), "Business contact name", 140),
		"contact_email": email,
		"contact_phone": phone,
		"mapping_ids": sorted(mapping_ids),
		"mapping_notes": text(payload.get("mapping_notes"), "Room/rate mapping notes", 4000,
		                      optional=True, multiline=True),
	}


def build_preview(context: dict, payload) -> dict:
	request = normalize_request(payload)
	by_id = {m["name"]: m for m in context["mappings"]}
	if any(name not in by_id for name in request["mapping_ids"]):
		raise OnboardingValidationError("A selected mapping does not belong to this Beds24 connection.")
	mappings = [by_id[name] for name in request["mapping_ids"]]
	lines = [
		"MOCK ONLY — not sent, not queued, and no OTA connection has been requested.",
		"", "Please review this simulated OTA onboarding request.",
		f"Channel: {request['channel']}", "OTA connectivity provider: Beds24",
		f"PMS Company: {context['company']}",
		f"Kamra property: {context['property_name']} ({context['property']})",
		f"Saved Beds24 connection: {context['connection']}",
		f"Beds24 property ID: {context['beds24_property_id']}",
		f"OTA hotel ID: {request['hotel_id']}",
		f"Property currency (unchanged): {context['currency']}",
		f"Business contact: {request['contact_name']}",
		f"Business contact email: {request['contact_email']}",
		f"Business contact phone: {request['contact_phone'] or 'Not supplied'}",
		"", "Existing Kamra → Beds24 mappings (context only; not verified OTA codes):",
	]
	for mapping in mappings:
		lines.append(f"- {mapping['room_type']} → Beds24 room {mapping['external_room_id']}; "
		             f"daily-price mapping {mapping['external_rate_id'] or 'Not mapped'}; "
		             f"Kamra rate plan {mapping['rate_plan'] or 'Room base price'}")
	if not mappings:
		lines.append("- None selected; room and rate mappings still need review.")
	lines.extend(["", "Room/rate mapping notes:", request["mapping_notes"] or "Not supplied",
	              "", "Manual onboarding prerequisites:",
	              "- The hotel must authorize Beds24 as its OTA connectivity provider.",
	              "- Verify OTA hotel, room and rate IDs against the hotel's extranet and Beds24.",
	              "- Complete the channel-specific mapping/activation process separately.",
	              "- This mock does not provision an OTA, change prices or enable inventory.",
	              f"Official guide: {CHANNEL_GUIDES[request['channel']]}"])
	mail = {"to": [MOCK_RECIPIENT], "cc": [], "bcc": [],
	        "subject": f"MOCK ONLY | Beds24 OTA onboarding | {request['channel']}",
	        "body": "\n".join(lines)}
	digest = hashlib.sha256(json.dumps(mail, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
	return {"mock_only": True, "delivered": False, "persisted": False,
	        "status": "mock_preview", "preview_id": digest, "mail": mail,
	        "connection": context["connection"], "property": context["property"],
	        "beds24_property_id": context["beds24_property_id"],
	        "provider_at_ota": "Beds24", "guide_url": CHANNEL_GUIDES[request["channel"]]}
