"""Exercise actual Reservation validation with isolated Frappe seams.

No Frappe site, database, network or source-string assertions are used. Only
unrelated model methods and imported service dependencies are substituted.
Run with ``python -B kamra/tests/test_nightly_quota_entrypoint.py``.
"""

from contextlib import contextmanager
from datetime import date, datetime, timedelta
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch


START = date(2027, 1, 1)
MODEL = Path(__file__).resolve().parents[1] / "kamra" / "doctype" / "reservation" / "reservation.py"


class AttrDict(dict):
	__getattr__ = dict.get
	__setattr__ = dict.__setitem__


def as_date(value):
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	return date.fromisoformat(str(value)[:10])


@contextmanager
def model_seam(guard_result=True, reject=False, pool_reject=False):
	"""Import the real model while replacing only its external dependencies."""
	events = []
	frappe = ModuleType("frappe")
	frappe.ValidationError = type("ValidationError", (Exception,), {})
	frappe._ = lambda message: message
	frappe._dict = AttrDict
	frappe.flags = AttrDict()

	def get_value(doctype, name, fieldname, **kwargs):
		if doctype == "Property" and fieldname == "name":
			events.append(("property_lock", name, kwargs.get("for_update")))
			return name
		if fieldname == "overbooking_pct":
			return 0
		return name

	frappe.db = SimpleNamespace(
		get_value=Mock(side_effect=get_value), count=Mock(return_value=1),
		sql=Mock(return_value=[]), commit=Mock(), set_value=Mock())

	def throw(message, exc=None, **kwargs):
		raise (exc or frappe.ValidationError)(message)

	frappe.throw = throw
	frappe_model = ModuleType("frappe.model")
	frappe_document = ModuleType("frappe.model.document")

	class Document:
		def get(self, key, default=None):
			return getattr(self, key, default)

	frappe_document.Document = Document
	utils = ModuleType("frappe.utils")
	utils.cint = lambda value: int(value or 0)
	utils.flt = lambda value: float(value or 0)
	utils.getdate = as_date
	utils.date_diff = lambda end, start: (as_date(end) - as_date(start)).days
	utils.add_days = lambda start, days: as_date(start) + timedelta(days=days)
	utils.formatdate = str
	utils.today = lambda: str(START)
	utils.now_datetime = lambda: datetime(2027, 1, 1)
	kamra = ModuleType("kamra")
	kamra.__path__ = []
	quota_service = ModuleType("kamra.nightly_quota")
	pool_service = ModuleType("kamra.channel_room_pool")
	state = ModuleType("kamra.reservation_state")
	state.holds_inventory = lambda status: status in {"Confirmed", "Checked In", "Held", "Pending Payment"}
	occupancy = ModuleType("kamra.occupancy")
	occupancy.InventoryRefused = type("InventoryRefused", (frappe.ValidationError,), {})
	occupancy.assert_reservation_inventory = Mock(side_effect=lambda doc: events.append(("occupancy", doc.name)))
	frappe.occupancy_assert = occupancy.assert_reservation_inventory
	modules = {"frappe": frappe, "frappe.model": frappe_model,
	           "frappe.model.document": frappe_document, "frappe.utils": utils,
	           "kamra": kamra, "kamra.nightly_quota": quota_service,
	           "kamra.reservation_state": state, "kamra.occupancy": occupancy,
	           "kamra.channel_room_pool": pool_service}
	with patch.dict(sys.modules, modules):
		spec = importlib.util.spec_from_file_location("nightly_reservation_entrypoint_under_test", MODEL)
		model = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(model)

		def pool_guard(doc):
			events.append(("channel_pool", doc.property))
			if pool_reject:
				raise model.InventoryRefused("channel pool refused")

		pool_service.validate_reservation_pool = Mock(side_effect=pool_guard)
		frappe.pool_assert = pool_service.validate_reservation_pool

		def guard(doc):
			events.append(("quota", doc.property))
			if reject:
				raise model.InventoryRefused("quota refused")
			return guard_result

		quota_service.validate_reservation = Mock(side_effect=guard)
		yield model, frappe, quota_service.validate_reservation, events


def make_doc(model, events, days=2, retain_capacity=False):
	doc = model.Reservation()
	doc.property, doc.room_type, doc.name = "PROP", "STD", "RES-test"
	doc.room, doc.status, doc.group_booking = None, "Confirmed", None
	doc.inventory_purpose = "Nightly"
	doc.check_in_date, doc.check_out_date = START, START + timedelta(days=days)
	doc.flags = AttrDict()
	methods = (
		"_sync_ota_live_key", "validate_dates", "_check_out_only_through_check_out",
		"validate_past_check_in", "validate_minimum_nights", "validate_status_transition",
		"validate_blacklist", "validate_occupancy", "validate_room_belongs_to_type",
		"validate_no_overlap", "validate_itinerary_leg", "validate_room_vacant",
		"validate_villa_lockout", "validate_cancellation_path", "apply_negotiated_rate_plan",
		"keep_hand_set_nights", "apply_pricing", "stamp_room_assignment",
	)
	for name in methods:
		setattr(doc, name, Mock(side_effect=lambda name=name: events.append((name,))))
	if not retain_capacity:
		doc.validate_type_capacity = Mock(side_effect=lambda: events.append(
			("capacity", doc.flags.get("nightly_quota_checked"))))
	doc._takes_new_inventory = Mock(return_value=False)
	return doc


class NightlyQuotaEntrypointTestCase(unittest.TestCase):
	def test_channel_pool_guard_runs_after_property_lock_and_before_quota_admission(self):
		with model_seam() as (model, frappe, guard, events):
			doc = make_doc(model, events)
			doc.validate()
			frappe.pool_assert.assert_called_once_with(doc)
			self.assertEqual(events[0], ("property_lock", "PROP", True))
			self.assertLess(events.index(("channel_pool", "PROP")), events.index(("quota", "PROP")))
			self.assertLess(events.index(("quota", "PROP")), events.index(("capacity", True)))

	def test_channel_pool_refusal_stops_quota_capacity_and_pricing(self):
		with model_seam(pool_reject=True) as (model, frappe, guard, events):
			doc = make_doc(model, events)
			with self.assertRaisesRegex(model.InventoryRefused, "channel pool refused"):
				doc.validate()
			frappe.pool_assert.assert_called_once_with(doc)
			guard.assert_not_called()
			doc.validate_type_capacity.assert_not_called()
			doc.apply_pricing.assert_not_called()
			frappe.db.commit.assert_not_called()
			frappe.db.set_value.assert_not_called()

	def test_property_lock_precedes_quota_and_guard_flag_reaches_capacity(self):
		with model_seam() as (model, frappe, guard, events):
			doc = make_doc(model, events)
			doc.validate()
			self.assertEqual(events[0], ("property_lock", "PROP", True))
			frappe.db.get_value.assert_called_once_with("Property", "PROP", "name", for_update=True)
			guard.assert_called_once_with(doc)
			self.assertIs(doc.flags.nightly_quota_checked, True)
			self.assertLess(events.index(("quota", "PROP")), events.index(("capacity", True)))
			self.assertLess(events.index(("capacity", True)), events.index(("apply_pricing",)))
			self.assertEqual(doc.nights, 2)
			frappe.db.commit.assert_not_called()
			frappe.db.set_value.assert_not_called()

	def test_disabled_guard_falls_through_and_clears_a_stale_enabled_flag(self):
		with model_seam(guard_result=False) as (model, frappe, guard, events):
			doc = make_doc(model, events)
			doc.flags.nightly_quota_checked = True
			doc.validate()
			guard.assert_called_once_with(doc)
			self.assertIs(doc.flags.nightly_quota_checked, False)
			frappe.pool_assert.assert_called_once_with(doc)
			self.assertIn(("capacity", False), events)
			doc.apply_pricing.assert_called_once_with()
			self.assertEqual(events[0], ("property_lock", "PROP", True))

	def test_guard_refusal_stops_capacity_and_pricing(self):
		with model_seam(reject=True) as (model, frappe, guard, events):
			doc = make_doc(model, events)
			with self.assertRaisesRegex(model.InventoryRefused, "quota refused"):
				doc.validate()
			guard.assert_called_once_with(doc)
			doc.validate_type_capacity.assert_not_called()
			doc.apply_pricing.assert_not_called()
			self.assertEqual(events[0], ("property_lock", "PROP", True))
			frappe.db.commit.assert_not_called()
			frappe.db.set_value.assert_not_called()

	def test_quota_on_and_off_both_retain_apartment_current_interval_occupancy_guard(self):
		for enabled in (True, False):
			with self.subTest(enabled=enabled), model_seam(guard_result=enabled) as (model, frappe, guard, events):
				doc = make_doc(model, events, days=730, retain_capacity=True)
				doc.validate()
				frappe.occupancy_assert.assert_called_once_with(doc)
				self.assertLess(events.index(("quota", "PROP")), events.index(("occupancy", "RES-test")))
				self.assertLess(events.index(("occupancy", "RES-test")), events.index(("apply_pricing",)))
				self.assertIs(doc.flags.nightly_quota_checked, enabled)

	def test_apartment_occupancy_refusal_still_stops_pricing_after_quota_guard(self):
		with model_seam() as (model, frappe, guard, events):
			doc = make_doc(model, events, days=730, retain_capacity=True)
			frappe.occupancy_assert.side_effect = model.InventoryRefused("synthetic tail block conflict")
			with self.assertRaises(model.InventoryRefused):
				doc.validate()
			guard.assert_called_once_with(doc)
			frappe.occupancy_assert.assert_called_once_with(doc)
			doc.apply_pricing.assert_not_called()

	def test_previous_held_nights_preserve_apartment_whole_interval_with_quota_on_or_off(self):
		for enabled, expected in ((True, 730), (False, 730)):
			with self.subTest(enabled=enabled), model_seam() as (model, frappe, guard, events):
				doc = make_doc(model, events, days=730)
				doc.flags.nightly_quota_checked = enabled
				doc.is_new = Mock(return_value=False)
				doc.get_doc_before_save = Mock(return_value=SimpleNamespace(
					room_type="STD", status="Confirmed", check_in_date=START,
					check_out_date=START + timedelta(days=730)))
				held = doc._nights_held_before()
				self.assertEqual(len(held), expected)
				self.assertIn(str(START + timedelta(days=expected - 1)), held)
				self.assertNotIn(str(START + timedelta(days=expected)), held)


if __name__ == "__main__":
	unittest.main()
