# Stay order credit

A mixed Stay order (room plus add-ons) is collected once by the property. This default-off stage moves the verified room share of that single collection onto the owned room hold, so the canonical Guest folio and `advance_paid` reflect it. It never creates a second collection, a placeholder booking, an invoice or a copied guest record. Standalone add-ons without a room keep using the Counter supplies in [`stay_service_charges`](stay-service-charges.md).

## Scope and flags

The methods live in `kamra.stay_order_credit` and are opened by the existing `stay.receipts` service-account scope: `allocate` (POST), `release` (POST) and `allocations` (GET). Reusing the receipts scope is a reversible decision; a dedicated scope can replace it without changing the journal. Writes also require `stay_connector_receipts_enabled`, `stay_connector_prepaid_enabled` and `prepaid_folio_credit_enabled`; reads stay available for reconciliation when writes are off. Migration enables none of them.

## Allocate

`allocate(property, allocation_id, correlation_key, stay_order_reference, source_id, amount_minor, currency)` requires, under the property lock:

- an owned Stay Booking Link that is not a voucher redemption, whose order reference equals `stay_order_reference`;
- a Stay Prepaid Funding settlement, posted through `stay_prepaid.post` by the same account and property, for that same order;
- a Held or Pending Payment reservation whose hold is current and whose `amount_after_tax` still equals the accepted room amount;
- net order credit on the hold plus the new amount not exceeding that room amount.

The add-on share stays on the funding folio for the Counter service charges. The canonical Prepaid Credit Transfer moves funds to the Guest folio, and the immutable Stay Prepaid Allocation records it with purpose `order`. An exact retry returns the original allocation, even after confirmation. A changed request under the same `allocation_id` fails closed.

## Release and history

`release(property, allocation_id, original_allocation_id, amount_minor)` appends the inverse transfer against an original `order` allocation. It applies while the reservation is Held, Pending Payment or Cancelled. Release all order credit before releasing an unconfirmed hold. Cancel a confirmed booking first; the PMS cancellation fee is retained and only unused credit returns. Returned funds stay on the funding folio until the verified refund service records a completed refund.

`allocations(property, correlation_key)` returns the complete bounded allocation and reversal history for the owned room hold, including a verified empty list, with the net allocated amount. A missing individual response is never proof that no funds moved.

## Boundaries with voucher allocation

Voucher scope cannot use this path. `stay_vouchers.allocate` accepts only `voucher` and `top_up`. `stay_vouchers.release` and `stay_vouchers.allocation` refuse `order` allocations. Order credit refuses voucher redemption links. Both services share the append-only Stay Prepaid Allocation journal and allocation-id namespace.

Native installed fixtures (`kamra.tests.test_stay_order_credit_native`) run only on the disposable opt-in test site and block network, mail and jobs. This stage does not implement the Stay checkout coordinator, gateway actions or tenant activation.
