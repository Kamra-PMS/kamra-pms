"""Native Frappe REST/Password/permission checks; synthetic fixtures only."""

from unittest.mock import patch

import frappe
import frappe.client
from frappe.tests import IntegrationTestCase

from kamra import beds24_tenant as tenant


class Beds24TenantIntegrationTest(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic fixture setup
		self.code = "TEST-B24-" + frappe.generate_hash(length=8).upper()
		self.companies = [frappe.get_doc({"doctype": "PMS Company", "company_code": f"{self.code}-{n}",
		                               "company_name": f"Synthetic Beds24 Company {self.code}-{n}"}).insert()
		                  for n in (1, 2)]
		self.properties = [frappe.get_doc({"doctype": "Property", "property_name": f"{self.code}-Hotel-{n}",
		                                 "company": company.name}).insert()
		                   for n, company in enumerate(self.companies, 1)]
		self.user = f"{self.code.lower()}@example.invalid"
		frappe.get_doc({"doctype": "User", "email": self.user, "first_name": "Synthetic Beds24",
		                "send_welcome_email": 0, "enabled": 1, "user_type": "System User",
		                "roles": [{"role": "Hotel Admin"}]}).insert()
		for doctype, value in (("PMS Company", self.companies[0].name), ("Property", self.properties[0].name)):
			frappe.get_doc({"doctype": "User Permission", "user": self.user, "allow": doctype,
			                "for_value": value, "apply_to_all_doctypes": 1}).insert()
		self.connections = [self.connection(index) for index in (0, 1)]
		frappe.clear_cache(user=self.user)

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- restore fixture context

	def connection(self, index):
		return frappe.get_doc({"doctype": tenant.CONNECTION, "provider": "Beds24",
		                       "property": self.properties[index].name, "company": self.companies[index].name,
		                       "external_property_id": str(900000 + index), "active": 0,
		                       "api_key": "synthetic-test-read-only",
		                       "beds24_refresh_token": "synthetic-test-refresh",
		                       "webhook_secret": "synthetic-test-webhook"}).insert()

	def as_staff(self):
		frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- restricted test persona

	def test_password_fields_are_encrypted_and_masked_in_native_form_reads(self):
		self.as_staff()
		doc = frappe.get_doc(tenant.CONNECTION, self.connections[0].name)
		values = doc.as_dict()
		api_values = frappe.client.get(tenant.CONNECTION, doc.name)
		for field in tenant.SECRET_FIELDS:
			self.assertTrue(values[field])
			self.assertEqual(set(values[field]), {"*"})
			self.assertEqual(set(api_values[field]), {"*"})
		# Only inspect the encrypted flag, never the persisted credential column.
		rows = frappe.db.sql("SELECT `fieldname`, `encrypted` FROM `__Auth` WHERE `doctype`=%s AND `name`=%s",
		                     (tenant.CONNECTION, doc.name), as_dict=True)
		self.assertEqual({row.fieldname for row in rows}, set(tenant.SECRET_FIELDS))
		self.assertTrue(all(row.encrypted == 1 for row in rows))

	def test_raw_rest_lists_and_reads_reject_other_company_when_strict_scope_off(self):
		self.as_staff()
		with patch.dict(frappe.conf, {"kamra_strict_property_scope": 0}):
			listed = frappe.get_list(tenant.CONNECTION, filters={"name": ["in", [c.name for c in self.connections]]},
			                         pluck="name")
			self.assertEqual(listed, [self.connections[0].name])
			with self.assertRaises(frappe.PermissionError):
				frappe.client.get(tenant.CONNECTION, self.connections[1].name)
			tenant.assert_connection_scope(self.connections[0])
			with self.assertRaises(frappe.PermissionError):
				tenant.assert_connection_scope(self.connections[1])

	def test_without_explicit_company_grant_staff_cannot_read_connection(self):
		frappe.db.delete("User Permission", {"user": self.user, "allow": "PMS Company"})
		frappe.clear_cache(user=self.user)
		self.as_staff()
		with patch.dict(frappe.conf, {"kamra_strict_property_scope": 0}):
			self.assertFalse(frappe.has_permission(tenant.CONNECTION, "read", self.connections[0]))
			with self.assertRaises(frappe.PermissionError):
				frappe.client.get(tenant.CONNECTION, self.connections[0].name)

	def test_scope_granted_hotel_admin_cannot_create_or_update_connection(self):
		self.as_staff()
		# The same scope still permits masked reads and read-only transport
		# authorization; connection management belongs to IT administrators.
		tenant.assert_connection_scope(self.connections[0])
		self.assertTrue(frappe.client.get(tenant.CONNECTION, self.connections[0].name))
		for field, value in (("api_key", "synthetic-replacement-only"), ("beds24_inbound_enabled", 1)):
			conn = frappe.get_doc(tenant.CONNECTION, self.connections[0].name)
			conn.set(field, value)
			with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
				conn.save()
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": tenant.CONNECTION, "provider": "Beds24",
			                "company": self.companies[0].name, "property": self.properties[0].name,
			                "external_property_id": "900002", "active": 0}).insert()
		# Even an internal caller that incorrectly sets ignore_permissions
		# cannot bypass the Beds24 controller's IT-admin requirement.
		conn = frappe.get_doc(tenant.CONNECTION, self.connections[0].name)
		conn.beds24_inbound_enabled = 1
		with self.assertRaises(frappe.PermissionError):
			conn.save(ignore_permissions=True)

	def test_reassignment_via_document_save_fails_and_preserves_binding(self):
		conn = frappe.get_doc(tenant.CONNECTION, self.connections[0].name)
		binding = conn.beds24_scope_binding
		conn.company = self.companies[1].name
		conn.property = self.properties[1].name
		conn.beds24_scope_binding = None
		with self.assertRaises(frappe.PermissionError):
			conn.save()
		self.assertEqual(frappe.db.get_value(tenant.CONNECTION, conn.name, "beds24_scope_binding"), binding)

	def test_staff_cannot_change_property_company(self):
		self.as_staff()
		prop = frappe.get_doc("Property", self.properties[0].name)
		prop.company = self.companies[1].name
		with self.assertRaises(frappe.PermissionError):
			prop.save()

	def test_metadata_reads_inherit_company_grant_even_with_misleading_property(self):
		rows = []
		for index in (0, 1):
			row = frappe.get_doc({"doctype": "Beds24 Poll State", "external_key": f"{self.code}-poll-{index}",
			                      "connection": self.connections[index].name, "property": self.properties[index].name})
			row.insert(ignore_permissions=True)
			rows.append(row)
		self.as_staff()
		with patch.dict(frappe.conf, {"kamra_strict_property_scope": 0}):
			listed = frappe.get_list("Beds24 Poll State", filters={"name": ["in", [row.name for row in rows]]}, pluck="name")
			self.assertEqual(listed, [rows[0].name])
			with self.assertRaises(frappe.PermissionError):
				frappe.client.get("Beds24 Poll State", rows[1].name)

	def test_public_ari_entrypoints_reject_ungranted_company_before_queueing(self):
		from kamra import channel_ari, channel_manager
		frappe.db.delete("User Permission", {"user": self.user, "allow": "PMS Company"})
		frappe.clear_cache(user=self.user)
		self.as_staff()
		before = frappe.db.count("Channel ARI Outbox", {"connection": self.connections[0].name})
		with patch.dict(frappe.conf, {"kamra_strict_property_scope": 0}), \
				patch.object(channel_ari, "queue_full_sync") as queue, patch.object(frappe, "enqueue") as enqueue:
			for function, args in ((channel_ari.request_full_sync, (self.connections[0].name,)),
			                       (channel_ari.outbox_status, (self.connections[0].name,)),
			                       (channel_manager.push_ari, (self.connections[0].name,)),
			                       (channel_manager.connection_status, (self.properties[0].name,))):
				with self.subTest(entrypoint=function.__name__), self.assertRaises(frappe.PermissionError):
					function(*args)
			queue.assert_not_called()
			enqueue.assert_not_called()
		self.assertEqual(frappe.db.count("Channel ARI Outbox", {"connection": self.connections[0].name}), before)

	def test_mapping_list_move_and_delete_are_company_scoped(self):
		rows = []
		for index in (0, 1):
			room_type = frappe.get_doc({"doctype": "Room Type", "property": self.properties[index].name,
			                            "room_type_name": f"{self.code}-Room-{index}"})
			room_type.name = f"{self.code}-Room-{index}"
			room_type.db_insert()
			row = frappe.get_doc({"doctype": "Channel Room Mapping", "connection": self.connections[index].name,
			                      "room_type": room_type.name, "external_room_id": "101", "external_rate_id": "101:price1"})
			row.name = f"{self.code}-Mapping-{index}"
			row.db_insert()
			rows.append(row)
		self.as_staff()
		with patch.dict(frappe.conf, {"kamra_strict_property_scope": 0}):
			listed = frappe.get_list("Channel Room Mapping", filters={"name": ["in", [r.name for r in rows]]}, pluck="name")
			self.assertEqual(listed, [rows[0].name])
			with self.assertRaises(frappe.PermissionError):
				frappe.client.get("Channel Room Mapping", rows[1].name)
			row = frappe.get_doc("Channel Room Mapping", rows[1].name)
			row.connection = self.connections[0].name
			row.room_type = rows[0].room_type
			with self.assertRaises(frappe.PermissionError):
				row.save()
			with self.assertRaises(frappe.PermissionError):
				frappe.delete_doc("Channel Room Mapping", rows[1].name)

