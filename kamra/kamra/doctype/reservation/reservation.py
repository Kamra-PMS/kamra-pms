# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, cint, date_diff, flt, formatdate, getdate, now_datetime, today


class InventoryRefused(frappe.ValidationError):
	"""No room left to sell: category sold out, room or villa already taken."""


# The SQL test for "a room type that is not a whole villa" (rt = Room Type).
# One definition shared by the villa <-> room lockout and the member-room
# fallback, so the two can never drift apart.
NON_VILLA_SQL = "(rt.room_category != 'Villa' OR rt.room_category IS NULL)"

# The price and what was paid: set by the pricing engine and Kamra's own
# endpoints (set_stay_total, amend_stay, payments), never by a plain edit.
_MONEY_FIELDS = ("auto_price", "amount_before_tax", "tax_amount", "amount_after_tax",
                 "advance_paid", "advance_due", "agreed_rate", "discount_amount",
                 "voucher_cap", "commission_amount", "cancellation_fee",
                 "exempt_tax_amount", "levy_exempt", "over_capacity_charge",
                 "rate_lock_key", "price_kept_for", "package_override", "extra_guest_on_top")
_MONEY_ROWS = {"night_rates": ("stay_date", "rate", "gst_rate", "meal_amount",
                               "hand_price", "demand_premium_pct", "extra_guest_rate",
                               "meal_tax_split"),
               "addons": ("experience", "qty", "rate", "amount", "gst_rate",
                          "levy_percent", "posted")}


def _money_rows(doc, table) -> list[tuple]:
	return [tuple(str(r.get(f)) if f == "stay_date" else
	              (round(flt(r.get(f)), 6) if f not in ("experience", "meal_tax_split")
	               else r.get(f) or None)
	              for f in _MONEY_ROWS[table])
	        for r in doc.get(table) or []]


def _nights_between(check_in, check_out) -> list[str]:
	"""The stay's nights as YYYY-MM-DD."""
	return [str(getdate(add_days(check_in, i)))
	        for i in range(date_diff(check_out, check_in))]


def _night_basis(doc) -> list[tuple]:
	"""A booking's locked nights, to tell whether a save brought new ones."""
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	return sorted((str(getdate(r.stay_date)), round(flt(r.rate), 4),
	               round(flt(r.gst_rate), 2), round(flt(r.get("hand_price")), digits))
	              for r in doc.get("night_rates") or [])


def lock_property_for_inventory(property: str) -> None:
	"""One inventory decision at a time for this property.

	Category capacity and the villa/room lockout both re-read after this
	returns. A plain SELECT would keep the snapshot from before the wait
	and a second booking would sell a room the first one just took.
	"""
	if property:
		frappe.db.get_value("Property", property, "name", for_update=True)


def ota_live_key(property: str, ota_ref: str) -> str:
	"""Unique key for one live, non-group stay with this OTA reference.

	Group rooming lists share a reference on purpose, so they do not use
	this key. Longer than the field allows, the key is a hash of the same
	pair so the unique index still rejects a duplicate delivery.
	"""
	raw = f"{property}::{(ota_ref or '').strip()}"
	if len(raw) <= 140:
		return raw
	import hashlib
	return hashlib.sha256(raw.encode()).hexdigest()


def is_entire_place(room_type: str | None) -> bool:
	"""An entire-place (whole villa) stay: its room type is Villa-category,
	sold as one unit - the same test validate_villa_lockout uses."""
	return bool(room_type) and frappe.get_cached_value(
		"Room Type", room_type, "room_category") == "Villa"


def uses_member_rooms(property: str, room_type: str | None) -> bool:
	"""True when a whole-villa stay has no Room of its own to assign and
	instead takes the property's member rooms (the hybrid estate). A villa
	type with its own Room records checks in to one of them like any room."""
	return is_entire_place(room_type) and not frappe.db.exists(
		"Room", {"property": property, "room_type": room_type})


def entire_place_rooms(property: str, room_type: str,
                       include_out_of_order: bool = False) -> list[dict]:
	"""The member rooms (name, room_number) a whole-villa stay occupies when
	its villa type has no rooms of its own: every non-villa room on the
	property, mirroring the villa <-> room lockout. Out of Order rooms are
	left out - they are not sold and must not be touched (check-out asks
	for them only to free one that went out of order mid-stay).

	Only safe when this is the property's ONLY Villa type: with two villa
	listings there is no telling which rooms belong to which, so it refuses
	and asks for the rooms to be set up under the villa type."""
	other_villas = frappe.db.count("Room Type", {
		"property": property, "room_category": "Villa",
		"name": ("!=", room_type)})
	if other_villas:
		frappe.throw(
			_("{0} has no rooms of its own and the property has other villa "
			  "types, so Kamra can't tell which rooms it takes. Add Room "
			  "records under {0}, or assign a room before check-in.").format(
				room_type),
			title=_("Villa has no rooms"))
	ooo = "" if include_out_of_order else \
		"AND COALESCE(r.housekeeping_status, '') != 'Out of Order'"
	return frappe.db.sql(  # nosemgrep: frappe-sql-format-injection -- interpolated text is the module constant NON_VILLA_SQL and a fixed clause; the property is bound
		f"""
		SELECT r.name, r.room_number FROM `tabRoom` r
		LEFT JOIN `tabRoom Type` rt ON rt.name = r.room_type
		WHERE r.property = %s
		  AND {NON_VILLA_SQL}
		  {ooo}
		ORDER BY r.room_number
		""", property, as_dict=True)


# Statuses that hold a room (kamra.reservation_state.LIVE_STATUSES), as SQL.
_LIVE_SQL = "('Confirmed', 'Checked In', 'Held', 'Pending Payment')"


def villa_lockout_bookings(property: str, room_type: str | None, check_in,
                           check_out, exclude: str | None = None,
                           limit: int | None = None,
                           for_update: bool = False) -> list[dict]:
	"""Live reservations on the OTHER side of the villa <-> room lockout that
	overlap [check_in, check_out): for a whole-villa type, any booked
	non-villa (member) room; for any other type, a booked whole villa.

	The one query behind both the write-time guard (validate_villa_lockout)
	and every availability read (desk, booking engine, ARI push), so what
	Kamra refuses to book and what it offers for sale can never disagree.
	A property with no villa type never matches (the join finds nothing)."""
	if not room_type:
		return []
	villa = is_entire_place(room_type)
	if not villa and not frappe.db.sql(
			"""SELECT name FROM `tabRoom Type` WHERE property = %s
			   AND room_category = 'Villa' LIMIT 1"""
			+ (" LOCK IN SHARE MODE" if for_update else ""), property):
		# no whole villa here to lock a room out: skip the scan (and, on the
		# write path, its lock on every live stay of the property) (#984).
		# A current read when locking, so a villa type added since this
		# transaction began is still seen
		return []
	side = NON_VILLA_SQL if villa else "rt.room_category = 'Villa'"
	return frappe.db.sql(  # nosemgrep: frappe-sql-format-injection -- interpolated text is module constants (_LIVE_SQL, NON_VILLA_SQL) or a fixed clause; every value is bound
		f"""
		SELECT r.name, r.check_in_date, r.check_out_date FROM `tabReservation` r
		LEFT JOIN `tabRoom Type` rt ON r.room_type = rt.name
		WHERE r.property = %(property)s
		  AND r.name != %(name)s
		  AND r.status IN {_LIVE_SQL}
		  AND {side}
		  AND r.check_in_date < GREATEST(%(check_out)s, DATE_ADD(%(check_in)s, INTERVAL 1 DAY))
		  AND GREATEST(r.check_out_date, DATE_ADD(r.check_in_date, INTERVAL 1 DAY)) > %(check_in)s
		ORDER BY r.check_in_date
		{"LIMIT %d" % int(limit) if limit else ""}
		{" FOR UPDATE" if for_update else ""}
		""",
		{
			"property": property,
			"name": exclude or "new",
			"check_in": check_in,
			"check_out": check_out,
		},
		as_dict=True,
	)


def villa_lockout_conflict(property: str, room_type: str | None, check_in,
                           check_out, exclude: str | None = None,
                           for_update: bool = False) -> str | None:
	"""The reservation that stops `room_type` selling for the stay under the
	villa <-> room lockout, or None when it is free to sell."""
	rows = villa_lockout_bookings(property, room_type, check_in, check_out,
	                              exclude=exclude, limit=1, for_update=for_update)
	return rows[0].name if rows else None


def villa_locked_nights(property: str, room_type: str | None, start,
                        end) -> set[str]:
	"""The nights in [start, end) on which `room_type` cannot sell because
	the other side of the villa <-> room lockout is booked."""
	from frappe.utils import add_days, getdate
	locked: set[str] = set()
	lo, hi = getdate(start), getdate(end)
	for b in villa_lockout_bookings(property, room_type, start, end):
		ci, co = getdate(b.check_in_date), getdate(b.check_out_date)
		co = max(co, getdate(add_days(ci, 1)))  # day-use holds its date
		d = max(ci, lo)
		while d < co and d < hi:
			locked.add(str(d))
			d = getdate(add_days(d, 1))
	return locked


def countable_rooms(property: str, room_type: str) -> int:
	"""The rooms of a type there are to sell, as the capacity guard counts
	them. A whole-villa type with no rooms of its own is one thing to sell:
	the property. Any other type with no rooms is not set up yet (0)."""
	return frappe.db.count("Room", {"room_type": room_type}) \
		or int(uses_member_rooms(property, room_type))


def overbooking_allowance(property: str, room_type: str) -> float:
	"""The % a type may sell above its rooms: its own, else the property's.
	Read from the database, not the document cache: enforcement must see the
	committed value."""
	return float(frappe.db.get_value("Room Type", room_type, "overbooking_pct") or 0) \
		or float(frappe.db.get_value("Property", property, "overbooking_pct") or 0)


def rooms_out_of_sale(room_type: str, dates: list[str]) -> dict[str, int]:
	"""Rooms of this type that can't be sold on each night: Out of Order,
	or held by an active Room Block. A stay already sitting in one of
	those rooms is still counted as sold, so this can over-count by one
	for a guest in house in a room marked Out of Order mid-stay; that
	errs on refusing a booking, never on overbooking."""
	rooms = frappe.get_all("Room", filters={"room_type": room_type},
	                       fields=["name", "housekeeping_status"])
	if not rooms:
		return {d: 0 for d in dates}
	ooo = {r.name for r in rooms if r.housekeeping_status == "Out of Order"}
	blocks = frappe.get_all("Room Block", filters={
		"room": ("in", [r.name for r in rooms]),
		"block_status": "Active",
		"from_date": ("<=", dates[-1]), "to_date": (">", dates[0])},
		fields=["room", "from_date", "to_date"])
	# a block holds its nights [from_date, to_date)
	return {d: len(ooo | {b.room for b in blocks
	                      if str(b.from_date) <= d < str(b.to_date)})
	        for d in dates}


class Reservation(Document):
	def autoname(self):
		# RES-<year>-00001, the year being the property's financial year, so
		# the count restarts in April in India and in January elsewhere
		from frappe.model.naming import make_autoname

		from kamra.localization import financial_year, pack_for
		prefix = f"RES-{financial_year(pack_for(self.property), today())}-"
		# a year's counter is seeded once, after the highest number that year
		# already has. Plain reads: an INSERT ... SELECT would hold shared
		# locks on Reservation rows and deadlock two bookings saved at once.
		if not frappe.db.sql("SELECT 1 FROM `tabSeries` WHERE name = %s", prefix):
			top = frappe.db.sql(
				"""SELECT MAX(CAST(SUBSTRING(name, %s) AS UNSIGNED))
				   FROM `tabReservation` WHERE name LIKE %s""",
				(len(prefix) + 1, f"{prefix}%"))[0][0]
			frappe.db.sql("INSERT IGNORE INTO `tabSeries` (name, current) VALUES (%s, %s)",
			              (prefix, int(top or 0)))
		self.name = make_autoname(f"{prefix}.#####")

	def before_insert(self):
		# set by the public multi-room booking, before validate prices the stay
		if frappe.flags.get("kamra_voucher_cap"):
			self.voucher_cap = frappe.flags.kamra_voucher_cap

	def insert(self, *args, **kwargs):
		"""Insert, and report a taken OTA reference as DuplicateEntryError.

		The unique index on ota_live_key is what stops two deliveries of one
		OTA booking. Frappe turns that collision into UniqueValidationError
		inside db_insert, before the caller sees it. create_booking and the
		channel manager catch DuplicateEntryError and hand back the stay that
		won, so translate just this key."""
		try:
			return super().insert(*args, **kwargs)
		except frappe.UniqueValidationError as exc:
			if self.ota_live_key and "ota_live_key" in str(exc):
				raise frappe.DuplicateEntryError(self.ota_live_key) from exc
			raise

	def _sync_ota_live_key(self):
		"""Set the unique live-stay key, or clear it when this stay no
		longer claims the reference. An older duplicate left in place by
		the patch keeps a blank key so editing it is still possible."""
		ref = (self.ota_ref or "").strip()
		desired = None
		if ref and (self.status or "") != "Cancelled" and not self.group_booking:
			desired = ota_live_key(self.property, ref)
		if desired and self.name and not self.is_new():
			other = frappe.db.get_value("Reservation", {"ota_live_key": desired}, "name")
			if other and other != self.name:
				self.ota_live_key = None
				return
		self.ota_live_key = desired

	def after_insert(self):
		# every booking gets a pre-arrival check-in link
		self.db_set(
			"precheckin_token", frappe.generate_hash(length=24),
			update_modified=False,
		)
		if self.source == "OTA" and self.channel:
			from kamra.booking_sources import ensure_ota
			ensure_ota(self.channel)
		if self.voucher and not frappe.flags.get("kamra_skip_voucher_consume"):
			from kamra.pricing import consume_voucher_use
			consume_voucher_use(self.voucher)
		# booking confirmation by email / WhatsApp, as the property set it
		# (kamra.guest_messages) - enqueued so a booking never waits on it
		if self.status == "Confirmed":
			self._notify_confirmed()
		# ADR-009: open deposit liability when property policy requires one.
		try:
			from kamra.deposit import ensure_deposit_for_reservation
			ensure_deposit_for_reservation(self)
		except Exception:
			frappe.log_error(title="Security deposit ensure failed")

	def validate_type_capacity(self):
		"""Room-type capacity with a controlled overbooking allowance.

		The room-level overlap guard below stops physical double-booking;
		this stops UNASSIGNED bookings quietly over-selling a category. The
		allowance (room type override, else property-wide, default 0%) is a
		revenue-management decision made in Settings - never implicit.
		"""
		# waitlisted / inquiry stays hold no inventory
		from kamra.reservation_state import holds_inventory
		if not holds_inventory(self.status):
			return
		# also skip classic non-inventory statuses not in LIVE
		if self.status in ("Cancelled", "No Show", "Checked Out", "Waitlist"):
			return
		# Serialize bookings of a category, even before a room is assigned.
		# The property lock in validate() is already held; this lock orders
		# category checks. The count below is a locking read so it sees a
		# booking that committed while this one waited.
		frappe.db.get_value("Room Type", self.room_type, "name", for_update=True)
		total = countable_rooms(self.property, self.room_type)
		if not total:
			return  # setup-time bookings before rooms exist
		if uses_member_rooms(self.property, self.room_type) \
				and not self._takes_new_inventory():
			# only new inventory holds a whole villa with no rooms to this:
			# stays already saved over each other can still be checked in,
			# edited and cancelled
			return
		pct = overbooking_allowance(self.property, self.room_type)
		from frappe.utils import add_days, date_diff
		nights = max(1, date_diff(self.check_out_date, self.check_in_date))
		dates = [str(add_days(self.check_in_date, i))
		         for i in range(min(int(nights), 366))]
		# rooms a confirmed group block holds back (until its cutoff) are
		# not for general sale; a pickup books against its own block. Only
		# a stay taking NEW inventory is held to this - a block made after
		# a booking never stops that booking being edited.
		# Out of order and blocked rooms are not for sale either, on the
		# nights this stay newly takes; a night it already held is not
		# re-checked, so shortening or extending a stay still works
		held, out = {}, {}
		if self._takes_new_inventory():
			from kamra.group_blocks import block_hold_by_night
			held = block_hold_by_night(self.property, self.room_type, dates,
			                           for_group=self.group_booking, for_update=True)
			before = self._nights_held_before()
			new_nights = [d for d in dates if d not in before]
			if new_nights:
				out = rooms_out_of_sale(self.room_type, new_nights)
		for d in dates:
			cnt = len(frappe.db.sql(
				"""SELECT name FROM `tabReservation`
				   WHERE room_type = %(rt)s AND name != %(name)s
				     AND status IN ('Confirmed', 'Checked In', 'Held', 'Pending Payment')
				     AND check_in_date <= %(d)s
				     AND GREATEST(check_out_date,
				                  DATE_ADD(check_in_date, INTERVAL 1 DAY)) > %(d)s
				   FOR UPDATE""",
				{"rt": self.room_type, "name": self.name or "new", "d": d},
			))
			hold = held.get(d, 0)
			rooms = total - out.get(d, 0)
			limit = int(rooms * (1 + pct / 100))
			if cnt + hold + 1 > limit:
				if hold:
					frappe.throw(
						_("{0} is sold out for {1}: {2} of {3} rooms sold and "
						  "{4} held for group blocks until their cutoff.").format(
							self.room_type, d, cnt, rooms, hold),
						title=_("Held for a group"), exc=InventoryRefused)
				if out.get(d):
					frappe.throw(
						_("{0} is sold out for {1}: {2} of {3} sellable rooms sold "
						  "({4} out of order or blocked).").format(
							self.room_type, d, cnt, rooms, out[d]),
						title=_("Overbooking limit"), exc=InventoryRefused)
				frappe.throw(
					_("{0} is sold out for {1}: {2} of {3} rooms sold and "
					  "the overbooking allowance ({4}%) is used up.").format(
						self.room_type, d, cnt, rooms, pct),
					title=_("Overbooking limit"), exc=InventoryRefused)

	def _nights_held_before(self) -> set[str]:
		"""Nights this stay already held in this room type before this save.
		A date change re-checks every night; these are not re-checked
		against the capacity that out of order or blocked rooms reduce."""
		from frappe.utils import add_days

		from kamra.reservation_state import holds_inventory
		old = None if self.is_new() else self.get_doc_before_save()
		if not old or old.room_type != self.room_type or not holds_inventory(old.status):
			return set()
		n = max(1, date_diff(old.check_out_date, old.check_in_date))
		return {str(add_days(old.check_in_date, i)) for i in range(min(int(n), 366))}

	def _takes_new_inventory(self) -> bool:
		"""True when this save starts holding rooms it did not hold before:
		a new live booking, one entering a live status, or a change of
		dates / room type."""
		from kamra.reservation_state import holds_inventory
		if self.is_new():
			return True
		old = self.get_doc_before_save()
		if not old or not holds_inventory(old.status):
			return True
		return (str(old.check_in_date), str(old.check_out_date), old.room_type) \
			!= (str(self.check_in_date), str(self.check_out_date), self.room_type)

	def load_doc_before_save(self, *, raise_exception: bool = False):
		# Frappe locks this booking's row here, before validate() locks the
		# property. A new booking takes the property first, then reservation
		# rows: the opposite order, a deadlock when both run at once. Take the
		# property first on every save, as booking does. (#985)
		if not self.is_new() and self.property:
			lock_property_for_inventory(self.property)
		return super().load_doc_before_save(raise_exception=raise_exception)

	def validate(self):
		self.guard_guest_choice()
		self.guard_client_edit()
		# Before any other inventory lock, so villa vs room and category
		# capacity take this row in the same order as booking and accept.
		if self.property:
			lock_property_for_inventory(self.property)
		self._sync_ota_live_key()
		if self.get("booked_check_out_date") and getdate(self.check_out_date) \
				>= getdate(self.booked_check_out_date):
			# extended back to (or past) the booked date: no longer leaving early
			self.booked_check_out_date = None
			self.early_departure_reason = None
		self.validate_dates()
		self._check_out_only_through_check_out()
		self.validate_past_check_in()
		self.nights = date_diff(self.check_out_date, self.check_in_date)
		self.validate_minimum_nights()
		self.validate_status_transition()
		self.validate_blacklist()
		self.validate_occupancy()
		self.validate_room_belongs_to_type()
		self.validate_no_overlap()
		self.validate_itinerary_leg()
		self.validate_room_vacant()
		self.validate_room_in_service()
		self.validate_villa_lockout()
		self.validate_type_capacity()
		self.validate_cancellation_path()
		self.apply_negotiated_rate_plan()
		self.charge_extra_guests_on_top()
		self.keep_hand_set_nights()
		self.split_held_nights_again()
		self.follow_new_dates()  # see whole_price_change
		self.apply_pricing()
		from kamra import tax_exempt
		tax_exempt.guard(self)
		tax_exempt.stay_totals(self)
		self.stamp_room_assignment()

	def guard_guest_choice(self):
		"""A booking opens its guest to the staff of its property, so a plain
		edit (Desk, /api/resource, frappe.client) may only name a guest the
		user can already open. Kamra's own endpoints check theirs."""
		from kamra.authz import assert_guest_access, generic_edit
		if generic_edit() and (self.is_new() or self.has_value_changed("guest")):
			assert_guest_access(self.guest)

	def guard_client_edit(self):
		"""A plain edit (Desk, /api/resource, frappe.client) may not set the
		stay's price or what was paid: that would mark a booking paid or price
		it at 1 with no rate right, reason or log. Notes, contacts and the
		like stay editable; the price goes through Kamra's endpoints."""
		from kamra.authz import generic_edit
		# money_correction: kamra.api.correct_stay_money, which checked the rate right
		if self.flags.money_correction or not generic_edit():
			return
		old = (None if self.is_new() else self.get_doc_before_save()) \
			or frappe.new_doc("Reservation")
		# `or 0`: 100 from a client and 100.0 from the database are the same
		if any((self.get(f) or 0) != (old.get(f) or 0) for f in _MONEY_FIELDS) \
				or any(_money_rows(self, t) != _money_rows(old, t) for t in _MONEY_ROWS):
			frappe.throw(_("A booking's price and payments are changed from the booking's "
			               "own screen, not by editing the record."), frappe.PermissionError)

	def stamp_room_assignment(self):
		"""Who put the guest in this room, and when. Every writer that
		changes the room (booking, allocator, check-in, room move, upgrade)
		goes through this save, so the record follows the room: a later move
		is stamped with whoever made it."""
		old = None if self.is_new() else self.get_doc_before_save()
		if self.room and self.room != (old.room if old else None):
			self.room_assigned_by = frappe.session.user
			self.room_assigned_at = now_datetime()

	def apply_negotiated_rate_plan(self):
		"""A new booking for a company with no rate plan of its own takes
		the plan the company negotiated. Stored on the booking, so the quote,
		the locked night rates and every folio night agree on it. Only new
		bookings: a confirmed stay is never re-priced by a contract change."""
		if not self.is_new() or self.rate_plan or not self.get("company"):
			return
		from kamra.pricing import negotiated_rate_plan
		plan = negotiated_rate_plan(self.property, self.company)
		if plan:
			self.rate_plan = plan

	def validate_minimum_nights(self):
		"""Property.minimum_nights is a hard floor for overnight stays."""
		if self.status in ("Cancelled", "No Show", "Checked Out", "Inquiry", "Quoted"):
			return
		# day-use is nights == 0; min nights applies to overnight only
		nights = date_diff(self.check_out_date, self.check_in_date)
		if nights <= 0:
			return
		min_n = cint(frappe.db.get_value(
			"Property", self.property, "minimum_nights") or 1)
		if min_n > 1 and nights < min_n:
			frappe.throw(
				_("This property requires a stay of at least {0} nights.").format(
					min_n),
				title=_("Minimum stay"),
			)

		# Peak dates can ask for longer than the property's own floor - a
		# two-night minimum over New Year, say - and the rule lives on the
		# Season that already prices those nights.
		from kamra.pricing import stay_season_rules

		# package_override is stored, set only by create_booking after the
		# rate right and a reason (a plain edit can't touch it: _MONEY_FIELDS),
		# so later saves - check-in, a room move - keep the exception
		rules = stay_season_rules(self.property, self.check_in_date,
		                          self.check_out_date, self.room_type,
		                          skip_package_minimum=bool(self.get("package_override")))
		if rules["minimum_nights"] > nights:
			frappe.throw(
				_("{0} needs a stay of at least {1} nights.").format(
					rules["season"] or _("These dates"),
					rules["minimum_nights"]),
				title=_("Minimum stay"),
			)

		# Rate Restrictions (#530), checked when what is sold changes. A
		# channel booking is never refused here: the channel manager applied
		# the same restrictions (they go out with ARI), and refusing an OTA
		# booking loses it.
		if self.get("source") != "OTA" and (self.is_new() or any(
				self.has_value_changed(f) for f in (
					"check_in_date", "check_out_date", "room_type", "rate_plan"))):
			from kamra.pricing import assert_stay_restrictions
			# the cut-off and max advance judge when a stay is booked: a stay
			# already on the books keeps its place when only its type or end moves
			assert_stay_restrictions(self.property, self.room_type, self.rate_plan,
			                         self.check_in_date, self.check_out_date,
			                         lead_time=self.is_new() or self.has_value_changed("check_in_date"))

	def validate_status_transition(self):
		if self.is_new():
			return
		old = self.get_doc_before_save()
		if not old:
			return
		from kamra.reservation_state import assert_transition
		assert_transition(old.status, self.status)
	def validate_cancellation_path(self):
		"""Cancellations must go through cancel_reservation so the
		property's cancellation policy is applied (or knowingly waived) —
		flipping the status field would silently skip the fee."""
		if self.is_new() or frappe.flags.kamra_cancelling:
			return
		old = self.get_doc_before_save()
		if old and old.status != "Cancelled" and self.status == "Cancelled":
			frappe.throw(_(
				"Use the Cancel action (or the cancel_reservation API) so "
				"the cancellation policy is applied."))

	def validate_occupancy(self):
		"""A room only sleeps so many. Checked when the party or room type
		changes — legacy over-capacity stays can still check out."""
		if not self.room_type:
			return
		old = None if self.is_new() else self.get_doc_before_save()
		if old and (
			cint(old.adults), cint(old.children), cint(old.get("over_capacity_guests")),
			cint(old.get("infants")), old.room_type,
		) == (cint(self.adults), cint(self.children),
		      cint(self.get("over_capacity_guests")), cint(self.get("infants")),
		      self.room_type):
			return
		adults = cint(self.adults)
		# infants stay free and sleep with their parents - they take no bed
		children = max(0, cint(self.children) - cint(self.get("infants")))
		extra = max(0, cint(self.get("over_capacity_guests")))
		if adults < 1:
			frappe.throw(_("A stay needs at least one adult."),
				title=_("Room capacity"))
		cap = frappe.db.get_value(
			"Room Type", self.room_type,
			["adults_capacity", "children_capacity", "room_type_name",
			 "max_extra_beds", "max_total_occupants"],
			as_dict=True,
		) or frappe._dict()
		cap_a, cap_c = cint(cap.adults_capacity), cint(cap.children_capacity)

		# A room can take a few more than it sleeps comfortably, by
		# arrangement - a family with one more child, a group happy to share.
		# The desk books them as extra guests on top of a full room; older
		# bookings and API callers may still count them inside adults or
		# children (with over_capacity_guests then naming those same people,
		# so the two are never added). Either way it is a decision someone
		# signs their name to, so it needs a reason and stops at the extra
		# beds the room type allows.
		from kamra.pricing import capacity_overflow
		above, beds = capacity_overflow(cap, adults, children, extra)
		stated = (self.get("over_capacity_reason") or "").strip()
		allowance = beds if stated else 0
		if beds and above and not stated:
			frappe.throw(_(
				"{0} sleeps {1}. Up to {2} more can be booked by arrangement "
				"- give a reason on the booking to record who agreed it."
			).format(cap.room_type_name or self.room_type, cap_a, beds),
				title=_("Over room capacity"))

		over = []
		if above > allowance:
			if extra:
				over.append(_("{0} extra guests (max {1})").format(above, allowance))
			if cap_a and adults > cap_a + allowance:
				over.append(_("{0} adults (max {1})").format(
					adults, cap_a + allowance))
			if cap_c and children > cap_c + allowance:
				over.append(_("{0} children (max {1})").format(
					children, cap_c + allowance))
			if not over:
				over.append(_("{0} guests above what it sleeps (max {1})").format(
					above, allowance))
		if over:
			frappe.throw(_(
				"{0} can't sleep {1}. Reduce the party, pick a bigger room "
				"type, or book additional rooms — use a Group Booking for "
				"large parties."
			).format(cap.room_type_name or self.room_type, " {} ".format(_("and")).join(over)),
				title=_("Over room capacity"))

	def validate_dates(self):
		diff = date_diff(self.check_out_date, self.check_in_date)
		if getattr(self, "is_day_use", 0):
			if diff != 0:
				frappe.throw(_("Day-use stays check out the same day."))
		elif diff < 1:
			frappe.throw(_("Check-out must be after check-in."))

	def validate_past_check_in(self):
		"""Check-in cannot be before calendar today for sellable stays.

		- New bookings with a past check-in are rejected.
		- Edits that *change* check-in to a past date are rejected (so desk
		  cannot quietly backdate Confirmed / Held / Checked In stays).
		- Saving an in-house stay without changing dates stays allowed —
		  arrival already happened, the nights are historical.
		- Cancelled / No Show are exempt (not inventoriable).
		- Walk-in catch-up, seeding, and imports set flags.allow_past_check_in
		  (or ignore_validate on history import).
		"""
		if self.flags.get("allow_past_check_in"):
			return
		if self.status in ("Cancelled", "No Show"):
			return
		if date_diff(today(), self.check_in_date) <= 0:
			return
		if not self.is_new():
			old = self.get_doc_before_save()
			if old and date_diff(old.check_in_date, self.check_in_date) == 0:
				return
		frappe.throw(
			_("Check-in {0} has already passed. Pick today or a later date.")
			.format(formatdate(self.check_in_date)),
			title=_("Check-in date is in the past"),
		)

	def validate_blacklist(self):
		if not self.guest or not self.is_new():
			return
		# a Hotel Admin confirmed this one guest, with a reason (api._blacklist_gate)
		if frappe.flags.get("kamra_blacklist_override") == self.guest:
			return
		flagged, reason = frappe.db.get_value(
			"Guest", self.guest, ["blacklisted", "blacklist_reason"]
		) or (0, None)
		if flagged:
			from kamra.authz import can_see_guest, hidden_blacklist_message
			# reached by a typed phone number, or by the anonymous booking page
			# running as the agent (public_api.book)
			if frappe.flags.get("kamra_public_booking") or not can_see_guest(self.guest):
				frappe.throw(hidden_blacklist_message(), title=_("Blacklisted guest"))
			frappe.throw(
				_("Guest {0} is blacklisted{1}. Remove the flag on the guest "
				  "profile to book.").format(
					self.guest_name or self.guest,
					f" — {reason}" if reason else "",
				),
				title=_("Blacklisted guest"),
			)

	def billable_children(self) -> int:
		"""Children who count for the price and a per-person levy: not infants,
		nor children at or under the room type's free age."""
		# Deduct free children under free_child_age from billing
		free_children = 0
		free_child_age = frappe.db.get_value("Room Type", self.room_type, "free_child_age")
		if free_child_age is None:
			free_child_age = 6
		else:
			free_child_age = int(free_child_age)

		if getattr(self, "occupants", None):
			for occ in self.occupants:
				if occ.age and int(occ.age) <= free_child_age:
					free_children += 1
		if getattr(self, "infants", None):
			free_children = max(free_children, int(self.infants))

		return max(0, int(self.children or 0) - free_children)

	def levy_free_children(self) -> int:
		"""Billable children a per-person levy leaves out because they are at or
		under the property's exempt age (`room_levy_child_exempt_age`), going by
		the ages on the stay's occupants. Those under the room type's free age
		are not billable already, so only those above it count here."""
		age = cint(frappe.db.get_value("Property", self.property, "room_levy_child_exempt_age"))
		if age <= 0 or not self.get("occupants"):
			return 0
		free = frappe.db.get_value("Room Type", self.room_type, "free_child_age")
		free = 6 if free is None else int(free)
		return min(self.billable_children(), sum(
			1 for o in self.occupants if o.age and free < int(o.age) <= age))

	def plan_on_price(self) -> str | None:
		"""The rate plan that moved this stay's room price, as pricing.quote
		applies it: not under an agreed rate, nor on an hourly or block day-use
		plan, which sets the price by itself."""
		if flt(self.get("agreed_rate")) > 0:
			return None
		if cint(self.get("is_day_use")):
			from kamra.day_use import plan_billing
			if plan_billing(self.rate_plan):
				return None
		return self.rate_plan or None

	def quote_inputs(self) -> dict:
		"""What the pricing engine needs to price this stay as it stands."""
		voucher_code = None
		if self.voucher:
			voucher_code = frappe.db.get_value(
				"Discount Voucher", self.voucher, "voucher_code"
			)
		inputs = {
			"property": self.property,
			"room_type": self.room_type,
			"check_in_date": str(self.check_in_date),
			"check_out_date": str(self.check_out_date),
			"adults": int(self.adults or 0),
			"children": self.billable_children(),
			"meal_plan": self.meal_plan or None,
			"rate_plan": self.rate_plan or None,
			"voucher_code": voucher_code,
			"over_capacity_charge": float(self.get("over_capacity_charge") or 0),
		}
		# only on a room holding a share of a flat voucher
		if voucher_code and flt(self.get("voucher_cap")) > 0:
			inputs["voucher_cap"] = flt(self.get("voucher_cap"))
		# only when there are pets, so the rate-lock key of every booking
		# made before pets existed stays the same and nothing re-prices
		if cint(self.get("pets")) > 0:
			inputs["pets"] = cint(self.get("pets"))
		# same rule: only when set, so existing rate-lock keys stay put
		if flt(self.get("agreed_rate")) > 0:
			inputs["agreed_rate"] = flt(self.get("agreed_rate"))
		if cint(self.get("levy_exempt")):
			inputs["levy_exempt"] = True
		# same rule: only when a child is exempt by age
		if self.levy_free_children():
			inputs["levy_free_children"] = self.levy_free_children()
		# nights the desk priced by hand: only when there are some, so every
		# other booking's rate-lock key stays the same
		hand = self.hand_set_prices()
		if hand:
			inputs["night_prices"] = hand
		# same rule: only where it moves the price
		if cint(self.get("extra_guest_on_top")) and self.above_base() \
				and (hand or flt(self.get("agreed_rate")) > 0):
			inputs["extra_on_top"] = True
		# Day-use times only enter the lock key when the stay is same-day:
		# overnight ETA/ETD is display-only and must not re-price.
		if cint(self.get("is_day_use")) or (
				self.check_in_date and self.check_out_date
				and getdate(self.check_in_date) == getdate(self.check_out_date)):
			# HH:MM whether the time came from the desk ("08:00:00") or
			# from the database (a timedelta), so the key does not change
			# when a saved booking is read back
			from kamra.day_use import hhmm
			# only a real HH:MM enters the key; None would change it
			check_in = hhmm(self.get("planned_check_in_time"))
			check_out = hhmm(self.get("planned_check_out_time"))
			if check_in:
				inputs["check_in_time"] = check_in
			if check_out:
				inputs["check_out_time"] = check_out
		return inputs

	def above_base(self) -> bool:
		"""More guests than the room type's own price covers."""
		from kamra.pricing import above_base
		if not self.room_type:
			return False
		return above_base(frappe.get_cached_doc("Room Type", self.room_type),
		                  self.adults, self.billable_children())

	def charge_extra_guests_on_top(self, convert: bool = False):
		"""From now on a typed night price or an agreed rate is the room's own,
		with the guests above the base occupancy paying on top. A booking sold
		before that at a price for the whole party keeps its total: it changes
		over once that price covers nobody extra, or (`convert`, when the desk
		changes prices or guests) by taking the extra guests out of each typed
		night, which leaves the total as it is."""
		if cint(self.get("extra_guest_on_top")):
			return
		from kamra.settings import get_setting
		if not get_setting(self.property, "extra_guests_on_top"):
			return
		was = None if self.is_new() or convert else self.get_doc_before_save()
		was = was or self
		typed = [r for r in was.get("night_rates") or [] if flt(r.get("hand_price")) > 0]
		agreed = flt(was.get("agreed_rate")) > 0
		if self.is_new() or not (typed or agreed) or not was.above_base():
			self.extra_guest_on_top = 1
			return
		if not convert or agreed:
			return
		from kamra.ledger import calc_digits
		digits = calc_digits(self.property)
		own = [round(flt(r.hand_price) - self.card_extra(r.stay_date), digits) for r in typed]
		if min(own) <= 0:
			return  # sold below the extra guest's own price: stays one price for all
		for r, price in zip(typed, own, strict=True):
			r.hand_price = price
		self.extra_guest_on_top = 1

	def card_extra(self, date) -> float:
		"""What the rate card asks for the guests above the base occupancy on a
		night, as the guest is shown it."""
		from kamra.pricing import (
			active_season,
			extra_guests_amount,
			own_price_plan,
			small_group_allows_stay,
			stay_season_rules,
		)
		rt = frappe.get_cached_doc("Room Type", self.room_type)
		small = small_group_allows_stay(rt, self.check_in_date, self.check_out_date) \
			and not stay_season_rules(self.property, self.check_in_date, self.check_out_date,
			                          self.room_type)["no_small_group"]
		return float(extra_guests_amount(
			active_season(self.property, date, self.room_type, own_price_plan(self.rate_plan)),
			rt, self.adults, self.billable_children(), date, small))

	def hand_set_prices(self) -> list[dict]:
		"""The nights the desk priced by hand that are still inside the stay,
		as the {date, price} list the quote takes (price as the desk typed it)."""
		if not self.check_in_date or not self.check_out_date:
			return []
		first = getdate(self.check_in_date)
		# a day-use stay is billed as one night, on its date
		last = max(getdate(self.check_out_date), getdate(add_days(first, 1)))
		rows = [{"date": str(getdate(r.stay_date)), "price": flt(r.hand_price)}
		        for r in self.get("night_rates") or []
		        if flt(r.get("hand_price")) > 0
		        and first <= getdate(r.stay_date) < last]
		return sorted(rows, key=lambda r: r["date"])

	def keep_hand_set_nights(self):
		"""Prices the nights a desk typed (night_rates rows carrying a
		hand_price, auto_price off): on the first save, quoted with those
		nights; after a date, room-type or party change, the typed nights
		still in the stay are kept and Kamra prices the others. With none
		left the booking goes back to auto pricing."""
		if self.get("auto_price") or not self.room_type or self.flags.get("keep_price"):
			return
		if not any(flt(r.get("hand_price")) > 0 for r in self.get("night_rates") or []):
			return  # priced by hand as a whole (OTA total, desk amount)
		inputs = self.quote_inputs()
		key = self.rate_lock_key_for(inputs)
		if self.get("rate_lock_key") == key:
			return
		if not inputs.get("night_prices"):
			if self.is_new():
				frappe.throw(_("None of the nights with a typed price is in this stay."))
			self.auto_price = 1  # apply_pricing re-quotes and re-locks it
			return
		self.apply_quote(self.requote(), key)

	def whole_price_change(self, was_in, was_out) -> dict | None:
		"""What new dates do to a booking priced as a whole (an OTA's total,
		or an amount the desk typed), whose nights are locked on it. It keeps
		that price for the nights it was sold. A night it gains is added to the
		total at what the folio bills for it, and a night it gives up comes off,
		so the booking says what the bill will. A night keeps its row when it
		leaves, so it comes back at the price it was sold at. A night already on
		the bill stays in the total: its line stays.

		Only a total that is evidently the sum of its nights follows the dates
		(_total_follows_nights); any other is left as it is. `was_in` /
		`was_out` are the dates the total stands for. Returns {rows, base, tax,
		nights} (the new night rows, the change to the total, the stay's
		nights), or None when nothing is to change. Reads only."""
		if self.is_new() or self.get("auto_price") or not self.room_type:
			return None
		if not cint(frappe.get_cached_value(
				"Property", self.property, "whole_price_follows_dates")):
			return None  # the hotel keeps a whole-price booking's total as sold
		rows = self.get("night_rates") or []
		if not rows or flt(self.amount_after_tax) <= 0 \
				or any(flt(r.get("hand_price")) > 0 for r in rows):
			return None
		if getdate(was_in) == getdate(was_out) \
				or getdate(self.check_in_date) == getdate(self.check_out_date):
			return None  # day use is priced by its slot
		old, new = _nights_between(was_in, was_out), _nights_between(
			self.check_in_date, self.check_out_date)
		if old == new:
			return None

		from kamra.folio import charged_nights
		from kamra.pricing import room_rate_digits
		charged = charged_nights(self.name, room_rate_digits(self.property))
		have = {str(getdate(r.stay_date)): r for r in rows}
		if not self._total_follows_nights(set(old) | set(charged), have):
			return None
		fresh = self._price_added_nights(
			[d for d in new if d not in have and d not in charged])
		have.update({str(r["stay_date"]): frappe._dict(r) for r in fresh})
		gained = [d for d in new if d not in charged
		          and (d not in old or d in {str(r["stay_date"]) for r in fresh})]
		lost = [d for d in old if d not in new and d not in charged and d in have]
		base = tax = 0.0
		for sign, dates in ((1, gained), (-1, lost)):
			for d in dates:
				b, t = self._night_money(have[d])
				base, tax = base + sign * b, tax + sign * t
		if gained or lost:
			gst = have[(gained or lost)[0]].gst_rate
			b, t = self._fixed_levy_money(len(set(new) | set(charged)), gst)
			was_b, was_t = self._fixed_levy_money(len(set(old) | set(charged)), gst)
			base, tax = base + b - was_b, tax + t - was_t
		if lost:
			# never below what the nights still held were sold at: an OTA total
			# need not hold what the bill adds on top (an extra guest, a levy)
			left = [self._night_money(have[d], on_top=False)
			        for d in sorted(set(new) | set(charged)) if d in have]
			floor, floor_base = sum(b + t for b, t in left), sum(b for b, _t in left)
			total = flt(self.amount_after_tax)
			if floor and total + base + tax < floor:
				delta = floor - total
				base = delta * floor_base / floor
				tax = delta - base
		return {"rows": fresh, "base": base, "tax": tax,
		        "nights": [have[d] for d in new if d in have]}

	def _total_follows_nights(self, held, have) -> bool:
		"""Whether the booking's total is the sum of the nights it holds, with or
		without what the bill adds on top. False for an amount edited apart
		from its nights, and for a booking whose dates were changed while its
		total stood still (every stored night still adds up to it)."""
		from kamra.ledger import calc_digits, cent_tol
		digits = calc_digits(self.property)
		total = flt(self.amount_after_tax)

		def span(dates):
			rows = [have[d] for d in dates if d in have]
			low = sum(sum(self._night_money(r, on_top=False)) for r in rows)
			high = sum(sum(self._night_money(r)) for r in rows)
			if rows:
				high += sum(self._fixed_levy_money(len(rows), rows[0].gst_rate))
			return len(rows), low, high, cent_tol(0.01, digits) * (len(rows) + 1)

		from kamra.ledger import rounding_slack
		extra = rounding_slack(self.property)
		count, low, high, slack = span(held)
		slack += extra
		if not count or not low - slack <= total <= high + slack:
			return False
		every, low, high, slack = span(have)
		slack += extra
		return not (every > count and (abs(total - low) <= slack or abs(total - high) <= slack))

	def _price_added_nights(self, dates: list[str]) -> list[dict]:
		"""Night-rate rows for nights a whole-price booking did not buy, priced
		exactly as the folio bills a night with no locked rate (season,
		occupancy, rate plan, meal plan): the money billed is what it always
		was, and the total now says so."""
		from kamra.folio import _nightly_gst, _nightly_room_rate
		from kamra.pricing import meal_night_net, room_rate_digits
		from kamra.tax_split import meal_split
		digits = room_rate_digits(self.property)
		meal, split = 0.0, None
		if self.meal_plan:
			mp = frappe.db.get_value(
				"Meal Plan", self.meal_plan,
				["price_per_adult", "price_per_child", "tax_split"], as_dict=True) or {}
			split = meal_split(self.property, mp)
			meal = round(float(meal_night_net(
				self.property, mp, self.adults or 1, self.children,
				rate_plan=self.plan_on_price())), 6)
		return [{"stay_date": d,
		         "rate": round(_nightly_room_rate(self, d), digits),
		         "gst_rate": _nightly_gst(self, d), "meal_amount": meal,
		         "meal_tax_split": split,
		         "demand_premium_pct": 0, "hand_price": 0} for d in sorted(dates)]

	def _night_money(self, row, on_top: bool = True) -> tuple[float, float]:
		"""(before tax, tax) of one locked night: the room, its % levy and its
		meal plan. With `on_top`, all the folio bills on the night's own lines:
		also the agreed extra-guest charge, and a % levy that sits outside the
		shown prices. An extra carries its levy as the booking was sold
		(booking_reading). A fixed levy goes by the number of nights
		(_fixed_levy_money)."""
		from kamra.folio import booking_reading
		from kamra.tax_split import meal_rate
		from kamra.pricing import (
			extra_net,
			levy_digits,
			levy_extras_percent,
			levy_is_percent,
			rates_include_levy,
		)
		prop = frappe.get_cached_doc("Property", self.property)
		pct = 0.0
		if levy_is_percent(prop) and not cint(self.get("levy_exempt")) \
				and (on_top or rates_include_levy(self.property)):
			pct = flt(prop.get("room_levy_percent")) / 100
		gst = flt(row.gst_rate)
		base = flt(row.rate)
		levy = round(base * pct, levy_digits(self.property))
		tax = (base + (levy if self._levy_is_taxed() else 0)) * gst / 100
		base += levy
		extras = []  # (before tax, tax %, how it was read)
		over = flt(self.get("over_capacity_charge")) if on_top else 0.0
		if over:
			reading = booking_reading(self, "over_capacity")
			extras.append((flt(extra_net(self.property, over, gst, reading)), gst, reading))
		# a channel's price holds the meal of a night on the bill even after the
		# plan is taken off the booking (split_held_nights_again)
		meal = flt(row.meal_amount) if self.meal_plan or cint(self.get("meal_in_channel_price")) else 0.0
		if meal:
			extras.append((meal, flt(meal_rate(self.property, row.get("meal_tax_split"))),
			               booking_reading(self)))
		for amount, rate, reading in extras:
			base, tax = base + amount, tax + amount * rate / 100
			if reading["levy_on_extras"] and not cint(self.get("levy_exempt")) \
					and (on_top or reading["levy_included"]):
				one = amount * flt(levy_extras_percent(prop)) / 100
				base += one
				tax += one * rate / 100 if self._levy_is_taxed() else 0
		return base, tax

	def _fixed_levy_money(self, nights: int, gst) -> tuple[float, float]:
		"""(before tax, tax) of a fixed levy (city tax per person / night) the
		folio bills over `nights` nights of this stay; nothing for a % levy or
		an exempt stay."""
		from kamra.pricing import fixed_levy_night, fixed_levy_nights
		prop = frappe.get_cached_doc("Property", self.property)
		from kamra.ledger import calc_digits
		digits = calc_digits(self.property)
		one = flt(fixed_levy_night(prop, self.adults, self.children,
		                           cint(self.get("levy_exempt"))), digits)
		base = one * fixed_levy_nights(prop, nights)
		return base, base * flt(gst) / 100 if self._levy_is_taxed() else 0.0

	def _levy_is_taxed(self) -> bool:
		taxable = frappe.get_cached_doc("Property", self.property).get("room_levy_taxable")
		return bool(cint(taxable if taxable is not None else 1))

	def stay_night_rows(self) -> list:
		"""The night rates inside the stay (day use: its one date). A
		booking priced as a whole keeps the rows of nights it gave up, so they
		come back at the price sold; the booking's screens do not list them."""
		first = getdate(self.check_in_date)
		last = max(getdate(self.check_out_date), getdate(add_days(first, 1)))
		return [r for r in self.get("night_rates") or []
		        if first <= getdate(r.stay_date) < last]

	def follow_new_dates(self):
		"""Put new dates on a whole-price booking (whole_price_change). A save
		that brings its own total or its own night rows (a channel's modify, an
		amount changed by hand) is left as it is."""
		from kamra.ledger import calc_digits, cent_tol
		digits = calc_digits(self.property)
		before = self.get_doc_before_save()
		if not before or before.get("auto_price") \
				or abs(flt(before.amount_after_tax) - flt(self.amount_after_tax)) >= cent_tol(0.005, digits) \
				or _night_basis(before) != _night_basis(self):
			return
		change = self.whole_price_change(before.check_in_date, before.check_out_date)
		if not change:
			return
		# 3 decimals: no currency has more, and the float noise of 6-decimal
		# night rates goes
		from kamra.ledger import booked_total
		raw = round(flt(self.amount_after_tax) + change["base"] + change["tax"], 3)
		self.amount_after_tax = booked_total(self.property, raw)
		if flt(self.amount_before_tax) or flt(self.tax_amount):
			self.amount_before_tax = round(flt(self.amount_before_tax) + change["base"], 3)
			# the rounding is not tax
			self.tax_amount = round(raw - flt(self.amount_before_tax), 3)
		for row in change["rows"]:
			self.append("night_rates", row)
		self.night_rates.sort(key=lambda r: str(r.stay_date))
		for i, row in enumerate(self.night_rates, start=1):
			row.idx = i

	def split_held_nights_again(self):
		"""A booking priced as a whole (an OTA total, an amount typed by the
		desk) keeps its price when the levy exemption or its meal plan changes.
		Each night still to be billed is split again from what the guest pays for
		it: with the levy inside the rates or without, and with its meals at the
		new plan's price. Where the price never held a meal, adding a plan leaves
		it as it is; where a channel's did, a plan taken off and put back is taken
		out of it again."""
		before = self.get_doc_before_save()
		if (not before or self.get("auto_price") or not self.room_type
				or any(flt(r.get("hand_price")) > 0 for r in self.get("night_rates") or [])):
			if self.get("auto_price"):
				self.meal_in_channel_price = 0  # the hotel prices it now
			return  # typed nights are priced again by keep_hand_set_nights
		from kamra.pricing import rates_include_levy, room_displayed_rate, room_rate_digits
		# with the levy outside the rates it is billed on top, or not
		exempt = cint(before.get("levy_exempt")) != cint(self.get("levy_exempt")) \
			and rates_include_levy(self.property)
		meals = (before.get("meal_plan") or None) != (self.get("meal_plan") or None)
		if not exempt and not meals:
			return
		from kamra.channel_manager import split_held_night
		from kamra.channel_meals import MealsInTotal
		from kamra.folio import charged_nights
		digits = room_rate_digits(self.property)
		charged = charged_nights(self.name, digits)
		was = {str(r.stay_date): (flt(r.rate), flt(r.meal_amount)) for r in before.get("night_rates") or []}
		rt = frappe.get_doc("Room Type", self.room_type)
		taken = MealsInTotal(self) if meals and self.meal_plan else None
		for row in self.get("night_rates") or []:
			night, meal = str(row.stay_date), flt(row.meal_amount)
			split_meal = bool(meal) or (meals and cint(self.get("meal_in_channel_price")) == 1)
			if night in charged or night not in was or abs(was[night][0] - flt(row.rate)) > 1e-6 \
					or abs(was[night][1] - meal) > 1e-6 or not (exempt or split_meal):
				continue  # on the bill already, or priced again in this save
			if cint(before.get("levy_exempt")):
				paid = flt(row.rate) * (1 + flt(row.gst_rate) / 100)
			else:
				paid = float(room_displayed_rate(
					self.property, flt(row.rate), flt(row.gst_rate), tax_included=True))
			if split_meal:
				eaten = frappe._dict(meal_amount=meal, meal_tax_split=row.get("meal_tax_split"))
				meal_paid = sum(before._night_money(eaten, on_top=False))
				if meals:
					paid += meal_paid
					row.meal_amount, now = taken.of_night(night, paid) if taken else (0.0, 0.0)
					row.meal_tax_split = taken.split if row.meal_amount else None
					paid -= now
				else:
					now = sum(self._night_money(eaten, on_top=False))
					row.meal_amount = round(meal * meal_paid / now, 6) if now else meal
			pre, gst = split_held_night(
				self.property, rt, round(paid, 4), self.get("levy_exempt"))
			if flt(row.rate):
				row.extra_guest_rate = round(
					flt(row.get("extra_guest_rate")) * float(pre) / flt(row.rate), digits)
			row.rate, row.gst_rate = round(float(pre), digits), float(gst)

	@staticmethod
	def rate_lock_key_for(inputs: dict) -> str:
		import hashlib
		import json
		raw = json.dumps(inputs, sort_keys=True, default=str)
		return hashlib.sha1(raw.encode()).hexdigest()[:20]  # nosec B324 -- change detector, not security

	def requote(self, check_voucher_limits: bool = False) -> dict:
		"""Price the stay as it stands now, without counting this booking
		in the house's occupancy. Used by the save path and the amendment
		previews, so a preview and the save that follows agree."""
		from kamra.pricing import quote
		# a stay already sold keeps whether its extras carry the levy: nights
		# and fees already billed could not follow a changed switch
		carries = None
		if not self.is_new() and self.get("quote_snapshot"):
			from kamra.folio import booking_reading
			carries = booking_reading(self)["levy_on_extras"]
		# restrictions are checked in validate_minimum_nights, which knows
		# whether the stay changed and whether it came from a channel
		return quote(**self.quote_inputs(), extras_carry_levy=carries,
		             check_voucher_limits=check_voucher_limits,
		             check_restrictions=False,
		             override_package=bool(self.get("package_override")),
		             # early-bird / last-minute count from the day it was booked
		             booked_on=None if self.is_new() else getdate(self.creation),
		             exclude_reservation=None if self.is_new() else self.name)

	def apply_pricing(self):
		"""Price the booking from the engine while auto_price is on, and lock
		the confirmed nightly rates (`night_rates`).

		Once the stay has its rates, a save that does not change what is
		being sold (dates, room type, party, meal / rate plan, voucher)
		keeps them: later rate, season or demand changes never re-price a
		confirmed booking. Changing what is sold re-quotes and re-locks;
		the desk endpoints (amend_stay, move_reservation) show that price
		and ask for confirmation first. Turn auto_price off to hold manually
		negotiated amounts."""
		if not getattr(self, "auto_price", 0) or not self.room_type:
			return
		# a share belongs to the voucher it was split from, not a later one
		if not self.is_new() and self.has_value_changed("voucher"):
			self.voucher_cap = 0
		inputs = self.quote_inputs()
		key = self.rate_lock_key_for(inputs)
		# keep_price: a save that only corrects a record (see change_booking_source)
		# must not re-price, even when the lock is older than the rate card
		if (not self.is_new() and self.get("night_rates")
				and (self.get("rate_lock_key") == key or self.flags.get("keep_price"))
				and not self.has_value_changed("auto_price")):
			self._apply_commission()
			return

		q = self.requote(
			# the voucher's dates and use limit apply when it is first
			# attached; a saved booking keeps its discount on later edits
			check_voucher_limits=bool(
				self.is_new() or self.has_value_changed("voucher")),
		)
		self.apply_quote(q, key)

	def apply_quote(self, q: dict, key: str | None):
		"""Put a quote on the booking: its amounts, the immutable snapshot and
		the locked nightly rates, under the lock key of the inputs it priced."""
		self.amount_before_tax = q["amount_before_tax"]
		self.tax_amount = q["tax_amount"]
		self.amount_after_tax = q["amount_after_tax"]
		self.discount_amount = q["discount"]
		# Persist immutable quote snapshot (ADR-008).
		if hasattr(self, "quote_snapshot"):
			import json
			snap = dict(q)
			snap["idempotency_key"] = getattr(self, "idempotency_key", None)
			self.quote_snapshot = json.dumps(snap, default=str)
		# nights already charged keep what the folio holds for them (or
		# get their adjustment lines): the totals follow the same nights
		d_base, d_tax = self.set_night_rates(q)
		if d_base or d_tax:
			from kamra.ledger import booked_total, calc_digits
			digits = calc_digits(self.property)
			self.amount_before_tax = round(flt(self.amount_before_tax) + d_base, digits)
			self.tax_amount = round(flt(self.tax_amount) + d_tax, digits)
			self.amount_after_tax = booked_total(self.property, round(
				flt(self.amount_before_tax) + flt(self.tax_amount), digits))
		self.rate_lock_key = key
		self._apply_commission()

	def set_night_rates(self, q: dict) -> tuple[float, float]:
		"""Lock the quote's nights on the booking - the rates the folio bills.

		Nights already charged to the folio are held by the property's
		rate-change policy (hold_charged_nights); returns what that changes
		in the quote's totals (before tax, tax). Lines it decides to post
		wait in flags until on_update."""
		rows = self.quote_night_rows(q)
		if self.get("price_kept_for") and not self.keeps_moved_price():
			self.price_kept_for = None  # priced again: the kept price is over
		hold = self.hold_charged_nights(
			rows, correct=bool(self.flags.get("correct_charged_nights")))
		self.flags.rate_change_lines = hold["lines"]
		self.set("night_rates", rows)
		return hold["base"], hold["tax"]

	def quote_night_rows(self, q: dict) -> list[dict]:
		"""The quote's nights as night-rate rows.

		A rate plan works on the stay total, so each night carries its share
		of the planned total (same spread as folio._rate_plan_factor), and
		the last night absorbs rounding so the nights add up to the quote's
		room total exactly."""
		nightly = q.get("nightly") or []
		plan_free = sum(float(n["rate"]) for n in nightly)
		room_total = float(q.get("room_total") or 0)
		factor = room_total / plan_free if plan_free else 1.0
		meal, split = 0.0, None
		if self.meal_plan:
			mp = frappe.db.get_value(
				"Meal Plan", self.meal_plan,
				["price_per_adult", "price_per_child", "tax_split"], as_dict=True) or {}
			from kamra.pricing import extra_reading, meal_night_net
			from kamra.tax_split import meal_split
			split = meal_split(self.property, mp)
			meal = round(float(meal_night_net(
				self.property, mp, self.adults or 1, self.children,
				extra_reading(self.property, q.get("levy_on_extras")),
				self.plan_on_price())), 6)
		# a price shown with tax / the levy inside it is split by division; the
		# pieces only add back up to the shown price at 6 decimals
		from kamra.pricing import room_rate_digits
		digits = room_rate_digits(self.property)
		rows, running = [], 0.0
		for i, n in enumerate(nightly):
			rate = round(float(n["rate"]) * factor, digits)
			if i == len(nightly) - 1 and plan_free:
				rate = round(room_total - running, digits)
			running += rate
			rows.append({
				"stay_date": n["date"],
				"rate": rate,
				"gst_rate": float(n.get("gst_rate") or 0),
				"meal_amount": meal,
				"meal_tax_split": split,
				"demand_premium_pct": float(n.get("demand_premium_pct") or 0),
				# what the desk typed for the night (0: Kamra priced it)
				"hand_price": float(n.get("typed_price") or 0),
				"extra_guest_rate": round(float(n.get("extra_guest_rate") or 0) * factor, digits),
			})
		return rows

	def sold_as_key(self) -> str:
		"""What the stay is sold as: everything its room price depends on but
		the dates and meals. Pets and the levy exemption have their own lines,
		so changing them leaves the room price alone."""
		inputs = self.quote_inputs()
		for k in ("check_in_date", "check_out_date", "meal_plan", "night_prices",
		          "pets", "levy_exempt", "levy_free_children", "extra_on_top"):
			inputs.pop(k, None)
		return self.rate_lock_key_for(inputs)

	def keeps_moved_price(self) -> bool:
		"""Moved to this room with "Keep current price" (api.move_reservation),
		and nothing the room price depends on changed but the dates or meals: a new
		party, rate plan, extra bed or agreed rate is priced as always. As on an
		early arrival, a stay priced as a whole (a voucher, an Amount or Absolute
		rate plan, a holiday package) is re-quoted too."""
		if not self.get("price_kept_for") or self.voucher \
				or self.price_kept_for != self.sold_as_key():
			return False
		if self.rate_plan and frappe.db.get_value(
				"Rate Plan", self.rate_plan, "modifier_type") not in (None, "", "Percent"):
			return False
		from kamra.pricing import active_holiday_package
		return not active_holiday_package(
			self.property, self.check_in_date, self.check_out_date, self.room_type)

	def hold_charged_nights(self, rows: list[dict], correct: bool = False) -> dict:
		"""Apply the property's rate-change policy to the nights already
		charged (kamra.settings charged_night_rate_change). Nobody changes
		the rate of a night on the folio in place:

		- Keep charged nights (default): the night keeps what the folio
		  holds; only nights still to come take the new rate.
		A night credited or corrected takes its % levy with it, on its own
		Room Levy lines, on each bill that holds a share of it. A credit is at
		the percentage the night was posted at, a correction at today's, and a
		voided levy is not charged again.
		- Credit the difference: a lower new rate is credited per night
		  (one Rate Adjustment line, taxed like the night); a higher one is
		  kept, as with Keep.
		- Correct back-dated rates: as Keep, except inside the dedicated
		  correction (correct=True), which reverses each changed night and
		  posts it again at the new rate.

		Mutates `rows` so each charged night carries what the folio will
		hold for it. Returns {base, tax} - the change against the quote's
		totals - plus `lines` to post and `nights` for a preview."""
		from kamra.ledger import calc_digits, cent_tol
		out = {"base": 0.0, "tax": 0.0, "lines": [], "nights": [],
		       "policy": None}
		if self.is_new() or not rows:
			return out
		from kamra.folio import charged_nights, voided_levy_nights
		from kamra.pricing import room_rate_digits
		digits = room_rate_digits(self.property)
		charged = charged_nights(self.name, digits)
		# an early arrival (api.check_in) keeps the nights the stay was booked
		# for at their booked rate; only the added nights take the new quote
		booked = {}
		if self.flags.get("keep_booked_nights"):
			for r in self.get("night_rates") or []:  # still the booked rows here
				if str(r.stay_date) not in charged:
					booked[str(r.stay_date)] = r
		# the desk re-priced some nights of a saved stay (api.set_stay_prices): the
		# open nights it left alone keep the rate they were booked at instead of
		# taking today's rate card
		held = self.flags.get("hold_nights") or ()
		for r in self.get("night_rates") or []:
			if str(r.stay_date) in held and str(r.stay_date) not in charged:
				booked[str(r.stay_date)] = r
		# after a room move that kept the price, the nights already booked keep it
		# through later changes; a price typed for a night still wins
		if self.keeps_moved_price():
			for r in self.get("night_rates") or []:
				if str(r.stay_date) not in charged and flt(r.get("hand_price")) <= 0:
					booked[str(r.stay_date)] = r
		if not charged and not booked:
			return out
		from kamra.settings import get_setting
		policy = get_setting(self.property, "charged_night_rate_change")
		out["policy"] = policy
		prop = frappe.get_cached_doc("Property", self.property)
		from kamra.folio import voucher_room_share
		from kamra.pricing import fixed_levy_night, levy_digits, levy_is_percent
		# the levy the quote charges for a night; an exempt stay is quoted none
		percent = levy_is_percent(prop)
		exempt = cint(self.get("levy_exempt"))
		levy_pct = flt(prop.get("room_levy_percent")) / 100 if percent and not exempt else 0
		# a fixed levy (city tax per person / night) does not follow the rate,
		# only the party and the number of nights the city taxes
		fixed, cap = 0.0, cint(prop.get("room_levy_max_nights"))
		if not percent and any(flt(r["rate"]) for r in rows):
			party = self.quote_inputs()
			fixed = float(fixed_levy_night(
				prop, party["adults"], party["children"], exempt, self.room_type,
				party.get("levy_free_children", 0)))

		def quoted_levy(night, rate):
			if percent:
				return rate * levy_pct
			return 0.0 if cap and date_diff(night, self.check_in_date) >= cap else fixed

		# a voucher takes its share off a % levy too. `billed_levy`: the nights
		# a levy was ever posted for, voided since or not
		voucher_share = voucher_room_share(self) if percent else 0.0
		billed_levy = {str(r.stay_date or r.posting_date) for r in frappe.get_all(
			"Folio Charge", fields=["posting_date", "stay_date"],
			filters={"reservation": self.name, "charge_type": "Room Levy",
			         "reversal_of": ["is", "not set"]})} if voucher_share else set()
		levy_taxed = cint(prop.get("room_levy_taxable")
		                  if prop.get("room_levy_taxable") is not None else 1)
		# the reversal is the exact charged rate; the replacement and the
		# credit have to use the same decimals or the difference comes back
		money = f",.{digits}f"
		# a % levy is posted at these decimals (folio._post_room_levy). A fixed
		# levy does not follow the rate, and an exempt stay has none to move
		follows = percent and not exempt
		places = levy_digits(self.property) if follows else 2
		label = prop.get("room_levy_label") or "Room levy"

		voided = voided_levy_nights(self.name) if follows else set()
		# a night already on the bill keeps the meal it was locked with: a later
		# change of guests prices only the nights still to come
		from kamra.folio import booking_reading
		from kamra.tax_split import meal_rate
		prev_meals = {str(r.stay_date): r for r in self.get("night_rates") or []}
		meal_reading = booking_reading(self)
		meal_levy = (meal_reading["levy_on_extras"] and not exempt
		             and percent)

		def tax_of(amount, tax):
			return round(tax / amount * 100, 2) if amount else 0.0

		def move_levy(night, c, new, tax_rate, whole):
			"""Lines that take a night's posted levy to the new rate's: a credit
			on each bill holding a share of it, or (`whole`) each share out and
			the new levy in on the bill that held the most."""
			if not follows:
				return
			was = round(c["levy_base"], places)
			if whole and night not in voided:
				now = round(new * levy_pct, places)  # posted again as quoted today
			else:
				# a credit keeps the percentage the night was posted at, as an
				# extra's levy does; a voided levy keeps only what still stands
				now = round(was * new / c["base"], places) if c["base"] else was
			now_gst = tax_rate if levy_taxed else 0.0
			bills = c["levy_bills"]
			largest = bills[0][0] if bills else None
			if whole:
				if now == was and (not now or now_gst == tax_of(c["levy_base"], c["levy_tax"])):
					return
				parts = [(folio, -round(held, 6), tax_of(held, tax),
				          f"correction: night of {night} reversed at {held:,.{places}f}")
				         for folio, held, tax in bills]
				parts.append((largest, now, now_gst,
				              f"correction: night of {night} at {now:,.{places}f}"))
			else:
				if now >= was:
					return  # a credit never raises what a charged night holds
				# each bill's share of the difference; the largest takes the rest
				left, parts = round(now - was, places), []
				for folio, held, tax in reversed(bills):
					amount = left if folio == largest else round((now - was) * held / was, places)
					left = round(left - amount, places)
					parts.append((folio, amount, tax_of(held, tax),
					              f"change: night of {night} {held:,.{places}f}"
					              f" to {held + amount:,.{places}f}"))
			for folio, amount, rate, what in parts:
				if not amount:
					continue
				out["lines"].append({
					"night": night, "folio": folio,
					"charge_type": "Room Levy", "amount": amount, "gst_rate": rate,
					"description": f"{label} {what}"[:140]})
				c["levy_base"] += amount
				c["levy_tax"] += amount * rate / 100

		for row in rows:
			night = str(row["stay_date"])
			c = charged.get(night)
			b = booked.get(night)
			if b:
				# a booked night is held like a kept charged night, with no folio
				bb, bg = flt(b.rate), flt(b.gst_rate)
				held_levy = quoted_levy(night, bb)
				c = {"base": bb, "gst_rate": bg, "levy_base": held_levy,
				     "levy_tax": held_levy * bg / 100 if levy_taxed else 0}
				row["demand_premium_pct"] = flt(b.demand_premium_pct)
				row["extra_guest_rate"] = flt(b.get("extra_guest_rate"))
			if not c:
				continue
			kept = b or prev_meals.get(night)
			if kept is not None:
				# each at its own tax: a meal can be split over two rates
				for sign, meal in ((1, kept), (-1, row)):
					one = sign * flt(meal.get("meal_amount"))
					if not one:
						continue
					rate = flt(meal_rate(self.property, meal.get("meal_tax_split"))) / 100
					levy = one * levy_pct if meal_levy else 0.0
					out["base"] += one + levy
					out["tax"] += (one + (levy if levy_taxed else 0)) * rate
				row["meal_amount"] = flt(kept.meal_amount)
				row["meal_tax_split"] = kept.get("meal_tax_split")
			new, new_gst = flt(row["rate"]), flt(row["gst_rate"])
			base, gst = c["base"], c["gst_rate"]
			changed = abs(new - base) >= cent_tol(0.01, digits) or (correct and abs(new_gst - gst) >= cent_tol(0.01, digits))
			action = "kept" if changed else "same"
			if b:
				pass  # never corrected or credited: nothing of it is on a folio
			elif changed and correct:
				out["lines"] += [
					{"night": night, "folio": c["folio"], "amount": -base,
					 "gst_rate": gst,
					 "description": f"Rate correction: night of {night} reversed at {base:{money}}"},
					{"night": night, "folio": c["folio"], "amount": round(new, digits),
					 "gst_rate": new_gst,
					 "description": f"Rate correction: night of {night} at {new:{money}}"},
				]
				move_levy(night, c, new, new_gst, whole=True)
				base, gst, action = new, new_gst, "corrected"
			elif changed and policy == "Credit the difference" and new < base:
				out["lines"].append(
					{"night": night, "folio": c["folio"],
					 "amount": round(new - base, digits), "gst_rate": gst,
					 "description": f"Rate change: night of {night} {base:{money}} to {new:{money}}"})
				move_levy(night, c, new, gst, whole=False)
				action = "credited"
				base = new
			# a kept night's levy stays as posted
			# ponytail: the quote taxes its levy at the stay's average rate;
			# a per-night levy rate here can differ by a rounding paisa
			levy_new = quoted_levy(night, new)
			levy_tax_new = levy_new * new_gst / 100 if levy_taxed else 0
			# a billed night that gains or loses its levy because the exemption
			# changed gains or loses it net of the voucher's share
			counted = 1.0
			if voucher_share and not b and (
					c["levy_base"] if exempt else night not in billed_levy):
				counted -= voucher_share
			out["base"] += (base - new) + (c["levy_base"] - levy_new) * counted
			out["tax"] += ((base * gst - new * new_gst) / 100
			               + (c["levy_tax"] - levy_tax_new) * counted)
			if action != "same" and not b:  # the summary is of nights on the folio
				out["nights"].append({"date": night, "charged": c["base"],
				                      "new": round(new, digits), "action": action})
			row["rate"], row["gst_rate"] = round(base, digits), gst
		out["base"], out["tax"] = round(out["base"], digits), round(out["tax"], digits)
		return out

	def _apply_commission(self):
		if getattr(self, "travel_agent", None):
			pct = frappe.db.get_value(
				"Travel Agent", self.travel_agent, "commission_pct") or 0
			self.commission_amount = float(self.amount_before_tax or 0) * float(pct) / 100
		# ponytail: an OTA booking's commission is set once at booking
		# (channel_manager.set_ota_commission) and kept; a re-price does not
		# rescale it. Store the % on the stay if that ever matters.
		elif not self.get("channel"):
			self.commission_amount = 0

	def validate_room_belongs_to_type(self):
		if not self.room:
			return
		room_type = frappe.db.get_value("Room", self.room, "room_type")
		if room_type != self.room_type:
			# help the user by naming the rooms they CAN move to: rooms of the
			# reservation's own type that are free for these dates
			from kamra.api import _available_rooms_raw
			free = [
				r.room_number for r in _available_rooms_raw(
					self.property, self.room_type,
					self.check_in_date, self.check_out_date)
				if r.name != self.room
			]
			if free:
				hint = " " + _("Free {0} rooms for these dates: {1}.").format(
					self.room_type, ", ".join(free))
			else:
				hint = " " + _("No {0} rooms are free for these dates.").format(
					self.room_type)
			frappe.throw(
				_("Room {0} belongs to {1}, not {2}.").format(
					self.room, room_type, self.room_type
				) + hint
			)

	def validate_no_overlap(self):
		"""A physical room can hold only one live reservation per night.

		This check is the seed of Kamra's no-overbooking guarantee: it runs
		on every insert/update, regardless of whether a human or an AI agent
		created the booking.
		"""
		if not self.room or self.status in (
			"Cancelled", "No Show", "Checked Out", "Waitlist",
			"Inquiry", "Quoted", "Requested",
		):
			return
		# serialize concurrent bookings for the same room: the row lock
		# makes the second transaction wait, and the locking read below
		# then sees the first one's committed reservation — check-then-
		# insert alone would let two simultaneous requests both pass
		frappe.db.get_value("Room", self.room, "name", for_update=True)
		# a day-use stay occupies [check_in, check_in + 1 day) — GREATEST
		# normalises both sides of the comparison
		conflict = frappe.db.sql(
			"""
			SELECT name FROM `tabReservation`
			WHERE room = %(room)s
			  AND name != %(name)s
			  AND status IN ('Confirmed', 'Checked In', 'Held', 'Pending Payment')
			  AND check_in_date < GREATEST(%(check_out)s,
			                               DATE_ADD(%(check_in)s, INTERVAL 1 DAY))
			  AND GREATEST(check_out_date,
			               DATE_ADD(check_in_date, INTERVAL 1 DAY)) > %(check_in)s
			LIMIT 1
			FOR UPDATE
			""",
			{
				"room": self.room,
				"name": self.name or "new",
				"check_in": self.check_in_date,
				"check_out": self.check_out_date,
			},
		)
		if conflict:
			frappe.throw(
				_("Room {0} is already booked ({1}) for these dates.").format(
					self.room, conflict[0][0]
				),
				title=_("Double booking blocked"),
				exc=InventoryRefused,
			)

	def validate_itinerary_leg(self):
		"""A leg of an itinerary can't overlap another live leg of the same
		trip - the guest can't sleep in two hotels on one night. Runs on
		every save, so amend_stay on one leg is held to it too.

		The link itself is kamra.crs's alone (it sets it with db.set_value
		when it books a leg): a save that adds, moves or drops it, from
		/api/resource say, is refused."""
		previous = None if self.is_new() else self.get_doc_before_save()
		if (self.get("itinerary") or None) != ((previous and previous.get("itinerary")) or None):
			frappe.throw(_("A stay joins or leaves a trip only through the "
			               "trip itself."), frappe.PermissionError)
		from kamra.reservation_state import holds_inventory
		if self.get("itinerary") and holds_inventory(self.status):
			from kamra.crs import assert_leg_fits
			assert_leg_fits(self.itinerary, self.check_in_date,
			                self.check_out_date, self.name, self.property)

	def validate_room_vacant(self):
		"""One guest in a room at a time. The night-based overlap guard lets a
		new stay start on another stay's departure date - right for bookings,
		since the departing guest will be gone by then - but a guest still
		Checked In has not gone. Checking in (or moving in-house) to a room
		whose occupant has not checked out yet is refused until they do."""
		if self.status != "Checked In" or not self.room:
			return
		before = self.get_doc_before_save()
		if before and before.status == "Checked In" and before.room == self.room:
			return  # already in this room; an unrelated edit
		# the occupant holds the room until they check out: their stay runs
		# to their departure date or, while they are still in, to tomorrow
		occupant = frappe.db.sql(
			"""
			SELECT name, guest_name FROM `tabReservation`
			WHERE room = %(room)s AND name != %(name)s
			  AND status = 'Checked In'
			  AND check_in_date < GREATEST(%(check_out)s,
			                               DATE_ADD(%(check_in)s, INTERVAL 1 DAY))
			  AND GREATEST(check_out_date,
			               DATE_ADD(check_in_date, INTERVAL 1 DAY),
			               DATE_ADD(%(today)s, INTERVAL 1 DAY)) > %(check_in)s
			LIMIT 1
			FOR UPDATE
			""",
			{"room": self.room, "name": self.name or "new",
			 "check_in": self.check_in_date, "check_out": self.check_out_date,
			 "today": today()},
			as_dict=True,
		)
		if occupant:
			room_no = frappe.db.get_value("Room", self.room, "room_number") \
				or self.room
			frappe.throw(
				_("Room {0} is still occupied by {1} ({2}). Check them out "
				  "first, or choose another room.").format(
					room_no, occupant[0].guest_name or occupant[0].name,
					occupant[0].name),
				title=_("Room still occupied"),
				exc=InventoryRefused,
			)

	def validate_room_in_service(self):
		"""A blocked or Out of Order room takes no guest. Checked when the room
		is taken, the dates move or the guest checks in, so other edits of a
		stay already sitting in such a room still save."""
		live = ("Confirmed", "Checked In", "Held", "Pending Payment")
		if not self.room or self.status not in live:
			return
		before = self.get_doc_before_save()
		takes_room = (not before or before.room != self.room or before.status not in live
		              or (self.status == "Checked In" and before.status != "Checked In"))
		moves_dates = before and (
			getdate(before.check_in_date) != getdate(self.check_in_date)
			or getdate(before.check_out_date) != getdate(self.check_out_date))
		if not (takes_room or moves_dates):
			return
		# the same row lock a Room Block takes, so the two can't both get through
		room = frappe.db.get_value("Room", self.room, ["room_number", "housekeeping_status"],
		                           as_dict=True, for_update=True)
		# Out of Order has no dates: it stops the room being taken, not a guest
		# already in it from staying another night
		if takes_room and room.housekeeping_status == "Out of Order":
			frappe.throw(_("Room {0} is Out of Order. Choose another room, or put it "
			               "back in service first.").format(room.room_number),
			             title=_("Room not available"), exc=InventoryRefused)
		block = frappe.db.sql(
			"""
			SELECT from_date, to_date FROM `tabRoom Block`
			WHERE room = %(room)s AND block_status = 'Active'
			  AND from_date < GREATEST(%(check_out)s, DATE_ADD(%(check_in)s, INTERVAL 1 DAY))
			  AND to_date > %(check_in)s
			LIMIT 1
			LOCK IN SHARE MODE
			""",
			{"room": self.room, "check_in": self.check_in_date,
			 "check_out": self.check_out_date},
			as_dict=True,
		)
		if block:
			frappe.throw(_("Room {0} is blocked from {1} to {2}. Choose another room, or "
			               "release the block first.").format(
				room.room_number, frappe.format(block[0].from_date, "Date"),
				frappe.format(block[0].to_date, "Date")),
				title=_("Room not available"), exc=InventoryRefused)

	def validate_villa_lockout(self):
		if self.status in (
			"Cancelled", "No Show", "Checked Out", "Waitlist",
			"Inquiry", "Quoted", "Requested",
		) or not self.room_type:
			return

		conflict = villa_lockout_conflict(
			self.property, self.room_type, self.check_in_date,
			self.check_out_date, exclude=self.name, for_update=True)
		if not conflict:
			return
		if is_entire_place(self.room_type):
			frappe.throw(
				_("This property cannot be booked as an Entire Villa for these dates because an individual room is already booked at {0} under Reservation {1}.").format(
					self.property, conflict
				),
				title=_("Double Booking Blocked"),
				exc=InventoryRefused,
			)
		frappe.throw(
			_("This room cannot be booked for these dates because the Entire Villa is already booked at {0} under Reservation {1}.").format(
				self.property, conflict
			),
			title=_("Double Booking Blocked"),
			exc=InventoryRefused,
		)

	def _check_out_only_through_check_out(self):
		"""A stay becomes Checked Out only through kamra.api.check_out, which
		refuses while the bill is unpaid or laundry / a restaurant bill is
		still open. A status edit (Desk form, REST) would skip all of it."""
		previous = self.get_doc_before_save()
		if (previous and previous.status != "Checked Out"
				and self.status == "Checked Out" and not self.flags.kamra_check_out):
			frappe.throw(_("Use Check out to check a guest out: it makes sure every "
			               "bill is cleared first."), title=_("Check out"))

	def on_update(self):
		from kamra.extra_bed import reservation_saved
		reservation_saved(self)
		lines = self.flags.pop("rate_change_lines", None)
		if lines:
			from kamra.folio import post_rate_lines
			post_rate_lines(self, lines)
		previous = self.get_doc_before_save()
		# a price held whole already is what the guest pays, voucher and all
		if previous and self.get("auto_price") and (
				cint(previous.levy_exempt) != cint(self.levy_exempt)
				# priced again: a Percent voucher is worth more or less now, and a
				# flat one sits differently on the room and the meals (#842)
				or previous.get("rate_lock_key") != self.get("rate_lock_key")):
			from kamra.folio import sync_voucher_discount
			sync_voucher_discount(self)
		old_status = previous.status if previous else None
		if self.status == old_status:
			return
		if self.status == "Checked In" and old_status == "Checked Out":
			self.handle_reinstate()
		elif self.status == "Checked In":
			self.handle_check_in()
		elif self.status == "Checked Out":
			self.handle_check_out()
		elif self.status == "Confirmed" and old_status in (
			"Held", "Pending Payment", "Requested", "Waitlist",
		):
			self._notify_confirmed()

	def _notify_confirmed(self):
		from kamra.guest_messages import queue_confirmation
		queue_confirmation(self)

	def _occupied_rooms(self, checking_in=True) -> list[str]:
		"""The rooms this stay holds: its assigned room, or for a whole-villa
		booking whose villa type has no rooms of its own, the member rooms
		(Out of Order ones excluded)."""
		if self.room:
			return [self.room]
		if uses_member_rooms(self.property, self.room_type):
			return [r.name for r in entire_place_rooms(
				self.property, self.room_type,
				include_out_of_order=not checking_in)]
		if checking_in:
			frappe.throw(_("Assign a room before check-in."))
		return []

	def handle_check_in(self):
		rooms = self._occupied_rooms()
		at = now_datetime()
		self.db_set({"actual_check_in": at, "checked_in_at": at,
		             "checked_in_by": frappe.session.user},
		            update_modified=False)
		# everyone on the register so far arrived with the guest; someone
		# added later gets their own time (api.update_occupants)
		for occ in self.get("occupants") or []:
			if not occ.get("arrived_at"):
				occ.db_set("arrived_at", at, update_modified=False)
		for room in rooms:
			frappe.db.set_value("Room", room, "occupancy_status", "Occupied")
		from kamra.folio import open_folio

		open_folio(self)
		# the advance stops being a deposit the moment the guest is in house:
		# it pays the stay, so it moves to the Guest ledger
		from kamra.ledger import transfer_advances_to_guest
		transfer_advances_to_guest(self.name)
		self.log_action("check_in", minutes_saved=10)

	def handle_reinstate(self):
		"""Back in house after a checkout undone the same day: the rooms are
		occupied again and the checkout clean is dropped. The folios stay as they are (kamra.api.reinstate_checkout
		reopened them)."""
		self.db_set({"actual_check_out": None, "check_out_business_date": None},
		            update_modified=False)
		from kamra.desk_extras import reverse_stay_points
		reverse_stay_points(self)
		# occupied again; it stays Dirty (the guest used it) for the next service
		for room in self._occupied_rooms(checking_in=False):
			frappe.db.set_value("Room", room, "occupancy_status", "Occupied")
		for task in frappe.get_all("Housekeeping Task", pluck="name", filters={
				"reservation": self.name, "task_type": "Checkout Clean",
				"status": ("in", ["Pending", "In Progress"])}):
			frappe.delete_doc("Housekeeping Task", task, ignore_permissions=True)

	def handle_check_out(self):
		from kamra.business_date import get_business_date
		self.db_set({"actual_check_out": now_datetime(),
		             "check_out_business_date": get_business_date(self.property)},
		            update_modified=False)
		from kamra.folio import post_remaining_nights
		from kamra.ledger import transfer_advances_to_guest

		post_remaining_nights(self)
		# a no-op unless an advance reached the stay some other way
		transfer_advances_to_guest(self.name)
		for room in self._occupied_rooms(checking_in=False):
			hk, occ = frappe.db.get_value(
				"Room", room, ["housekeeping_status", "occupancy_status"]) or (None, None)
			if hk == "Out of Order":
				# out of service: never flipped to Dirty, no checkout clean.
				# Only one that went out of order mid-stay is freed.
				if occ == "Occupied":
					frappe.db.set_value("Room", room, "occupancy_status", "Vacant")
				continue
			frappe.db.set_value(
				"Room",
				room,
				{"occupancy_status": "Vacant", "housekeeping_status": "Dirty"},
			)
			task = frappe.get_doc(
				{
					"doctype": "Housekeeping Task",
					"property": self.property,
					"room": room,
					"task_type": "Checkout Clean",
					"priority": "High",
					"status": "Pending",
					"reservation": self.name,
				}
			)
			task.insert(ignore_permissions=True)
		self.log_action("check_out", minutes_saved=12)
		from kamra.desk_extras import earn_for_stay
		earn_for_stay(self)

	def log_action(self, action_type, minutes_saved=0):
		from kamra.savings import log_action

		log_action(
			action_type=action_type,
			reference_doctype="Reservation",
			reference_name=self.name,
			property=self.property,
			minutes_saved=minutes_saved if self.source == "AI Agent" else 0,
			rationale=f"{self.guest_name}: {self.status}"
			          + (f", room {frappe.db.get_value('Room', self.room, 'room_number') or self.room}"
			             if self.room else ""),
		)


def on_doctype_update():
	"""Indexes for the locking reads in validate(): without them each
	FOR UPDATE scans, and locks, every reservation. (#984)"""
	frappe.db.add_index("Reservation", ["room_type", "status", "check_in_date"])
	frappe.db.add_index("Reservation", ["room", "status", "check_in_date"])
	frappe.db.add_index("Reservation", ["property", "status", "check_in_date"])
