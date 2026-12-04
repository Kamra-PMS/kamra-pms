"""Scoped tax mapping/quote through installed handlers; no money or bookings."""

import uuid
from unittest.mock import patch

import frappe
from werkzeug.test import EnvironBuilder

from kamra import service_accounts
from kamra.tests import test_stay_experiences_native as experience_native


class StayChargeNativeTest(experience_native.StayExperienceNativeTest):
	def setUp(self):
		super().setUp()
		self.stack.enter_context(patch.dict(frappe.conf, {"stay_connector_charges_enabled": 1}))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated category fixture
		self.category = (
			frappe.get_doc(
				dict(
					doctype="Transaction Code",
					code=self.code + "-LAUNDRY",
					description="Synthetic laundry",
					property=self.home,
					txn_type="Revenue",
					revenue_group="Other",
					charge_type="Laundry",
					default_tax_rate=7,
					disabled=0,
				)
			)
			.insert()
			.name
		)
		self.foreign_category = (
			frappe.get_doc(
				dict(
					doctype="Transaction Code",
					code=self.code + "-FOREIGN",
					description="Synthetic foreign",
					property=self.foreign,
					txn_type="Revenue",
					revenue_group="Other",
					charge_type="Misc",
					default_tax_rate=0,
					disabled=0,
				)
			)
			.insert()
			.name
		)
		frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- scoped synthetic writer
		self.items[0]["amount_minor"] = 1050
		self.sync()

	def charge_command(self, action, method="GET", **changes):
		from frappe.handler import execute_cmd

		values = dict(property=self.home)
		if action not in ("categories",):
			values["source_scope"] = self.scope
		if action in ("quote", "map_category"):
			values.update(source_id=self.items[0]["source_id"], revision=1)
		if action == "map_category":
			values["income_category"] = self.category
		values.update(changes)
		cmd = "kamra.stay_charges." + action
		old_request, old_form = getattr(frappe.local, "request", None), frappe.local.form_dict
		frappe.local.request = EnvironBuilder(method=method, path="/api/method/" + cmd).get_request()
		frappe.local.form_dict = frappe._dict(values)
		try:
			service_accounts.enforce_scope()
			return execute_cmd(cmd)
		finally:
			frappe.local.request, frappe.local.form_dict = old_request, old_form

	def test_mapping_and_canonical_tax_quote_without_posting(self):
		categories = self.charge_command("categories")["categories"]
		self.assertIn(self.category, {row["name"] for row in categories})
		self.assertNotIn(self.foreign_category, {row["name"] for row in categories})
		first = self.charge_command("map_category", "POST")
		self.assertEqual(
			first["request_digest"], self.charge_command("map_category", "POST")["request_digest"]
		)
		with self.assertRaises(frappe.ValidationError):
			self.charge_command("map_category", "POST", income_category=self.foreign_category)
		self.assertEqual(self.charge_command("mappings")["items"][0]["income_category"], self.category)
		quote = self.charge_command("quote")
		self.assertEqual(
			(quote["base_amount_minor"], quote["tax_amount_minor"], quote["amount_minor"]), (1050, 74, 1124)
		)
		self.assertEqual(quote["tax_basis"], "pms_adds_tax")
		self.assertEqual(self.charge_command("quote", quantity=2)["amount_minor"], 2247)
		self.assertEqual({dt: frappe.db.count(dt) for dt in self.money_counts}, self.money_counts)
		self.assertEqual(self.experience().price, 0)
		self.assertEqual(self.experience().disabled, 1)
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_quote_rejects_missing_retired_stale_and_cross_property_sources(self):
		with self.assertRaises(frappe.DoesNotExistError):
			self.charge_command("quote")
		self.charge_command("map_category", "POST")
		for changes in ({"property": self.foreign}, {"source_scope": str(uuid.uuid4())}):
			with self.assertRaises(frappe.PermissionError):
				self.charge_command("quote", **changes)
		for changes in ({"revision": 2}, {"quantity": 0}, {"quantity": 51}):
			with self.assertRaises(frappe.ValidationError):
				self.charge_command("quote", **changes)
		with patch.dict(frappe.conf, {"stay_connector_charges_enabled": 0}):
			with self.assertRaises(frappe.PermissionError):
				self.charge_command("quote")
		self.items[0]["active"] = False
		self.sync(revision=2)
		with self.assertRaises(frappe.ValidationError):
			self.charge_command("quote", revision=2)
		frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- catalog-only scope rejection
		with self.assertRaises(frappe.PermissionError):
			self.charge_command("categories")

	def test_tax_and_source_changes_produce_new_quote_and_mapping_is_guarded(self):
		self.charge_command("map_category", "POST")
		first = self.charge_command("quote")
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic configured-tax change
		code = frappe.get_doc("Transaction Code", self.category)
		code.default_tax_rate = 0
		code.save()
		mapping = frappe.get_doc("Stay Experience Tax Mapping", self.experience().name)
		with self.assertRaises(frappe.PermissionError):
			mapping.save()
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Stay Experience Tax Mapping", mapping.name)
		frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- restore scoped synthetic connector
		second = self.charge_command("quote")
		self.assertEqual(second["amount_minor"], 1050)
		self.assertNotEqual(first["request_digest"], second["request_digest"])
		self.items[0]["amount_minor"] = 2000
		self.sync(revision=2)
		with self.assertRaises(frappe.ValidationError):
			self.charge_command("quote")
		self.assertEqual(self.charge_command("quote", revision=2)["amount_minor"], 2000)
		self.assertEqual({dt: frappe.db.count(dt) for dt in self.money_counts}, self.money_counts)
