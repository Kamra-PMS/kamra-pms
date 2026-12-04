# Prepaid folio credit foundation

This internal, default-off service transfers an existing canonical bank advance from a standalone Account folio to a pre-arrival Guest folio. It is not a public API and does not activate voucher fulfillment. A caller must bind verified source settlement, Stay sale, entitlement and the independently correlated reservation before calling it.

`prepaid_folio_credit_enabled` is off unless explicitly enabled. No tenant setting is changed by this patch. Only THB property bank advances are supported. Original collection/refunds remain canonical Folio Payment rows. Allocation/release writes two legs to the existing Folio Ledger Entry writer and an immutable reference document, without another payment, cashier collection, charge or invoice.

`payments_total` remains the settled amount shown on the folio, including net prepaid credit; `prepaid_credit_total` identifies the transferred portion. The source reduces by the same amount the guest folio receives, so property totals and ledger reconciliation do not double count funds. Cash collection reports continue to read actual payment rows. Releases append references; prior records and closed invoices are not rewritten. Refunds of the source are limited to its unallocated funds and release its Deposit liability.

Operations lock the property and both folios; repeat keys return the original allocation and changed requests fail. At check-in the existing advance transfer service moves the applied liability from Deposit to Guest without recording money again. No guest identity is copied into this reference.

Installed synthetic tests cover partial allocation, duplicate keys, changed requests, original-source partial refunds, release limits, wrong property/currency, disabled configuration, immutable sources, issued folios, atomic ledger failure and reconciliation. A separate disposable site races real independent database transactions from deliberately stale snapshots to prove no duplicate allocation or overspend.

## Voucher policy recorded for the next integration stage

The user selected verified top-up before confirmation whenever the canonical eligible PMS quote exceeds the prepaid voucher allocation. A voucher's sale must not hold inventory. Entitlement is consumed only after the correlated PMS reservation is confirmed; failure recovery must retain or release the allocation and claim explicitly. Separately sold Stay add-on catalog prices are base amounts: PMS adds its configured tax. No fallback repricing or invented tax rate is permitted.

The Stay claim journal, independent funding proof wrapper, top-up workflow, scoped allocation endpoint, and entitlement commit/release are still required before voucher fulfillment may be enabled.
