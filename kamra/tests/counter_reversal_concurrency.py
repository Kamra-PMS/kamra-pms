"""Real separate-connection Counter replay races on the disposable site only."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

import frappe


def run():
	site = frappe.local.site
	if (
		site != "test_stay_booking.test"
		or os.environ.get("KAMRA_STAY_BOOKING_CONCURRENCY_SITE") != site
		or os.environ.get("CI") != "true"
		or frappe.conf.db_host != "fixture-db"
		or not frappe.conf.allow_tests
		or not frappe.conf.mute_emails
		or not frappe.conf.pause_scheduler
	):
		raise RuntimeError("Refusing non-isolated Counter concurrency site")
	from kamra import api, cashier, counter_income, counter_reversal

	sites_path = frappe.local.sites_path
	original_user = frappe.session.user
	with ExitStack() as stack:
		stack.enter_context(
			patch("requests.sessions.Session.request", side_effect=AssertionError("HTTP forbidden"))
		)
		stack.enter_context(patch("frappe.sendmail", side_effect=AssertionError("email forbidden")))
		stack.enter_context(patch("frappe.enqueue", return_value=None))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated synthetic setup
		code = "COUNTER-RACE-" + uuid.uuid4().hex[:10]
		company = frappe.get_doc(dict(doctype="PMS Company", company_name=code, company_code=code)).insert()
		prop = (
			frappe.get_doc(
				dict(
					doctype="Property",
					property_name=code,
					company=company.name,
					country="Thailand",
					currency="THB",
					timezone="Asia/Bangkok",
					disabled=0,
				)
			)
			.insert()
			.name
		)
		category = (
			frappe.get_doc(
				dict(
					doctype="Transaction Code",
					code=code,
					property=prop,
					description="Synthetic laundry",
					txn_type="Revenue",
					revenue_group="Other",
					charge_type="Laundry",
					default_tax_rate=7,
					disabled=0,
				)
			)
			.insert()
			.name
		)
		bill = counter_income.create_counter_bill(prop, "Synthetic service", 100, category, uuid.uuid4().hex)[
			"folio"
		]
		cashier.open_session(prop, opening_float=0)
		api.add_folio_payment(bill, "Bank Transfer", 107, idempotency_key="original")
		payment = frappe.get_doc("Folio", bill).payments[0].name
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- disposable fixture shared by workers

		def race(inputs):
			barrier = Barrier(len(inputs))

			def worker(values):
				frappe.init(site=site, sites_path=sites_path)
				frappe.connect()
				try:
					frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated synthetic worker
					frappe.db.count("Folio Payment")  # deliberately establish an old read snapshot
					barrier.wait(timeout=20)
					for attempt in range(3):
						try:
							operation = values["operation"]
							if operation == "cancel":
								result = counter_reversal.cancel_counter_bill(
									values["folio"], "Synthetic cancellation"
								)
							elif operation == "pay":
								result = api.add_folio_payment(
									values["folio"],
									"Bank Transfer",
									values["amount"],
									idempotency_key=values["key"],
								)
							else:
								result = counter_reversal.refund_counter_payment(
									values["folio"],
									values["payment"],
									values["amount"],
									"Synthetic completed refund",
									values["key"],
								)
							frappe.db.commit()  # nosemgrep: frappe-manual-commit -- isolated worker transaction
							return {"ok": True, "row": result.get("refund") or result.get("reversal")}
						except frappe.QueryDeadlockError:
							frappe.db.rollback()
							if attempt == 2:
								raise
						except frappe.ValidationError:
							frappe.db.rollback()
							return {"ok": False}
				finally:
					frappe.destroy()

			with ThreadPoolExecutor(max_workers=len(inputs)) as pool:
				return list(pool.map(worker, inputs))

		cancels = race([dict(operation="cancel", folio=bill)] * 3)
		assert all(r["ok"] for r in cancels) and len({r["row"] for r in cancels}) == 1, cancels
		refunds = race(
			[dict(operation="refund", folio=bill, payment=payment, amount=20, key="refund-same")] * 3
		)
		assert all(r["ok"] for r in refunds) and len({r["row"] for r in refunds}) == 1, refunds
		competing = race(
			[
				dict(operation="refund", folio=bill, payment=payment, amount=80, key="refund-" + str(n))
				for n in range(2)
			]
		)
		assert sum(r["ok"] for r in competing) == 1, competing
		frappe.db.rollback()
		doc = frappe.get_doc("Folio", bill)
		assert len(doc.charges) == 2 and len(doc.payments) == 3 and Decimal(str(doc.balance)) == Decimal(-7)
		counter_reversal.refund_counter_payment(bill, payment, 7, "Synthetic completed refund", "refund-last")
		second = counter_income.create_counter_bill(prop, "Second service", 100, category, uuid.uuid4().hex)[
			"folio"
		]
		api.add_folio_payment(second, "Bank Transfer", 50, idempotency_key="second-first")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- isolated second race setup
		mixed = race(
			[
				dict(operation="cancel", folio=second),
				dict(operation="pay", folio=second, amount=57, key="second-rest"),
			]
		)
		assert mixed[0]["ok"], mixed
		frappe.db.rollback()
		other = frappe.get_doc("Folio", second)
		assert len(other.charges) == 2 and len(other.payments) in (1, 2)
		assert Decimal(str(other.balance)) in (Decimal(-50), Decimal(-107))
		for folio in (bill, second):
			current = frappe.get_doc("Folio", folio)
			rows = frappe.get_all(
				"Folio Ledger Entry", filters={"folio": folio, "ledger": "Guest"}, fields=["debit", "credit"]
			)
			net = sum(Decimal(str(r.debit)) - Decimal(str(r.credit)) for r in rows)
			assert net == Decimal(str(current.balance))
			assert not current.invoice_number and not current.reservation
		assert frappe.db.count("Reservation", {"property": prop}) == 0
		frappe.set_user(original_user)  # nosemgrep: frappe-setuser -- restore original synthetic actor
		return {
			"same_cancel_once": True,
			"same_refund_once": True,
			"limited_refund_one_winner": True,
			"cancel_vs_receipt_serialized": True,
			"ledger_matches": True,
		}
