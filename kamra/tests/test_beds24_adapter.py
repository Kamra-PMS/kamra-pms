"""Synthetic protocol tests: no Frappe installation or live Beds24 access.

Run with ``python -B kamra/tests/test_beds24_adapter.py``. The isolated
module load avoids importing the Frappe-backed channel registry. All
transport calls are replaced, and credentials below are synthetic labels.
"""

import importlib.util
import sys
import threading
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

_SPEC = importlib.util.spec_from_file_location(
	"beds24_adapter_synthetic", Path(__file__).resolve().parents[1] / "channels" / "beds24.py")
beds24 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(beds24)


class Connection(types.SimpleNamespace):
	def __init__(self, **values):
		super().__init__(name="synthetic-connection", property="synthetic-property", external_property_id="42",
			endpoint="", beds24_currency="THB", beds24_timezone="Asia/Bangkok",
			beds24_inventory_verified=0, **values)
		self.credentials = {"beds24_refresh_token": "synthetic-refresh", "api_key": "synthetic-readonly"}

	def get_password(self, field, raise_exception=False):
		return self.credentials.get(field)


class Response:
	def __init__(self, body=None, status=200, headers=None):
		self.body, self.status_code, self.headers = body, status, headers or {}

	def json(self):
		if isinstance(self.body, Exception):
			raise self.body
		return self.body


def collection(data, next_link=None):
	return {"success": True, "data": data, "pages": {"nextPageExists": bool(next_link),
		**({"nextPageLink": next_link} if next_link else {})}}


def remote_property():
	return {"id": 42, "currency": "THB", "name": "Synthetic hotel", "roomTypes": [
		{"id": 101, "propertyId": 42, "qty": 3, "maxPeople": 2, "priceRules": [
			{"id": 1, "name": "Standard", "priceFor": {"type": "upToPerson", "upToPersonValue": 2}},
			{"id": 2, "name": "Flexible", "priceFor": {"type": "maxCapacity"}}]},
		{"id": 202, "propertyId": 42, "qty": 2, "maxPeople": 2, "priceRules": [
			{"id": 1, "name": "Standard", "priceFor": {"type": "maxCapacity"}}]}]}


class AdapterTests(unittest.TestCase):
	def setUp(self):
		self.conn = Connection()
		beds24._TOKEN_CACHE.clear()
		beds24._TOKEN_LOCKS.clear()
		self.frappe = types.SimpleNamespace(local=types.SimpleNamespace(site="synthetic-site"))
		self.frappe.db = Mock()
		self.frappe.db.get_value.side_effect = self.local_doc
		self.frappe.db.count.return_value = 3
		self.mappings = [{"room_type": "Synthetic twin", "external_room_id": "101",
			"external_rate_id": "101:price1", "rate_plan": None}]
		self.frappe.get_all = Mock(side_effect=lambda *a, **k: self.mappings)
		self.scope_guard = Mock()
		self.module_patch = patch.dict(sys.modules, {"frappe": self.frappe,
			"kamra.beds24_tenant": types.SimpleNamespace(assert_connection_scope=self.scope_guard)})
		self.module_patch.start()
		self.addCleanup(self.module_patch.stop)

	@staticmethod
	def local_doc(doctype, name, *args, **kwargs):
		if doctype == "Property":
			return {"currency": "THB", "timezone": "Asia/Bangkok"}
		return {"property": "synthetic-property", "base_occupancy": 2, "max_total_occupants": 2,
			"adults_capacity": 2, "children_capacity": 0}

	def test_fixed_endpoint_and_operation_allowlist(self):
		for endpoint in ["http://beds24.com/api/v2", "https://attacker.invalid", "https://beds24.com.evil/api/v2"]:
			with self.subTest(endpoint=endpoint):
				self.conn.endpoint = endpoint
				with self.assertRaises(beds24.Beds24Error):
					beds24.Client(self.conn)
		self.conn.endpoint = ""
		client = beds24.Client(self.conn)
		for method, path in [("POST", "bookings"), ("DELETE", "bookings"), ("GET", "../bookings")]:
			with self.assertRaises(beds24.Beds24Error), patch.object(client, "_http") as http:
				client.request(method, path)
			self.assertFalse(http.called)

	def test_tenant_denial_precedes_credential_read_and_http(self):
		self.scope_guard.side_effect = PermissionError("Synthetic tenant denied")
		self.conn.get_password = Mock()
		with patch.object(beds24.Client, "_http") as http:
			with self.assertRaises(PermissionError):
				beds24.Client(self.conn)
		self.assertFalse(self.conn.get_password.called)
		self.assertFalse(http.called)

	def test_tenant_scope_rechecked_and_background_is_explicit(self):
		client = beds24.Client(self.conn, background=True)
		self.scope_guard.assert_called_with(self.conn, background=True)
		self.scope_guard.side_effect = PermissionError("Synthetic tenant changed")
		self.conn.get_password = Mock()
		with patch.object(client, "_http") as http:
			with self.assertRaises(PermissionError):
				client.request("GET", "properties")
		self.assertFalse(self.conn.get_password.called)
		self.assertFalse(http.called)

	def test_refresh_token_header_cache_and_singleflight(self):
		calls, lock = [], threading.Lock()
		def http(method, url, **kwargs):
			with lock:
				calls.append((url, kwargs))
			return Response({"token": "synthetic-access", "expiresIn": 3600})
		with patch.object(beds24.Client, "_http", side_effect=http):
			with ThreadPoolExecutor(max_workers=8) as pool:
				results = list(pool.map(lambda _: beds24.Client(self.conn)._token(), range(20)))
		self.assertEqual(results, ["synthetic-access"] * 20)
		self.assertEqual(len(calls), 1)
		self.assertEqual(calls[0][0], f"{beds24.DEFAULT_ENDPOINT}/authentication/token")
		self.assertEqual(set(calls[0][1]["headers"]), {"refreshToken"})

	def test_401_refreshes_once_then_stops(self):
		responses = [Response({"token": "synthetic-access-a", "expiresIn": 3600}),
			Response(status=401), Response({"token": "synthetic-access-b", "expiresIn": 3600}),
			Response(status=401)]
		with patch.object(beds24.Client, "_http", side_effect=responses) as http:
			with self.assertRaises(beds24.Beds24Error) as error:
				beds24.Client(self.conn).request("GET", "properties")
		self.assertEqual(error.exception.status, 401)
		self.assertEqual(http.call_count, 4)

	def test_expiry_and_credential_rotation_invalidate_cache(self):
		with patch.object(beds24.Client, "_http", return_value=Response({"token": "synthetic-access", "expiresIn": 10})) as http:
			with patch.object(beds24.time, "monotonic", return_value=100):
				beds24.Client(self.conn)._token()
			with patch.object(beds24.time, "monotonic", return_value=111):
				beds24.Client(self.conn)._token()
			self.conn.credentials["beds24_refresh_token"] = "synthetic-rotated"
			beds24.Client(self.conn)._token()
		self.assertEqual(http.call_count, 3)

	def test_readonly_credential_cannot_write(self):
		self.conn.credentials.pop("beds24_refresh_token")
		with patch.object(beds24.Client, "_http", return_value=Response(collection([]))) as http:
			beds24.Client(self.conn).get_bookings()
			with self.assertRaises(beds24.Beds24Error):
				beds24.Client(self.conn).request("POST", "inventory/rooms/calendar", payload=[])
		self.assertEqual(http.call_count, 1)
		self.assertEqual(set(http.call_args.kwargs["headers"]), {"token"})

	def test_no_redirects_and_transport_errors_are_redacted(self):
		self.conn.credentials.pop("beds24_refresh_token")
		request = Mock(return_value=Response(status=302, headers={"Location": "https://attacker.invalid"}))
		with patch.dict(sys.modules, {"requests": types.SimpleNamespace(request=request)}):
			with self.assertRaises(beds24.Beds24Error):
				beds24.Client(self.conn).request("GET", "properties")
		self.assertIs(request.call_args.kwargs["allow_redirects"], False)
		with patch.object(beds24.Client, "_http", side_effect=RuntimeError("synthetic-secret-leak")):
			with self.assertRaises(beds24.Beds24Error) as error:
				beds24.Client(self.conn).request("GET", "properties")
		self.assertNotIn("synthetic-secret-leak", str(error.exception))
		self.conn.get_password = Mock(side_effect=RuntimeError("synthetic-secret-leak"))
		with self.assertRaises(beds24.Beds24Error) as error:
			beds24.Client(self.conn)._token()
		self.assertNotIn("synthetic-secret-leak", str(error.exception))

	def test_bad_token_and_json_response_fail_safely(self):
		for body in [{}, {"token": "x"}, {"token": "x", "expiresIn": True},
			{"token": "x", "expiresIn": "3600"}, ValueError("synthetic-secret-leak")]:
			with self.subTest(body=type(body).__name__), patch.object(beds24.Client, "_http", return_value=Response(body)):
				with self.assertRaises(beds24.Beds24Error) as error:
					beds24.Client(self.conn)._token()
				self.assertNotIn("synthetic-secret-leak", str(error.exception))

	def test_credit_headers_and_429_delay(self):
		self.assertEqual(beds24.rate_limit_wait({"X-FiveMinCreditLimit-Remaining": "0",
			"X-FiveMinCreditLimit-ResetsIn": "12.2"}), 13)
		self.assertEqual(beds24.rate_limit_wait({"X-FiveMinCreditLimit-Remaining": "5"}), 0)
		self.conn.credentials.pop("beds24_refresh_token")
		with patch.object(beds24.Client, "_http", return_value=Response(status=429,
			headers={"X-FiveMinCreditLimit-ResetsIn": "75"})):
			with self.assertRaises(beds24.Beds24RateLimited) as error:
				beds24.Client(self.conn).request("GET", "properties")
		self.assertEqual(error.exception.retry_after, 75)

	def test_booking_scope_filters_and_next_page(self):
		client = beds24.Client(self.conn)
		link = "https://beds24.com/api/v2/bookings?page=2&propertyId=42&modifiedFrom=2026-11-01T00%3A00%3A00"
		with patch.object(client, "request", return_value=(collection([{"id": 5, "propertyId": 42}], link), {})) as request:
			body = client.get_bookings({"modifiedFrom": "2026-11-01T00:00:00", "status": ["cancelled", "confirmed"]})
			self.assertEqual(body["pages"]["nextPageLink"], link)
			self.assertEqual(request.call_args.kwargs["params"]["propertyId"], [42])
		with patch.object(client, "request", return_value=(collection([]), {})) as request:
			client.get_bookings(next_page_link=link)
			self.assertEqual(request.call_args.kwargs["params"]["page"], ["2"])
		for params in [{"propertyId": [43]}, {"modifiedSince": "yesterday"}, {"token": "x"}]:
			with self.assertRaises(beds24.Beds24Error), patch.object(client, "request") as request:
				client.get_bookings(params)
			self.assertFalse(request.called)

	def test_unsafe_pagination_links_never_send(self):
		client = beds24.Client(self.conn)
		for link in ["https://attacker.invalid/api/v2/bookings", "http://beds24.com/api/v2/bookings",
			"https://beds24.com@attacker.invalid/api/v2/bookings", "https://beds24.com/api/v2/properties",
			"https://beds24.com/api/v2/bookings?token=x", "https://beds24.com/api/v2/bookings?propertyId=43"]:
			with self.subTest(link=link), patch.object(client, "request") as request:
				with self.assertRaises(beds24.Beds24Error):
					client.get_bookings(next_page_link=link)
				self.assertFalse(request.called)

	def test_malformed_and_cross_property_collections_are_rejected(self):
		client = beds24.Client(self.conn)
		for body in [{}, {"success": True, "data": [], "pages": {}}, collection(["bad"]),
			collection([{"id": 9, "propertyId": 99}]), collection([], "https://attacker.invalid")]:
			with patch.object(client, "request", return_value=(body, {})):
				with self.assertRaises(beds24.Beds24Error):
					client.get_bookings()

	def test_property_query_and_composite_price_mapping(self):
		with patch.object(beds24.Client, "request", return_value=(collection([remote_property()]), {})) as request:
			details = beds24.fetch_property_details(self.conn)
		self.assertEqual(request.call_args.kwargs["params"]["id"], [42])
		self.assertIs(request.call_args.kwargs["params"]["includePriceRules"], True)
		self.assertEqual(details["rooms"][0]["rateplans"][0]["rateplan_id"], "101:price1")
		self.assertEqual(details["rooms"][1]["rateplans"][0]["rateplan_id"], "202:price1")
		self.assertIsNone(details["timezone"])

	def test_bootstrap_currency_can_be_empty_and_does_not_verify_timezone(self):
		self.conn.beds24_currency = ""
		with patch.object(beds24.Client, "get_property", return_value=remote_property()):
			result = beds24.bootstrap_property(self.conn)
		self.assertEqual(result["currency"], "THB")
		self.assertEqual(self.conn.beds24_currency, "")
		self.assertIs(result["api_timezone_verified"], False)
		bad = remote_property()
		bad["currency"] = "EUR"
		with patch.object(beds24.Client, "get_property", return_value=bad):
			with self.assertRaises(beds24.Beds24Error):
				beds24.bootstrap_property(self.conn)

	def test_preflight_accepts_exact_occupancy_and_counts(self):
		with patch.object(beds24.Client, "get_property", return_value=remote_property()):
			result = beds24.preflight(self.conn)
		self.assertEqual(result["rate_count"], 1)
		self.assertIs(result["api_timezone_verified"], False)
		self.assertEqual(result["timezone_source"], "manual_confirmation")

	def test_preflight_rejects_currency_timezone_capacity_and_pricefor(self):
		variants = [lambda p: p.update(currency="EUR"), lambda p: p["roomTypes"][0].update(qty=4),
			lambda p: p["roomTypes"][0].update(maxPeople=3),
			lambda p: p["roomTypes"][0]["priceRules"][0].update(priceFor={"type": "perPerson"}),
			lambda p: p["roomTypes"][0]["priceRules"][0].update(priceLinking={"priceId": 2})]
		for mutate in variants:
			prop = remote_property()
			mutate(prop)
			with patch.object(beds24.Client, "get_property", return_value=prop):
				with self.assertRaises(beds24.Beds24Error):
					beds24.preflight(self.conn)
		self.conn.beds24_timezone = "UTC"
		with patch.object(beds24.Client, "get_property", return_value=remote_property()):
			with self.assertRaises(beds24.Beds24Error):
				beds24.preflight(self.conn)

	def test_preflight_rejects_global_slot_and_mismatched_room(self):
		for rate in ["1", "price1", "202:price1", "101:price17"]:
			self.mappings[0]["external_rate_id"] = rate
			with patch.object(beds24.Client, "get_property", return_value=remote_property()):
				with self.assertRaises(beds24.Beds24Error):
					beds24.preflight(self.conn)

	def context(self):
		client = Mock(property_id=42)
		rooms = {101: {"qty": 3}, 202: {"qty": 2}}
		rates = {"101:price1": (101, "price1"), "101:price2": (101, "price2"), "202:price1": (202, "price1")}
		return client, {}, rooms, rates

	@staticmethod
	def change(external_id="101:price1", **values):
		return {"external_id": external_id, "date": "2026-12-01", "values": values or {"rate": 123.45, "stop_sell": False}}

	def push(self, changes, response, observed=None, kind="restrictions", prior=None):
		context = self.context()
		client = context[0]
		if isinstance(response, Exception):
			client.request.side_effect = response
		else:
			client.request.return_value = (response, {})
		client.get_calendar.return_value = observed or []
		with patch.object(beds24, "_preflight", return_value=context), patch.object(
			beds24, "_sent_restrictions", return_value=prior or {}):
			return beds24.push_ari_changes(self.conn, kind, changes), client

	def test_bulk_prices_keep_slots_local_and_do_not_touch_restrictions(self):
		changes = [self.change(), self.change("101:price2", rate=200), self.change("202:price1", rate=300)]
		result, client = self.push(changes, [{"success": True}, {"success": True}])
		payload = client.request.call_args.kwargs["payload"]
		self.assertEqual(len(payload), 2)
		self.assertEqual(payload[0]["calendar"][0], {"from": "2026-12-01", "to": "2026-12-01",
			"price1": 123.45, "price2": 200})
		self.assertEqual(payload[1]["calendar"][0]["price1"], 300)
		self.assertEqual(len(result["accepted"]), 3)
		self.assertFalse(client.get_calendar.called)

	def test_roomwide_restrictions_and_unsupported_values_fail_before_post(self):
		for field, value in [("min_stay_arrival", 2), ("max_stay", 10),
			("closed_to_arrival", False), ("closed_to_departure", False), ("typo", 1)]:
			context = self.context()
			with patch.object(beds24, "_preflight", return_value=context), patch.object(
				beds24, "_sent_restrictions", return_value={}):
				with self.assertRaises(beds24.Beds24Error):
					beds24.push_ari_changes(self.conn, "restrictions", [self.change(**{field: value})])
			self.assertFalse(context[0].request.called)

	def test_invalid_prices_never_reach_provider(self):
		for amount in [0, -1, "NaN", "Infinity", "1.001", "1e100", None, True]:
			with self.subTest(amount=str(amount)):
				with self.assertRaises(beds24.Beds24Error):
					self.push([self.change(rate=amount)], [{"success": True}])

	def test_stop_sell_rejected_when_fixed_price_fallback_can_still_book(self):
		# Removing the Daily Price would expose the Fixed Price, not close
		# this synthetic room. The adapter must not publish that deletion.
		provider_state = {"daily_price": 200, "fixed_price": 175}
		result, client = self.push([self.change(stop_sell=True)], [{"success": True}])
		self.assertFalse(client.request.called)
		self.assertFalse(client.get_calendar.called)
		self.assertEqual(provider_state["daily_price"] or provider_state["fixed_price"], 200)
		self.assertFalse(result["accepted"])
		self.assertIs(result["retry_rejected"], False)
		self.assertIn("Fixed Price fallback", result["rejected"][0]["reasons"]["stop_sell"][0])

	def test_explicit_stop_sell_false_can_restore_remembered_positive_rate(self):
		prior = {"101:price1": {"2026-12-01": {"rate": "150.50", "stop_sell": True}}}
		_, client = self.push([self.change(stop_sell=False)], [{"success": True}], prior=prior)
		self.assertEqual(client.request.call_args.kwargs["payload"][0]["calendar"][0]["price1"], 150.5)
		with self.assertRaises(beds24.Beds24Error):
			self.push([self.change(stop_sell=False)], [{"success": True}])

	def test_stop_sell_rejection_does_not_block_plain_positive_rate_update(self):
		result, client = self.push([self.change(stop_sell=True), self.change("101:price2", rate=250, stop_sell=False)],
			[{"success": True}])
		self.assertEqual(client.request.call_args.kwargs["payload"], [{"roomId": 101, "calendar": [
			{"from": "2026-12-01", "to": "2026-12-01", "price2": 250}]}])
		self.assertEqual([c["external_id"] for c in result["accepted"]], ["101:price2"])
		self.assertEqual([c["external_id"] for c in result["rejected"]], ["101:price1"])
		self.assertIs(result["retry_rejected"], False)

	def test_rate_update_with_remembered_stop_sell_is_not_acknowledged_as_closed(self):
		prior = {"101:price1": {"2026-12-01": {"rate": "150.50", "stop_sell": True}}}
		result, client = self.push([self.change(rate=250)], [{"success": True}], prior=prior)
		self.assertFalse(client.request.called)
		self.assertFalse(result["accepted"])
		self.assertEqual(result["rejected"][0]["values"], {"rate": 250})

	def test_inventory_gate_and_capacity_bounds(self):
		with self.assertRaises(beds24.Beds24Error):
			self.push([self.change("101", availability=1)], [{"success": True}], kind="availability")
		self.conn.beds24_inventory_verified = "0"
		with self.assertRaises(beds24.Beds24Error):
			self.push([self.change("101", availability=1)], [{"success": True}], kind="availability")
		self.conn.beds24_inventory_verified = 1
		for count in [-1, 4, 1.5, True]:
			with self.assertRaises(beds24.Beds24Error):
				self.push([self.change("101", availability=count)], [{"success": True}], kind="availability")
		_, client = self.push([self.change("101", availability=0)], [{"success": True}], kind="availability")
		self.assertEqual(client.request.call_args.kwargs["payload"][0]["calendar"][0],
			{"from": "2026-12-01", "to": "2026-12-01", "numAvail": 0})

	def test_partial_post_reconciles_and_preserves_only_verified_slots(self):
		changes = [self.change(), self.change("101:price2", rate=200)]
		observed = [{"roomId": 101, "propertyId": 42, "calendar": [{"from": "2026-12-01",
			"to": "2026-12-01", "price1": 123.45, "price2": 199}]}]
		result, client = self.push(changes, [{"success": False, "errors": [{"message": "not copied"}]}], observed)
		self.assertEqual([c["external_id"] for c in result["accepted"]], ["101:price1"])
		self.assertEqual([c["external_id"] for c in result["rejected"]], ["101:price2"])
		self.assertIs(result["retry_rejected"], True)
		self.assertEqual(client.request.call_count, 1)

	def test_warning_missing_result_and_timeout_all_reconcile_without_repost(self):
		observed = [{"roomId": 101, "calendar": [{"from": "2026-12-01", "to": "2026-12-01", "price1": 123.45}]}]
		for response in [[{"success": True, "warnings": [{"message": "ignored"}]}], [],
			{}, beds24.Beds24Error(0, "Synthetic timeout")]:
			result, client = self.push([self.change()], response, observed)
			self.assertEqual(len(result["accepted"]), 1)
			self.assertFalse(result["rejected"])
			self.assertEqual(client.request.call_count, 1)
			self.assertEqual(client.get_calendar.call_count, 1)

	def test_uncertain_write_with_failed_reconciliation_requires_review(self):
		context = self.context()
		context[0].request.side_effect = beds24.Beds24Error(0, "Synthetic timeout")
		context[0].get_calendar.side_effect = beds24.Beds24Error(503, "Synthetic unavailable")
		with patch.object(beds24, "_preflight", return_value=context), patch.object(
			beds24, "_sent_restrictions", return_value={}):
			with self.assertRaises(beds24.Beds24Error) as error:
				beds24.push_ari_changes(self.conn, "restrictions", [self.change()])
		self.assertEqual(error.exception.status, 409)
		self.assertEqual(context[0].request.call_count, 1)

	def test_429_does_not_reconcile_or_repost(self):
		with self.assertRaises(beds24.Beds24RateLimited):
			self.push([self.change()], beds24.Beds24RateLimited(12))

	def test_ranges_become_daily_items_without_end_boundary_guess(self):
		change = {"external_id": "101:price1", "date_from": "2026-12-01", "date_to": "2026-12-02",
			"values": {"rate": 100}}
		result, client = self.push([change], [{"success": True}, {"success": True}])
		items = client.request.call_args.kwargs["payload"]
		self.assertEqual(len(items), 2)
		self.assertTrue(all(i["calendar"][0]["from"] == i["calendar"][0]["to"] for i in items))
		self.assertEqual(len(result["accepted"]), 2)

	def test_conflicting_duplicate_day_rejected_before_post(self):
		context = self.context()
		with patch.object(beds24, "_preflight", return_value=context), patch.object(
			beds24, "_sent_restrictions", return_value={}):
			with self.assertRaises(beds24.Beds24Error):
				beds24.push_ari_changes(self.conn, "restrictions", [self.change(rate=100), self.change(rate=101)])
		self.assertFalse(context[0].request.called)

	def test_multiple_batches_preserve_success_before_429(self):
		context = self.context()
		changes = [self.change(), {**self.change(), "date": "2026-12-02"}]
		context[0].request.side_effect = [([{"success": True}], {}), beds24.Beds24RateLimited(75)]
		with patch.object(beds24, "_preflight", return_value=context), patch.object(
			beds24, "_sent_restrictions", return_value={}), patch.object(beds24, "_MAX_ITEMS", 1):
			result = beds24.push_ari_changes(self.conn, "restrictions", changes)
		self.assertEqual([c["date"] for c in result["accepted"]], ["2026-12-01"])
		self.assertEqual([c["date"] for c in result["rejected"]], ["2026-12-02"])
		self.assertEqual(result["wait"], 75)
		self.assertIs(result["retry_rejected"], True)

	def test_multiple_batches_preserve_success_before_uncertain_outcome(self):
		context = self.context()
		changes = [self.change(), {**self.change(), "date": "2026-12-02"}]
		context[0].request.side_effect = [([{"success": True}], {}), beds24.Beds24Error(0, "Synthetic timeout")]
		context[0].get_calendar.side_effect = beds24.Beds24Error(503, "Synthetic unavailable")
		with patch.object(beds24, "_preflight", return_value=context), patch.object(
			beds24, "_sent_restrictions", return_value={}), patch.object(beds24, "_MAX_ITEMS", 1):
			result = beds24.push_ari_changes(self.conn, "restrictions", changes)
		self.assertEqual([c["date"] for c in result["accepted"]], ["2026-12-01"])
		self.assertEqual(len(result["rejected"]), 1)
		self.assertIs(result["retry_rejected"], False)

	def test_credit_pause_stops_before_next_batch(self):
		context = self.context()
		changes = [self.change(), {**self.change(), "date": "2026-12-02"}]
		context[0].request.return_value = ([{"success": True}], {
			"X-FiveMinCreditLimit-Remaining": "0", "X-FiveMinCreditLimit-ResetsIn": "25"})
		with patch.object(beds24, "_preflight", return_value=context), patch.object(
			beds24, "_sent_restrictions", return_value={}), patch.object(beds24, "_MAX_ITEMS", 1):
			result = beds24.push_ari_changes(self.conn, "restrictions", changes)
		self.assertEqual(context[0].request.call_count, 1)
		self.assertEqual(result["wait"], 25)
		self.assertEqual(len(result["accepted"]), 1)
		self.assertEqual(len(result["rejected"]), 1)


class PropertyWriteTests(unittest.TestCase):
	local_doc = AdapterTests.local_doc
	setUp = AdapterTests.setUp

	def test_property_write_accepts_only_this_property_room_qty_and_webhook(self):
		body = [{"success": True, "modified": {"roomTypes": []}}]
		payload = {"id": 42, "roomTypes": [{"id": 101, "qty": 3, "maxPeople": 2,
			"priceRules": [{"id": 1, "priceFor": {"type": "upToPerson", "upToPersonValue": 2}}]}],
			"webhooks": {"version": "one", "url": "https://pms.example/x", "customHeader": "X-Webhook-Secret: s"}}
		with patch.object(beds24.Client, "_http", side_effect=[
				Response({"token": "synthetic-access", "expiresIn": 900}), Response(body)]) as http:
			result = beds24.Client(self.conn).update_property(payload)
		self.assertTrue(result[0]["success"])
		sent = http.call_args_list[-1]
		self.assertEqual(sent.args[0], "POST")
		self.assertTrue(sent.args[1].endswith("/properties"))
		self.assertEqual(sent.kwargs["json"], [payload])

	def test_property_write_rejects_other_properties_fields_and_rooms(self):
		client = beds24.Client(self.conn)
		bad = [
			{"id": 43, "roomTypes": [{"id": 101, "qty": 1}]},
			{"id": 42, "name": "Renamed hotel"},
			{"id": 42, "roomTypes": [{"id": 101, "qty": 1, "priceRules": [{"id": 1, "name": "x"}]}]},
			{"id": 42, "roomTypes": [{"id": 101, "qty": 1,
				"priceRules": [{"id": 1, "priceFor": {"type": "perPerson"}}]}]},
			{"id": 42, "roomTypes": [{"id": 101, "qty": 1,
				"priceRules": [{"id": 1, "priceFor": {"type": "upToPerson"}}]}]},
			{"id": 42, "roomTypes": [{"id": 101}]},
			{"id": 42, "webhooks": {"version": "one", "additionalData": "token"}},
			{"id": 42, "roomTypes": [{"id": 101, "qty": 1}] * (beds24._MAX_ROOM_WRITES + 1)},
		]
		for payload in bad:
			with self.subTest(payload=payload), patch.object(beds24.Client, "_http") as http:
				with self.assertRaises(beds24.Beds24Error):
					client.update_property(payload)
				http.assert_not_called()

	def test_property_write_refusal_and_401_are_bounded(self):
		payload = {"id": 42, "roomTypes": [{"id": 101, "qty": 3}]}
		with patch.object(beds24.Client, "_http", side_effect=[
				Response({"token": "synthetic-access", "expiresIn": 900}), Response([{"success": False}])]):
			with self.assertRaises(beds24.Beds24Error):
				beds24.Client(self.conn).update_property(payload)
		beds24._TOKEN_CACHE.clear()
		responses = [Response({"token": "synthetic-access", "expiresIn": 900}), Response(status=401),
			Response({"token": "synthetic-access", "expiresIn": 900}), Response(status=401)]
		with patch.object(beds24.Client, "_http", side_effect=responses) as http:
			with self.assertRaises(beds24.Beds24Error):
				beds24.Client(self.conn).update_property(payload)
		self.assertEqual(http.call_count, 4)


if __name__ == "__main__":
	unittest.main()
