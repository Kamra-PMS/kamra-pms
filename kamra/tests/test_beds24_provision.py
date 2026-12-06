"""Beds24 room provision: capacity vs base-occupancy price basis."""

from unittest.mock import Mock, patch

import frappe
from frappe.tests import IntegrationTestCase

from kamra import beds24_provision
from kamra.channels import beds24


class Beds24ProvisionTest(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated fixture setup
		frappe.clear_cache(user="Administrator")
		self.code = "TEST-B24-PROV-" + frappe.generate_hash(length=8).upper()
		company = frappe.get_doc({"doctype": "PMS Company", "company_code": self.code,
			"company_name": self.code}).insert()
		self.prop = frappe.get_doc({"doctype": "Property", "property_name": self.code,
			"company": company.name, "currency": "THB", "timezone": "Asia/Bangkok"}).insert()
		self.conn = frappe.get_doc({"doctype": "Channel Manager Connection", "provider": "Beds24",
			"company": company.name, "property": self.prop.name,
			"external_property_id": "424242", "active": 0}).insert()
		self.family = frappe.get_doc({
			"doctype": "Room Type", "property": self.prop.name,
			"room_type_name": "Family Suite", "room_type_code": "FAM",
			"base_price": 1000, "base_occupancy": 2, "max_total_occupants": 4,
			"adults_capacity": 4, "children_capacity": 2,
		}).insert()
		self.twin = frappe.get_doc({
			"doctype": "Room Type", "property": self.prop.name,
			"room_type_name": "Twin", "room_type_code": "TWN",
			"base_price": 800, "base_occupancy": 2, "max_total_occupants": 2,
			"adults_capacity": 2, "children_capacity": 0,
		}).insert()
		frappe.get_doc({"doctype": "Room", "property": self.prop.name, "room_type": self.family.name,
			"room_number": "F1"}).insert()
		frappe.get_doc({"doctype": "Room", "property": self.prop.name, "room_type": self.twin.name,
			"room_number": "T1"}).insert()
		self.client = Mock()
		self.client.property_id = 424242
		self.remote = {
			"id": 424242, "currency": "THB", "roomTypes": [
				{"id": 101, "name": "Family Suite", "qty": 1, "maxPeople": 4,
					"priceRules": [{"id": 1, "priceFor": {"type": "maxCapacity"}}]},
				{"id": 202, "name": "Twin", "qty": 1, "maxPeople": 2,
					"priceRules": [{"id": 1, "priceFor": {"type": "maxCapacity"}}]},
			],
		}
		self.client.get_property.return_value = self.remote
		self.client.update_property.return_value = [{"success": True}]
		self.patches = [
			patch.object(beds24, "Client", return_value=self.client),
			patch.object(beds24_provision, "_webhook_base", return_value="https://pms.example"),
			patch.object(beds24_provision, "_webhook_secret", return_value="synthetic-secret"),
			patch.dict(frappe.conf, {"kamra_beds24_webhook_base_url": "https://pms.example"}),
		]
		for p in self.patches:
			p.start()
			self.addCleanup(p.stop)

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- restore fixture context

	def test_price_for_uses_base_occupancy(self):
		self.assertEqual(beds24_provision._price_for(2),
			{"type": "upToPerson", "upToPersonValue": 2})

	def test_apply_writes_up_to_person_basis_after_room_upsert(self):
		frappe.get_doc({"doctype": "Channel Room Mapping", "connection": self.conn.name,
			"room_type": self.family.name, "external_room_id": "101",
			"external_rate_id": "101:price1"}).insert()
		frappe.get_doc({"doctype": "Channel Room Mapping", "connection": self.conn.name,
			"room_type": self.twin.name, "external_room_id": "202",
			"external_rate_id": "202:price1"}).insert()
		out = beds24_provision.apply(self.conn.name)
		self.assertEqual(len(out["linked"]), 2)
		self.assertEqual(self.client.update_property.call_count, 2)
		first = self.client.update_property.call_args_list[0].args[0]
		second = self.client.update_property.call_args_list[1].args[0]
		self.assertIn("webhooks", first)
		self.assertNotIn("priceRules", first["roomTypes"][0])
		by_id = {room["id"]: room for room in second["roomTypes"]}
		self.assertEqual(by_id[101]["priceRules"],
			[{"id": 1, "priceFor": {"type": "upToPerson", "upToPersonValue": 2}}])
		self.assertEqual(by_id[202]["priceRules"],
			[{"id": 1, "priceFor": {"type": "upToPerson", "upToPersonValue": 2}}])

	def test_plan_refuses_base_above_capacity(self):
		self.family.base_occupancy = 5
		self.family.save()
		with self.assertRaises(frappe.ValidationError):
			beds24_provision.plan(self.conn.name)
