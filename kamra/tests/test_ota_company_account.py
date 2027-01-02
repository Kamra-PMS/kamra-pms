"""Check-in, "Who pays": an OTA that already collected the room is billed
through its company account.

"OTA prepaid" used to be a label: nothing was recorded as paid, so the bill
still asked the guest for the whole room and check-out refused. The desk's
process is one company account per OTA (on credit, no billing rules), set as
the booking's company, so the room goes to the account and the guest settles
the extras. When a booking says the OTA prepaid and has no company, the
check-in screen now offers that account (or opens it, once) and does the
rest. Skipping the offer leaves the booking exactly as it was."""

import frappe
from frappe.permissions import add_permission, add_user_permission, update_permission_property
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra import api, checkin, checkout
from kamra.checkin import _billing
from kamra.credit import CreditBlocked
from kamra.folio import open_folio, post_remaining_nights
from kamra.ledger import _ar_account
from kamra.tests.audit_fixtures import ensure_user
from kamra.tests.test_credit_control import set_setting

DESK = "ut.otaco.desk@test.local"
BOSS = "ut.otaco.admin@test.local"
AUDITOR = "ut.otaco.auditor@test.local"
OUTSIDER = "ut.otaco.outsider@test.local"
# a hotel's own roles: one with nothing on company accounts, one that only bills
NO_ACCOUNTS = "UT OTA No Accounts"
BILLER = "UT OTA Biller"
# (country, currency, room price, what the OTA sold the stay for, an extra, its tax %):
# 0, 2 and 3 decimals
HOTELS = (
	("Japan", "JPY", 11000, 12000, 700, 10),
	("India", "INR", 3000, 3300, 250, 12),
	("Indonesia", "IDR", 389000, 750000, 50000, 10),
	("Kuwait", "KWD", 45.125, 55.375, 3.5, 10),
)


class TestOtaCompanyAccount(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		# an OTA name no other account on the site can already carry
		self.ota = "TestOta" + frappe.generate_hash(length=6)
		self.prop, self.rt = self.hotel()

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture

	def hotel(self, room_price=4000, **fields):
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST OTACO " + frappe.generate_hash(length=8), **fields}
		).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": prop,
			"room_type_code": "TWN", "room_type_name": "Twin", "base_price": room_price,
			"tax_percent": 10, "adults_capacity": 2}).insert(ignore_permissions=True).name
		for n in ("101", "102", "103", "104"):
			frappe.get_doc({"doctype": "Room", "property": prop, "room_type": rt,
				"room_number": n, "housekeeping_status": "Clean"}).insert(ignore_permissions=True)
		return prop, rt

	def book(self, via=None, total=5000, prop=None, rt=None, **kw):
		"""A one-night stay the OTA sold for `total`."""
		via = self.ota if via is None else via
		out = api.create_booking(prop or self.prop, rt or self.rt, nowdate(),
		                         str(add_days(nowdate(), 1)), "OTA Guest", adults=2,
		                         booked_via=via or None,
		                         ota_ref=("UT" + frappe.generate_hash(length=8)) if via else None,
		                         ota_total=total if via else 0, **kw)
		return out["reservation"]

	def account(self, name=None, **fields):
		return frappe.get_doc({"doctype": "Corporate Account",
			"company_name": name or self.ota, "credit_allowed": 1, **fields}
		).insert(ignore_permissions=True).name

	def billing(self, res):
		return _billing(frappe.get_doc("Reservation", res))

	def accounts_like(self, name):
		return frappe.get_all("Corporate Account", filters={"company_name": ("like", name)},
		                      pluck="name")

	def folio(self, res, kind):
		return frappe.db.get_value("Folio", {"reservation": res, "folio_type": kind},
		                           ["name", "grand_total", "payments_total", "balance"],
		                           as_dict=True)

	# the offer

	def test_an_ota_prepaid_booking_with_no_company_is_offered_an_account(self):
		res = self.book()
		b = self.billing(res)
		self.assertEqual(b["payer"], "OTA prepaid")
		offer = b["ota_offer"]
		self.assertEqual(offer["channel"], self.ota)
		self.assertIsNone(offer["match"])
		self.assertTrue(offer["can_link"])
		self.assertTrue(offer["can_create"])

	def test_no_offer_when_the_booking_does_not_fit(self):
		# a company is already on the booking: Company pays, as it always did
		co = self.account("Other Co " + frappe.generate_hash(length=6))
		self.assertIsNone(self.billing(self.book(company=co))["ota_offer"])
		# the guest pays the hotel
		paying = self.book()
		frappe.db.set_value("Reservation", paying, "is_pay_at_hotel", 1)
		b = self.billing(paying)
		self.assertEqual(b["payer"], "OTA, guest pays here")
		self.assertIsNone(b["ota_offer"])
		# not an OTA booking at all
		self.assertIsNone(self.billing(self.book(via=""))["ota_offer"])

	def test_an_account_that_is_there_is_preselected_in_any_letter_case(self):
		shouting = self.account(self.ota.upper())
		b = self.billing(self.book(via=self.ota.lower()))
		self.assertEqual(b["ota_offer"]["match"], shouting)
		self.assertIn(shouting, [a["name"] for a in b["ota_offer"]["accounts"]])

	def test_a_known_site_is_matched_however_it_was_typed(self):
		# the booking says "booking" (kept as Booking.com); the account says Booking.com
		name = "Booking.com"
		if not frappe.db.exists("Corporate Account", name):
			self.account(name)
		frappe.db.set_value("Corporate Account", name, {"disabled": 0, "credit_allowed": 1})
		self.assertEqual(self.billing(self.book(via="booking"))["ota_offer"]["match"], name)

	def test_only_accounts_on_credit_are_listed(self):
		on_credit = self.account("Credit Co " + frappe.generate_hash(length=6))
		not_on_credit = self.account("Cash Co " + frappe.generate_hash(length=6), credit_allowed=0)
		off = self.account("Off Co " + frappe.generate_hash(length=6), disabled=1)
		listed = [a["name"] for a in self.billing(self.book())["ota_offer"]["accounts"]]
		self.assertIn(on_credit, listed)
		self.assertNotIn(not_on_credit, listed)
		self.assertNotIn(off, listed)

	# opening the account and billing the room to it

	def test_one_click_opens_the_account_and_bills_the_room_to_it(self):
		res = self.book()
		flow = checkin.bill_room_to_ota_account(res, create=1)
		acc = frappe.get_doc("Corporate Account", self.ota)
		self.assertEqual(acc.company_name, self.ota)
		self.assertEqual(acc.credit_allowed, 1)
		self.assertFalse(acc.billing_rules)
		self.assertTrue(frappe.db.exists("City Ledger Account",
		                                 {"property": self.prop, "company": acc.name}))
		doc = frappe.get_doc("Reservation", res)
		self.assertEqual(doc.company, acc.name)
		self.assertEqual(doc.booking_type, "Corporate")
		self.assertEqual(doc.channel, self.ota)
		# the screen is handed the new state
		self.assertEqual(flow["billing"]["payer"], "Company")
		self.assertIsNone(flow["billing"]["ota_offer"])
		self.assertEqual(flow["records"]["billing_check"]["payer"], "Company")

	def test_the_next_booking_from_that_ota_finds_the_account_and_opens_no_second(self):
		first, second = self.book(), self.book()
		checkin.bill_room_to_ota_account(first, create=1)
		self.assertEqual(self.billing(second)["ota_offer"]["match"], self.ota)
		# even a click on "create" reuses it
		checkin.bill_room_to_ota_account(second, create=1)
		self.assertEqual(len(self.accounts_like(self.ota)), 1)
		self.assertEqual(frappe.db.get_value("Reservation", second, "company"), self.ota)

	def test_creating_never_adds_a_second_account_for_a_name_in_other_letter_case(self):
		shouting = self.account(self.ota.upper())
		res = self.book(via=self.ota.lower())
		checkin.bill_room_to_ota_account(res, create=1)
		self.assertEqual(frappe.db.get_value("Reservation", res, "company"), shouting)
		self.assertEqual(len(self.accounts_like(self.ota)), 1)

	def test_picking_an_account_bills_the_room_to_it(self):
		co = self.account("Pick Co " + frappe.generate_hash(length=6))
		res = self.book()
		flow = checkin.bill_room_to_ota_account(res, company=co)
		self.assertEqual(frappe.db.get_value("Reservation", res, "company"), co)
		self.assertEqual(flow["billing"]["payer"], "Company")
		self.assertEqual(self.accounts_like(self.ota), [])

	def test_the_account_is_flagged_as_an_agent_in_receivables(self):
		from kamra.receivables import ar_accounts, save_ar_account
		co = self.account("Agent Co " + frappe.generate_hash(length=6))
		self.assertFalse(frappe.db.get_value("Corporate Account", co, "travel_agent"))
		checkin.bill_room_to_ota_account(self.book(), company=co)
		self.assertEqual(frappe.db.get_value("Corporate Account", co, "travel_agent"), 1)
		account = _ar_account(self.prop, co)
		row = next(r for r in ar_accounts(self.prop)["accounts"] if r["company"] == co)
		self.assertEqual(row["travel_agent"], 1)
		# the desk can take it off again; leaving it out keeps it
		save_ar_account(self.prop, co, account=account)
		self.assertEqual(frappe.db.get_value("Corporate Account", co, "travel_agent"), 1)
		save_ar_account(self.prop, co, account=account, travel_agent=0)
		self.assertEqual(frappe.db.get_value("Corporate Account", co, "travel_agent"), 0)

	def test_skipping_leaves_the_booking_as_it_was(self):
		res = self.book()
		checkin.confirm_billing(res, "OTA prepaid")
		doc = frappe.get_doc("Reservation", res)
		self.assertFalse(doc.company)
		self.assertEqual(doc.booking_type, "Individual")
		self.assertEqual(self.accounts_like(self.ota), [])
		self.assertEqual(self.billing(res)["payer"], "OTA prepaid")

	def test_a_guest_who_pays_the_hotel_is_not_moved_to_an_account(self):
		res = self.book()
		frappe.db.set_value("Reservation", res, "is_pay_at_hotel", 1)
		with self.assertRaises(frappe.ValidationError):
			checkin.bill_room_to_ota_account(res, create=1)
		self.assertEqual(self.accounts_like(self.ota), [])

	def test_a_booking_that_is_not_ota_prepaid_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			checkin.bill_room_to_ota_account(self.book(via=""), create=1)
		co = self.account("Taken Co " + frappe.generate_hash(length=6))
		with self.assertRaises(frappe.ValidationError):
			checkin.bill_room_to_ota_account(self.book(company=co), create=1)

	def test_bad_choices_are_refused_and_change_nothing(self):
		res = self.book()
		cash = self.account("Cash Only " + frappe.generate_hash(length=6), credit_allowed=0)
		off = self.account("Off Co " + frappe.generate_hash(length=6), disabled=1)
		for pick in ("No Such Company", cash, off):
			with self.subTest(pick=pick), self.assertRaises(frappe.ValidationError):
				checkin.bill_room_to_ota_account(res, company=pick)
		with self.assertRaises(frappe.ValidationError):
			checkin.bill_room_to_ota_account(res)  # neither an account nor "create"
		self.assertFalse(frappe.db.get_value("Reservation", res, "company"))

	def test_an_account_of_that_name_that_is_off_or_not_on_credit_is_not_duplicated(self):
		off = self.account(self.ota, disabled=1)
		res = self.book()
		offer = self.billing(res)["ota_offer"]
		self.assertIsNone(offer["match"])
		self.assertIn("off", (offer["blocked"] or "").lower())
		with self.assertRaises(frappe.ValidationError):
			checkin.bill_room_to_ota_account(res, create=1)
		frappe.db.set_value("Corporate Account", off, {"disabled": 0, "credit_allowed": 0})
		self.assertIn("credit", (self.billing(res)["ota_offer"]["blocked"] or "").lower())
		with self.assertRaises(frappe.ValidationError):
			checkin.bill_room_to_ota_account(res, create=1)
		self.assertEqual(self.accounts_like(self.ota), [off])

	# who may do what

	def test_the_desk_can_pick_an_account_but_not_open_one(self):
		ensure_user(DESK, ["Front Desk"])
		co = self.account("Desk Co " + frappe.generate_hash(length=6))
		res = self.book()
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- test persona
		offer = self.billing(res)["ota_offer"]
		self.assertTrue(offer["can_link"])
		self.assertFalse(offer["can_create"])
		with self.assertRaises(frappe.PermissionError):
			checkin.bill_room_to_ota_account(res, create=1)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test persona
		self.assertEqual(self.accounts_like(self.ota), [])
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- test persona
		checkin.bill_room_to_ota_account(res, company=co)
		self.assertEqual(frappe.db.get_value("Reservation", res, "company"), co)

	def test_a_hotel_admin_can_open_the_account(self):
		ensure_user(BOSS, ["Hotel Admin"])
		res = self.book()
		frappe.set_user(BOSS)  # nosemgrep: frappe-setuser -- test persona
		self.assertTrue(self.billing(res)["ota_offer"]["can_create"])
		checkin.bill_room_to_ota_account(res, create=1)
		self.assertEqual(frappe.db.get_value("Reservation", res, "company"), self.ota)

	# an account credit control blocks

	def test_a_blocked_account_tells_the_desk_how_to_carry_on(self):
		ensure_user(DESK, ["Front Desk"])
		ensure_user(BOSS, ["Hotel Admin"])
		co = self.account()
		set_setting(self.prop, "credit_control", "Block")
		frappe.db.set_value("City Ledger Account", _ar_account(self.prop, co),
		                    {"restricted": 1, "restricted_reason": "unpaid statements"})
		res = self.book()
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- test persona
		# picking it, and "open an account" (which finds the same one), say the same
		for args in ({"company": co}, {"create": 1}):
			with self.subTest(args=args):
				frappe.clear_messages()
				frappe.db.savepoint("ut_blocked")
				with self.assertRaises(CreditBlocked) as refused:
					checkin.bill_room_to_ota_account(res, **args)
				frappe.db.rollback(save_point="ut_blocked")  # as the web request does
				text = str(refused.exception)
				for part in (co, "unpaid statements", "take no money for the room",
				             "Change company"):
					self.assertIn(part, text)
				self.assertNotIn("CREDIT_BLOCKED", text)
				# the screen shows the first message the server sends
				self.assertEqual(frappe.local.message_log[0]["message"], text)
		# the desk carries on without the account
		checkin.confirm_billing(res, "OTA prepaid")
		api.check_in(res, room=frappe.db.get_value("Reservation", res, "room"))
		self.assertFalse(frappe.db.get_value("Reservation", res, "company"))
		# and the way out the message names works
		frappe.set_user(BOSS)  # nosemgrep: frappe-setuser -- test persona
		api.change_stay_company(res, "The OTA collected the room", co,
		                        override_reason="Agreed with the OTA")
		self.assertEqual(frappe.db.get_value("Reservation", res, "company"), co)

	# the offer lists only the accounts the person may see

	def grant(self, role, **rights):
		"""A hotel's own role with these rights, as ticked in Role Permission
		Manager. Undone after the test."""
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role}).insert(ignore_permissions=True)

		def undo():
			frappe.db.rollback()
			for doctype in rights:
				frappe.clear_cache(doctype=doctype)
			for user in (AUDITOR, OUTSIDER):
				frappe.clear_cache(user=user)

		self.addCleanup(undo)
		for doctype, ptypes in rights.items():
			add_permission(doctype, role, 0)  # read
			for ptype in ptypes:
				update_permission_property(doctype, role, 0, ptype, 1)
			frappe.clear_cache(doctype=doctype)

	def test_a_role_with_no_right_on_accounts_is_listed_none_and_still_checks_in(self):
		self.grant(NO_ACCOUNTS,
		           Reservation=("check_in_out", "guided_check_in", "view_stays"),
		           Folio=("bill",))
		ensure_user(OUTSIDER, [NO_ACCOUNTS])
		self.account()  # the OTA's own
		res = self.book()
		frappe.set_user(OUTSIDER)  # nosemgrep: frappe-setuser -- test persona
		self.assertFalse(frappe.has_permission("Corporate Account", "select"))
		offer = checkin.checkin_flow(res)["billing"]["ota_offer"]
		self.assertEqual(offer["accounts"], [])
		self.assertFalse(offer["can_link"])
		self.assertFalse(offer["can_create"])
		# the booking still opens, and the guest still checks in
		api.reservation_detail(res)
		api.check_in(res, room=frappe.db.get_value("Reservation", res, "room"))
		self.assertEqual(frappe.db.get_value("Reservation", res, "status"), "Checked In")

	def test_the_night_auditor_who_may_only_pick_accounts_gets_them_by_name(self):
		ensure_user(AUDITOR, ["Night Auditor"])
		co = self.account()
		res = self.book()
		frappe.set_user(AUDITOR)  # nosemgrep: frappe-setuser -- test persona
		offer = checkin.checkin_flow(res)["billing"]["ota_offer"]
		self.assertEqual(offer["match"], co)
		self.assertIn({"name": co, "company_name": co}, offer["accounts"])
		self.assertFalse(offer["can_link"])  # billing needs Folio: bill
		api.check_in(res, room=frappe.db.get_value("Reservation", res, "room"))
		# a hotel that lets the night auditor bill: the pick works
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test persona
		self.grant(BILLER, Folio=("bill",))
		ensure_user(AUDITOR, ["Night Auditor", BILLER])
		second = self.book()
		frappe.set_user(AUDITOR)  # nosemgrep: frappe-setuser -- test persona
		offer = checkin.checkin_flow(second)["billing"]["ota_offer"]
		self.assertTrue(offer["can_link"])
		self.assertIn(co, [a["name"] for a in offer["accounts"]])
		checkin.bill_room_to_ota_account(second, company=co)
		self.assertEqual(frappe.db.get_value("Reservation", second, "company"), co)

	def test_the_list_keeps_to_the_persons_user_permissions(self):
		ensure_user(DESK, ["Front Desk"])
		allowed = self.account("Allowed Co " + frappe.generate_hash(length=6))
		hidden = self.account("Hidden Co " + frappe.generate_hash(length=6))
		theirs = self.account()  # the OTA's own, not allowed to this person either
		add_user_permission("Corporate Account", allowed, DESK, ignore_permissions=True)
		self.addCleanup(frappe.clear_cache, user=DESK)
		self.addCleanup(frappe.db.delete, "User Permission", {"user": DESK})
		res = self.book()
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- test persona
		offer = self.billing(res)["ota_offer"]
		listed = [a["name"] for a in offer["accounts"]]
		self.assertIn(allowed, listed)
		self.assertNotIn(hidden, listed)
		self.assertNotIn(theirs, listed)
		# it is still known to exist, so nobody is offered to open a second one
		self.assertEqual(offer["match"], theirs)

	# the OTA has its account: Continue bills it, nobody is asked again

	def test_continue_bills_the_otas_own_account(self):
		self.account()
		offer = self.billing(self.book())["ota_offer"]
		self.assertEqual(offer["match"], self.ota)
		self.assertTrue(offer["auto"])
		self.assertEqual(offer["paid"], 0)

	def test_continue_bills_the_account_linked_in_booking_sources(self):
		# the payouts come from a company with another name
		payouts = self.account("Payouts " + frappe.generate_hash(length=6))
		frappe.get_doc({"doctype": "Booking Source", "source_name": self.ota,
			"source_type": "OTA", "ar_account": payouts}).insert(ignore_permissions=True)
		offer = self.billing(self.book())["ota_offer"]
		self.assertEqual(offer["match"], payouts)
		self.assertTrue(offer["auto"])

	def test_an_ota_with_no_usable_account_is_still_asked_about(self):
		res = self.book()
		self.assertFalse(self.billing(res)["ota_offer"]["auto"])  # no account yet
		co = self.account(credit_allowed=0)
		self.assertFalse(self.billing(res)["ota_offer"]["auto"])  # not on credit
		frappe.db.set_value("Corporate Account", co, {"credit_allowed": 1, "disabled": 1})
		self.assertFalse(self.billing(res)["ota_offer"]["auto"])  # switched off
		frappe.db.set_value("Corporate Account", co, "disabled", 0)
		self.assertTrue(self.billing(res)["ota_offer"]["auto"])

	def test_continue_bills_nothing_for_someone_who_may_not(self):
		ensure_user(DESK, ["Front Desk"])
		ensure_user(AUDITOR, ["Night Auditor"])
		self.account()
		res = self.book()
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- test persona
		self.assertTrue(self.billing(res)["ota_offer"]["auto"])
		frappe.set_user(AUDITOR)  # nosemgrep: frappe-setuser -- test persona
		self.assertFalse(self.billing(res)["ota_offer"]["auto"])  # needs Folio: bill
		# an account this person is not listed is not billed behind their back
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test persona
		other = self.account("Allowed Co " + frappe.generate_hash(length=6))
		add_user_permission("Corporate Account", other, DESK, ignore_permissions=True)
		self.addCleanup(frappe.clear_cache, user=DESK)
		self.addCleanup(frappe.db.delete, "User Permission", {"user": DESK})
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- test persona
		self.assertFalse(self.billing(res)["ota_offer"]["auto"])

	def test_money_already_on_the_guests_bill_is_looked_at_first(self):
		# billing the whole room to the account would leave that money on the
		# guest's bill and ask the OTA for it a second time
		for country, currency, price, sold, extra, _tax in HOTELS:
			with self.subTest(currency=currency):
				ota = "TestOta" + frappe.generate_hash(length=6)
				self.account(ota)
				prop, rt = self.hotel(price, country=country, currency=currency)
				res = self.book(via=ota, total=sold, prop=prop, rt=rt)
				self.assertTrue(self.billing(res)["ota_offer"]["auto"])
				api.record_advance(res, extra, mode="Bank Transfer")
				offer = self.billing(res)["ota_offer"]
				self.assertFalse(offer["auto"])
				self.assertAlmostEqual(offer["paid"], extra, delta=0.0005)
				self.assertEqual(offer["match"], ota)  # it can still be billed by hand

	def test_a_security_deposit_does_not_count_as_money_for_the_room(self):
		self.account()
		res = self.book()
		api.collect_security_deposit(res, 1000)
		offer = self.billing(res)["ota_offer"]
		self.assertTrue(offer["auto"])
		self.assertAlmostEqual(offer["paid"], 0, delta=0.0005)
		# held beside real money, only the real money counts
		api.record_advance(res, 400)
		offer = self.billing(res)["ota_offer"]
		self.assertFalse(offer["auto"])
		self.assertAlmostEqual(offer["paid"], 400, delta=0.0005)

	def test_blocking_room_charges_is_still_suggested_once_the_account_has_the_room(self):
		def suggested(res):
			return checkin.checkin_flow(res)["room_charges"]["recommend_block"]
		self.account()
		res = self.book()
		self.assertTrue(suggested(res))
		checkin.bill_room_to_ota_account(res, company=self.ota)
		self.assertTrue(suggested(res))  # the OTA still pays the room only
		api.collect_security_deposit(res, 1000)
		self.assertFalse(suggested(res))  # held for the extras
		# a company that is not the booking's OTA is as before
		co = self.account("Own Co " + frappe.generate_hash(length=6))
		self.assertFalse(suggested(self.book(company=co)))
		self.assertFalse(suggested(self.book(via="", company=self.ota)))

	# what it is all for: the guest pays only the extras

	def test_who_pays_reads_what_the_guest_owes_once_the_room_is_on_the_account(self):
		res = self.book(total=5000)
		self.assertEqual(self.billing(res)["balance_due"], 0)  # a label, as before
		checkin.bill_room_to_ota_account(res, create=1)
		b = self.billing(res)
		self.assertEqual(b["payer"], "Company")
		self.assertAlmostEqual(b["balance_due"], 0, delta=0.0005)
		# an extra bought with the booking is the guest's own
		extra = frappe.get_doc({"doctype": "Experience", "property": self.prop,
			"experience_name": "Airport pickup", "price": 750, "gst_rate": 12}
		).insert(ignore_permissions=True).name
		with_extra = self.book(addons=[{"experience": extra, "qty": 1}])
		checkin.bill_room_to_ota_account(with_extra, company=self.ota)
		self.assertAlmostEqual(self.billing(with_extra)["balance_due"], 840, delta=0.0005)

	def test_the_guest_settles_the_extras_and_check_out_bills_the_account(self):
		for country, currency, price, sold, extra, tax in HOTELS:
			with self.subTest(currency=currency):
				ota = "TestOta" + frappe.generate_hash(length=6)
				prop, rt = self.hotel(price, country=country, currency=currency)
				res = self.book(via=ota, total=sold, prop=prop, rt=rt)
				checkin.bill_room_to_ota_account(res, create=1)
				api.check_in(res, room=frappe.db.get_value("Reservation", res, "room"))
				doc = frappe.get_doc("Reservation", res)
				api.add_folio_charge(open_folio(doc), "Laundry", "Pressing", extra, gst_rate=tax)
				post_remaining_nights(doc)

				room, guest = self.folio(res, "Company"), self.folio(res, "Guest")
				stay = flt(frappe.db.get_value("Reservation", res, "amount_after_tax"))
				# the OTA's price goes on the account as the booking priced it (its tax
				# and base lines are rounded to the currency, so KWD can differ by a thousandth)
				self.assertAlmostEqual(flt(room.grand_total), stay, delta=0.005)
				self.assertEqual(
					{c.charge_type for c in frappe.get_doc("Folio", guest.name).charges},
					{"Laundry"})
				owed = flt(guest.balance)
				self.assertGreater(owed, 0)
				self.assertLess(owed, stay)
				# the guest's left to pay and the check-out screen agree
				self.assertAlmostEqual(self.billing(res)["balance_due"], owed, delta=0.0005)
				ctx = checkout.checkout_context(res)
				self.assertEqual([b["code"] for b in ctx["blockers"]], ["owed"])
				to_account = checkout.settlement_position(res)["to_city_ledger"]
				self.assertEqual([x[1] for x in to_account], [ota])
				# (that figure is shown to two decimals whatever the currency)
				self.assertAlmostEqual(flt(to_account[0][2]), flt(room.grand_total), delta=0.005)

				api.add_folio_payment(open_folio(doc), "Cash", owed)
				api.check_out(res)
				self.assertEqual(frappe.db.get_value("Reservation", res, "status"), "Checked Out")
				self.assertAlmostEqual(flt(self.folio(res, "Guest").balance), 0, delta=0.0005)
				self.assertAlmostEqual(flt(self.folio(res, "Company").balance), 0, delta=0.0005)
				ar = frappe.db.get_value("City Ledger Account",
				                         {"property": prop, "company": ota}, "balance")
				# (the ledger keeps two decimals whatever the currency)
				self.assertAlmostEqual(flt(ar), flt(room.grand_total), delta=0.005)
