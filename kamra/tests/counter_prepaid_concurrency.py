"""Real separate-connection Counter prepaid races on the disposable site only."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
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
	from kamra import api, counter_income, counter_reversal, prepaid_credit

	sites_path = frappe.local.sites_path
	original_user = frappe.session.user
	with ExitStack() as stack:
		stack.enter_context(
			patch("requests.sessions.Session.request", side_effect=AssertionError("HTTP forbidden"))
		)
		stack.enter_context(patch("frappe.sendmail", side_effect=AssertionError("email forbidden")))
		stack.enter_context(patch("frappe.enqueue", return_value=None))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated synthetic setup
		code = "COUNTER-PREPAID-" + uuid.uuid4().hex[:10]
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
		frappe.conf.prepaid_folio_credit_enabled = 1
		source = frappe.get_doc(
			dict(doctype="Folio", property=prop, folio_type="Account", status="Open")
		).insert(ignore_permissions=True)
		api.add_folio_payment(
			source.name, "Bank Transfer", 107, kind="Advance", idempotency_key=str(uuid.uuid4())
		)
		source.reload()
		targets = [
			counter_income.create_counter_bill(prop, "Synthetic service", 100, category, uuid.uuid4().hex)[
				"folio"
			]
			for _ in range(2)
		]
		v = dict(
			property=prop,
			source_folio=source.name,
			source_payment=source.payments[0].name,
			target_folio=targets[0],
			amount_minor=2000,
			currency="THB",
			idempotency_key=str(uuid.uuid4()),
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- isolated fixture visible to workers

		def race(inputs):
			barrier = Barrier(len(inputs))

			def worker(values):
				frappe.init(site=site, sites_path=sites_path)
				frappe.connect()
				try:
					frappe.conf.prepaid_folio_credit_enabled = 1
					frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated worker
					frappe.db.count("Prepaid Credit Transfer")
					barrier.wait(timeout=20)
					for attempt in range(3):
						try:
							if values.get("operation") == "cancel":
								row = counter_reversal.cancel_counter_bill(
									values["folio"], "Synthetic cancel"
								)
							else:
								row = prepaid_credit.transfer(**values)
							frappe.db.commit()  # nosemgrep: frappe-manual-commit -- isolated request boundary
							return {"ok": True, "name": row.get("name") or row.get("reversal")}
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

		same = race([dict(v)] * 3)
		assert all(r["ok"] for r in same) and len({r["name"] for r in same}) == 1, same
		competing = race(
			[
				{**v, "target_folio": t, "amount_minor": 6000, "idempotency_key": str(uuid.uuid4())}
				for t in targets
			]
		)
		assert sum(r["ok"] for r in competing) == 1, competing
		frappe.db.rollback()
		assert frappe.db.get_value("Folio", source.name, "balance") == -27
		for target in targets:
			counter_reversal.cancel_counter_bill(target, "Synthetic cancel")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- isolated cancellation setup
		release = {
			**v,
			"amount_minor": 500,
			"reversal_of": same[0]["name"],
			"idempotency_key": str(uuid.uuid4()),
		}
		duplicate = race([dict(release)] * 3)
		assert all(r["ok"] for r in duplicate) and len({r["name"] for r in duplicate}) == 1, duplicate
		release_race = race(
			[{**release, "amount_minor": 1000, "idempotency_key": str(uuid.uuid4())} for _ in range(2)]
		)
		assert sum(r["ok"] for r in release_race) == 1, release_race
		frappe.db.rollback()
		assert frappe.db.get_value("Folio", source.name, "balance") == -42
		# Each original allocation can return only its own remaining portion.
		prepaid_credit.transfer(**{**release, "idempotency_key": str(uuid.uuid4())})
		winner = next(r["name"] for r in competing if r["ok"])
		original = frappe.get_doc("Prepaid Credit Transfer", winner)
		prepaid_credit.transfer(
			**{
				**v,
				"target_folio": original.target_folio,
				"amount_minor": 6000,
				"reversal_of": winner,
				"idempotency_key": str(uuid.uuid4()),
			}
		)
		third = counter_income.create_counter_bill(
			prop, "Synthetic cancel race", 100, category, uuid.uuid4().hex
		)["folio"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- independent cancellation/allocation race
		mixed = race(
			[
				{**v, "target_folio": third, "amount_minor": 5000, "idempotency_key": str(uuid.uuid4())},
				{"operation": "cancel", "folio": third},
			]
		)
		assert mixed[1]["ok"], mixed
		frappe.db.rollback()
		target = frappe.get_doc("Folio", third)
		assert len(target.charges) == 2 and target.balance in (0, -50)
		if mixed[0]["ok"]:
			prepaid_credit.transfer(
				**{
					**v,
					"target_folio": third,
					"amount_minor": 5000,
					"reversal_of": mixed[0]["name"],
					"idempotency_key": str(uuid.uuid4()),
				}
			)
		assert frappe.db.get_value("Folio", source.name, "balance") == -107
		for name in (*targets, third):
			doc = frappe.get_doc("Folio", name)
			assert doc.balance == 0 and not doc.payments and not doc.reservation and not doc.invoice_number
		assert frappe.db.count("Reservation", {"property": prop}) == 0
		assert frappe.db.count("Folio Payment", {"parent": source.name}) == 1
		from kamra.ledger import folio_reconciliation

		assert folio_reconciliation(prop)["in_balance"]
		frappe.set_user(original_user)  # nosemgrep: frappe-setuser -- restore synthetic caller
		return {
			"same_allocation_once": True,
			"limited_credit_one_winner": True,
			"same_release_once": True,
			"limited_release_one_winner": True,
			"cancel_allocation_reconciled": True,
			"no_extra_collection_or_room": True,
		}
