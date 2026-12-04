# Stay verified receipts on canonical folios

The optional `stay.receipts` service-account scope exposes only `kamra.stay_receipts.post` and `receipt`. The site connector and `stay_connector_receipts_enabled` must be explicitly enabled. No migration, UI or default enables them.

This stage supports verified property-received THB bank transfers and their completed refunds for an existing service-correlated Stay room sale. Stay must derive the source ID, timestamp, amount and evidence digest from its existing verified payment/refund records. Pending records, gateway snapshots, Stay-as-merchant receipts, unrelated bookings and cross-property evidence are refused. This endpoint records existing money movement; it never requests a capture, bank transfer, refund or invoice.

An immutable Stay Receipt binds a source event to one canonical Folio Payment and ledger entry. The source key is stable across transport retries and distinct installments have distinct keys. Changed requests with the same source fail. The original service-written booking correlation and same-account ownership are rechecked. The canonical advance writer posts money without automatically confirming; the separate booking confirmation endpoint applies PMS payment and inventory policy. Canonical refund limits, cancellation fees and closed invoice guards apply. A closed-folio refund remains pending for the existing credit-note workflow, and never changes an issued bill.

Canonical payment or evidence failure rolls back the whole transaction. No successful receipt is returned without its ledger entry. This change adds no alternate invoice, guest catalog or fee policy. Financial synchronization from the Stay producer and its pending/retry UI is a dependent stage. Do not activate this stage on populated tenants.

CI dispatches installed endpoints on an explicitly disposable site with outbound HTTP, mail and queued jobs blocked. It covers installments/replay, explicit confirmation, partial refunds, cancellation fees, closed bills, forged identity, property/scope rejection and rollback after missing ledger/evidence. These fixtures are not a tenant smoke.
