# Apartment billing bridge

Apartment schedules are plans before tax. They are not invoices, received cash,
or an outstanding customer balance until a staff member posts a bill.

An authorized Finance or Hotel Admin user must first confirm an **existing City
Ledger Account at the same property** as the lease. The binding is one account
per lease and one lease per account. It cannot be rebound through this module.
The module never creates a Guest, Reservation, Corporate Account, or AR account
from a tenant's typed name. An unbound lease fails closed for money actions.

Posting a planned rent period or a named charge such as laundry or parking calls
the existing `receivables.create_ar_invoice` writer. A category and tax rate must
come from the property's existing configuration. The result is the existing
Account Folio and City Ledger invoice, with its existing invoice sequence,
credit-control rules, transaction codes, tax rules, and accounting integration.
Apartment stores only immutable lease-to-document provenance and retry identity;
it has no parallel financial ledger.

Posting is always an explicit staff action. A selected future service period does
not schedule a future posting: the existing AR writer posts on the property's
current business date and carries the chosen service period on the invoice line.
Existing financial policy controls the accounting treatment. Apartment introduces
no automatic schedule execution or new revenue-recognition/advance-payment rule.

Recording money already received outside PMS calls `ledger.city_ledger_settle`.
Staff must allocate exactly that received amount to one or more invoices owned
by this lease. Partial payment is supported. Overpayment, unapplied cash, duplicate
bills in an allocation, and allocation to another lease are refused. Existing
cashier/PIN and business-date policies remain in force. An agent's pending
payment request is never presented as received cash by this path.

The payment's existing **City Ledger Entry reference** is the receipt reference.
The UI links its existing printable document. Apartment creates no additional
receipt sequence, tax-document format, payout, bank call, AP bill, or approval of
an expense. Existing configured invoice/payment hooks remain the responsibility
of the existing financial writers.

## Authorization and provenance

Every action checks Apartment property access regardless of the optional legacy
strict-property setting. Financial facts additionally need existing AR viewing
permission. Mutations need Apartment Lease write, Folio bill, and AR settlement
permissions. Payer binding also requires the module's explicit financial
approval rule: Finance or Hotel Admin at that property. Front Desk can never
approve a financial binding, even if an unrelated role permission is broader.

Authorized Front Desk staff may enter ordinary invoices and record external
receipts only when their existing Folio, AR and Lease permissions permit those
data-entry actions. Data entry does not approve an expense or a transfer. IT
administration alone grants no Apartment money writer: an assigned Front Desk,
Finance or Hotel Admin business role is also required. Frappe's synthesized
all-roles result for `Administrator` is not accepted as an explicit assignment.

Bindings and operation records cannot be created, edited, deleted, or renamed
through generic document APIs. Mutations run under the lease/property lock,
read provenance and financial balances with current locking reads, and roll back
both existing-writer changes and Apartment provenance if any step fails.

Retries with identical keys return the original result. Reusing a key for changed
facts fails. A rental period cannot be posted twice, even with a fresh key after
renewal or an early close. The same named-charge reference or external receipt
reference cannot be recorded again through Apartment.

Before a new post, the bridge also checks current canonical City Ledger invoice
or payment references under the existing account lock. A reference already
recorded through Hotel Finance fails closed and asks staff to reconcile the
original document. Invoices transferred to another account also fail closed;
Apartment does not silently rebind the payer or recreate the invoice.

## Current limits and dependencies

- **Global cross-workflow uniqueness is not claimed.** Other existing financial
  writers can accept a reused external reference after an Apartment transaction.
  A shared reference-identity constraint and recovery/link workflow across all
  financial entry points belongs to the separate Hotel Finance integration.
- Already posted bills do not change automatically after renewal, repricing or
  early departure. Adjustments use the existing financial correction workflow;
  the current schedule cannot rebill the same starting period.
- Imported opening debt is not new revenue. The existing go-live writer creates
  historical stays and needs a separately reconciled payer mapping. Apartment
  migration therefore does not manufacture opening invoices from lease names.
- Tax choice and existing printable payment documents are reused. No new legal
  contract or jurisdiction-specific receipt certification is asserted.
- The staff attention summary counts only verified, lease-owned posted AR, using
  the existing due date and property business date. Planned rent is never counted
  as debt. No AR permission or an inconsistent financial owner produces an
  unavailable summary with no partial money totals.

Synthetic verification uses isolated Frappe/financial-writer doubles and a local
browser whose API traffic is fully intercepted. It does not post into a Frappe
database, collect money, or call any bank, tenant, or external service. Native
Frappe schema/permission/financial integration and MariaDB concurrency validation
remain separate checks before deployment.
