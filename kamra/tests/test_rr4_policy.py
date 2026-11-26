"""Local-only R.R.4 policy tests. Every registrant and document is synthetic."""

from __future__ import annotations

import copy
import unittest
from unittest.mock import patch

from kamra import rr4_policy as policy


def person(number=1, **changes):
	row = {
		"registration_id": f"RR4-SYNTHETIC-{number:03d}", "revision": 1,
		"property": "SYNTHETIC-PROPERTY-A", "reservation": f"SYNTHETIC-STAY-{number:03d}",
		"full_name": f"Synthetic Person {number:03d}", "identity_type": "Passport",
		"identity_number": f"TESTP{number:06d}", "nationality": "Synthetic nationality",
		"room": f"TEST-{number:03d}", "check_in": "2026-11-26T00:30:00+07:00",
		"current_address": "Synthetic address only", "current_country": "Synthetic country",
		"occupation": "Synthetic occupation", "arrived_from": "Synthetic origin",
		"arrived_from_country": "Synthetic origin country", "departing_to": "Synthetic destination",
		"departing_to_country": "Synthetic destination country",
	}
	row.update(changes)
	return row


def exported_batch(*rows):
	# A local fixture models the lifecycle after a verified exporter has run.
	# No production export switch, file, DOPA portal, or network is involved.
	return {
		"name": "SYNTHETIC-BATCH-001", "property": "SYNTHETIC-PROPERTY-A",
		"revision": 1, "status": "exported",
		"rows": [{**copy.deepcopy(row), "status": "exported"} for row in rows],
	}


class RR4ValidationTests(unittest.TestCase):
	def test_complete_real_person_checklist_without_a_guessed_codebook(self):
		row = person()
		self.assertEqual(policy.validate_person(row), [])
		self.assertNotIn("date_of_birth", row)
		preview = policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26")
		self.assertEqual(preview["counts"]["eligible"], 1)
		self.assertFalse(preview["export_gate"]["enabled"])

	def test_does_not_create_people_from_the_booking_head_count(self):
		row = person(adults=5, children=3)
		preview = policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26")
		self.assertEqual(len(preview["rows"]), 1)

	def test_incomplete_draft_is_visible_with_specific_field_reasons(self):
		row = person(current_address="", occupation=" ", identity_number="")
		preview = policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26")
		prepared = preview["rows"][0]
		self.assertFalse(prepared["eligible"])
		self.assertEqual(prepared["eligibility"], "incomplete")
		self.assertTrue({"current_address", "occupation", "identity_number"} <= {issue["field"] for issue in prepared["readiness"]["issues"]})

	def test_masked_and_last_four_document_numbers_are_never_ready(self):
		for value in ("••••1234", "****1234", "XXXX1234", "1234"):
			with self.subTest(value=value):
				issues = policy.validate_person(person(identity_number=value))
				self.assertIn("identity_redacted_or_incomplete", {issue["code"] for issue in issues})

	def test_thai_id_is_text_of_thirteen_digits_without_inventing_document_data(self):
		self.assertEqual(policy.validate_person(person(identity_type="Thai National ID", identity_number="0000000000000")), [])
		issues = policy.validate_person(person(identity_type="Thai National ID", identity_number="000000000000"))
		self.assertIn("thai_identity_length", {issue["code"] for issue in issues})

	def test_formula_and_control_characters_are_flagged_without_rewriting_the_draft(self):
		for value in ("=HYPERLINK(\"synthetic\")", " +1", "@SUM(1)", "-1", "Synthetic\x00text"):
			row = person(full_name=value)
			issues = policy.validate_person(row)
			self.assertTrue(any(issue["field"] == "full_name" for issue in issues))
			self.assertEqual(row["full_name"], value)

	def test_error_messages_do_not_include_document_or_name_values(self):
		row = person(full_name="=SYNTHETIC-PERSON-SECRET", identity_number="****SYNTHETIC-ID-SECRET")
		messages = repr(policy.validate_person(row))
		self.assertNotIn(row["full_name"], messages)
		self.assertNotIn(row["identity_number"], messages)

	def test_revision_is_a_positive_integer_not_a_boolean_or_client_string(self):
		for value in (True, 0, -1, "1", None):
			self.assertIn("invalid_revision", {issue["code"] for issue in policy.validate_person(person(revision=value))})

	def test_missing_timestamp_remains_visible_as_incomplete(self):
		row = person(check_in=None)
		preview = policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26")
		self.assertIsNone(preview["rows"][0]["local_date"])
		self.assertEqual(preview["counts"]["incomplete"], 1)

	def test_preview_uses_bangkok_arrival_day_not_business_date(self):
		row = person(check_in="2026-11-25T17:30:00Z", business_date="2026-11-25")
		self.assertEqual(policy.normalize_check_in_date(row["check_in"]), "2026-11-26")
		self.assertEqual(policy.prepare_preview([row], row["property"], "2026-11-25", "2026-11-25")["counts"]["total"], 0)
		self.assertEqual(policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26")["counts"]["total"], 1)

	def test_naive_timestamp_and_invalid_date_range_fail_without_guessing_timezone(self):
		with self.assertRaises(policy.RR4PolicyError) as error:
			policy.normalize_check_in_date("2026-11-26 00:30:00")
		self.assertEqual(error.exception.code, "invalid_timestamp")
		with self.assertRaises(policy.RR4PolicyError):
			policy.prepare_preview([], "SYNTHETIC-PROPERTY-A", "2026-11-27", "2026-11-26")

	def test_cross_property_sources_and_history_are_refused(self):
		row = person()
		with self.assertRaises(policy.RR4PolicyError) as error:
			policy.prepare_preview([row], "SYNTHETIC-PROPERTY-B", "2026-11-26", "2026-11-26")
		self.assertEqual(error.exception.code, "property_scope")
		with self.assertRaises(policy.RR4PolicyError):
			policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26", [{"registration_id": row["registration_id"], "revision": 1, "status": "accepted", "property": "SYNTHETIC-PROPERTY-B"}])

	def test_duplicate_ids_block_every_ambiguous_instance(self):
		row = person()
		preview = policy.prepare_preview([row, {**row, "full_name": "Different Synthetic Person"}], row["property"], "2026-11-26", "2026-11-26")
		self.assertEqual(preview["counts"]["duplicate"], 2)
		self.assertEqual(preview["counts"]["eligible"], 0)

	def test_accepted_registration_never_requeues_after_profile_changes(self):
		row = person(revision=2, full_name="Changed Synthetic Profile")
		ledger = [{"registration_id": row["registration_id"], "revision": 1, "status": "manager_confirmed_accepted"}]
		preview = policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26", ledger)
		self.assertEqual(preview["rows"][0]["eligibility"], "accepted")
		self.assertEqual(preview["counts"]["eligible"], 0)

	def test_active_export_blocks_a_new_revision_until_manager_outcome(self):
		row = person(revision=2)
		ledger = [{"registration_id": row["registration_id"], "revision": 1, "status": "exported"}]
		preview = policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26", ledger)
		self.assertEqual(preview["rows"][0]["eligibility"], "awaiting_outcome")

	def test_rejected_requires_explicit_linked_correction(self):
		row = person(revision=2)
		ledger = [{"registration_id": row["registration_id"], "revision": 1, "status": "rejected"}]
		preview = policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26", ledger)
		self.assertEqual(preview["rows"][0]["eligibility"], "rejected")
		row["correction_of_revision"] = 1
		preview = policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26", ledger)
		self.assertEqual(preview["counts"]["eligible"], 1)

	def test_unknown_history_does_not_silently_allow_duplicate_exports(self):
		row = person()
		with self.assertRaises(policy.RR4PolicyError) as error:
			policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26", [{"registration_id": row["registration_id"], "revision": 1, "status": "unknown"}])
		self.assertEqual(error.exception.code, "invalid_ledger")

	def test_malformed_registration_and_ledger_return_safe_validation_errors(self):
		row = person(registration_id=["SYNTHETIC-INVALID"])
		preview = policy.prepare_preview([row], row["property"], "2026-11-26", "2026-11-26")
		self.assertEqual(preview["counts"]["incomplete"], 1)
		with self.assertRaises(policy.RR4PolicyError) as error:
			policy.prepare_preview([person()], row["property"], "2026-11-26", "2026-11-26", None)
		self.assertEqual(error.exception.code, "invalid_ledger")


class RR4OutcomeTests(unittest.TestCase):
	def setUp(self):
		self.batch = exported_batch(person(1), person(2), person(3))

	def test_partial_accept_reject_is_immutable_and_does_not_imply_dopa_receipt(self):
		result = policy.transition_rows(self.batch, [
			{"registration_id": person(1)["registration_id"], "status": "accepted"},
			{"registration_id": person(2)["registration_id"], "status": "rejected", "reason_code": "incorrect_details"},
		], 1, ("manage",))
		self.assertEqual(result["status"], "partially_confirmed")
		self.assertEqual(result["revision"], 2)
		self.assertEqual([row["status"] for row in result["rows"]], ["manager_confirmed_accepted", "rejected", "exported"])
		self.assertEqual(self.batch["revision"], 1)
		self.assertTrue(all(row["status"] == "exported" for row in self.batch["rows"]))

	def test_nonmanager_and_stale_revision_are_refused(self):
		outcome = [{"registration_id": person(1)["registration_id"], "status": "accepted"}]
		with self.assertRaises(policy.RR4PolicyError) as error:
			policy.transition_rows(self.batch, outcome, 1, ("view", "edit"))
		self.assertEqual(error.exception.code, "permission_denied")
		with self.assertRaises(policy.RR4PolicyError) as error:
			policy.transition_rows(self.batch, outcome, 2, ("manage",))
		self.assertEqual(error.exception.code, "revision_conflict")

	def test_an_incomplete_draft_cannot_be_marked_accepted(self):
		self.batch["status"] = "draft"
		with self.assertRaises(policy.RR4PolicyError) as error:
			policy.transition_rows(self.batch, [{"registration_id": person(1)["registration_id"], "status": "accepted"}], 1, ("manage",))
		self.assertEqual(error.exception.code, "batch_not_exported")

	def test_duplicate_or_unknown_outcomes_are_refused_atomically(self):
		outcome = {"registration_id": person(1)["registration_id"], "status": "accepted"}
		for outcomes in ([outcome, outcome], [{"registration_id": "SYNTHETIC-OTHER", "status": "accepted"}]):
			with self.assertRaises(policy.RR4PolicyError):
				policy.transition_rows(self.batch, outcomes, 1, ("manage",))
			self.assertEqual(self.batch["revision"], 1)
		with self.assertRaises(policy.RR4PolicyError):
			policy.transition_rows(self.batch, [{"registration_id": ["SYNTHETIC-INVALID"], "status": "accepted"}], 1, ("manage",))

	def test_rejection_requires_a_non_pii_internal_reason_code(self):
		for reason in (None, "", "A synthetic name and document number", "bad\ninput"):
			with self.assertRaises(policy.RR4PolicyError) as error:
				policy.transition_rows(self.batch, [{"registration_id": person(1)["registration_id"], "status": "rejected", "reason_code": reason}], 1, ("manage",))
			self.assertEqual(error.exception.code, "rejection_reason_required")

	def test_accepted_outcome_cannot_be_rejected_or_corrected(self):
		batch = exported_batch(person())
		accepted = policy.transition_rows(batch, [{"registration_id": person()["registration_id"], "status": "accepted"}], 1, ("manage",))
		self.assertEqual(accepted["status"], "manager_confirmed_accepted")
		with self.assertRaises(policy.RR4PolicyError):
			policy.transition_rows(accepted, [{"registration_id": person()["registration_id"], "status": "rejected", "reason_code": "other"}], 2, ("manage",))
		with self.assertRaises(policy.RR4PolicyError):
			policy.correction_revision(accepted["rows"][0], {"full_name": "Changed Synthetic Person"}, 1)

	def test_repeated_identical_outcome_is_a_noop_not_a_second_acceptance(self):
		batch = exported_batch(person())
		outcome = [{"registration_id": person()["registration_id"], "status": "accepted"}]
		accepted = policy.transition_rows(batch, outcome, 1, ("manage",))
		again = policy.transition_rows(accepted, outcome, 2, ("manage",))
		self.assertEqual(again, accepted)
		self.assertIsNot(again, accepted)
		with self.assertRaises(policy.RR4PolicyError):
			policy.transition_rows(accepted, outcome, 1, ("manage",))

	def test_rejected_snapshot_creates_only_an_explicit_new_revision(self):
		row = {**person(), "status": "rejected", "reason_code": "incorrect_details"}
		corrected = policy.correction_revision(row, {"current_address": "Corrected synthetic address"}, 1)
		self.assertEqual((corrected["revision"], corrected["correction_of_revision"], corrected["status"]), (2, 1, "correction_draft"))
		self.assertEqual(row["revision"], 1)
		self.assertNotEqual(row["current_address"], corrected["current_address"])
		for changes in ({"property": "SYNTHETIC-PROPERTY-B"}, {"registration_id": "SYNTHETIC-OTHER"}, {"revision": 99}, {}):
			with self.assertRaises(policy.RR4PolicyError):
				policy.correction_revision(row, changes, 1)

	def test_gate_cannot_be_opened_by_mutating_a_flag_or_a_returned_dictionary(self):
		gate = policy.export_gate()
		gate["enabled"] = True
		with patch.object(policy, "OFFICIAL_EXPORT_ENABLED", True):
			self.assertFalse(policy.export_gate()["enabled"])
			with self.assertRaises(policy.RR4PolicyError) as error:
				policy.assert_official_export_available()
			self.assertEqual(error.exception.code, "official_template_unverified")


class RR4CadenceTests(unittest.TestCase):
	def test_recording_deadline_is_not_a_daily_submission_deadline(self):
		result = policy.cadence("2026-11-26T00:30:00+07:00", "2026-11-27T00:31:00+07:00")
		self.assertEqual(result["rr4_recording"]["state"], "overdue")
		self.assertEqual(result["rr4_recording"]["due_at"], "2026-11-27T00:30:00+07:00")
		self.assertEqual(result["rr3"]["basis"], "immediately_at_check_in")
		self.assertIsNone(result["delivery"]["due_at"])
		self.assertEqual(result["delivery"]["basis"], "weekly_or_registrar_specific")

	def test_exactly_twenty_four_hours_is_not_late_and_completed_state_is_separate(self):
		arrival, deadline = "2026-11-26T00:30:00+07:00", "2026-11-27T00:30:00+07:00"
		self.assertEqual(policy.cadence(arrival, deadline)["rr4_recording"]["state"], "pending")
		self.assertEqual(policy.cadence(arrival, "2026-11-28T00:30:00+07:00", rr4_completed_at=deadline)["rr4_recording"]["state"], "completed_on_time")

	def test_registrar_specific_due_date_is_preserved_without_forcing_a_weekday(self):
		result = policy.cadence("2026-11-26T00:30:00+07:00", "2026-12-02T01:00:00+07:00", registrar_due_at="2026-12-15T13:45:00+07:00")
		self.assertEqual(result["rr4_recording"]["state"], "overdue")
		self.assertEqual(result["delivery"], {"basis": "registrar_specific", "due_at": "2026-12-15T13:45:00+07:00", "state": "scheduled"})

	def test_recording_cannot_precede_the_actual_arrival(self):
		with self.assertRaises(policy.RR4PolicyError):
			policy.cadence("2026-11-26T00:30:00+07:00", "2026-11-26T01:00:00+07:00", rr4_completed_at="2026-11-25T01:00:00+07:00")

	def test_a_future_completion_cannot_hide_an_overdue_record(self):
		with self.assertRaises(policy.RR4PolicyError):
			policy.cadence("2026-11-26T00:30:00+07:00", "2026-11-28T01:00:00+07:00", rr4_completed_at="2026-12-01T01:00:00+07:00")


if __name__ == "__main__":
	unittest.main()
