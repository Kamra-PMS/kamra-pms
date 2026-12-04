"""Independent transactions contending for one prepaid advance; isolated CI only."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier
from unittest.mock import patch

import frappe
from frappe.utils import add_days, cint, nowdate


def run():
	site = getattr(frappe.local, "site", None)
	if (
		site != "test_stay_booking.test"
		or os.environ.get("KAMRA_STAY_BOOKING_CONCURRENCY_SITE") != site
		or os.environ.get("CI") != "true"
		or not cint(frappe.conf.get("allow_tests"))
	):
		raise RuntimeError("Refusing non-disposable prepaid concurrency site.")
	from kamra import service_accounts
	from kamra.api import add_folio_payment
	from kamra.authz import act_as
	from kamra.folio import open_folio
	from kamra.prepaid_credit import transfer
	from kamra.public_api import GUEST_AGENT
	from kamra.stay_connector import quote
	from kamra.tests.audit_fixtures import make_room, make_room_type
	from kamra.tests.stay_booking_concurrency import dispatch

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
					"prepaid_folio_credit_enabled": 1,
				},
			)
		)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated synthetic setup
		code = "PREPAID-RACE-" + uuid.uuid4().hex[:10]
		company = frappe.get_doc(dict(doctype="PMS Company", company_name=code, company_code=code)).insert()
		prop = frappe.get_doc(
			dict(
				doctype="Property",
				property_name=code,
				company=company.name,
				country="Thailand",
				currency="THB",
				timezone="Asia/Bangkok",
				disabled=0,
			)
		).insert()
		room_type = make_room_type(prop.name, "STD", base_price=1000, tax_percent=0)
		for room in ("101", "102"):
			make_room(prop.name, room_type, room)
		user = service_accounts.create_service_account(code, ["stay.catalog", "stay.bookings"], [prop.name])[
			"user"
		]
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- scoped synthetic booking identity
		start, end = str(add_days(nowdate(), 30)), str(add_days(nowdate(), 32))
		amount = int(float(quote(prop.name, room_type, start, end)["amount_after_tax"]) * 100)
		targets = []
		for _ in range(2):
			held = dispatch(
				"hold",
				dict(
					property=prop.name,
					correlation_key=str(uuid.uuid4()),
					stay_order_reference=str(uuid.uuid4()),
					room_type=room_type,
					check_in_date=start,
					check_out_date=end,
					guest_name="Synthetic Prepaid Race",
					phone="+66810000008",
					expected_amount_minor=amount,
					currency="THB",
				),
			)
			with act_as(GUEST_AGENT):
				targets.append(open_folio(frappe.get_doc("Reservation", held["reservation"])))
		with act_as(GUEST_AGENT):
			source = frappe.get_doc(
				dict(doctype="Folio", property=prop.name, folio_type="Account", status="Open")
			).insert(ignore_permissions=True)
			add_folio_payment(
				source.name, "Bank Transfer", 1000, kind="Advance", idempotency_key=str(uuid.uuid4())
			)
			source.reload()
		payload = dict(
			property=prop.name,
			source_folio=source.name,
			source_payment=source.payments[0].name,
			target_folio=targets[0],
			amount_minor=10000,
			currency="THB",
			idempotency_key=str(uuid.uuid4()),
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- disposable fixture visible to worker connections

		def race(inputs):
			barrier = Barrier(len(inputs))

			def worker(values):
				frappe.init(site=site, sites_path=sites_path)
				frappe.connect()
				try:
					frappe.conf.prepaid_folio_credit_enabled = 1
					frappe.set_user(
						GUEST_AGENT
					)  # nosemgrep: frappe-setuser -- internal canonical service test only
					# Establish an old repeatable-read snapshot deliberately.
					frappe.db.count("Prepaid Credit Transfer")
					barrier.wait(timeout=20)
					for attempt in range(3):
						try:
							if values.get("operation") == "refund":
								from kamra.api import refund_folio_payment

								refund_folio_payment(
									values["folio"],
									amount=600,
									mode="Bank Transfer",
									reason="Synthetic completed source refund",
									payment_row=values["payment_row"],
									idempotency_key=values["idempotency_key"],
								)
								result = {"name": values["idempotency_key"]}
							else:
								result = transfer(**values)
							frappe.db.commit()  # nosemgrep: frappe-manual-commit -- synthetic request boundary
							return {"ok": True, "name": result["name"]}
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

		same = race([dict(payload), dict(payload)])
		assert all(row["ok"] for row in same) and same[0]["name"] == same[1]["name"], same
		frappe.db.rollback()
		assert frappe.db.get_value("Folio", source.name, "balance") == -900
		competitors = [
			{**payload, "target_folio": target, "amount_minor": 60000, "idempotency_key": str(uuid.uuid4())}
			for target in targets
		]
		result = race(competitors)
		assert sum(row["ok"] for row in result) == 1, result
		frappe.db.rollback()
		assert frappe.db.get_value("Folio", source.name, "balance") == -300
		assert frappe.db.count("Prepaid Credit Transfer", {"property": prop.name}) == 2
		assert frappe.db.count("Folio Payment", {"parent": source.name}) == 1
		from kamra.ledger import folio_reconciliation

		assert folio_reconciliation(prop.name)["in_balance"]
		with act_as(GUEST_AGENT):
			second = frappe.get_doc(
				dict(doctype="Folio", property=prop.name, folio_type="Account", status="Open")
			).insert(ignore_permissions=True)
			add_folio_payment(
				second.name, "Bank Transfer", 1000, kind="Advance", idempotency_key=str(uuid.uuid4())
			)
			second.reload()
			# Mark this source via a small allocation before racing its canonical refund.
			transfer(
				**{
					**payload,
					"source_folio": second.name,
					"source_payment": second.payments[0].name,
					"amount_minor": 10000,
					"idempotency_key": str(uuid.uuid4()),
				}
			)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- synthetic source visible to competing refund
		refund_race = race(
			[
				{
					**payload,
					"source_folio": second.name,
					"source_payment": second.payments[0].name,
					"target_folio": targets[1],
					"amount_minor": 60000,
					"idempotency_key": str(uuid.uuid4()),
				},
				{
					"operation": "refund",
					"folio": second.name,
					"payment_row": second.payments[0].name,
					"idempotency_key": str(uuid.uuid4()),
				},
			]
		)
		assert sum(row["ok"] for row in refund_race) == 1, refund_race
		frappe.db.rollback()
		assert frappe.db.get_value("Folio", second.name, "balance") == -300
		assert folio_reconciliation(prop.name)["in_balance"]
		frappe.set_user(original_user)  # nosemgrep: frappe-setuser -- restore CI caller
	return {
		"same_key_one_allocation": True,
		"limited_credit_one_winner": True,
		"one_original_collection": True,
		"refund_and_allocation_cannot_overspend": True,
	}
