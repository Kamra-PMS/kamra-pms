"""Guards from the December 2026 security review.

- A scoped service-account key and an MCP token are good for what they name
  and nothing else: Frappe still runs a `cmd` parameter in place of the path's
  method, so neither gate may let a request carrying one through.
- The money on a bill and the till's own records are written by Kamra's
  endpoints after their checks. An edit of the record itself, as Desk,
  /api/resource and frappe.client make, is refused.
- The assistant's provider address may not be a way into the server's network,
  and an empty guest link is no link.
"""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import mcp_http
from kamra import service_accounts as sa
from kamra.api import create_booking
from kamra.folio import open_folio

HOME = "TEST SECURITY Home"


def _request(path: str):
	return SimpleNamespace(path=path, method="GET", headers={}, get_data=lambda: b"")


class SecurityGuardsTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture setup
		if not frappe.db.exists("Property", HOME):
			frappe.get_doc({"doctype": "Property", "property_name": HOME}).insert(
				ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture teardown
		frappe.local.request = None
		frappe.local.form_dict.pop("cmd", None)
		frappe.local.flags.kamra_service_refusal = None
		frappe.local.cache.pop("kamra_service_accounts", None)
		frappe.db.rollback()

	def test_a_service_account_cannot_name_another_method_in_cmd(self):
		acct = sa.create_service_account("TEST security app", ["reports.read"], [HOME])
		frappe.local.cache.pop("kamra_service_accounts", None)
		frappe.set_user(acct["user"])  # nosemgrep: frappe-setuser -- acting as the service account under test
		frappe.local.form_dict.pop("cmd", None)
		# a path inside the scope, on its own, is let through
		frappe.local.request = _request("/api/method/kamra.reports.manager_flash")
		sa.enforce_scope()
		# the same path carrying the method Frappe would really run is not
		frappe.local.form_dict.cmd = "frappe.client.get_list"
		with self.assertRaises(frappe.PermissionError):
			sa.enforce_scope()

	def test_an_mcp_token_is_not_a_login_for_cmd(self):
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- an unauthenticated request
		frappe.local.request = _request("/mcp")
		grant = SimpleNamespace(user="Administrator")
		with patch.object(mcp_http, "_bearer", return_value=grant):
			frappe.local.form_dict.cmd = "kamra.api.cancel_reservation"
			mcp_http.authenticate()
			self.assertEqual(frappe.session.user, "Guest")
			# the same token on a plain MCP call is still the grant's user
			frappe.local.form_dict.pop("cmd", None)
			mcp_http.authenticate()
			self.assertEqual(frappe.session.user, "Administrator")

	def _folio(self):
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST SECURITY " + frappe.generate_hash(length=8),
			"short_code": frappe.generate_hash(length=6).upper()}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": prop, "room_type_code": "STD",
			"room_type_name": "Standard", "base_price": 1000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": prop, "room_type": rt,
			"room_number": "101"}).insert(ignore_permissions=True)
		name = create_booking(prop, rt, str(add_days(nowdate(), 10)), str(add_days(nowdate(), 12)),
		                      "Security Guest", adults=2)["reservation"]
		return prop, frappe.get_doc("Folio", open_folio(frappe.get_doc("Reservation", name)))

	def test_a_bill_cannot_be_marked_paid_by_editing_the_record(self):
		_prop, folio = self._folio()
		# Kamra's own endpoints (no generic request) post as they always did
		folio.append("charges", {"posting_date": nowdate(), "charge_type": "Minibar",
		                         "description": "Water", "qty": 1, "rate": 50, "amount": 50})
		folio.save()
		frappe.local.request = _request("/api/resource/Folio/" + folio.name)
		folio.reload()
		folio.append("payments", {"mode": "Cash", "amount": 500})
		with self.assertRaises(frappe.PermissionError):
			folio.save()
		folio.reload()
		folio.append("charges", {"posting_date": nowdate(), "charge_type": "Discount",
		                         "description": "by hand", "qty": 1, "rate": -500, "amount": -500})
		with self.assertRaises(frappe.PermissionError):
			folio.save()
		folio.reload()
		folio.balance = 0
		folio.status = "Closed"
		with self.assertRaises(frappe.PermissionError):
			folio.save()
		# a save that leaves the money alone is not refused
		folio.reload()
		folio.save()
		# the same through frappe.client.save / the Desk form
		frappe.local.request = _request("/api/method/frappe.client.save")
		frappe.local.form_dict.cmd = "frappe.client.save"
		folio.append("payments", {"mode": "Cash", "amount": 500})
		with self.assertRaises(frappe.PermissionError):
			folio.save()

	def test_the_tills_records_are_not_edited_by_hand(self):
		frappe.local.request = _request("/api/resource/Cashier Session")
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": "Cashier Session", "property": HOME,
			                "user": "Administrator", "status": "Closed",
			                "business_date": nowdate(), "variance_status": "Approved"}).insert()
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": "Cashier Transaction", "property": HOME,
			                "kind": "Paid Out", "mode": "Cash", "amount": 100,
			                "business_date": nowdate()}).insert()
		from kamra.kamra.doctype.cashier_session.cashier_session import CashierSession
		session = frappe.new_doc("Cashier Session")
		self.assertIsInstance(session, CashierSession)
		with self.assertRaises(frappe.PermissionError):
			session.guard_client_edit()
		frappe.local.request = _request("/api/method/kamra.cashier.close_session")
		session.guard_client_edit()  # the till's own endpoint

	def test_a_hotel_admin_cannot_point_the_assistant_at_the_servers_network(self):
		from kamra.assistant import check_base_url
		check_base_url("http://169.254.169.254/latest")  # whoever runs the server may
		with patch("frappe.get_roles", return_value=["Hotel Admin"]):
			for url in ("http://169.254.169.254/latest", "https://127.0.0.1:8000/v1",
			            "https://localhost/v1"):
				with self.assertRaises(frappe.ValidationError, msg=url):
					check_base_url(url)
			check_base_url("")  # nothing typed: the default provider

	def test_an_empty_guest_link_opens_nothing(self):
		from kamra.access import guest_access_info
		_prop, folio = self._folio()
		frappe.db.set_value("Reservation", folio.reservation, "precheckin_token", "")
		for token in ("", None, "short"):
			with self.assertRaises(frappe.ValidationError):
				guest_access_info(token)
