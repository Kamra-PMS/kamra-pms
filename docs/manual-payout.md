# Manual payout records

The Payables screen contains a Manual payouts tab. It records an external payment only. It cannot initiate transfers, connect to a bank or payment gateway, or post to a folio, deposit, cash drawer, ledger or ERPNext. Vendor Bill and its existing payment child table store the request, approval and recorded installments; no parallel ledger is created.

1. Create a request with recipient type/name, reason, expense category, amount, currency and supporting document reference.
2. A different authorized user approves the request. The requester cannot approve their own request, including administrators.
3. Accounting pays outside the PMS, then records each payment's actual date, amount, method, transaction reference and private image evidence. The action records a completed external payment; it does not send money.
4. The tab shows Awaiting Approval, Approved, Part Paid, Paid and Cancelled, with actors and timestamps in the audit history. Recorded installments are append-only. A request with any payment cannot be cancelled.

Use the existing Vendor Bill permission types: `enter_bills`, `approve_bills`, `pay_bills` and `view_payables`. Every user must have an explicit Frappe User Permission for the selected Property, even if the installation's optional global strict-property setting is off. Explicit PMS Company restrictions are also honored. The manual payout endpoints do not add a site-wide administrator bypass. The server rechecks permissions on every request and evidence read. UI visibility is only a convenience. Hotel Admin and Finance roles can approve financial requests within their authorized Property, subject to the existing financial action permissions. The default Vendor Bill Finance permission now includes `approve_bills`. Front/Office-only users cannot approve or record financial payouts, even if they have work-order permissions. Office/Front Desk permission to approve or assign technician/housekeeper work orders grants no financial approval permission. Every approval and payment also requires a finance-capable role; there are no invented approval limits or emergency bypasses.

Guest refunds require a same-property source record and an explicit reference-only acknowledgement. The user must reconcile the source folio/deposit separately before recording a completed external refund. A second active request for the same source is rejected. This deliberately does not infer refundable balances or automatically create/reverse any folio or deposit payment. Generic AP detail, approval, payment and cancellation endpoints reject manual requests. Reference records are excluded from supplier aging, finance-book aggregates and ERPNext supplier sync so a guest refund cannot become a second expense or posting.

Request and payment retry keys are scoped to the property/request. Reusing a key with a changed payload fails. Parent row locks serialize partial payments, approvals and cancellations; the server recalculates the remaining amount from stored installments while locked. Duplicate external payment references within a Property are rejected, including across different requests. Reusing a supporting document reference for another active request is also rejected. Supported currencies are THB, USD, EUR, GBP, JPY, SGD, AUD, CNY and INR. JPY uses whole units; the other supported currencies use at most two decimal places. No currency conversion is performed.

Evidence is a JPG or PNG image up to 4 MB that is decoded and re-encoded to remove metadata before private storage. Files use neutral names and a governed owner. The app supplies evidence through a role/property checked endpoint; general File and Vendor Bill access does not expose these records. Do not include bank-account numbers or identity documents in free text or uploaded evidence.

## Validation

Synthetic tests: `python3 -m unittest kamra.tests.test_manual_payout`.

A real Frappe/MariaDB concurrency and migration run is still required before release. It must use a newly provisioned isolated test bench with synthetic data. The local synthetic lock model checks serialization logic, but it does not prove database isolation behavior. Never point tests at a production or existing live development site.

Frontend checks and the production build run locally using synthetic API responses, without a running PMS or external financial service. No live migration, merge or deployment is part of this change. The normal app migration is required by a future authorized release to add the AP metadata fields.
