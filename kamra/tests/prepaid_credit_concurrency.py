"""Independent transactions contending for one prepaid advance; isolated CI only."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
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
					"stay_connector_prepaid_enabled": 1,
					"stay_connector_vouchers_enabled": 1,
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
		user = service_accounts.create_service_account(
			code,
			["stay.catalog", "stay.bookings", "stay.receipts", "stay.prepaid", "stay.vouchers"],
			[prop.name],
		)["user"]
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- scoped synthetic booking identity
		start, end = str(add_days(nowdate(), 30)), str(add_days(nowdate(), 32))
		amount = int(float(quote(prop.name, room_type, start, end)["amount_after_tax"]) * 100)
		targets, helds = [], []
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
			helds.append(held)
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
					frappe.conf.stay_connector_enabled = 1
					frappe.conf.stay_connector_receipts_enabled = 1
					frappe.conf.stay_connector_prepaid_enabled = 1
					frappe.conf.stay_connector_vouchers_enabled = 1
					frappe.conf.stay_connector_bookings_enabled = 1
					fixture_user = (
						user
						if values.get("operation")
						in (
							"funding",
							"room_receipt",
							"voucher_allocate",
							"voucher_release",
							"voucher_confirm",
						)
						else GUEST_AGENT
					)
					frappe.set_user(fixture_user)  # nosemgrep: frappe-setuser -- isolated fixture
					# Establish an old repeatable-read snapshot deliberately.
					frappe.db.count("Prepaid Credit Transfer")
					barrier.wait(timeout=20)
					for attempt in range(3):
						try:
							if values.get("operation") in (
								"funding",
								"room_receipt",
								"voucher_allocate",
								"voucher_release",
								"voucher_confirm",
							):
								from frappe.handler import execute_cmd
								from werkzeug.test import EnvironBuilder

								command = {
									"funding": "kamra.stay_prepaid.post",
									"room_receipt": "kamra.stay_receipts.post",
									"voucher_allocate": "kamra.stay_vouchers.allocate",
									"voucher_release": "kamra.stay_vouchers.release",
									"voucher_confirm": "kamra.stay_booking.confirm",
								}[values["operation"]]
								frappe.local.request = EnvironBuilder(
									method="POST", path="/api/method/" + command
								).get_request()
								frappe.local.form_dict = frappe._dict(
									{k: v for k, v in values.items() if k != "operation"}
								)
								service_accounts.enforce_scope()
								posted = execute_cmd(command)
								result = {
									"name": posted.get("payment_row")
									or posted.get("transfer")
									or posted.get("reservation")
								}
							elif values.get("operation") == "refund":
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
		base_source = dict(
			property=prop.name,
			stay_order_reference=helds[0]["stay_order_reference"],
			source_kind="settlement",
			source_id=str(uuid.uuid4()),
			amount_minor=10000,
			currency="THB",
			evidence_digest="c" * 64,
			source_occurred_at=datetime.now(timezone.utc).isoformat(),
			receiver="property",
			method="bank_transfer",
			source_status="paid",
		)
		payments_before = frappe.db.count("Folio Payment")
		same_funding = race([{**base_source, "operation": "funding"} for _ in range(2)])
		assert (
			all(row["ok"] for row in same_funding) and same_funding[0]["name"] == same_funding[1]["name"]
		), same_funding
		frappe.db.rollback()
		assert frappe.db.count("Folio Payment") == payments_before + 1
		base_source["source_id"] = str(uuid.uuid4())
		mixed = race(
			[
				{**base_source, "operation": "funding"},
				{**base_source, "operation": "room_receipt", "correlation_key": helds[0]["correlation_key"]},
			]
		)
		assert sum(row["ok"] for row in mixed) == 1, mixed
		frappe.db.rollback()
		assert frappe.db.count("Folio Payment") == payments_before + 2
		assert folio_reconciliation(prop.name)["in_balance"]
		# Use real scoped endpoints for a fully funded voucher hold. Independent
		# connections race release against confirmation; at most one may win.
		start, end = str(add_days(nowdate(), 40)), str(add_days(nowdate(), 42))
		order, redemption, correlation = (str(uuid.uuid4()) for _ in range(3))
		voucher = dispatch(
			"hold",
			dict(
				property=prop.name,
				correlation_key=correlation,
				stay_order_reference=order,
				stay_redemption_reference=redemption,
				room_type=room_type,
				check_in_date=start,
				check_out_date=end,
				guest_name="Synthetic Voucher Race",
				phone="+66810000009",
				expected_amount_minor=amount,
				currency="THB",
			),
		)
		funding = {
			**base_source,
			"stay_order_reference": order,
			"source_id": str(uuid.uuid4()),
			"amount_minor": amount,
		}
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- synthetic voucher visible to independent workers
		assert race([{**funding, "operation": "funding"}])[0]["ok"]
		allocation_id = str(uuid.uuid4())
		request = dict(
			operation="voucher_allocate",
			property=prop.name,
			allocation_id=allocation_id,
			correlation_key=correlation,
			stay_order_reference=order,
			stay_redemption_reference=redemption,
			source_id=funding["source_id"],
			funding_order_reference=order,
			purpose="voucher",
			amount_minor=amount,
			currency="THB",
		)
		duplicate = race([dict(request), dict(request)])
		assert all(row["ok"] for row in duplicate) and duplicate[0]["name"] == duplicate[1]["name"], duplicate
		contested = race(
			[
				dict(operation="voucher_confirm", property=prop.name, correlation_key=correlation),
				dict(
					operation="voucher_release",
					property=prop.name,
					allocation_id=str(uuid.uuid4()),
					original_allocation_id=allocation_id,
					amount_minor=amount,
				),
			]
		)
		assert sum(row["ok"] for row in contested) == 1, contested
		frappe.db.rollback()
		reservation = frappe.get_doc("Reservation", voucher["reservation"])
		assert (reservation.status == "Confirmed" and round(reservation.advance_paid * 100) == amount) or (
			reservation.status == "Held" and reservation.advance_paid == 0
		)
		assert folio_reconciliation(prop.name)["in_balance"]
		frappe.set_user(original_user)  # nosemgrep: frappe-setuser -- restore CI caller
	return {
		"same_key_one_allocation": True,
		"limited_credit_one_winner": True,
		"one_original_collection": True,
		"refund_and_allocation_cannot_overspend": True,
		"prepaid_source_replay_one_collection": True,
		"prepaid_or_room_one_collection": True,
		"voucher_allocation_replay_once": True,
		"voucher_confirm_or_release_one_winner": True,
	}
