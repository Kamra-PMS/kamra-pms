# Stay voucher allocation

This default-off stage binds original prepaid settlements and distinct verified top-up orders to a service-written Stay booking/redemption correlation. It uses the canonical Prepaid Credit Transfer ledger, never a second payment or invoice. The scoped methods are `stay_vouchers.allocate`, `allocation`, and `release`, under the `stay.vouchers` service scope.

Stay must first lock its durable entitlement and validate eligibility, then use the canonical PMS hold. Funding has to be independently verified and posted through `stay_prepaid.post`. Each allocation names opaque UUIDv4 keys, the original sale and redemption, and the exact funding order/source. Voucher credit must use the original sale; top-ups use a distinct order. One top-up order cannot be rebound to another redemption. No voucher code or customer profile is copied into this journal.

Confirmation requires positive original voucher credit and allocations covering the unchanged canonical quote in full. A pending top-up, staff-entered advance, unrelated reservation, or shared room/date attributes cannot substitute. A quote below prepaid value leaves the unapplied amount as remaining voucher credit; room prices stay canonical. Allocation does not consume the Stay entitlement: Stay commits it only after reconciling successful PMS confirmation.

A release appends the inverse canonical transfer. Release all unused allocations before releasing an unconfirmed hold; cancel a confirmed reservation before releasing only credit still unused under PMS cancellation/folio rules. Completed refunds reference the original funding source and cannot spend allocated credit. Exact replays return the original reference, and changed requests fail. A lost acknowledgement must be reconciled using the same allocation ID before any further entitlement action.

Native installed fixtures run only on the disposable opt-in test site and block network, mail and jobs. This stage does not implement the Stay entitlement journal, customer top-up checkout, transaction-fee attribution for top-ups, or tenant activation.


The scoped `stay_vouchers.allocations` GET returns the complete allocation and reversal set for one owned voucher booking, including a verified empty list. Property and service-account scope, opaque sale/redemption correlation and canonical reservation identity remain mandatory. Reconciliation must fail closed if the set is unavailable, incomplete, stale or larger than its bounded limit; a missing individual request is not proof that no funds moved.

Validation of the added read: `bench --site test.localhost run-tests --module kamra.tests.test_stay_voucher_allocation_native --test test_complete_allocation_read_recovers_missing_and_released_acknowledgements` passed (1 test, 5.450s) on the guarded disposable internal-network fixture. It covers empty, posted, reversed and cancelled histories, foreign property and unknown correlation. No real tenant, mail, gateway, OTA or scheduler was used.

The complete-history assertions are integrated into `test_release_replay_then_release_hold_and_completed_refund`. The existing workflow has a fixed 34-test discovery contract; combining related assertions preserves all coverage without changing that workflow. The initial #62 DEV run passed all 35 tests but stopped on that fixed-count check before deployment.
