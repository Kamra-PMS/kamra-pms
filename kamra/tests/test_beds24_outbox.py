"""Synthetic outbox acknowledgement tests: no provider or network is used."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
from frappe.tests import UnitTestCase

from kamra import channel_ari as ari
from kamra.channels.beds24 import Beds24Error


class Beds24OutboxTestCase(UnitTestCase):
	def _row(self):
		return frappe._dict(name="B24-OUTBOX-TEST", status="Sending", kinds="restrictions", full=1,
		                   date_from="2026-11-25", date_to="2026-11-26", attempts=0,
		                   next_attempt_at=None, task_ids=None)

	def _conn(self):
		return frappe._dict(name="B24-CONNECTION-TEST", property="B24-DEV-TEST", provider="Beds24")

	def _run(self, conn, row, provider, remembered, sent):
		cells = {"763272:price1": {day: {"rate": "1000.00", "stop_sell": False}
		                               for day in ("2026-11-25", "2026-11-26")}}
		with patch("kamra.channels.provider_for", return_value=provider), \
		     patch.object(ari, "_hold", return_value=0), \
		     patch.object(ari, "_cells", return_value=cells), \
		     patch.object(ari, "_load_sent", return_value=sent), \
		     patch.object(ari, "_remember", side_effect=remembered), \
		     patch.object(ari, "_count_call"), patch.object(ari, "_report"), \
		     patch.object(frappe.db, "set_value"), patch.object(frappe.db, "commit"), \
		     patch.object(frappe, "log_error"):
			result = {kind: {"nothing": True} for kind in ari.KINDS}
			ari._flush(conn, [row], 1000, result)
			ari._release([row])
			return result

	def test_partial_full_sync_remembers_only_accepted_day_and_retries_remaining_day(self):
		conn, row, sent = self._conn(), self._row(), {}
		first = {"external_id": "763272:price1", "date": "2026-11-25",
		         "values": {"rate": "1000.00", "stop_sell": False}}
		second = dict(first, date="2026-11-26")
		provider = SimpleNamespace(push_ari_changes=Mock(side_effect=[
			{"accepted": [first], "rejected": [dict(second, reasons={"rate": ["not applied"]})],
			 "retry_rejected": True},
			{"accepted": [second], "rejected": [], "retry_rejected": True},
		]))

		def remember(_connection, _kind, cells):
			for external_id, days in cells.items():
				sent.setdefault(external_id, {}).update(days)

		result = self._run(conn, row, provider, remember, sent)
		self.assertEqual(result["restrictions"], {"sent": 1, "retry": 30})
		self.assertEqual(row.status, "Pending")
		self.assertEqual(row.full, 0)
		self.assertEqual(set(sent["763272:price1"]), {"2026-11-25"})
		self._run(conn, row, provider, remember, sent)
		self.assertEqual(row.status, "Sent")
		self.assertEqual(provider.push_ari_changes.call_args.args[2], [second])
		self.assertTrue(provider.push_ari_changes.call_args.kwargs["background"])

	def test_terminal_rejection_is_failed_instead_of_silently_completed(self):
		row = self._row()
		provider = SimpleNamespace(push_ari_changes=Mock(return_value={
			"accepted": [], "rejected": [{"external_id": "763272:price1", "date": "2026-11-25",
			 "values": {"rate": "1000.00"}, "reasons": {"rate": ["review required"]}}],
			"retry_rejected": False}))
		result = self._run(self._conn(), row, provider, Mock(), {})
		self.assertEqual(row.status, "Failed")
		self.assertIn("failed", result["restrictions"])

	def test_uncertain_write_is_terminal_and_does_not_schedule_blind_retry(self):
		row = self._row()
		provider = SimpleNamespace(push_ari_changes=Mock(side_effect=Beds24Error(
			409, "Calendar write outcome is uncertain; reconcile before another write.")))
		result = self._run(self._conn(), row, provider, Mock(), {})
		self.assertEqual(row.status, "Failed")
		self.assertNotIn("retry", result["restrictions"])
		self.assertEqual(row.attempts, 0)

	def test_unverified_inventory_is_not_published_in_rate_only_mode(self):
		conn = self._conn()
		conn.beds24_inventory_verified = 0
		with patch("kamra.channel_manager.ari_snapshot") as snapshot:
			self.assertEqual(ari.availability_cells(conn, "2026-11-25", "2026-11-26"), {})
			snapshot.assert_not_called()
