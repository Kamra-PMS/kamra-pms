# Beds24 explicit daily room allocations

A Beds24 room with quantity 1 cannot safely map an entire PMS Room Type with
40 physical rooms. Legacy mode still rejects that mismatch. Explicit Daily
Rooms is an opt-in contract that selects the exact physical rooms used by
both outbound availability and inbound booking assignment.

## Configuration after an independently approved release

1. Keep the connection inactive, booking import off and inventory publishing
   unverified. Resolve all pending, retry, failed or uncertain work.
2. Explicitly classify the intended physical Rooms as `Daily` in room master
   data. `Unspecified` and `Monthly` cannot be allocated.
3. Save the required Room Type / external Room ID mappings. Rate aliases for
   one local type share one external room and one physical pool.
4. In the existing connection actions, load the daily room allocation editor,
   choose `Explicit Daily Rooms`, select exact rooms and save. Saving makes no
   provider call and does not enable synchronization.
5. Run the existing read-only preflight. Remote quantity must exactly equal
   selected membership; property, capacity, currency, confirmed time zone and
   daily-price occupancy guards still apply.

Every selected type must have a mapping. Unallocated mappings may remain as
dormant master data and are excluded from both directions in explicit mode.
Rooms cannot belong to two independent explicit connections. Existing
connections default to `Legacy Room Type`; no room classification or allocation
is inferred from a prefix, floor, price or a migration.

## Inventory and lifecycle

Static selected capacity is independent of dated bookings, Out of Order and
Room Blocks. Date availability subtracts these using the existing complete
occupancy snapshot. Apartment and pending-handover blocks are retained. New
leases cannot enter an allocated daily room.

Inbound intake chooses one exact member free for the whole stay while holding
the common Property inventory lock. It saves through the normal Reservation
controller with immutable connection/type provenance. A full pool follows the
existing Requested/review path; it never spills into unselected or monthly
rooms. Replay, amendment and cancellation use the existing canonical intake.
A manual move cannot clear provenance or move a live allocated stay outside
its pool.

Unassigned same-type reservations reduce capacity conservatively. The first
version refuses villa competition, active composite/whole-property units,
confirmed group blocks and overbooking in explicit mode. Individual units must
have exactly one matching physical Room.

Property locks precede ORM document locks for the affected inventory writers,
including before the first opt-in. Existing inventory calculations remain
unchanged. Raw SQL and other non-cooperative writers are outside this proof.

Membership/mapping edits and deletion are frozen while active, with unresolved
work, booking history or published calendar history. There is no remote
retirement/zero-and-restore workflow in this change, so published allocations
must be retained. Disabling a connection is not evidence that old published
calendar values have been retired.

## Validation and remaining release gates

Offline synthetic commands:

```sh
python -B kamra/tests/test_beds24_adapter.py
python -B kamra/tests/test_beds24_daily_pool.py
python -B kamra/tests/test_beds24_pool_lifecycle.py
python -B kamra/tests/run_beds24_regressions.py
python -B kamra/tests/test_beds24_transaction_retry.py
python -B -m unittest kamra.tests.test_channel_room_pool -v
python -B -m unittest kamra.tests.test_channel_room_pool_config -v
```

These use synthetic transport or database boundaries. They do not establish
native MariaDB concurrency or provider calendar semantics. The composed ingress
tests exercise the actual Beds24 and generic channel lifecycle together, with
synthetic repository/occupancy boundaries.

Thirteen native ORM integration cases are provided and require an isolated test site:

```sh
KAMRA_RUN_ROOM_POOL_INTEGRATION=1 bench --site test.localhost run-tests \
  --module kamra.tests.test_channel_room_pool_integration
```

Its site/environment gates fail closed. Run that fixture and the existing eval
harness after schema synchronization on an isolated bench. Prove two
independent database transactions competing for the final member, including
manual bookings, block/lease writers and configuration changes, before rollout.

The existing `beds24_inventory_verified` gate remains OFF by default and still
blocks availability writes. Allocation/parity preflight, rate readback and
effective availability/booking lifecycle are separate acceptance results.
Before enabling it, compare the same dates in the isolated provider calendar:
free 1, assigned/held 0 with other unselected rooms free, repeated import still
one reservation, cancellation free 1. Prove that provider booking subtraction
does not subtract the same stay twice.

This change does not add a one-booking pull or one-date/type push-and-restore
UI. Existing Full Sync still spans its normal horizon. Do not use broad or
persistent synchronization as a substitute for bounded provider acceptance.
No deployed configuration, inventory, bookings, payments or provider settings
are changed by this PR.

The CI-only two-transaction checker creates a separately named disposable site. It refuses shared or hotel sites and requires CI, an exact site environment binding and allow_tests before writes. It observes two distinct MariaDB connections contending on the actual production Property lock under repeatable-read snapshots, then verifies one confirmed selected room, a requested loser, no spill, replay and cancellation. The proof uses the real process_inbox pipeline with a local GET-only canonical client, persisted inbox/state rows and fresh worker transactions for Retry. Snapshot isolation must stay ON. At least one actual MariaDB transaction abort and a matching committed Retry are required; a zero-abort race cannot establish Retry recovery. The only positive native marker is POOL_CONCURRENCY_PASS; offline guard tests are a separate result.

A remote Beds24 Property ID is exclusive whenever any binding opts into Explicit Daily Rooms. Other bindings count even while inactive and across local properties/companies; numeric whitespace and leading-zero aliases are checked. All-Legacy connections retain their prior behavior. Duplicate binding checks run before configuration saves, outbound claims/calendar POSTs and inbound reservation mutation. A conflict or metadata-lock error fails closed; it never authorizes a second writer. The server derives an indexed SHA-256 target identity from the canonical numeric external Property ID. The post-schema migration backfills only that metadata, without changing credentials, sync flags, physical inventory or modified timestamps. Runtime checks require the expected index and use an exact forced-index equality lookup; missing or stale metadata refuses admission rather than scanning and locking unrelated connections.

Recognized Frappe-wrapped MariaDB whole-transaction aborts (1020 or 1213) leave no usable savepoint. Intake now performs a full rollback, reacquires current Property/Connection/Inbox locks, rechecks the saved scope and wake-up generation, and records the normal durable Retry metadata. It does not refetch a provider or reapply a reservation in that recovery transaction. A competing job's completed Applied/NeedsReview outcome is preserved even if the connection was later disabled or a newer wake-up completed. Unknown database errors still propagate. Retry limits and later fresh-job admission retain their existing review behavior.
