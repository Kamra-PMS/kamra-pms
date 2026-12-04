# Internal cancellation of open Counter supplies

A standalone Stay add-on must not invent a room reservation or duplicate a collection. Before connecting that flow, this compatible canonical stage adds internal cancel_counter_bill and refund_counter_payment helpers for an open uninvoiced Counter folio. Neither helper is whitelisted. A calling connector must independently prove the property/service-account sale and completed external refund; these helpers record accounting only.

Cancellation preserves the original supply, source tax snapshot and receipts, and appends one exact canonical void through folio.void_charge. Identical cancellation evidence replays that reversal. Refunds use the existing refund_folio_payment writer, link to an original positive receipt and retain the same currency/mode. A refund key compares amount, receipt and reason on replay. Multiple completed partial refunds cannot exceed that receipt or the cancelled folio credit.

The existing Counter validation still rejects direct resource mutations, unscoped voids/refunds, overwritten source rows and overcollection. Only the internal cancellation/refund context admits a new signed inverse. Each operation verifies the canonical ledger leg and rolls back folio/cashier/ledger changes if it is missing. Database conflicts propagate for a whole-request retry using unchanged evidence; they are not converted to a successful result.

Issued invoices, credit notes, invoice cancellation and interim settlement retain existing Finance-review restrictions. No existing invoice is edited. No tenant configuration, gateway, mail, scheduler or workflow is activated. This stage alone does not expose a Stay charge endpoint or change checkout.

Installed validation covers the existing Counter regressions plus cancellation, split completed refunds, replay, amount/key mismatch, role/resource isolation, issued invoices and missing ledger rollback. The separate disposable-site harness uses independent database connections and deliberately stale snapshots for same cancellation, same refund, competing refunds and cancellation versus a later receipt.
