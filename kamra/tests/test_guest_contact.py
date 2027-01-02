"""Guest: View Contact - a role without it sees guest phone and email masked
on every way out (REST, Desk lists, Kamra endpoints, MCP, Kamra Agent),
can't export from Desk, and can't overwrite the real number with the mask.
Copy a role (Settings > Staff & access) makes such a role in one step."""

import json

import frappe
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from kamra.authz import act_as, perm_roles
from kamra.guest_contact import (
	MASK,
	PERM,
	can_view_contact,
	drop_masked_input,
	mask_data,
	mask_value,
)
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	make_guest,
	make_property,
	make_reservation,
	make_room_type,
)

PHONE = "+91 9876543221"
EMAIL = "asha.contact@example.com"
MASKED_ROLE = "UT Desk No Contact"
MASKED = "ut.nocontact@example.com"
DESK = "ut.withcontact@example.com"


def _api(user: str, cmd: str, path: str | None = None, **kwargs):
	"""`cmd` as a REST call by `user`: Frappe's handler, its JSON response and
	the site's after_request hooks, as /api/method/<cmd> runs them."""
	from frappe.app import run_after_request_hooks
	from frappe.handler import execute_cmd
	from frappe.utils.response import build_response

	request = Request(EnvironBuilder(path=path or f"/api/method/{cmd}").get_environ())
	had = getattr(frappe.local, "request", None)
	frappe.local.request = request
	try:
		with act_as(user):
			frappe.local.response = frappe._dict()
			frappe.local.form_dict = frappe._dict(kwargs)
			frappe.response["message"] = execute_cmd(cmd)
			response = build_response("json")
			run_after_request_hooks(request, response)
	finally:
		frappe.local.request = had
	return response


class TestGuestContact(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A, business_date=TODAY)
		from kamra.staff import clone_role
		clone_role(PROP_A, "Front Desk", MASKED_ROLE, view_contact=0)
		ensure_user(MASKED, [MASKED_ROLE])
		ensure_user(DESK, ["Front Desk"])
		self.guest = make_guest("Asha", phone=PHONE, email=EMAIL)
		rt = make_room_type(PROP_A, "GCT")
		self.res = make_reservation(PROP_A, rt, d(2), d(4), guest=self.guest).name

	def tearDown(self):
		super().tearDown()
		frappe.clear_cache()

	def test_mask_format(self):
		self.assertEqual(mask_value(PHONE), f"+91 98{MASK * 6}21")
		self.assertEqual(mask_value("9876543221"), f"9876{MASK * 4}21")
		self.assertEqual(mask_value(EMAIL), f"a{MASK * 4}@example.com")
		# not contact data: left alone
		for v in ("booking_confirmation", "12", True, None):
			self.assertEqual(mask_value(v), v)
		out = mask_data({"guest_phone": PHONE, "has_phone": True, "room_number": "101234567",
		                 "keys": ["name", "`tabGuest`.`email`"], "values": [["G-1", EMAIL]]})
		self.assertEqual(out["has_phone"], True)
		self.assertEqual(out["room_number"], "101234567")
		self.assertNotIn(PHONE, json.dumps(out))
		self.assertNotIn(EMAIL, json.dumps(out))

	def test_every_built_in_role_keeps_contact(self):
		have = perm_roles(*PERM)
		for role in ("Hotel Admin", "Front Desk", "Finance", "Revenue Manager", "Night Auditor",
		             "Housekeeping", "Housekeeping Supervisor", "F&B Manager", "Kamra Agent",
		             "POS Integrator", "Owner", "System Manager"):
			self.assertIn(role, have, role)
		self.assertTrue(can_view_contact(DESK))
		self.assertFalse(can_view_contact(MASKED))
		# a public page (no login) shows the hotel's own number
		self.assertTrue(can_view_contact("Guest"))

	def test_hotel_made_roles_keep_contact_on_upgrade(self):
		from kamra.install import SYNCED_PTYPES, sync_permission_types
		if not frappe.db.exists("Role", "UT Old Hotel Role"):
			frappe.get_doc({"doctype": "Role", "role_name": "UT Old Hotel Role",
			                "desk_access": 1}).insert(ignore_permissions=True)
		# a role the hotel made before the right existed: it reads guests through
		# a Custom DocPerm without view_contact
		row = frappe.get_doc({"doctype": "Custom DocPerm", "parent": "Guest", "parenttype": "DocType",
		                      "parentfield": "permissions", "role": "UT Old Hotel Role",
		                      "permlevel": 0, "read": 1}).insert(ignore_permissions=True)
		pt = frappe.db.get_value("Permission Type", {"doc_type": "Guest", "perm_type": "view_contact"})
		done = [n for n in json.loads(frappe.db.get_default(SYNCED_PTYPES) or "[]") if n != pt]
		frappe.db.set_default(SYNCED_PTYPES, json.dumps(done))
		sync_permission_types()
		self.assertEqual(frappe.db.get_value("Custom DocPerm", row.name, "view_contact"), 1)
		frappe.clear_cache()
		user = ensure_user("ut.oldrole@example.com", ["UT Old Hotel Role"])
		self.assertTrue(can_view_contact(user))

	def test_clone_copies_permissions(self):
		from frappe.permissions import get_role_permissions
		with act_as(MASKED):
			perms = get_role_permissions(frappe.get_meta("Reservation"))
			self.assertTrue(perms.get("check_in_out"))
			self.assertFalse(get_role_permissions(frappe.get_meta("Guest")).get("view_contact"))
		from kamra.staff import clone_role, staff_roles
		clone_role(PROP_A, "Front Desk", "UT Desk Copy")
		self.assertTrue(frappe.has_permission(*PERM, user=ensure_user("ut.copy@example.com", ["UT Desk Copy"])))
		rows = {r["role"]: r for r in staff_roles()}
		self.assertFalse(rows[MASKED_ROLE]["sees_contact"])
		self.assertTrue(rows["UT Desk Copy"]["sees_contact"])
		with self.assertRaises(frappe.ValidationError):
			clone_role(PROP_A, "Front Desk", MASKED_ROLE)
		hotel_admin = ensure_user("ut.gm.contact@example.com", ["Hotel Admin"])
		with act_as(hotel_admin), self.assertRaises(frappe.PermissionError):
			clone_role(PROP_A, "System Manager", "UT IT Copy")

	def test_rest_and_desk_list_are_masked(self):
		body = _api(MASKED, "frappe.client.get", doctype="Guest", name=self.guest).get_data(as_text=True)
		self.assertIn("Asha", body)
		self.assertNotIn(PHONE, body)
		self.assertNotIn(EMAIL, body)
		self.assertIn(f"98{MASK * 6}21", body)
		body = _api(MASKED, "frappe.desk.reportview.get", doctype="Guest",
		            fields=json.dumps(["name", "phone", "email"]),
		            filters=json.dumps({"name": self.guest})).get_data(as_text=True)
		self.assertIn(self.guest, body)
		self.assertNotIn(PHONE, body)
		self.assertNotIn(EMAIL, body)
		# a role that sees contact gets it as before
		body = _api(DESK, "frappe.client.get", doctype="Guest", name=self.guest).get_data(as_text=True)
		self.assertIn(PHONE, body)

	def test_alias_filter_and_print_are_refused(self):
		# `phone as p` comes back under a key the mask can't read, a filter
		# answers digit by digit, and a print view is HTML: all refused
		for kwargs in ({"fields": json.dumps(["name", "phone as p", "email as e"])},
		               {"fields": json.dumps(["name"]),
		                "filters": json.dumps([["phone", "like", "+9198%"]])}):
			r = _api(MASKED, "frappe.desk.reportview.get", doctype="Guest", **kwargs)
			self.assertEqual(r.status_code, 403, kwargs)
			self.assertNotIn(PHONE, r.get_data(as_text=True))
		r = _api(MASKED, "frappe.www.printview.get_html_and_style", doc="Guest", name=self.guest)
		self.assertEqual(r.status_code, 403)
		self.assertNotIn(PHONE.replace(" ", ""), r.get_data(as_text=True).replace(" ", ""))
		# a role that sees contact keeps every one of these
		r = _api(DESK, "frappe.desk.reportview.get", doctype="Guest",
		         fields=json.dumps(["name", "phone as p"]), filters=json.dumps({"name": self.guest}))
		self.assertEqual(r.status_code, 200)
		self.assertIn(PHONE, r.get_data(as_text=True))

	def test_people_outside_the_hotel_are_not_under_the_rule(self):
		# another app's user on the same site: no rule on any Kamra doctype
		role, user = "UT Books Only", "ut.books@example.com"
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}
			               ).insert(ignore_permissions=True)
		ensure_user(user, [role])
		self.assertTrue(can_view_contact(user))
		# their own papers print; the hotel's records stay closed to them
		printed = {"doc": "User", "name": user}
		cmd = "frappe.www.printview.get_html_and_style"
		self.assertEqual(_api(user, cmd, **printed).status_code, 200)
		self.assertEqual(_api(MASKED, cmd, doc="User", name=MASKED).status_code, 403)
		for doctype, name in (("Guest", self.guest), ("Reservation", self.res)):
			with self.assertRaises(frappe.PermissionError):
				_api(user, "frappe.client.get", doctype=doctype, name=name)

		def rule(doctype):
			return frappe.get_doc({"doctype": "Custom DocPerm", "parent": doctype, "parenttype": "DocType",
			                       "parentfield": "permissions", "role": role, "permlevel": 0, "read": 1,
			                       }).insert(ignore_permissions=True)

		# any single hotel doctype, or guest mail, puts the role under the rule
		for doctype in ("Reservation", "Phone Call", "WhatsApp Message", "Communication"):
			row = rule(doctype)
			frappe.clear_cache()
			self.assertFalse(can_view_contact(user), doctype)
			frappe.db.delete("Custom DocPerm", {"name": row.name})
			frappe.clear_cache()
			self.assertTrue(can_view_contact(user), doctype)
		# so does one shared record
		share = frappe.share.add("Reservation", self.res, user, read=1,
		                         flags={"ignore_share_permission": True})
		self.assertFalse(can_view_contact(user))
		body = _api(user, "frappe.client.get", doctype="Reservation", name=self.res).get_data(as_text=True)
		self.assertNotIn(PHONE, body)
		self.assertNotIn(EMAIL, body)
		share.delete(ignore_permissions=True)
		self.assertTrue(can_view_contact(user))

	def test_kamra_endpoint_and_mcp_are_masked(self):
		body = _api(MASKED, "kamra.api.reservation_detail", reservation=self.res).get_data(as_text=True)
		self.assertIn("Asha", body)
		self.assertNotIn(PHONE, body)
		self.assertNotIn(EMAIL, body)
		from kamra.mcp_tools import BY_NAME, call_tool
		with act_as(MASKED):
			out = json.dumps(call_tool(BY_NAME["stay_detail"], {"reservation": self.res}, PROP_A),
			                 default=str)
		self.assertNotIn(PHONE, out)
		self.assertNotIn(EMAIL, out)
		with act_as(DESK):
			out = json.dumps(call_tool(BY_NAME["stay_detail"], {"reservation": self.res}, PROP_A),
			                 default=str)
		self.assertIn(PHONE, out)

	def test_desk_export_refused(self):
		cmd = "frappe.desk.reportview.export_query"
		from frappe.app import run_after_request_hooks
		from werkzeug.wrappers import Response
		for user, status in ((MASKED, 403), (DESK, 200)):
			response = Response("name,phone\nG-1,+919876543221\n", content_type="text/csv",
			                    headers={"Content-Disposition": "attachment; filename=Guest.csv"})
			with act_as(user):
				run_after_request_hooks(
					Request(EnvironBuilder(path=f"/api/method/{cmd}").get_environ()), response)
			self.assertEqual(response.status_code, status)
			self.assertEqual(PHONE.replace(" ", "") in response.get_data(as_text=True), status == 200)

	def test_masked_value_never_overwrites(self):
		masked = mask_value(PHONE)
		frappe.local.form_dict = frappe._dict(phone=masked, email=mask_value(EMAIL), city="Pune")
		drop_masked_input()
		self.assertEqual(dict(frappe.local.form_dict), {"city": "Pune"})
		g = frappe.get_doc("Guest", self.guest)
		g.phone, g.last_name = masked, "Rao"
		g.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Guest", self.guest, ["phone", "last_name"]), (PHONE, "Rao"))
		fresh = make_guest("New", phone=masked)
		self.assertFalse(frappe.db.get_value("Guest", fresh, "phone"))
