"""CI-only two-transaction proof on one fresh, disposable MariaDB site.

Runner (after installing Kamra on the exact new site):
  CI=true KAMRA_POOL_CONCURRENCY_SITE=test_pool_concurrency.test \
    bench --site test_pool_concurrency.test execute \
    kamra.scripts.channel_pool_concurrency_check.run

This intentionally commits synthetic fixtures so independent connections can
see them. It never targets test.localhost or a hotel site. CI owns disposal of
the entire dedicated site. No provider, HTTP, mail or background job is allowed.
"""

from contextlib import ExitStack
from copy import deepcopy
import json
import os
from queue import Queue
from threading import Barrier, Event, Lock, Thread
import time
import traceback
from unittest.mock import patch


SITE = "test_pool_concurrency.test"


def _require_environment():
	if os.environ.get("CI") != "true" or os.environ.get("KAMRA_POOL_CONCURRENCY_SITE") != SITE:
		raise RuntimeError("Concurrency proof requires CI=true and the exact dedicated test_pool_concurrency.test site.")


def _require_current_site(frappe):
	_require_environment()
	if str(getattr(frappe.local, "site", "") or "") != SITE:
		raise RuntimeError("Concurrency proof refuses every site except test_pool_concurrency.test.")
	if frappe.conf.get("allow_tests") not in (True, 1, "1"):
		raise RuntimeError("Concurrency proof requires allow_tests on its dedicated CI site.")


def _wait(event, label):
	if not event.wait(25):
		raise AssertionError("Timed out waiting for synthetic concurrency phase: " + label)


def _canonical_booking(fixture, label):
	return {"id": fixture["booking_ids"][label], "propertyId": 999999, "roomId": 999901,
		"roomQty": 1, "status": "confirmed", "arrival": fixture["start"], "departure": fixture["end"],
		"numAdult": 2, "numChild": 0, "price": 2000, "channel": "Agoda",
		"firstName": "Synthetic CI", "lastName": "pool contender " + label,
		"modifiedTime": "2026-11-01T00:00:00Z"}


def _readonly_client(fixture, calls, calls_lock):
	"""Only the local canonical-read boundary is replaced, never allocation."""
	class LocalCanonicalClient:
		def __init__(self, conn, *, background=False):
			assert background is True and conn.name == fixture["connection"]
			assert conn.property == fixture["property"] and str(conn.external_property_id) == "999999"

		def get_bookings(self, params):
			from kamra.beds24_bookings import STATUSES
			ids = params.get("id")
			assert isinstance(ids, list) and len(ids) == 1 and ids[0] in fixture["payloads"], params
			assert params == {"propertyId": [999999], "id": ids, "status": list(STATUSES),
				"includeGuests": False, "includeInvoiceItems": False, "includeInfoItems": False,
				"includeBookingGroup": True}, params
			with calls_lock:
				calls.append({"booking_id": ids[0], "operation": "GET /bookings"})
				return {"data": [deepcopy(fixture["payloads"][ids[0]])]}

		def __getattr__(self, name):
			raise AssertionError("CI pool proof forbids every provider operation except canonical GET /bookings: " + name)

	return LocalCanonicalClient


def _seed(frappe):
	_require_current_site(frappe)
	# A correctly named but reused site is also refused before fixture writes.
	for doctype in ("Property", "PMS Company", "Reservation", "Channel Manager Connection"):
		if frappe.db.count(doctype):
			raise RuntimeError("Concurrency proof requires an empty dedicated site; found existing " + doctype)
	from frappe.utils import add_days, nowdate
	code = "TEST-POOL-RACE-" + frappe.generate_hash(length=8).upper()
	company = frappe.get_doc({"doctype": "PMS Company", "company_code": code,
		"company_name": "Synthetic CI concurrency " + code}).insert()
	prop = frappe.get_doc({"doctype": "Property", "property_name": code, "company": company.name,
		"country": "Thailand", "currency": "THB", "booking_engine_enabled": 0,
		"auto_send_checkin_links": 0, "security_deposit_amount": 0, "overbooking_pct": 0}).insert()
	rt = frappe.get_doc({"doctype": "Room Type", "property": prop.name, "room_type_code": "RACE",
		"room_type_name": "Synthetic pool race", "room_category": "Private", "base_price": 1000,
		"adults_capacity": 2, "overbooking_pct": 0}).insert()
	rooms = [frappe.get_doc({"doctype": "Room", "property": prop.name, "room_type": rt.name,
		"room_number": number, "rental_mode": "Daily", "housekeeping_status": "Clean"}).insert()
		for number in ("SELECTED", "UNMAPPED")]
	conn = frappe.get_doc({"doctype": "Channel Manager Connection", "provider": "Beds24",
		"property": prop.name, "company": company.name, "external_property_id": "999999",
		"active": 0, "beds24_inbound_enabled": 0, "beds24_inventory_verified": 0}).insert()
	frappe.get_doc({"doctype": "Channel Room Mapping", "connection": conn.name,
		"room_type": rt.name, "external_room_id": "999901"}).insert()
	conn.inventory_scope = "Explicit Daily Rooms"
	conn.set("daily_room_allocations", [{"room_type": rt.name, "room": rooms[0].name}])
	conn.save()
	# These flags authorize only the dedicated site's real intake processor.
	# No token/secret is created or read. The local Client below has no HTTP.
	conn.beds24_currency = "THB"
	conn.beds24_timezone = "Asia/Bangkok"
	conn.active = 1
	conn.beds24_inbound_enabled = 1
	conn.save()
	from kamra import beds24_bookings as bookings
	fixture = {"code": code, "property": prop.name, "room_type": rt.name, "connection": conn.name,
		"selected": rooms[0].name, "unselected": rooms[1].name,
		"start": str(add_days(nowdate(), 30)), "end": str(add_days(nowdate(), 32)),
		"booking_ids": {"A": 700001, "B": 700002}, "inboxes": {}}
	# Durable synthetic wake-up rows are seeded without running the scheduler
	# or enqueueing jobs. Every admission/retry/replay/cancel uses process_inbox.
	for label, booking_id in fixture["booking_ids"].items():
		name = bookings._key(conn.name, booking_id)
		frappe.get_doc({"doctype": bookings.INBOX, "external_key": name,
			"connection": conn.name, "property": prop.name, "booking_id": str(booking_id),
			"generation": 1, "source": "Polling", "status": "Pending", "attempts": 0,
			"queued_at": bookings._stamp(bookings._utcnow())}).insert(ignore_permissions=True)
		fixture["inboxes"][label] = name
	fixture["payloads"] = {fixture["booking_ids"][label]: _canonical_booking(fixture, label) for label in ("A", "B")}
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- exact fresh CI-only site; worker transactions must see committed synthetic fixtures
	return fixture


def _property_lock_observer(original_get_value, property, label, winner_holds,
		contender_attempt, observed_wait, abort):
	"""Observe a real get_value lock without changing its calling convention."""
	state = {"first_seen": False}

	def observe(*args, **kwargs):
		doctype = args[0] if args else kwargs.get("doctype")
		filters = args[1] if len(args) > 1 else kwargs.get("filters", kwargs.get("name"))
		matches = filters == property or (isinstance(filters, dict)
			and set(filters) == {"name"} and filters["name"] == property)
		if not state["first_seen"] and doctype == "Property" and matches and kwargs.get("for_update"):
			state["first_seen"] = True
			if label == "A":
				value = original_get_value(*args, **kwargs)
				winner_holds.set()
				_wait(observed_wait, "contender observed in the production Property lock query")
				if abort.is_set():
					raise AssertionError("The synthetic race was aborted")
				return value
			_wait(winner_holds, "winner owns production Property lock")
			contender_attempt.set()
			value = original_get_value(*args, **kwargs)
			if abort.is_set():
				raise AssertionError("The synthetic race was aborted")
			return value
		return original_get_value(*args, **kwargs)

	return observe, state


def _worker(label, fixture, sites_path, ready, winner_holds, contender_attempt,
		observed_wait, abort, identities, identities_lock, results):
	frappe = None
	outcome = None
	history, sql_errors = [], []
	try:
		_require_environment()  # before init/connect and every possible fixture write
		import frappe as framework
		frappe = framework
		frappe.init(site=SITE, sites_path=sites_path, force=True)
		_require_current_site(frappe)
		frappe.connect()
		frappe.local.lang = "en"
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- independent transaction on the exact disposable CI site
		# Establish both old snapshots before the race. Admission must use
		# current FOR UPDATE reads after the common Property lock, not these.
		frappe.db.rollback()
		frappe.db.sql("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
		frappe.db.sql("SET SESSION innodb_lock_wait_timeout=20")
		frappe.db.begin()
		connection_id, isolation, snapshot_isolation = frappe.db.sql(
			"SELECT CONNECTION_ID(), @@tx_isolation, @@innodb_snapshot_isolation")[0]
		before = int(frappe.db.sql("SELECT COUNT(*) FROM `tabReservation` WHERE property=%s",
			(fixture["property"],))[0][0])
		with identities_lock:
			identities[label] = {"connection_id": int(connection_id), "isolation": str(isolation),
				"snapshot_isolation": bool(snapshot_isolation), "before": before}
		ready.wait(timeout=25)  # before ANY canonical helper can take a Property lock
		from kamra import beds24_bookings as bookings
		# Patch this worker's concrete database instance, not frappe.db's
		# context-local proxy. The lock itself is the production helper's call;
		# the fixture never pre-locks the row and cannot hide a missing guard.
		db = frappe.local.db
		original_get_value = db.get_value
		original_sql = db.sql
		observe_first_lock, lock_state = _property_lock_observer(original_get_value, fixture["property"],
			label, winner_holds, contender_attempt, observed_wait, abort)

		def observed_sql(*args, **kwargs):
			try:
				return original_sql(*args, **kwargs)
			except Exception as exc:
				# Capture the real framework/driver traceback without changing it,
				# manufacturing an exception or exposing query parameters/secrets.
				sql_errors.append({"type": type(exc).__name__, "known_transaction_abort":
					bookings._inventory_transaction_abort(exc), "traceback": traceback.format_exc(),
					"caller_stack": "".join(traceback.format_stack())})
				raise

		with patch.object(db, "get_value", side_effect=observe_first_lock), \
				patch.object(db, "sql", side_effect=observed_sql):
			for attempt in range(1, 5):
				# A retry is a new worker transaction after the actual production
				# Retry metadata has committed. Never manually construct Requested.
				if attempt > 1:
					frappe.db.rollback()
					frappe.db.begin()
				out = bookings.process_inbox(fixture["inboxes"][label])
				assert lock_state["first_seen"], "Production process returned without locking its Property"
				inbox = frappe.get_doc(bookings.INBOX, fixture["inboxes"][label], for_update=True)
				history.append({"job": attempt, "returned": dict(out), "persisted_status": inbox.status,
					"persisted_detail": inbox.detail, "persisted_attempts": int(inbox.attempts or 0)})
				assert inbox.status == out["status"] and inbox.detail == out["detail"], history
				_require_current_site(frappe)
				assert not abort.is_set(), "The synthetic race was aborted before commit"
				if out["status"] == "Retry":
					assert out["detail"] == "inventory_transaction_conflict", history
					assert any(error["known_transaction_abort"] for error in sql_errors), sql_errors
					assert inbox.next_attempt_at and int(inbox.attempts or 0) == attempt, history
					frappe.db.commit()  # nosemgrep: frappe-manual-commit -- commit the real dedicated-site Retry metadata before a fresh job transaction
					continue
				assert out["status"] in ("Applied", "NeedsReview"), out
				state = frappe.get_doc(bookings.STATE, fixture["inboxes"][label], for_update=True)
				doc = frappe.get_doc("Reservation", state.reservation, for_update=True)
				assert doc.status in ("Confirmed", "Requested"), (out, doc.status)
				assert bool(state.review_required) == (doc.status == "Requested")
				assert out["status"] == ("NeedsReview" if doc.status == "Requested" else "Applied")
				if doc.status == "Requested":
					assert out["detail"] == "inventory_review", out
				frappe.db.commit()  # nosemgrep: frappe-manual-commit -- exact disposable CI site; publish the real processor's atomic reservation + state outcome
				outcome = {"label": label, "reservation": doc.name, "status": doc.status, "room": doc.room,
					"jobs": attempt, "retry_count": attempt - 1, "inbox_history": history, "sql_errors": sql_errors}
				break
			else:
				raise AssertionError("Real process_inbox did not converge within four fresh job transactions")
	except BaseException as exc:
		if frappe is not None:
			try:
				frappe.db.rollback()
			except Exception:
				pass
		outcome = {"label": label, "error": type(exc).__name__ + ": " + str(exc),
			"traceback": traceback.format_exc(), "inbox_history": history, "sql_errors": sql_errors}
	finally:
		if frappe is not None:
			try:
				frappe.destroy()
			except BaseException as exc:
				outcome = {"label": label, "error": "Worker cleanup failed: " + type(exc).__name__ + ": " + str(exc)}
		results.put(outcome or {"label": label, "error": "Worker did not produce a transaction outcome"})


def _observe_real_lock_wait(frappe, contender_id, winner_holds):
	deadline = time.monotonic() + 20
	while time.monotonic() < deadline:
		# A normal MariaDB user can see its own connections. Both worker
		# connections use this dedicated site's database user; no PROCESS
		# grant, other database credentials or hotel query text is required.
		for row in frappe.db.sql("SHOW FULL PROCESSLIST", as_dict=True):
			if int(row.get("Id") or 0) != contender_id:
				continue
			query = str(row.get("Info") or "").upper()
			if winner_holds.is_set() and "TABPROPERTY" in query and "FOR UPDATE" in query:
				return
		time.sleep(0.02)
	raise AssertionError("The second database connection was not observed waiting on the held Property lock.")


def run():
	_require_environment()  # no Frappe import/init/connection/write before the environment gate
	import frappe
	_require_current_site(frappe)
	if not getattr(frappe.local, "sites_path", None):
		raise RuntimeError("The initialized disposable site's sites_path is required.")
	sites_path = os.path.abspath(frappe.local.sites_path)
	previous_user = frappe.session.user
	ready, winner_holds, contender_attempt, observed_wait, abort = Barrier(2), Event(), Event(), Event(), Event()
	identities, identities_lock, results = {}, Lock(), Queue()
	threads, outcomes, client_reads, fixture = [], [], [], None
	client_reads_lock = Lock()
	with ExitStack() as stack:
		http = stack.enter_context(patch("requests.sessions.Session.request", side_effect=AssertionError("CI pool proof forbids HTTP")))
		client = stack.enter_context(patch("kamra.channels.beds24.Client", side_effect=AssertionError("CI pool proof forbids provider clients")))
		mail = stack.enter_context(patch.object(frappe, "sendmail", side_effect=AssertionError("CI pool proof forbids mail")))
		enqueue = stack.enter_context(patch.object(frappe, "enqueue", side_effect=AssertionError("CI pool proof forbids background jobs")))
		stack.enter_context(patch("kamra.channel_manager.enqueue_property_push", return_value=None))
		ari_changes = stack.enter_context(patch("kamra.channel_ari.enqueue_ari_change", return_value=[]))
		stack.enter_context(patch("kamra.whatsapp.has_connection", return_value=False))
		realtime = stack.enter_context(patch.object(frappe, "publish_realtime", return_value=None))
		try:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- exact empty disposable CI site, never a hotel or shared test site
			frappe.local.lang = "en"
			fixture = _seed(frappe)
			# Seed/configuration may not construct a provider client. Only now
			# replace it with the narrow local canonical GET fixture boundary.
			client.side_effect = _readonly_client(fixture, client_reads, client_reads_lock)
			for label in ("A", "B"):
				thread = Thread(target=_worker, args=(label, fixture, sites_path, ready, winner_holds,
					contender_attempt, observed_wait, abort, identities, identities_lock, results), name="ci-pool-" + label)
				threads.append(thread)
				thread.start()
			_wait(winner_holds, "first worker holds the Property lock")
			_wait(contender_attempt, "second worker attempts the same Property lock")
			with identities_lock:
				assert set(identities) == {"A", "B"}, "Both independent transactions must be initialized"
				assert identities["A"]["connection_id"] != identities["B"]["connection_id"], "Workers reused one database connection"
				assert all(v["before"] == 0 and v["isolation"] == "REPEATABLE-READ" for v in identities.values()), identities
				assert all(v["snapshot_isolation"] for v in identities.values()), "This native abort regression requires snapshot isolation ON; never change the server setting to make it pass"
				contender_id = identities["B"]["connection_id"]
			_observe_real_lock_wait(frappe, contender_id, winner_holds)
			observed_wait.set()
			for thread in threads:
				thread.join(timeout=35)
			assert not any(thread.is_alive() for thread in threads), "A database contender did not finish"
			outcomes = [results.get(timeout=1), results.get(timeout=1)]
			assert not any("error" in row for row in outcomes), outcomes
			frappe.db.rollback()  # discard any parent read snapshot before checking the two committed transactions
			rows = frappe.db.sql("""SELECT name, status, room, channel_allocation_connection,
				channel_allocation_room_type FROM `tabReservation` WHERE property=%s ORDER BY name FOR UPDATE""",
				(fixture["property"],), as_dict=True)
			assert len(rows) == 2, rows
			confirmed = [row for row in rows if row.status == "Confirmed"]
			requested = [row for row in rows if row.status == "Requested"]
			assert len(confirmed) == len(requested) == 1, rows
			assert confirmed[0].room == fixture["selected"] and not requested[0].room, rows
			assert all(row.channel_allocation_connection == fixture["connection"]
				and row.channel_allocation_room_type == fixture["room_type"] for row in rows), rows
			from kamra.api import _available_rooms_raw
			from kamra.channel_room_pool import daily_members, pool_availability
			from kamra import beds24_bookings as bookings
			assert fixture["unselected"] in {row["name"] for row in _available_rooms_raw(
				fixture["property"], fixture["room_type"], fixture["start"], fixture["end"])}, "The unselected physical room must remain free"
			assert len(daily_members(fixture["connection"], fixture["room_type"])) == 1
			assert pool_availability(fixture["connection"], fixture["room_type"], fixture["start"]) == 0
			winner = next(row for row in outcomes if row["reservation"] == confirmed[0].name)
			winner_inbox = fixture["inboxes"][winner["label"]]
			# End verification's transaction; replay is another real worker job.
			frappe.db.rollback()
			replay = bookings.process_inbox(winner_inbox)
			assert replay == {"status": "Applied", "detail": "duplicate_ignored"}, replay
			assert frappe.db.get_value(bookings.STATE, winner_inbox, "reservation", for_update=True) == confirmed[0].name
			assert frappe.db.count("Reservation", {"property": fixture["property"]}) == 2
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- exact dedicated CI site; finish the actual duplicate delivery before cancellation
			# Change only the local read-only client's synthetic next revision.
			# process_inbox itself performs the canonical cancellation and state.
			with client_reads_lock:
				payload = fixture["payloads"][fixture["booking_ids"][winner["label"]]]
				payload.update(status="cancelled", modifiedTime="2026-11-01T00:01:00Z")
			cancel = bookings.process_inbox(winner_inbox)
			assert cancel == {"status": "Applied", "detail": "cancelled"}, cancel
			_require_current_site(frappe)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- dedicated CI proof only; verify committed replay/cancellation and restored pool capacity
			assert pool_availability(fixture["connection"], fixture["room_type"], fixture["start"]) == 1
			assert frappe.db.get_value("Reservation", confirmed[0].name, "status", for_update=True) == "Cancelled"
			assert frappe.db.count("Channel ARI Outbox", {"property": fixture["property"]}) == 0
			for transport in (http, mail, enqueue):
				transport.assert_not_called()
			assert client.call_count == len(client_reads) == sum(row["jobs"] for row in outcomes) + 2
			assert all(error["known_transaction_abort"] for row in outcomes for error in row["sql_errors"]), outcomes
			retry_count = sum(row["retry_count"] for row in outcomes)
			observed_aborts = sum(len(row["sql_errors"]) for row in outcomes)
			assert retry_count == observed_aborts, outcomes
			assert retry_count >= 1, "No real transaction abort/Retry was observed; concurrency alone does not prove native Retry recovery"
			proof = {"confirmed": 1, "requested": 1, "selected": 1, "unselected_free": 1,
				"distinct_connections": 2, "lock_contention": "observed", "initial_snapshots": [0, 0],
				"isolation": "REPEATABLE-READ", "no_spill": True, "replay": "stable", "cancellation": "restored",
				"snapshot_isolation": {label: row["snapshot_isolation"] for label, row in identities.items()},
				"processor": "kamra.beds24_bookings.process_inbox", "actual_retry_count": retry_count,
				"actual_transaction_aborts": observed_aborts, "canonical_local_reads": len(client_reads),
				"realtime_intercepted": realtime.call_count, "http_mail_enqueue_calls": 0,
				"outbound_change_requests_intercepted": ari_changes.call_count,
				"frappe_version": getattr(frappe, "__version__", "unknown"),
				"database_version": str(frappe.db.sql("SELECT VERSION()")[0][0])}
			print("POOL_CONCURRENCY_TRANSACTIONS " + json.dumps(outcomes, sort_keys=True))
			print("POOL_CONCURRENCY_PASS " + json.dumps(proof, sort_keys=True))
			return proof
		except BaseException:
			print("POOL_CONCURRENCY_FAILURE " + json.dumps({"identities": identities, "outcomes": outcomes,
				"canonical_local_reads": len(client_reads), "traceback": traceback.format_exc()}, sort_keys=True))
			raise
		finally:
			abort.set()
			ready.abort()
			winner_holds.set()
			contender_attempt.set()
			observed_wait.set()
			for thread in threads:
				thread.join(timeout=25)
			frappe.set_user(previous_user)  # nosemgrep: frappe-setuser -- restore the disposable CI command's context
