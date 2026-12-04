"""Installed read-only source projection; no sales or financial side effects."""

import uuid
from unittest.mock import patch

import frappe
from werkzeug.test import EnvironBuilder

from kamra import service_accounts
from kamra.tests import test_stay_connector_native as connector_native


class StayExperienceNativeTest(connector_native.StayConnectorNativeTest):
	source_amount_minor = 12345

	def setUp(self):
		super().setUp()
		self.stack.enter_context(patch.dict(frappe.conf, {"stay_connector_experiences_enabled": 1}))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated catalog fixture
		result = service_accounts.create_service_account(
			self.code + " experiences", ["stay.catalog", "stay.experiences"], [self.home]
		)
		self.writer = result["user"]
		self.users.append(self.writer)
		self.scope = str(uuid.uuid4())
		self.items = [
			dict(
				source_id=str(uuid.uuid4()),
				name="Synthetic Thai Massage",
				description="Synthetic only",
				unit="person",
				amount_minor=self.source_amount_minor,
				active=True,
			)
		]
		frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- scoped synthetic writer

	def sync(self, **changes):
		from frappe.handler import execute_cmd

		values = dict(
			property=self.home, source_scope=self.scope, revision=1, currency="THB", items=self.items
		)
		values.update(changes)
		cmd = "kamra.stay_experiences.sync"
		old_request, old_form = getattr(frappe.local, "request", None), frappe.local.form_dict
		frappe.local.request = EnvironBuilder(method="POST", path="/api/method/" + cmd).get_request()
		frappe.local.form_dict = frappe._dict(values)
		try:
			service_accounts.enforce_scope()
			return execute_cmd(cmd)
		finally:
			frappe.local.request, frappe.local.form_dict = old_request, old_form

	def experience(self):
		return frappe.get_doc(
			"Experience",
			frappe.db.get_value(
				"Experience", {"property": self.home, "stay_source_id": self.items[0]["source_id"]}
			),
		)

	def test_source_replay_update_and_retirement_without_money_or_booking(self):
		first = self.sync()
		self.assertEqual(self.sync()["request_digest"], first["request_digest"])
		exp = self.experience()
		identity = exp.name
		self.assertEqual(exp.stay_amount_minor, self.source_amount_minor)
		self.assertEqual(exp.stay_price_display, f"THB {self.source_amount_minor / 100:.2f} / person")
		self.assertEqual(exp.price, 0)
		self.assertEqual(exp.disabled, 1)
		self.assertEqual(exp.show_on_booking_page, 0)
		self.items[0]["amount_minor"] = 20000
		self.sync(revision=2)
		self.assertEqual(self.experience().name, identity)
		self.assertEqual(self.experience().stay_amount_minor, 20000)
		self.sync(revision=3, items=[])
		self.assertEqual(self.experience().stay_source_active, 0)
		self.assertEqual(frappe.db.count("Experience", {"property": self.home}), 1)
		self.assertEqual({dt: frappe.db.count(dt) for dt in self.money_counts}, self.money_counts)
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_scope_flag_cross_property_and_source_ownership(self):
		with patch.dict(frappe.conf, {"stay_connector_experiences_enabled": 0}):
			with self.assertRaises(frappe.PermissionError):
				self.sync()
		with self.assertRaises(frappe.PermissionError):
			self.sync(property=self.foreign)
		self.sync()
		with self.assertRaises(frappe.PermissionError):
			self.sync(source_scope=str(uuid.uuid4()), revision=2)
		frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- catalog-only fixture
		with self.assertRaises(frappe.PermissionError):
			self.sync()
		self.assertEqual(service_accounts.scope_roles(["stay.experiences"]), {"Kamra Service Account"})

	def test_stale_changed_duplicate_and_unexpected_payload_reject(self):
		self.sync(revision=2)
		with self.assertRaises(frappe.ValidationError):
			self.sync()
		self.items[0]["amount_minor"] += 1
		with self.assertRaises(frappe.ValidationError):
			self.sync(revision=2)
		with self.assertRaises(frappe.ValidationError):
			self.sync(revision=3, items=self.items * 2)
		with self.assertRaises(frappe.ValidationError):
			self.sync(revision=3, items=[{**self.items[0], "guest": "not allowed"}])
		self.assertEqual(self.experience().stay_amount_minor, self.source_amount_minor)

	def test_manual_edit_delete_reparent_and_forged_projection_are_blocked(self):
		self.sync()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- attempt normal privileged edits
		for field, value in (
			("stay_snapshot", ""),
			("price", 999),
			("stay_amount_minor", 999),
			("disabled", 0),
			("property", self.foreign),
		):
			doc = self.experience()
			doc.set(field, value)
			with self.assertRaises(frappe.PermissionError):
				doc.save()
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Experience", self.experience().name)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				dict(
					doctype="Experience",
					property=self.home,
					experience_name="Forged",
					stay_source="Travigo Stay",
				)
			).insert()
		normal = frappe.get_doc(
			dict(
				doctype="Experience",
				property=self.home,
				experience_name="Independent PMS Experience",
				price=20,
			)
		).insert()
		normal.price = 25
		normal.save()
		self.assertEqual(normal.price, 25)

	def test_partial_snapshot_failure_is_atomic(self):
		self.sync()
		self.items[0]["amount_minor"] = 999
		with patch(
			"kamra.kamra.doctype.experience.experience.Experience.validate",
			side_effect=ValueError("synthetic failure"),
		):
			with self.assertRaises(ValueError):
				self.sync(revision=2)
		self.assertEqual(self.experience().stay_amount_minor, self.source_amount_minor)
		self.assertEqual(
			frappe.db.get_value("Stay Experience Snapshot", {"property": self.home}, "revision"), 1
		)
		self.sync(revision=2)
		self.assertEqual(self.experience().stay_amount_minor, 999)

	def test_native_booking_cannot_sell_a_projected_price(self):
		self.sync()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated native booking attempt
		from kamra.api import create_booking

		with self.assertRaises(frappe.PermissionError):
			create_booking(
				self.home,
				self.room_type,
				self.start,
				self.end,
				"Synthetic projection buyer",
				phone="+66810000001",
				addons=[{"experience": self.experience().name, "qty": 1}],
			)
		self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"])
