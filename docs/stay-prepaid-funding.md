# Verified Stay prepaid funding

The `stay.prepaid` service scope records an independently verified property bank settlement or completed refund, and reads its receipt. The separate `stay_connector_prepaid_enabled` and `prepaid_folio_credit_enabled` settings are both off by default. Existing credentials receive no new scope automatically.

`POST kamra.stay_prepaid.post` accepts the original opaque Stay order and source UUIDs, positive amount in minor units, THB home currency, evidence digest and completed UTC source timestamp. Receiver must be `property`, method `bank_transfer`, settlement status `paid` or refund status `completed`. Refunds also identify the original settlement source. The caller must independently verify bank evidence before invoking this route; OCR, a pending transfer, gateway snapshot or operator-supplied amount alone is not proof.

A settlement records one canonical Advance on a standalone Account folio. It creates no guest, room reservation, inventory hold, supply charge or invoice. Each verified installment has its own immutable source receipt; exact retries return that original receipt. Source IDs cannot be reused by the ordinary Stay room receipt writer, and changed requests are rejected. Both writers share the property lock and use current reads at the boundary.

A completed refund returns through the canonical refund writer, limited to funds still unallocated. Allocated or spent funds must first be reconciled through the allocation release path. Direct unbound payment additions to a funded pool are refused; immutable original receipt data is retained. This route does not execute a bank or gateway refund.

`GET kamra.stay_prepaid.funding` returns the original order/source identity, canonical folio/payment reference, amount, currency and synchronization result. It returns no guest data or credentials. A connection/account change must be reconciled against the original durable Stay destination mapping before retrying.

This stage depends on the canonical prepaid transfer foundation. It does not enable voucher redemption: the scoped reservation allocation/top-up proof, durable Stay claim journal, confirmation and entitlement commit are follow-on work. No live tenant configuration is changed.
