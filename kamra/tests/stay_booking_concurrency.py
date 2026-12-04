"""Committed concurrent requests on a separate disposable CI site only."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier
from unittest.mock import patch

import frappe
from frappe.utils import add_days, cint, nowdate
from werkzeug.test import EnvironBuilder


def dispatch(action, values, method="POST"):
	from frappe.handler import execute_cmd

	from kamra.service_accounts import enforce_scope

	command = "kamra.stay_booking." + action
	old_request, old_form = getattr(frappe.local, "request", None), frappe.local.form_dict
	frappe.local.request = EnvironBuilder(method=method, path="/api/method/" + command).get_request()
	frappe.local.form_dict = frappe._dict(values)
	try:
		enforce_scope()
		return execute_cmd(command)
	finally:
		frappe.local.request, frappe.local.form_dict = old_request, old_form


def run():
	site = getattr(frappe.local, "site", None)
	if (
		site != "test_stay_booking.test"
		or os.environ.get("KAMRA_STAY_BOOKING_CONCURRENCY_SITE") != site
		or os.environ.get("CI") != "true"
		or not cint(frappe.conf.get("allow_tests"))
	):
		raise RuntimeError("Refusing non-disposable booking concurrency site.")
	from kamra import service_accounts
	from kamra.stay_connector import quote
	from kamra.tests.audit_fixtures import make_room, make_room_type

	sites_path = frappe.local.sites_path
	original_user = frappe.session.user
	with ExitStack() as stack:
		stack.enter_context(
			patch("requests.sessions.Session.request", side_effect=AssertionError("External HTTP forbidden"))
		)
		stack.enter_context(patch("frappe.sendmail", side_effect=AssertionError("Email forbidden")))
		stack.enter_context(patch("frappe.enqueue", return_value=None))
		stack.enter_context(
			patch.dict(
				frappe.conf,
				{
					"stay_connector_enabled": 1,
					"stay_connector_bookings_enabled": 1,
					"stay_connector_vouchers_enabled": 1,
				},
			)
		)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- separate disposable CI site
		code = "STAY-RACE-" + uuid.uuid4().hex[:10]
		company = frappe.get_doc(
			{"doctype": "PMS Company", "company_name": code, "company_code": code}
		).insert()
		prop = frappe.get_doc(
			{
				"doctype": "Property",
				"property_name": code,
				"company": company.name,
				"country": "Thailand",
				"currency": "THB",
				"timezone": "Asia/Bangkok",
				"disabled": 0,
			}
		).insert()
		room_type = make_room_type(prop.name, "STD", base_price=1000, tax_percent=0)
		make_room(prop.name, room_type, "101")
		account = service_accounts.create_service_account(
			code, ["stay.catalog", "stay.bookings"], [prop.name]
		)
		user = account["user"]
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- scoped synthetic service identity
		start, end = str(add_days(nowdate(), 20)), str(add_days(nowdate(), 22))
		priced = quote(prop.name, room_type, start, end)
		payload = {
			"property": prop.name,
			"correlation_key": str(uuid.uuid4()),
			"stay_order_reference": str(uuid.uuid4()),
			"room_type": room_type,
			"check_in_date": start,
			"check_out_date": end,
			"guest_name": "Synthetic Concurrent Guest",
			"phone": "+66810000009",
			"expected_amount_minor": int(float(priced["amount_after_tax"]) * 100),
			"currency": "THB",
		}
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- isolated CI fixture must be visible to separate connections

		def race(inputs):
			barrier = Barrier(len(inputs))

			def worker(values):
				frappe.init(site=site, sites_path=sites_path)
				frappe.connect()
				try:
					frappe.conf.stay_connector_enabled = 1
					frappe.conf.stay_connector_bookings_enabled = 1
					frappe.conf.stay_connector_vouchers_enabled = 1
					frappe.set_user(user)  # nosemgrep: frappe-setuser -- isolated concurrent service request
					barrier.wait(timeout=20)
					# A database deadlock ends the entire HTTP transaction. Simulate
					# the caller retrying that same durable request, never an inner
					# reservation-only retry after its journal was rolled back.
					for attempt in range(3):
						try:
							result = dispatch("hold", values)
							frappe.db.commit()  # nosemgrep: frappe-manual-commit -- successful synthetic POST boundary
							return {"ok": True, "state": result, "attempts": attempt + 1}
						except frappe.QueryDeadlockError:
							frappe.db.rollback()
							if attempt == 2:
								raise
				except Exception as error:
					frappe.db.rollback()
					return {"ok": False, "error": type(error).__name__}
				finally:
					frappe.destroy()

			with ThreadPoolExecutor(max_workers=len(inputs)) as pool:
				return list(pool.map(worker, inputs))

		identical = race([dict(payload), dict(payload)])
		assert all(row["ok"] for row in identical), identical
		assert identical[0]["state"]["reservation"] == identical[1]["state"]["reservation"], identical
		frappe.db.rollback()
		assert frappe.db.count("Stay Booking Link", {"property": prop.name}) == 1
		assert frappe.db.count("Reservation", {"property": prop.name}) == 1
		released = dispatch("release", {"property": prop.name, "correlation_key": payload["correlation_key"]})
		assert released["status"] == "Cancelled"
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- release synthetic inventory before next race
		competing = [
			dict(payload, correlation_key=str(uuid.uuid4()), stay_order_reference=str(uuid.uuid4()))
			for _ in range(2)
		]
		outcomes = race(competing)
		assert sum(row["ok"] for row in outcomes) == 1, outcomes
		frappe.db.rollback()
		assert frappe.db.count("Stay Booking Link", {"property": prop.name}) == 2
		assert frappe.db.count("Reservation", {"property": prop.name, "status": "Held"}) == 1
		winner = next(row["state"] for row in outcomes if row["ok"])
		state = dispatch("confirm", {"property": prop.name, "correlation_key": winner["correlation_key"]})
		assert state["status"] == "Confirmed"
		state = dispatch("cancel", {"property": prop.name, "correlation_key": winner["correlation_key"]})
		assert state["status"] == "Cancelled"
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- retain only synthetic evidence in disposable CI site
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated additional capacity
		make_room(prop.name, room_type, "102")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- two available rooms distinguish identity rejection from sold-out
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- scoped synthetic caller
		voucher = dict(
			payload,
			correlation_key=str(uuid.uuid4()),
			stay_order_reference=str(uuid.uuid4()),
			stay_redemption_reference=str(uuid.uuid4()),
		)
		replays = race([dict(voucher), dict(voucher)])
		assert all(row["ok"] for row in replays), replays
		assert replays[0]["state"]["reservation"] == replays[1]["state"]["reservation"], replays
		frappe.db.rollback()
		assert frappe.db.count("Reservation", {"property": prop.name, "status": "Held"}) == 1
		dispatch("release", {"property": prop.name, "correlation_key": voucher["correlation_key"]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- unpaid synthetic release before identity race
		redemption = str(uuid.uuid4())
		contenders = [
			dict(voucher, correlation_key=str(uuid.uuid4()), stay_redemption_reference=redemption)
			for _ in range(2)
		]
		outcomes = race(contenders)
		assert sum(row["ok"] for row in outcomes) == 1, outcomes
		assert next(row for row in outcomes if not row["ok"])["error"] == "UniqueValidationError", outcomes
		frappe.db.rollback()
		assert (
			frappe.db.count(
				"Stay Booking Link", {"property": prop.name, "stay_redemption_reference": redemption}
			)
			== 1
		)
		assert frappe.db.count("Reservation", {"property": prop.name, "status": "Held"}) == 1
		winner = next(row["state"] for row in outcomes if row["ok"])
		dispatch("release", {"property": prop.name, "correlation_key": winner["correlation_key"]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- leave only cancelled synthetic fixtures
		frappe.set_user(original_user)  # nosemgrep: frappe-setuser -- restore CI caller
	return {
		"same_request_one_booking": True,
		"overlap_one_winner": True,
		"canonical_confirm_cancel": True,
		"voucher_replay_one_hold": True,
		"voucher_unique_one_hold": True,
	}
