# Travigo Stay / PMS integration checkpoint

This is stage 1: operator connection, authorized property mapping and fresh canonical reads.
It does not activate PMS-backed checkout, reservation writes, voucher redemption or financial sync.

## Operator entry point

Use the existing Stay Integrations (การเชื่อมต่อ) -> Readiness & tests -> Travigo PMS card.
The existing route and all adapter endpoints require `stay.manage`.
No new top-level navigation or unrelated permissions are added.

Both sides default off:
- Stay API: `STAY_PMS_CONNECTOR_ENABLED=false`.
- PMS site: `stay_connector_enabled` must explicitly equal boolean true or integer 1.
- Create a dedicated account using PMS's existing connected-app/service-account flow,
  with only `stay.catalog` and the explicitly authorized property.
- Do not reuse the guest PIN account or give the connector finance/front-desk scopes.

Test credentials to list only authorized PMS properties, explicitly select one, then save.
The API repeats authorization and currency checks before saving an inactive connection.
Secrets are encrypted with the existing envelope service and bound to Stay company/property.
No credentials, upstream error payloads or guest data are returned.
The existing active provider is preserved. The generic connection editor cannot enable this live provider.

## Contract v1

PMS GET methods under `/api/method/kamra.stay_connector.`:
- `connection`: authorized property identities and capabilities.
- `catalog(property)`: scoped room/plan/meal/package IDs and descriptions, without price copies.
- `quote(property, room_type, check_in_date, check_out_date, rate_plan, meal_plan, adults, children, child_ages)`:
  PMS canonical sellable inventory plus `kamra.pricing.quote`, using actual dates and occupancy.
  Holiday package identity/inclusions are projected, never cloned or repriced.
  Quotes expire in 60 seconds and do not reserve inventory.

Stay endpoints, all property-scoped under `/v1/admin/stay/adapters/travigo-pms`:
- GET: saved mapping status (no upstream call).
- POST `/test`: read authorization/catalog check; does not save.
- POST `/connect`: test and save explicitly selected mapping, with booking disabled.
- POST `/quote`: read current PMS quote using the saved PMS property. Caller cannot override it.

The client rejects expired/future timestamps, changed property/room/plan/date identity,
missing/negative/overflow monetary values, sold-out inventory, unsupported currencies,
redirects, non-public HTTP(S) origins, malformed/oversized responses and upstream errors.
Stay currently supports THB satang; no FX conversion or stale local price fallback is attempted.
Every operation uses the bounded public-HTTPS transport; no automatic network retry.

## Remaining implementation gates (not shipped by stage 1)

1. Route Stay customer search/quote and offers to this canonical quote, maintaining
   PMS ownership of room rates/packages and Stay ownership of separate add-ons.
2. Add a durable operation record keyed by tenant/property/connection/order/generation.
   Use the canonical PMS booking writer with property/SIU locks. Request hashes must
   reject changed replays. Recover ambiguous outcomes by operation identity before retry.
3. Hold room-voucher entitlement in Stay, reserve/confirm in PMS, then commit redemption
   by reservation identity. Release only after definitive booking failure/cancellation;
   persist uncertain results for reconciliation. Voucher sale and service-only orders
   must never create room bookings.
4. Sync Stay add-ons to externally owned PMS Experiences or canonical mapped charges,
   with one authoritative master and one line per immutable source reference.
5. Let the payment receiver perform collection/refund; post verified references once
   through the existing canonical folio services. Keep payment status distinct from
   reservation confirmation. Never generate a duplicate capture, invoice or folio line.
6. Add persisted pending/failed/retry/reconciliation status to this same Integrations
   workflow, plus explicit opt-in for writes only after end-to-end safety checks.

Required transaction fixtures before write activation: cross-property/ref mismatch,
lost response after commit, timeout before/after payment posting, two concurrent last-room
bookings, overlapping SIU bookings, repeated redemption, cancellation/refund replay,
partial order fulfillment, service-only checkout, and stale/unavailable PMS fail-closed.
Run these through actual customer/admin/webhook/worker entry points with synthetic data.

## Validation and deployment

Local Windows validation:
- `go test ./stay/integration ./stay/service ./handler -count=1` (CGO + existing Zig compiler).
- `go test ./handler -run TestPMSActualAdminEntryPoint -count=1`.
- PMS: `python -B kamra/tests/test_stay_connector.py`.
- Admin: targeted PMS/provider/navigation Jest suites and `tsc --noEmit`.

PMS -> API -> admin are compatible additive deployments, all opt-in gates default off.
Each repository's develop workflow gates deployment through CI. Verify the resulting image
revision after any authorized merge. Production and real transactions remain prohibited.
