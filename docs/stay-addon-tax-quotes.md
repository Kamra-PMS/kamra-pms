# Scoped Stay add-on tax preparation

Stay owns an add-on's base price, unit, sellability and source identity. PMS owns its configured income category and tax. The connector maps each existing Stay Experience reference to an existing active incidental-income Transaction Code. The mapping is property/service-account scoped, has monotonic replay-safe revisions, retains document versions and cannot be edited through ordinary resource writes. It does not create a new price list.

`stay_charges.categories`, `mappings`, `map_category` and `quote` require the existing `stay.experiences` service scope and explicit `stay_connector_charges_enabled` site opt-in. The default is disabled; installing the new `Stay Experience Tax Mapping` DocType does not activate or populate any tenant mapping. No unrelated finance/front-desk roles are added.

A quote accepts only the source identity, current projected catalog revision and bounded quantity. The base amount comes from the active owned Stay projection. Tax resolution and half-up-cent calculation reuse the canonical PMS category/folio services. The result includes source/mapping revisions, base/tax/total minor units, currency, short freshness stamps and a digest. Missing, retired, stale, foreign or unsupported sources fail closed. Public Experience pricing remains disabled.

This compatible stage does not post a charge, collect payment, issue an invoice, create a reservation or send a notification. Charge posting and cancellation/refund allocation must use the accepted quote digest and canonical folio writers in the next compatible stage. Stay admin will expose these mappings in the existing property Integrations card.
