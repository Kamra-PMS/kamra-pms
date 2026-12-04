"""Scoped service purchases through installed handlers, on synthetic sites only."""

import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import frappe
from werkzeug.test import EnvironBuilder

from kamra import service_accounts
from kamra.tests import test_stay_charges_native as tax_fixture
from kamra.tests import test_stay_connector_native as base
from kamra.tests import test_stay_experiences_native as experience_fixture


class StayServiceChargeNativeTest(base.StayConnectorNativeTest):
	sync = experience_fixture.StayExperienceNativeTest.sync
	experience = experience_fixture.StayExperienceNativeTest.experience
	charge_command = tax_fixture.StayChargeNativeTest.charge_command

	def setUp(self):
		super().setUp()
		self.stack.enter_context(
			patch.dict(
				frappe.conf,
				{
					"stay_connector_experiences_enabled": 1,
					"stay_connector_charges_enabled": 1,
					"stay_connector_prepaid_enabled": 1,
					"prepaid_folio_credit_enabled": 1,
				},
			)
		)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated fixtures
		self.writer = service_accounts.create_service_account(
			self.code + " service",
			["stay.catalog", "stay.experiences", "stay.charges", "stay.prepaid"],
			[self.home],
		)["user"]
		self.users.append(self.writer)
		self.category = (
			frappe.get_doc(
				dict(
					doctype="Transaction Code",
					code=self.code + "-LAUNDRY",
					property=self.home,
					description="Synthetic laundry",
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
		self.scope, self.source, self.order, self.key = (str(uuid.uuid4()) for _ in range(4))
		self.items = [
			dict(
				source_id=str(uuid.uuid4()),
				name="Synthetic laundry",
				description="Synthetic only",
				unit="bag",
				amount_minor=1050,
				active=True,
			)
		]
		frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- scoped synthetic caller
		self.sync()
		self.charge_command("map_category", "POST")
		self.quoted = self.charge_command("quote")

	def dispatch(self, command, http_method="POST", **values):
		from frappe.handler import execute_cmd

		command = "kamra." + command
		request, form = getattr(frappe.local, "request", None), frappe.local.form_dict
		frappe.local.request = EnvironBuilder(method=http_method, path="/api/method/" + command).get_request()
		frappe.local.form_dict = frappe._dict(dict(property=self.home, **values))
		try:
			service_accounts.enforce_scope()
			return execute_cmd(command)
		finally:
			frappe.local.request, frappe.local.form_dict = request, form

	def funding(self, **changes):
		values = dict(
			stay_order_reference=self.order,
			source_kind="settlement",
			source_id=self.source,
			amount_minor=1124,
			currency="THB",
			evidence_digest="a" * 64,
			source_occurred_at=datetime.now(timezone.utc).isoformat(),
			receiver="property",
			method="bank_transfer",
			source_status="paid",
		)
		values.update(changes)
		return self.dispatch("stay_prepaid.post", **values)

	def post(self, **changes):
		values = dict(
			charge_key=self.key,
			stay_order_reference=self.order,
			source_scope=self.scope,
			source_id=self.items[0]["source_id"],
			source_revision=1,
			quantity=1,
			quote_digest=self.quoted["request_digest"],
			funding_source_id=self.source,
		)
		values.update(changes)
		return self.dispatch("stay_service_charges.post", **values)

	def operation(self, name, **values):
		return self.dispatch(
			"stay_service_charges." + name,
			http_method="GET" if name in ("status", "allocations") else "POST",
			charge_key=self.key,
			**values,
		)

	def test_funded_service_replay_allocation_cancel_release_and_original_refund(self):
		before = {dt: frappe.db.count(dt) for dt in ("Reservation", "Guest")}
		source = self.funding()
		result = self.post()
		self.assertEqual(result["amount_minor"], 1124)
		self.assertEqual(self.post()["folio"], result["folio"])
		allocations = self.operation("allocations")
		self.assertTrue(allocations["complete"])
		self.assertEqual(allocations["allocations"], [])
		key = str(uuid.uuid4())
		allocation = self.operation("allocate", allocation_id=key, source_id=self.source, amount_minor=1124)
		self.assertEqual(
			self.operation("allocate", allocation_id=key, source_id=self.source, amount_minor=1124)[
				"transfer"
			],
			allocation["transfer"],
		)
		self.assertEqual(self.operation("status")["balance_minor"], 0)
		self.assertEqual(self.operation("cancel")["status"], "cancelled")
		self.assertEqual(self.operation("cancel")["status"], "cancelled")
		self.assertEqual(self.post()["status"], "cancelled")
		release_key = str(uuid.uuid4())
		released = self.operation(
			"release", allocation_id=release_key, original_allocation_id=key, amount_minor=1124
		)
		self.assertEqual(
			self.operation(
				"release", allocation_id=release_key, original_allocation_id=key, amount_minor=1124
			)["transfer"],
			released["transfer"],
		)
		history = self.operation("allocations")["allocations"]
		self.assertEqual([r["amount_minor"] for r in history], [1124, -1124])
		refunded = self.funding(
			source_kind="refund",
			source_id=str(uuid.uuid4()),
			original_source_id=self.source,
			source_status="completed",
		)
		self.assertEqual(refunded["folio"], source["folio"])
		self.assertEqual(frappe.db.get_value("Folio", source["folio"], "balance"), 0)
		folio = frappe.get_doc("Folio", result["folio"])
		self.assertEqual((len(folio.charges), len(folio.payments), folio.balance), (2, 0, 0))
		self.assertFalse(folio.invoice_number or folio.reservation)
		self.assertEqual({dt: frappe.db.count(dt) for dt in before}, before)
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_unpaid_stale_and_other_order_funding_never_create_a_supply(self):
		count = frappe.db.count("Folio")
		with self.assertRaises(frappe.DoesNotExistError):
			self.post()
		self.funding(stay_order_reference=str(uuid.uuid4()))
		with self.assertRaises(frappe.PermissionError):
			self.post()
		self.assertEqual(frappe.db.count("Folio"), count + 1)
		self.source = str(uuid.uuid4())
		self.funding()
		with self.assertRaises(frappe.ValidationError):
			self.post(quote_digest="b" * 64)
		self.items[0]["amount_minor"] = 1100
		self.sync(revision=2)
		with self.assertRaises(frappe.ValidationError):
			self.post()
		self.assertEqual(frappe.db.count("Stay Service Charge"), 0)

	def test_cross_order_allocation_changed_replay_and_excess_release_reject(self):
		self.funding()
		self.post()
		with self.assertRaises(frappe.ValidationError):
			self.post(quantity=2)
		alien = str(uuid.uuid4())
		self.funding(source_id=alien, stay_order_reference=str(uuid.uuid4()))
		with self.assertRaises(frappe.PermissionError):
			self.operation("allocate", allocation_id=str(uuid.uuid4()), source_id=alien, amount_minor=1124)
		key = str(uuid.uuid4())
		self.operation("allocate", allocation_id=key, source_id=self.source, amount_minor=400)
		with self.assertRaises(frappe.ValidationError):
			self.operation("allocate", allocation_id=key, source_id=self.source, amount_minor=401)
		with self.assertRaises(frappe.ValidationError):
			self.operation(
				"release", allocation_id=str(uuid.uuid4()), original_allocation_id=key, amount_minor=400
			)
		self.operation("cancel")
		with self.assertRaises(frappe.ValidationError):
			self.operation(
				"release", allocation_id=str(uuid.uuid4()), original_allocation_id=key, amount_minor=401
			)
		self.assertEqual(len(self.operation("allocations")["allocations"]), 1)

	def test_explicit_financial_scope_flags_and_immutable_link(self):
		self.funding()
		self.post()
		with (
			patch.dict(frappe.conf, {"stay_connector_charges_enabled": 0}),
			self.assertRaises(frappe.PermissionError),
		):
			self.operation("cancel")
		# Reads remain available for pending reconciliation when writes are disabled.
		with patch.dict(frappe.conf, {"stay_connector_charges_enabled": 0}):
			self.assertEqual(self.operation("status")["status"], "posted")
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- immutable source rejection
		from kamra.stay_service_charges import _name

		doc = frappe.get_doc("Stay Service Charge", _name(self.home, self.key))
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc(doc.doctype, doc.name)
		reader = service_accounts.create_service_account(
			self.code + " tax-only", ["stay.experiences"], [self.home]
		)["user"]
		self.users.append(reader)
		frappe.set_user(reader)  # nosemgrep: frappe-setuser -- no financial scope
		with self.assertRaises(frappe.PermissionError):
			self.operation("status")
		self.assertEqual(service_accounts.scope_roles(["stay.charges"]), {"Kamra Service Account"})

	def test_failed_link_insert_rolls_back_supply_and_retry_posts_once(self):
		self.funding()
		count = frappe.db.count("Folio")
		with (
			patch(
				"kamra.kamra.doctype.stay_service_charge.stay_service_charge.StayServiceCharge.before_insert",
				side_effect=ValueError("synthetic failure"),
			),
			self.assertRaises(ValueError),
		):
			self.post()
		self.assertEqual(frappe.db.count("Folio"), count)
		result = self.post()
		self.assertEqual(self.post()["folio"], result["folio"])
		self.assertEqual(frappe.db.count("Folio"), count + 1)
