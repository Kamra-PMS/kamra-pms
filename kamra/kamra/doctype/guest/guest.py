# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import unicodedata

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate


MAX_GUEST_NAME_LENGTH = 140
_ALLOWED_NAME_PUNCTUATION = frozenset(" -'\u2019.,")
RESERVATION_CLOSED_STATUSES = ("Checked Out", "Cancelled", "No Show")
TICKET_CLOSED_STATUSES = ("Resolved", "Closed", "Cancelled")
LAUNDRY_CLOSED_STATUSES = ("Delivered", "Cancelled")
POS_TABLE_ACTIVE_STATUSES = ("Booked", "Seated")
ROOM_ENQUIRY_OPEN_STATUSES = ("Open", "Room given away")


def validate_guest_name(raw_name: str | None) -> str:
	"""Validate and normalize a guest full name before saving."""
	if raw_name is None or not isinstance(raw_name, str):
		frappe.throw(_("Guest name cannot be empty."))
	if any(unicodedata.category(ch).startswith("C") for ch in raw_name):
		frappe.throw(_("Guest name contains invalid control characters."))
	cleaned = " ".join(raw_name.split())
	if not cleaned:
		frappe.throw(_("Guest name cannot be empty."))
	if len(cleaned) > MAX_GUEST_NAME_LENGTH:
		frappe.throw(
			_("Guest name cannot exceed {0} characters.").format(MAX_GUEST_NAME_LENGTH)
		)
	if not all(
		unicodedata.category(ch)[0] in ("L", "M", "N") or ch in _ALLOWED_NAME_PUNCTUATION
		for ch in cleaned
	):
		frappe.throw(_("Guest name contains unsupported characters."))
	if not any(unicodedata.category(ch).startswith("L") for ch in cleaned):
		frappe.throw(_("Guest name must include at least one letter."))
	return cleaned


def _phones_match(a: str | None, b: str | None, prop: str | None = None) -> bool:
	"""Compare two phone numbers using property normalization with a digit fallback."""
	s1 = (a or "").strip()
	s2 = (b or "").strip()
	if not s1 or not s2:
		return False
	if s1 == s2:
		return True
	try:
		from kamra import phone as phone_mod

		n1 = phone_mod.for_property(s1, prop)[0]
		n2 = phone_mod.for_property(s2, prop)[0]
		if n1 and n2 and n1 == n2:
			return True
	except Exception:
		pass  # a number the property's rules cannot read: compare the digits below
	d1 = "".join(c for c in s1 if c.isdigit())
	d2 = "".join(c for c in s2 if c.isdigit())
	return len(d1) >= 7 and d1 == d2


def sync_guest_name(
	guest_id: str,
	full_name: str,
	*,
	properties=None,
	previous_name: str | None = None,
) -> dict[str, int]:
	"""Propagate an updated guest full_name to open, accessible linked records.

	Closed or invoiced folios and terminal/past records are intentionally left
	untouched so issued invoices (and their statutory copies) continue to match
	the document as issued. Updates are scoped to the caller's accessible
	properties intersected with ``properties`` when provided, and performed with
	``update_modified=False`` so historic timestamps remain intact.
	"""
	from kamra.authz import restricted_properties

	clean_name = " ".join((full_name or "").split())
	if not guest_id or not clean_name:
		return {}

	prev_norm = " ".join((previous_name or "").split()).casefold()

	allowed = restricted_properties()
	if properties is not None:
		requested = {p for p in properties if p}
		scoped_props = (requested & allowed) if allowed is not None else requested
	else:
		scoped_props = allowed

	def _with_property_scope(filters: dict, meta) -> bool:
		if scoped_props is not None and meta.has_field("property"):
			if not scoped_props:
				return False
			filters["property"] = ["in", sorted(scoped_props)]
		return True

	synced: dict[str, int] = {}

	def _update_rows(doctype: str, row_names: list[str], value: str) -> None:
		for row in row_names:
			frappe.db.set_value(doctype, row, "guest_name", value, update_modified=False)
		if row_names:
			synced[doctype] = len(row_names)

	try:
		open_reservations: list[str] = []

		# 1. Reservation (open/active stays only)
		if frappe.db.exists("DocType", "Reservation"):
			meta = frappe.get_meta("Reservation")
			if meta.has_field("guest"):
				res_filters: dict = {"guest": guest_id}
				if meta.has_field("status"):
					res_filters["status"] = ["not in", RESERVATION_CLOSED_STATUSES]
				if _with_property_scope(res_filters, meta):
					open_reservations = frappe.get_all(
						"Reservation", filters=res_filters, pluck="name"
					)
					if meta.has_field("guest_name"):
						update_filters = dict(res_filters)
						update_filters["guest_name"] = ["!=", clean_name]
						rows = frappe.get_all(
							"Reservation", filters=update_filters, pluck="name"
						)
						_update_rows("Reservation", rows, clean_name)

		# 2. Folio (strictly Open and un-invoiced only)
		if frappe.db.exists("DocType", "Folio"):
			meta = frappe.get_meta("Folio")
			if meta.has_field("guest") and meta.has_field("guest_name"):
				folio_filters: dict = {"guest": guest_id, "guest_name": ["!=", clean_name]}
				if meta.has_field("status"):
					folio_filters["status"] = "Open"
				if _with_property_scope(folio_filters, meta):
					fields = ["name"]
					if meta.has_field("status"):
						fields.append("status")
					if meta.has_field("invoice_number"):
						fields.append("invoice_number")
					candidates = frappe.get_all(
						"Folio", filters=folio_filters, fields=fields
					)
					rows = [
						r["name"]
						for r in candidates
						if r.get("status") != "Closed"
						and not (r.get("invoice_number") or "").strip()
					]
					_update_rows("Folio", rows, clean_name)

		# 3. Service Ticket (open/in-progress only)
		if frappe.db.exists("DocType", "Service Ticket"):
			meta = frappe.get_meta("Service Ticket")
			if meta.has_field("guest") and meta.has_field("guest_name"):
				tkt_filters: dict = {"guest": guest_id, "guest_name": ["!=", clean_name]}
				if meta.has_field("status"):
					tkt_filters["status"] = ["not in", TICKET_CLOSED_STATUSES]
				if _with_property_scope(tkt_filters, meta):
					rows = frappe.get_all(
						"Service Ticket", filters=tkt_filters, pluck="name"
					)
					_update_rows("Service Ticket", rows, clean_name)

		# 4. Guest Review (property-scoped)
		if frappe.db.exists("DocType", "Guest Review"):
			meta = frappe.get_meta("Guest Review")
			if meta.has_field("guest") and meta.has_field("guest_name"):
				rev_filters: dict = {"guest": guest_id, "guest_name": ["!=", clean_name]}
				if _with_property_scope(rev_filters, meta):
					rows = frappe.get_all(
						"Guest Review", filters=rev_filters, pluck="name"
					)
					_update_rows("Guest Review", rows, clean_name)

		# 5. Itinerary (no property field; scope via linked Reservation legs)
		if frappe.db.exists("DocType", "Itinerary"):
			meta = frappe.get_meta("Itinerary")
			if meta.has_field("guest") and meta.has_field("guest_name"):
				itn_candidates = frappe.get_all(
					"Itinerary",
					filters={"guest": guest_id, "guest_name": ["!=", clean_name]},
					pluck="name",
				)
				itn_rows: list[str] = []
				has_res_dt = frappe.db.exists("DocType", "Reservation")
				for itn_name in itn_candidates:
					legs = (
						frappe.get_all(
							"Reservation",
							filters={"itinerary": itn_name},
							fields=["property", "status"],
						)
						if has_res_dt
						else []
					)
					if scoped_props is not None:
						if not legs:
							continue
						leg_props = {leg.get("property") for leg in legs}
						if not leg_props <= scoped_props:
							continue
						if not any(
							leg.get("status") not in RESERVATION_CLOSED_STATUSES
							for leg in legs
						):
							continue
					elif legs and not any(
						leg.get("status") not in RESERVATION_CLOSED_STATUSES
						for leg in legs
					):
						continue
					itn_rows.append(itn_name)
				_update_rows("Itinerary", itn_rows, clean_name)

		# 6. Laundry Order (via open reservations, non-terminal only)
		if open_reservations and frappe.db.exists("DocType", "Laundry Order"):
			meta = frappe.get_meta("Laundry Order")
			if meta.has_field("reservation") and meta.has_field("guest_name"):
				lnd_filters: dict = {
					"reservation": ["in", open_reservations],
					"guest_name": ["!=", clean_name],
				}
				if meta.has_field("status"):
					lnd_filters["status"] = ["not in", LAUNDRY_CLOSED_STATUSES]
				if _with_property_scope(lnd_filters, meta):
					rows = frappe.get_all(
						"Laundry Order", filters=lnd_filters, pluck="name"
					)
					_update_rows("Laundry Order", rows, clean_name)

		# 7. Guest contact lookup for unlinked doctypes
		guest_phone = ""
		guest_email = ""
		if frappe.db.exists("Guest", guest_id):
			contact = frappe.db.get_value(
				"Guest", guest_id, ["phone", "email"], as_dict=True
			) or {}
			guest_phone = (contact.get("phone") or "").strip()
			guest_email = (contact.get("email") or "").strip().casefold()

		# 8. Room Enquiry (via booked_as open reservation, or open enquiry matching contact + previous name)
		if frappe.db.exists("DocType", "Room Enquiry"):
			meta = frappe.get_meta("Room Enquiry")
			if meta.has_field("guest_name"):
				enquiry_names: list[str] = []
				seen_enq: set[str] = set()
				if open_reservations and meta.has_field("booked_as"):
					enq_res_filters: dict = {
						"booked_as": ["in", open_reservations],
						"guest_name": ["!=", clean_name],
					}
					if _with_property_scope(enq_res_filters, meta):
						for name in frappe.get_all(
							"Room Enquiry", filters=enq_res_filters, pluck="name"
						):
							if name not in seen_enq:
								seen_enq.add(name)
								enquiry_names.append(name)

				if prev_norm and (guest_phone or guest_email):
					enq_open_filters: dict = {"guest_name": ["!=", clean_name]}
					if meta.has_field("status"):
						enq_open_filters["status"] = ["in", ROOM_ENQUIRY_OPEN_STATUSES]
					if _with_property_scope(enq_open_filters, meta):
						fields = ["name", "guest_name"]
						for f in ("phone", "email", "property"):
							if meta.has_field(f):
								fields.append(f)
						for row in frappe.get_all(
							"Room Enquiry", filters=enq_open_filters, fields=fields
						):
							name = row["name"]
							if name in seen_enq:
								continue
							row_name_norm = " ".join(
								(row.get("guest_name") or "").split()
							).casefold()
							if row_name_norm != prev_norm:
								continue
							phone_hit = _phones_match(
								row.get("phone"), guest_phone, row.get("property")
							)
							email_hit = bool(
								guest_email
								and (row.get("email") or "").strip().casefold() == guest_email
							)
							if phone_hit or email_hit:
								seen_enq.add(name)
								enquiry_names.append(name)

				_update_rows("Room Enquiry", enquiry_names, clean_name)

		# 9. POS Table Reservation (active only, matching phone + previous name)
		if (
			prev_norm
			and guest_phone
			and frappe.db.exists("DocType", "POS Table Reservation")
		):
			meta = frappe.get_meta("POS Table Reservation")
			if meta.has_field("guest_name") and meta.has_field("phone"):
				pos_filters: dict = {"guest_name": ["!=", clean_name]}
				if meta.has_field("status"):
					pos_filters["status"] = ["in", POS_TABLE_ACTIVE_STATUSES]
				if _with_property_scope(pos_filters, meta):
					fields = ["name", "guest_name", "phone"]
					if meta.has_field("property"):
						fields.append("property")
					pos_rows: list[str] = []
					for row in frappe.get_all(
						"POS Table Reservation", filters=pos_filters, fields=fields
					):
						row_name_norm = " ".join(
							(row.get("guest_name") or "").split()
						).casefold()
						if row_name_norm != prev_norm:
							continue
						if _phones_match(
							row.get("phone"), guest_phone, row.get("property")
						):
							pos_rows.append(row["name"])
					_update_rows("POS Table Reservation", pos_rows, clean_name[:100])
	except Exception:
		frappe.log_error(
			title="Kamra: sync_guest_name failed",
			message=f"guest={guest_id!r}, full_name={clean_name!r}",
		)
		raise

	return synced


def _copy_nationality_to_open_stays(guest: str, nationality: str) -> None:
	"""Keep stay-only pre-check-in answers in step with a real nationality edit."""
	for name in frappe.get_all(
		"Reservation",
		filters={"guest": guest, "status": ["not in", list(RESERVATION_CLOSED_STATUSES)]},
		pluck="name",
	):
		raw = frappe.db.get_value("Reservation", name, "precheckin_details")
		if not raw:
			continue
		mine = frappe.parse_json(raw) or {}
		if not isinstance(mine, dict) or mine.get("nationality") == nationality:
			continue
		mine["nationality"] = nationality
		frappe.db.set_value(
			"Reservation", name, "precheckin_details",
			frappe.as_json(mine, indent=None), update_modified=False,
		)


class Guest(Document):
	def before_save(self):
		parts = [self.first_name or "", self.last_name or ""]
		self.full_name = " ".join(p.strip() for p in parts if p.strip())

	def validate(self):
		from kamra import tax_exempt
		tax_exempt.guard(self)
		# consent changes only through kamra.privacy.set_marketing_consent,
		# which records the source and logs the change
		if self.has_value_changed("marketing_consent") \
				and (self.marketing_consent or not self.is_new()):
			frappe.throw(_("Marketing consent is changed from the guest profile, "
			               "the booking page or a STOP / START reply."))
		# a document cannot expire before it was issued; a typo here would
		# otherwise show every check-in a false "expired" warning
		if self.id_issue_date and self.id_expiry_date \
				and getdate(self.id_expiry_date) < getdate(self.id_issue_date):
			frappe.throw(_("The ID cannot expire before the day it was issued."))

	def on_update(self):
		# a returning guest's stay-only answers win on the card; a later note
		# must not put the old profile nationality back. Copy only when the
		# nationality itself changed.
		if self.has_value_changed("nationality") and (self.nationality or "").strip():
			_copy_nationality_to_open_stays(self.name, self.nationality.strip())
		if getattr(self.flags, "skip_guest_name_sync", False):
			return
		if self.full_name and self.has_value_changed("full_name"):
			prev_doc = self.get_doc_before_save() if hasattr(self, "get_doc_before_save") else None
			prev_name = getattr(prev_doc, "full_name", None) if prev_doc else None
			sync_guest_name(self.name, self.full_name, previous_name=prev_name)
