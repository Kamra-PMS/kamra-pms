# Stay-owned Experiences

The `stay.experiences` service scope and separate `stay_connector_experiences_enabled` site flag enable complete, ordered add-on snapshots from a single authorized Stay connection. Both are required; no tenant setting is enabled by installation.

Stay remains the only editable catalog. The existing PMS Experiences list displays its source price, currency and unit. Projected rows cannot be edited, renamed, deleted or sold through the PMS booking basket. The normal PMS price is zero and the rows are disabled; the source price is reference data, never an alternate pricing or tax engine. Missing/inactive Stay items are retained as inactive references. No room booking, folio charge, payment, guest or invoice is created.

A property lock serializes snapshots. One property binds to one opaque Stay connection and service-account identity. Lower revisions and changed payloads at the same revision fail closed; exact replays return the existing result. Ownership changes require a separately reviewed migration, not a new catalog or silent reassignment. Stay persists the original outbound snapshot before sending it, so a lost success response retries the same revision.

Mixed-order allocation, service fulfillment charges and standalone service refunds remain separate accounting work. This projection alone does not activate them.
