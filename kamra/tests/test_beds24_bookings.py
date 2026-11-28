"""Synthetic Beds24 lifecycle and repair tests; all HTTP and queues are mocked."""

import json
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from kamra import beds24_bookings as b


class D(dict):
	def __getattr__(self, key):
		return self.get(key)

	def __setattr__(self, key, value):
		self[key] = value


class InventoryRefused(Exception):
	pass


def booking(**updates):
	return dict({"id": 123, "propertyId": 370692, "roomId": 763272,
	             "roomQty": 1, "masterId": None, "bookingGroup": None,
	             "status": "confirmed", "arrival": "2027-02-01", "departure": "2027-02-03",
	             "numAdult": 2, "numChild": 0, "price": 2000,
	             "modifiedTime": "2026-11-25T10:00:00Z", "channel": "agoda",
	             "firstName": "Synthetic", "lastName": "Guest"}, **updates)


class InboundCase(unittest.TestCase):
	def setUp(self):
		self.conn = D(name="CMC-BEDS24", property="DEV-HOTEL", provider="Beds24", active=1,
		              external_property_id="370692", beds24_inbound_enabled=1,
		              beds24_currency="THB", beds24_poll_start="2026-11-24T00:00:00")
		self.frappe = MagicMock()
		self.frappe.db.get_value.return_value = "THB"
		self.frappe.db.count.return_value = 1
		self.frappe.get_all.return_value = [D(external_room_id="763272")]
		self.frappe.flags = D(kamra_status_transition=False)
		self.framework = patch.object(b, "frappe", self.frappe)
		self.framework.start()
		self.addCleanup(self.framework.stop)
		self.target_guard = patch("kamra.beds24_tenant.assert_allocation_target_exclusive")
		self.target_guard.start()
		self.addCleanup(self.target_guard.stop)
		self.state = D(name="state", reservation=None, modified_time=None,
		               fingerprint=None, external_status=None, review_required=0)
		self.apply = Mock(return_value={"result": "modified", "reservation": "RES-SYNTHETIC"})
		self.locked = Mock(return_value=None)
		self.modules = patch.dict(sys.modules, {
			"kamra.channel_manager": SimpleNamespace(_apply_event=self.apply, _locked_live_ota=self.locked),
			"kamra.kamra.doctype.reservation.reservation": SimpleNamespace(InventoryRefused=InventoryRefused),
		})
		self.modules.start()
		self.addCleanup(self.modules.stop)
		self.frappe.get_doc.return_value = D(status="Confirmed")


class TestNormalize(InboundCase):
	def test_canonical_single_booking_has_stable_namespaced_reference(self):
		event = b.normalize_payload(self.conn, {"booking": booking()})[0]
		self.assertEqual(event["ota_ref"], "B24:370692:123")
		self.assertEqual(event["currency"], "THB")
		self.assertEqual(event["total"], 2000)
		self.assertEqual(event["check_out"], "2027-02-03")
		self.assertEqual(event["event"], "modify")

	def test_wrong_property_and_unmapped_room_never_apply(self):
		for changes, reason in [({"propertyId": 99}, "property_mismatch"),
		                        ({"roomId": 99}, "unmapped_room")]:
			with self.subTest(changes=changes), self.assertRaisesRegex(b.NeedsReview, reason):
				b.normalize_payload(self.conn, booking(**changes))
		self.apply.assert_not_called()


class TestReplayAndLifecycle(InboundCase):
	def test_duplicate_and_old_revisions_do_not_touch_reservation(self):
		event = b.normalize_payload(self.conn, booking())[0]
		self.state.update(modified_time=event["modified_time"], fingerprint=b._fingerprint(event))
		self.assertEqual(b._apply_snapshot(self.conn, self.state, booking())["detail"], "duplicate_ignored")
		self.assertEqual(b._apply_snapshot(self.conn, self.state,
		    booking(modifiedTime="2026-11-25T09:59:59Z"))["detail"], "stale_ignored")
		self.apply.assert_not_called()

	def test_same_revision_different_snapshot_is_quarantined(self):
		event = b.normalize_payload(self.conn, booking())[0]
		self.state.update(modified_time=event["modified_time"], fingerprint=b._fingerprint(event))
		with self.assertRaisesRegex(b.NeedsReview, "conflicting_revision"):
			b._apply_snapshot(self.conn, self.state, booking(price=3000))
		self.apply.assert_not_called()

	def test_cancel_tombstone_does_not_reopen(self):
		self.state.external_status = "cancelled"
		with self.assertRaisesRegex(b.NeedsReview, "cancelled_reinstatement"):
			b._apply_snapshot(self.conn, self.state, booking())
		self.apply.assert_not_called()

	def test_cancel_disables_financial_consequences(self):
		b._apply_snapshot(self.conn, self.state, booking(status="cancelled"))
		self.assertFalse(self.apply.call_args.kwargs["issue_credit_note"])
		self.assertEqual(self.apply.call_args.args[1]["event"], "cancel")

	def test_request_and_inquiry_stay_non_inventory(self):
		for status in ("request", "inquiry"):
			with self.subTest(status=status):
				b._apply_snapshot(self.conn, self.state, booking(status=status))
				self.assertIsNotNone(self.apply.call_args.kwargs["requested_reason"])

	def test_inventory_refusal_rolls_back_and_retains_requested(self):
		self.apply.side_effect = [InventoryRefused(), {"result": "booked", "reservation": "RES-REVIEW"}]
		out = b._apply_snapshot(self.conn, self.state, booking())
		self.frappe.db.rollback.assert_called_once_with(save_point="beds24_booking_apply")
		self.assertTrue(out["needs_inventory_review"])
		self.assertIn("overbooking", self.apply.call_args.kwargs["requested_reason"])
		self.assertEqual(self.frappe.db.set_value.call_args.args[2]["review_required"], 1)

	def test_inventory_review_survives_duplicate_delivery(self):
		event = b.normalize_payload(self.conn, booking())[0]
		self.state.update(modified_time=event["modified_time"], fingerprint=b._fingerprint(event),
		                  review_required=1)
		self.assertTrue(b._apply_snapshot(self.conn, self.state, booking())["needs_inventory_review"])

	def test_inhouse_stay_is_locked_and_quarantined(self):
		self.state.reservation = "RES-INHOUSE"
		self.locked.return_value = D(name="RES-INHOUSE", status="Checked In")
		with self.assertRaisesRegex(b.NeedsReview, "stay_in_progress_or_closed"):
			b._apply_snapshot(self.conn, self.state, booking())
		self.locked.assert_called_once_with("DEV-HOTEL", "B24:370692:123")
		self.apply.assert_not_called()

	def test_state_cannot_point_at_a_different_local_reservation(self):
		self.state.reservation = "RES-WRONG"
		self.locked.return_value = D(name="RES-RIGHT", status="Confirmed")
		with self.assertRaisesRegex(b.NeedsReview, "reservation_mapping_changed"):
			b._apply_snapshot(self.conn, self.state, booking())
		self.apply.assert_not_called()


class TestNormalizeGuards(InboundCase):
	def test_groups_quantities_black_and_unknown_statuses_are_explicit(self):
		for changes in ({"roomQty": 2}, {"roomQty": True}, {"masterId": 123},
		                {"bookingGroup": {"master": 123, "ids": [123, 124]}},
		                {"status": "black"}, {"status": "deleted"}):
			with self.subTest(changes=changes), self.assertRaises(b.NeedsReview):
				b.normalize_payload(self.conn, booking(**changes))

	def test_invalid_prices_do_not_invent_a_rack_rate(self):
		for value in (None, 0, -1, "NaN", "Infinity", "not-money", "12.345"):
			with self.subTest(value=value), self.assertRaisesRegex(b.NeedsReview, "invalid_price"):
				b.normalize_payload(self.conn, booking(price=value))

	def test_currency_must_be_verified(self):
		self.conn.beds24_currency = "USD"
		with self.assertRaisesRegex(b.NeedsReview, "currency_not_verified"):
			b.normalize_payload(self.conn, booking())

	def test_cancel_does_not_require_dates_or_price(self):
		event = b.normalize_payload(self.conn, booking(status="cancelled", price=None,
		                                             arrival=None, departure=None))[0]
		self.assertEqual(event["event"], "cancel")
		self.assertNotIn("total", event)

	def test_payment_fields_are_not_carried_to_core(self):
		event = b.normalize_payload(self.conn, booking(stripeToken="SYNTHETIC-NON-CREDENTIAL",
		    invoiceItems=[{"amount": 1000}], deposit=1000))[0]
		self.assertNotIn("stripeToken", event)
		self.assertNotIn("invoiceItems", event)
		self.assertNotIn("deposit", event)

	def test_whitelisted_dev_target_always_redacts_guest_data(self):
		self.conn.company = "DEV-COMPANY"
		self.frappe.conf = {"beds24_dev_company": "DEV-COMPANY", "beds24_dev_property": "DEV-HOTEL",
		                    "developer_mode": 0}
		event = b.normalize_payload(self.conn, booking(firstName="Real-looking", lastName="Synthetic",
		    email="synthetic@example.invalid", phone="0990000000"))[0]
		self.assertEqual(event["guest_name"], "Beds24 DEV Guest")
		self.assertEqual(event["email"], "")
		self.assertEqual(event["phone"], "")

	def test_invalid_occupancy_dates_and_revision_are_rejected(self):
		for changes in ({"numAdult": 0}, {"numAdult": True}, {"numChild": -1},
		                {"departure": "2027-02-01"}, {"modifiedTime": "2026-11-25"}):
			with self.subTest(changes=changes), self.assertRaises(b.NeedsReview):
				b.normalize_payload(self.conn, booking(**changes))


class TestDurableIngress(InboundCase):
	def test_official_envelope_extracts_only_unique_numeric_ids(self):
		self.assertEqual(b.booking_ids({"booking": booking()}), [123])
		self.assertEqual(b.booking_ids([{"id": 123}, {"id": "123"}]), [123])
		for bad in (True, -1, "../123", "123?token=bad", "１２３"):
			with self.subTest(bad=bad), self.assertRaises(b.NeedsReview):
				b.booking_ids({"booking": {"id": bad}})

	def test_queue_persists_only_metadata_then_enqueues_after_commit(self):
		row = D(name="inbox", generation=4)
		with patch.object(b, "_ensure", return_value=row) as ensure, patch.object(b, "_enqueue"), \
		     patch("kamra.beds24_tenant.assert_connection_binding") as binding:
			self.assertEqual(b.queue_ids(self.conn, [123, 123]), 1)
			binding.assert_called_once_with(self.conn)
			self.assertEqual(ensure.call_args.args[2]["booking_id"], "123")
			self.assertNotIn("payload", ensure.call_args.args[2])
			self.assertNotIn("guest", ensure.call_args.args[2])
			self.assertEqual(self.frappe.db.set_value.call_args.args[2]["generation"], 5)
		b._enqueue("inbox")
		self.assertTrue(self.frappe.enqueue.call_args.kwargs["enqueue_after_commit"])
		self.assertTrue(self.frappe.enqueue.call_args.kwargs["deduplicate"])

	def test_failed_binding_cannot_create_an_inbox_row(self):
		with patch("kamra.beds24_tenant.assert_connection_binding", side_effect=PermissionError("scope")), \
		     patch.object(b, "_ensure") as ensure, patch.object(b, "_enqueue") as enqueue:
			with self.assertRaises(PermissionError):
				b.queue_ids(self.conn, [123])
			ensure.assert_not_called()
			enqueue.assert_not_called()

	def test_wrong_header_is_rejected_without_queueing(self):
		self.conn.get_password = Mock(return_value="TEST-ONLY-WEBHOOK-SECRET")
		self.frappe.get_request_header.return_value = "different-test-value"
		self.frappe.PermissionError = PermissionError
		self.frappe.throw.side_effect = lambda text, error: (_ for _ in ()).throw(error(text))
		with patch.object(b, "_connection", return_value=self.conn), patch.object(b, "queue_ids") as queue:
			with self.assertRaises(PermissionError):
				b.webhook(connection=self.conn.name)
			queue.assert_not_called()

	def test_authenticated_webhook_acknowledges_durable_ids_only(self):
		self.conn.get_password = Mock(return_value="TEST-ONLY-WEBHOOK-SECRET")
		self.frappe.get_request_header.return_value = "TEST-ONLY-WEBHOOK-SECRET"
		self.frappe.request.data = json.dumps({"booking": booking()}).encode()
		with patch.object(b, "_connection", return_value=self.conn), patch.object(b, "queue_ids", return_value=1) as queue:
			self.assertEqual(b.webhook(connection=self.conn.name), {"ok": True, "queued": 1})
			queue.assert_called_once_with(self.conn, [123])


class TestPolling(InboundCase):
	def setUp(self):
		super().setUp()
		self.client = Mock()
		self.client_module = patch.dict(sys.modules, {"kamra.channels.beds24":
		    SimpleNamespace(Client=Mock(return_value=self.client))})
		self.client_module.start()
		self.addCleanup(self.client_module.stop)

	def test_poll_includes_cancelled_and_has_no_upcoming_filter(self):
		self.client.get_bookings.return_value = {"data": [booking()], "pages": {"nextPageExists": False}}
		with patch.object(b, "queue_ids", return_value=1) as queue:
			count = b._poll_pages(self.conn, datetime(2026, 11, 24), datetime(2026, 11, 25), 2)
			queue.assert_called_once_with(self.conn, [123], source="Polling")
			self.assertEqual(count, 1)
		params = self.client.get_bookings.call_args.args[0]
		self.assertIn("cancelled", params["status"])
		self.assertEqual(params["propertyId"], [370692])
		self.assertEqual(params["modifiedFrom"], "2026-11-24T00:00:00")
		self.assertNotIn("filter", params)
		self.assertNotIn("arrivalFrom", params)

	def test_incomplete_pagination_does_not_silently_finish(self):
		self.client.get_bookings.return_value = {"data": [], "pages": {
		    "nextPageExists": True, "nextPageLink": "https://beds24.com/api/v2/bookings?page=2"}}
		with self.assertRaisesRegex(b.NeedsReview, "pagination_limit"):
			b._poll_pages(self.conn, datetime(2026, 11, 24), datetime(2026, 11, 25), 1)

	def test_poll_rejects_wrong_property_before_intake(self):
		self.client.get_bookings.return_value = {"data": [booking(propertyId=99)],
		                                         "pages": {"nextPageExists": False}}
		with patch.object(b, "queue_ids") as queue:
			with self.assertRaisesRegex(b.NeedsReview, "property_mismatch"):
				b._poll_pages(self.conn, datetime(2026, 11, 24), datetime(2026, 11, 25), 2)
			queue.assert_not_called()

	def _poll_state(self):
		state = D(name="poll", watermark="2026-11-24T12:00:00", lease_until=None, lease_owner=None)
		state.reload = Mock()
		self.frappe.db.set_value.side_effect = lambda dt, name, values, **kwargs: state.update(values)
		return state

	def test_failed_poll_keeps_watermark_and_redacts_exception(self):
		state = self._poll_state()
		with patch.object(b, "_connection", return_value=self.conn), patch.object(b, "_ensure", return_value=state), \
		     patch.object(b, "_poll_pages", side_effect=ValueError("SYNTHETIC-SECRET-MUST-NOT-PERSIST")), \
		     patch.object(b, "_utcnow", return_value=datetime(2026, 11, 25, 12)):
			self.assertEqual(b.poll_bookings(self.conn.name)["status"], "retry")
		self.assertEqual(state.watermark, "2026-11-24T12:00:00")
		self.assertEqual(state.last_status, "poll_read_failed")
		self.assertNotIn("SECRET", str(self.frappe.db.set_value.call_args_list))

	def test_success_advances_only_complete_window_with_overlap(self):
		state = self._poll_state()
		with patch.object(b, "_connection", return_value=self.conn), patch.object(b, "_ensure", return_value=state), \
		     patch.object(b, "_poll_pages", return_value=2) as poll, \
		     patch.object(b, "_utcnow", return_value=datetime(2026, 11, 25, 12)):
			self.assertEqual(b.poll_bookings(self.conn.name), {"status": "ok", "queued": 2})
		self.assertEqual(poll.call_args.args[1], datetime(2026, 11, 24, 11, 58))
		self.assertEqual(state.watermark, "2026-11-25 11:58:00.000000")

	def test_missing_bootstrap_makes_no_network_request(self):
		state = D(name="poll", watermark=None, lease_until=None)
		self.conn.beds24_poll_start = None
		with patch.object(b, "_connection", return_value=self.conn), patch.object(b, "_ensure", return_value=state):
			self.assertEqual(b.poll_bookings(self.conn.name)["status"], "needs_configuration")
		self.client.get_bookings.assert_not_called()


class TestCanonicalWorker(InboundCase):
	def setUp(self):
		super().setUp()
		self.row = D(name="inbox", property=self.conn.property, connection=self.conn.name,
		             booking_id="123", generation=1, attempts=0)
		self.row.reload = Mock()
		self.frappe.get_doc.side_effect = lambda dt, *a, **k: self.row if dt == b.INBOX else D(status="Confirmed")
		self.client = Mock()
		self.client.get_bookings.return_value = {"data": [booking()]}
		self.client_module = patch.dict(sys.modules, {"kamra.channels.beds24":
		    SimpleNamespace(Client=Mock(return_value=self.client))})
		self.client_module.start()
		self.addCleanup(self.client_module.stop)

	def test_canonical_read_uses_id_and_commits_state_with_core_result(self):
		with patch.object(b, "_connection", return_value=self.conn), patch.object(b, "_ensure", return_value=self.state):
			self.assertEqual(b.process_inbox("inbox")["status"], "Applied")
		params = self.client.get_bookings.call_args.args[0]
		self.assertEqual(params["id"], [123])
		self.assertEqual(params["propertyId"], [370692])
		self.assertIn("cancelled", params["status"])
		self.assertFalse(params["includeInvoiceItems"])
		self.apply.assert_called_once()
		self.assertTrue(any(c.args[0] == b.STATE for c in self.frappe.db.set_value.call_args_list))

	def test_wrong_booking_is_quarantined_before_core(self):
		self.client.get_bookings.return_value = {"data": [booking(id=124)]}
		with patch.object(b, "_connection", return_value=self.conn):
			out = b.process_inbox("inbox")
		self.assertEqual(out, {"status": "NeedsReview", "detail": "booking_mismatch"})
		self.apply.assert_not_called()

	def test_transport_exception_is_redacted_and_durably_retried(self):
		self.client.get_bookings.side_effect = ValueError("SYNTHETIC-SECRET-MUST-NOT-PERSIST")
		with patch.object(b, "_connection", return_value=self.conn):
			self.assertEqual(b.process_inbox("inbox"), {"status": "Retry", "detail": "canonical_read_failed"})
		self.assertNotIn("SECRET", str(self.frappe.db.set_value.call_args_list))
		self.apply.assert_not_called()

	def test_newer_wakeup_during_read_prevents_stale_apply(self):
		self.row.reload.side_effect = lambda: self.row.update(generation=2)
		with patch.object(b, "_connection", return_value=self.conn), patch.object(b, "_enqueue") as enqueue:
			self.assertEqual(b.process_inbox("inbox"), {"status": "Pending", "detail": "newer_wakeup"})
			enqueue.assert_called_once_with("inbox")
		self.apply.assert_not_called()

	def test_changed_connection_during_read_stops_apply(self):
		changed = D(self.conn, external_property_id="999")
		with patch.object(b, "_connection", side_effect=[self.conn, changed]):
			self.assertEqual(b.process_inbox("inbox"), {"status": "NeedsReview", "detail": "connection_changed"})
		self.apply.assert_not_called()


class TestCoreCancellationPolicy(unittest.TestCase):
	def test_legacy_url_dispatches_beds24_before_reading_secret(self):
		from kamra import channel_manager as core
		conn = D(provider="Beds24", name="CMC-BEDS24", get_password=Mock())
		with patch.object(core.frappe, "get_doc", return_value=conn), \
		     patch.object(b, "webhook", return_value={"ok": True, "queued": 1}) as ingress:
			self.assertEqual(core.webhook(connection=conn.name), {"ok": True, "queued": 1})
			ingress.assert_called_once_with(connection=conn.name)
			conn.get_password.assert_not_called()

	def test_beds24_cancel_releases_without_credit_or_refund(self):
		from kamra import channel_manager as core
		pay = Mock(return_value={})
		conn, res = D(property="DEV-HOTEL", name="CMC-BEDS24"), D(name="RES-TEST")
		event = {"event": "cancel", "ota_ref": "B24:370692:123", "channel": "agoda"}
		with patch.dict(sys.modules, {"kamra.api": SimpleNamespace(_do_cancel=pay)}), \
		     patch.object(core, "_locked_live_ota", return_value=None), \
		     patch.object(core, "_reservations_for_booking", return_value=[D(name="RES-TEST", status="Confirmed")]), \
		     patch.object(core.frappe, "get_doc", return_value=res), patch.object(core, "_release") as release:
			self.assertEqual(core._apply_event(conn, event, issue_credit_note=False)["result"], "cancelled")
			release.assert_called_once()
			pay.assert_not_called()

	def test_other_providers_keep_existing_credit_policy(self):
		from kamra import channel_manager as core
		pay = Mock(return_value={})
		conn, res = D(property="DEV-HOTEL", name="CMC-OTHER"), D(name="RES-TEST")
		event = {"event": "cancel", "ota_ref": "OTHER:123", "channel": "agoda"}
		with patch.dict(sys.modules, {"kamra.api": SimpleNamespace(_do_cancel=pay)}), \
		     patch.object(core, "_locked_live_ota", return_value=None), \
		     patch.object(core, "_reservations_for_booking", return_value=[D(name="RES-TEST", status="Confirmed")]), \
		     patch.object(core.frappe, "get_doc", return_value=res), patch.object(core, "_release") as release:
			core._apply_event(conn, event)
			self.assertEqual(pay.call_args.kwargs["issue_credit_note"], 1)
			release.assert_not_called()
