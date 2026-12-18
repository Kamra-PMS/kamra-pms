"""Built-in engines with manual / suggest / autopilot modes (#555)."""

from __future__ import annotations

import dataclasses
import json
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from kamra import agents_api, engines
from kamra.engines import ENGINES, FAILED_RETRY_HOURS, MONEY_FLOOR, may_act
from kamra.engines.base import Engine, Recommendation, source
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

PROP = "UT Engines"
DESK = "ut.engines.desk@test.local"
REVENUE = "ut.engines.revenue@test.local"
AGENT = "ut.engines.agent@test.local"


def _stub(risk: str) -> Engine:
	return Engine("stub", "Stub", risk, "", lambda p: [], lambda p, a: {})


class MayActTestCase(AuditTestCase):
	"""The policy alone: no records needed."""

	properties = ()

	def test_manual_and_off_never_act(self):
		for risk in ("ops", "money", "guest"):
			for mode in ("off", "manual"):
				self.assertFalse(may_act(_stub(risk), mode, 0.0, 1.0), (risk, mode))

	def test_suggest_acts_from_the_threshold(self):
		ops = _stub("ops")
		self.assertTrue(may_act(ops, "suggest", 0.8, 0.8))
		self.assertFalse(may_act(ops, "suggest", 0.8, 0.79))
		self.assertTrue(may_act(ops, "autopilot", 0.8, 0.1))

	def test_money_needs_the_floor_in_every_mode(self):
		money = _stub("money")
		below = MONEY_FLOOR - 0.01
		self.assertFalse(may_act(money, "suggest", 0.5, below))
		self.assertFalse(may_act(money, "autopilot", 0.5, below))
		self.assertTrue(may_act(money, "autopilot", 0.5, MONEY_FLOOR))
		# a property threshold above the floor still counts in suggest mode
		self.assertFalse(may_act(money, "suggest", 0.95, MONEY_FLOOR))

	def test_guest_engines_never_act_alone(self):
		for mode in ("suggest", "autopilot"):
			self.assertFalse(may_act(_stub("guest"), mode, 0.0, 1.0))


class EngineTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		make_property(PROP, business_date=TODAY)
		self.rt = make_room_type(PROP, "STD", base_price=1000)
		self.room = make_room(PROP, self.rt, "101")
		ensure_user(DESK, ["Front Desk"])
		ensure_user(REVENUE, ["Revenue Manager"])
		ensure_user(AGENT, ["Kamra Agent"])

	# -- helpers -------------------------------------------------------------

	def mode(self, engine: str, mode: str, threshold: float = 0.8):
		engines.set_engine_config(PROP, engine, mode, threshold)

	def decisions(self, engine: str, status: str | None = None) -> list:
		filters = {"property": PROP, "engine": engine}
		if status:
			filters["status"] = status
		return frappe.get_all(
			"Agent Decision", filters=filters, fields=["name", "status", "action_log", "decided_by"]
		)

	def fake(self, engine_id: str, *recs: Recommendation):
		"""Replace an engine's recommend() for one test."""
		engine = dataclasses.replace(ENGINES[engine_id], recommend=lambda p: list(recs))
		return patch.dict(ENGINES, {engine_id: engine})

	def price_rec(self, price: float, confidence: float = 0.99) -> Recommendation:
		return Recommendation(
			subject=f"{self.rt}:{d(1)}",
			confidence=confidence,
			reason="test price",
			action={"room_type": self.rt, "date": d(1), "price": price},
			source_rows=[source("Room Type", self.rt)],
		)

	def calendar_price(self, day: str):
		from kamra.rates import _calendar_seasons

		found = _calendar_seasons(PROP, self.rt, day)
		return found and frappe.db.get_value("Season", found[0].name, "adjustment_value")

	def guardrail(self, floor: float, ceiling: float):
		frappe.get_doc(
			{
				"doctype": "Rate Guardrail",
				"property": PROP,
				"room_type": self.rt,
				"floor_price": floor,
				"ceiling_price": ceiling,
			}
		).insert(ignore_permissions=True)

	def as_user(self, user: str):
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- the role under test

	# -- modes -----------------------------------------------------------------

	def test_off_by_default(self):
		make_reservation(PROP, self.rt, TODAY, d(2))
		self.assertEqual(engines.engine_config(PROP, "room_allocation")["mode"], "off")
		self.assertEqual(engines.run_engine(PROP, "room_allocation")["recommended"], 0)
		self.assertEqual(self.decisions("room_allocation"), [])

	def test_manual_recommends_and_never_writes(self):
		res = make_reservation(PROP, self.rt, TODAY, d(2))
		self.mode("room_allocation", "manual", 0.0)
		out = engines.run_engine(PROP, "room_allocation")
		self.assertEqual(out, {"recommended": 1, "executed": 0, "failed": 0})
		self.assertFalse(frappe.db.get_value("Reservation", res.name, "room"))
		[row] = self.decisions("room_allocation")
		self.assertEqual(row.status, "Pending")
		log = frappe.get_doc("Agent Action Log", row.action_log)
		self.assertEqual((log.approval_status, log.reference_name), ("Pending", row.name))
		# the same recommendation is not recorded twice
		engines.run_engine(PROP, "room_allocation")
		self.assertEqual(len(self.decisions("room_allocation")), 1)

	def test_suggest_acts_through_the_staff_function(self):
		res = make_reservation(PROP, self.rt, TODAY, d(2))
		self.mode("room_allocation", "suggest", 0.9)
		out = engines.run_engine(PROP, "room_allocation")
		self.assertEqual(out["executed"], 1)
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "room"), self.room)
		[row] = self.decisions("room_allocation", "Executed")
		self.assertIsNone(row.decided_by)
		self.assertEqual(
			frappe.db.get_value("Agent Action Log", row.action_log, "approval_status"), "Executed"
		)
		# apply_allocation logged the assignment itself, as for staff
		self.assertTrue(
			frappe.db.exists("Agent Action Log", {"action_type": "allocate_room", "reference_name": res.name})
		)

	def test_a_stay_given_a_room_by_hand_closes_the_recommendation(self):
		res = make_reservation(PROP, self.rt, TODAY, d(2))
		self.mode("room_allocation", "manual")
		engines.run_engine(PROP, "room_allocation")
		frappe.db.set_value("Reservation", res.name, "room", self.room)
		engines.run_engine(PROP, "room_allocation")
		self.assertEqual([r.status for r in self.decisions("room_allocation")], ["Superseded"])

	# -- money -----------------------------------------------------------------

	def test_a_full_night_gets_a_raise_inside_the_ceiling(self):
		make_reservation(PROP, self.rt, d(1), d(2))  # one room: 100% that night
		self.guardrail(500, 1050)
		recs = [r for r in ENGINES["demand_rate"].recommend(PROP) if r.action["date"] == d(1)]
		[rec] = recs
		self.assertGreater(rec.action["price"], rec.inputs["current_rate"])
		self.assertLessEqual(rec.action["price"], 1050)
		self.assertIn({"doctype": "Rate Guardrail", "name": rec.inputs["guardrail"]}, rec.source_rows)
		self.assertFalse(rec.hold)

	def test_a_price_with_no_guardrail_waits_for_a_person(self):
		make_reservation(PROP, self.rt, d(1), d(2))  # 100% that night, confident
		self.mode("demand_rate", "autopilot", 0.0)
		out = engines.run_engine(PROP, "demand_rate")
		self.assertEqual((out["executed"], out["failed"]), (0, 0))
		self.assertGreater(out["recommended"], 0)
		self.assertEqual({r.status for r in self.decisions("demand_rate")}, {"Pending"})
		self.assertFalse(self.calendar_price(d(1)))

	def test_money_below_the_floor_waits_even_on_autopilot(self):
		with self.fake("demand_rate", self.price_rec(1100, confidence=0.7)):
			self.mode("demand_rate", "autopilot", 0.5)
			self.assertEqual(engines.run_engine(PROP, "demand_rate")["executed"], 0)
		self.assertEqual([r.status for r in self.decisions("demand_rate")], ["Pending"])
		self.assertFalse(self.calendar_price(d(1)))

	def test_autopilot_never_prices_outside_the_guardrails(self):
		self.guardrail(500, 1200)
		with self.fake("demand_rate", self.price_rec(5000)):
			self.mode("demand_rate", "autopilot", 0.5)
			out = engines.run_engine(PROP, "demand_rate")
		self.assertEqual(out["failed"], 1)
		[row] = self.decisions("demand_rate", "Failed")
		error = json.loads(frappe.db.get_value("Agent Decision", row.name, "outcome"))["error"]
		self.assertIn("guardrail", error.lower())
		self.assertFalse(self.calendar_price(d(1)))
		self.assertEqual(
			frappe.db.get_value("Agent Action Log", row.action_log, "approval_status"), "Rejected"
		)

	def test_approve_then_reverse_a_price(self):
		with self.fake("demand_rate", self.price_rec(1100)):
			self.mode("demand_rate", "manual")
			engines.run_engine(PROP, "demand_rate")
		[row] = self.decisions("demand_rate")
		self.as_user(REVENUE)
		self.assertEqual(agents_api.decide(row.name)["status"], "Approved")
		self.assertEqual(float(self.calendar_price(d(1))), 1100)
		out = agents_api.reverse_decision(row.name)
		self.assertEqual(out["status"], "Reverted")
		self.assertEqual(out["decided_by"], REVENUE)
		self.assertFalse(self.calendar_price(d(1)))

	def test_a_price_changed_since_is_not_reverted(self):
		from kamra.rates import set_night_prices

		with self.fake("demand_rate", self.price_rec(1100)):
			self.mode("demand_rate", "manual")
			engines.run_engine(PROP, "demand_rate")
		[row] = self.decisions("demand_rate")
		engines.execute(row.name, approver="Administrator")
		set_night_prices(PROP, [{"room_type": self.rt, "date": d(1)}], price=1234)
		with self.assertRaises(frappe.ValidationError):
			engines.reverse(row.name)
		self.assertEqual(float(self.calendar_price(d(1))), 1234)

	def failed_hours_ago(self, name: str, hours: float):
		frappe.db.set_value("Agent Decision", name, "decided_at", add_to_date(now_datetime(), hours=-hours))

	def test_a_failed_recommendation_comes_back_after_the_wait(self):
		self.guardrail(500, 1200)
		with self.fake("demand_rate", self.price_rec(5000)):
			self.mode("demand_rate", "autopilot", 0.5)
			self.assertEqual(engines.run_engine(PROP, "demand_rate")["failed"], 1)
			[row] = self.decisions("demand_rate")
			# the next hourly runs add nothing to the log
			none = {"recommended": 0, "executed": 0, "failed": 0}
			self.assertEqual(engines.run_engine(PROP, "demand_rate"), none)
			self.failed_hours_ago(row.name, FAILED_RETRY_HOURS - 1)
			self.assertEqual(engines.run_engine(PROP, "demand_rate"), none)
			self.assertEqual(len(self.decisions("demand_rate")), 1)
			self.failed_hours_ago(row.name, FAILED_RETRY_HOURS + 1)
			self.mode("demand_rate", "manual")
			self.assertEqual(engines.run_engine(PROP, "demand_rate")["recommended"], 1)
		self.assertEqual(sorted(r.status for r in self.decisions("demand_rate")), ["Failed", "Pending"])

	def test_a_failed_recommendation_holds_back_only_itself(self):
		self.guardrail(500, 1200)
		self.mode("demand_rate", "autopilot", 0.5)
		with self.fake("demand_rate", self.price_rec(5000)):
			self.assertEqual(engines.run_engine(PROP, "demand_rate")["failed"], 1)
		# another price for the same night is another recommendation
		with self.fake("demand_rate", self.price_rec(5000), self.price_rec(1100)):
			out = engines.run_engine(PROP, "demand_rate")
		self.assertEqual(out, {"recommended": 1, "executed": 1, "failed": 0})
		self.assertEqual(float(self.calendar_price(d(1))), 1100)

	def test_a_money_decision_needs_the_right_to_set_rates(self):
		with self.fake("demand_rate", self.price_rec(1100)):
			self.mode("demand_rate", "manual")
			engines.run_engine(PROP, "demand_rate")
		[row] = self.decisions("demand_rate")
		self.as_user(DESK)
		with self.assertRaises(frappe.PermissionError):
			agents_api.decide(row.name)
		self.assertEqual(agents_api.decision_detail(row.name)["status"], "Pending")

	# -- guests ----------------------------------------------------------------

	def winback_rec(self) -> Recommendation:
		guest = make_guest("Winback", email="winback@test.local")
		from kamra.privacy import set_marketing_consent
		set_marketing_consent(guest, 1, "Desk")   # the only writer of consent
		return Recommendation(
			subject=guest,
			confidence=1.0,
			reason="test come-back",
			action={"guest": guest, "reservation": None, "stay_date": d(-198)},
			source_rows=[source("Guest", guest)],
		)

	def test_guest_messages_always_wait_for_a_person(self):
		rec = self.winback_rec()
		with self.fake("winback_draft", rec), patch("kamra.guest_outreach.deliver") as deliver:
			self.mode("winback_draft", "autopilot", 0.0)
			self.assertEqual(engines.run_engine(PROP, "winback_draft")["executed"], 0)
			[row] = self.decisions("winback_draft", "Pending")
			with self.assertRaises(frappe.ValidationError):
				engines.execute(row.name)
			deliver.assert_not_called()
		self.assertFalse(frappe.db.exists("Guest Outreach", {"guest": rec.subject}))

	def test_a_person_approves_the_message_and_is_recorded(self):
		rec = self.winback_rec()

		def sent(doc):
			doc.status = "Sent"
			doc.save(ignore_permissions=True)
			return True

		with self.fake("winback_draft", rec), patch("kamra.guest_outreach.deliver", side_effect=sent):
			self.mode("winback_draft", "manual")
			engines.run_engine(PROP, "winback_draft")
			[row] = self.decisions("winback_draft")
			self.as_user(DESK)
			out = agents_api.decide(row.name)
		self.assertEqual((out["status"], out["decided_by"]), ("Approved", DESK))
		self.assertEqual(frappe.db.get_value("Guest Outreach", {"guest": rec.subject}, "approved_by"), DESK)

	# -- failures and the kill switch ---------------------------------------------

	def test_one_broken_recommendation_leaves_the_others(self):
		res = make_reservation(PROP, self.rt, TODAY, d(2))
		real = ENGINES["room_allocation"].recommend(PROP)
		broken = Recommendation(
			subject="broken", confidence=1.0, reason="", action={}, source_rows=[source("Room", self.room)]
		)
		with self.fake("room_allocation", *real, broken):
			self.mode("room_allocation", "suggest", 0.0)
			out = engines.run_engine(PROP, "room_allocation")
		self.assertEqual(out, {"recommended": 1, "executed": 1, "failed": 1})
		self.assertEqual([r.status for r in self.decisions("room_allocation")], ["Executed"])
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "room"), self.room)

	def test_paused_engines_do_nothing(self):
		from kamra.settings import clear_cache, write_kv

		res = make_reservation(PROP, self.rt, TODAY, d(2))
		self.mode("room_allocation", "autopilot", 0.0)
		write_kv(PROP, "agent_engines_paused", 1)
		clear_cache(PROP)
		self.assertTrue(engines.paused(PROP))
		self.assertEqual(engines.run_engine(PROP, "room_allocation")["recommended"], 0)
		self.assertEqual(self.decisions("room_allocation"), [])
		self.assertFalse(frappe.db.get_value("Reservation", res.name, "room"))

	# -- the record and who decides -----------------------------------------------

	def test_a_decision_needs_a_reason_and_source_rows(self):
		base = {
			"doctype": "Agent Decision",
			"property": PROP,
			"engine": "room_allocation",
			"subject": "x",
			"subject_key": "x",
			"recommendation": "{}",
		}
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{**base, "reason": " ", "source_rows": json.dumps([source("Room", self.room)])}
			).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({**base, "reason": "why", "source_rows": "[]"}).insert(ignore_permissions=True)

	def test_an_ai_agent_never_runs_the_engines(self):
		self.as_user(AGENT)
		with self.assertRaises(frappe.PermissionError):
			agents_api.run_engines(PROP)

	def test_an_ai_agent_never_decides_and_the_desk_never_sets_modes(self):
		make_reservation(PROP, self.rt, TODAY, d(2))
		self.mode("room_allocation", "manual")
		engines.run_engine(PROP, "room_allocation")
		[row] = self.decisions("room_allocation")
		self.as_user(AGENT)
		with self.assertRaises(frappe.PermissionError):
			agents_api.decide(row.name)
		self.as_user(DESK)
		with self.assertRaises(frappe.PermissionError):
			agents_api.set_engine_mode(PROP, "room_allocation", "autopilot")
		self.assertEqual(agents_api.decision_detail(row.name)["status"], "Pending")

	def test_a_decision_is_decided_once(self):
		make_reservation(PROP, self.rt, TODAY, d(2))
		self.mode("room_allocation", "manual")
		engines.run_engine(PROP, "room_allocation")
		[row] = self.decisions("room_allocation")
		engines.reject(row.name, "not now")
		with self.assertRaises(frappe.ValidationError):
			engines.execute(row.name, approver="Administrator")
		self.assertEqual(
			frappe.db.get_value("Agent Action Log", row.action_log, "approval_status"), "Rejected"
		)
