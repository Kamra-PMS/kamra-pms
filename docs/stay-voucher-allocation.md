# Stay voucher allocation

This default-off stage binds original prepaid settlements and distinct verified top-up orders to a service-written Stay booking/redemption correlation. It uses the canonical Prepaid Credit Transfer ledger, never a second payment or invoice. The scoped methods are `stay_vouchers.allocate`, `allocation`, and `release`, under the `stay.vouchers` service scope.

Stay must first lock its durable entitlement and validate eligibility, then use the canonical PMS hold. Funding has to be independently verified and posted through `stay_prepaid.post`. Each allocation names opaque UUIDv4 keys, the original sale and redemption, and the exact funding order/source. Voucher credit must use the original sale; top-ups use a distinct order. One top-up order cannot be rebound to another redemption. No voucher code or customer profile is copied into this journal.

Confirmation requires positive original voucher credit and allocations covering the unchanged canonical quote in full. A pending top-up, staff-entered advance, unrelated reservation, or shared room/date attributes cannot substitute. A quote below prepaid value leaves the unapplied amount as remaining voucher credit; room prices stay canonical. Allocation does not consume the Stay entitlement: Stay commits it only after reconciling successful PMS confirmation.

A release appends the inverse canonical transfer. Release all unused allocations before releasing an unconfirmed hold; cancel a confirmed reservation before releasing only credit still unused under PMS cancellation/folio rules. Completed refunds reference the original funding source and cannot spend allocated credit. Exact replays return the original reference, and changed requests fail. A lost acknowledgement must be reconciled using the same allocation ID before any further entitlement action.

Native installed fixtures run only on the disposable opt-in test site and block network, mail and jobs. This stage does not implement the Stay entitlement journal, customer top-up checkout, transaction-fee attribution for top-ups, or tenant activation.
