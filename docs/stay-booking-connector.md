# Scoped Stay booking connector

This extends the existing read connector with canonical one-room holds, confirmation, unpaid release and cancellation. It does not collect or refund money. No tenant is enabled by migration.

A site operator must explicitly enable `stay_connector_enabled` and `stay_connector_bookings_enabled` and issue an account with `stay.catalog`, `stay.bookings` and only the intended property permissions. A separate booking gate defaults off. Turning that gate off blocks new holds and confirmations while existing scoped holds can still be inspected or released.

`POST /api/method/kamra.stay_booking.hold` accepts the canonical property/room/rate/meal identifiers, dates, occupancy and child ages, a bounded guest name/phone, accepted currency/minor amount, plus opaque UUIDv4 `correlation_key` and `stay_order_reference`. Stay must generate and durably save these before dispatch. PMS prices again and calls its existing booking engine; no caller-supplied room price is applied. A single Stay order reference has at most one reservation on this connection. Exact repeats return the original booking; a changed request is refused.

`GET ...stay_booking.booking` and `POST ...stay_booking.confirm`, `release`, `cancel` use property plus correlation key. The same service-account identity must own the correlation. Credential rotation on that account is supported. Replacing the account requires a separately governed recovery; it does not silently take over previous bookings.

The immutable Stay Booking Link is inserted in the reservation transaction. Staff cannot create or change this provenance through ordinary document APIs. The canonical property/inventory locks and unique reservation/order keys prevent concurrent oversell and duplicate attribution. A deadlock retries the entire request, never an insert detached from its journal. Lost responses must be recovered with the same key; absence or an unavailable response is not permission to choose a new key.

Confirmation requires a nonexpired canonical hold and the property's snapshotted payment requirement. Payment verification is separate; this API does not accept an assertion that money was paid. Release accepts only unpaid held/pending reservations and does not levy cancellation fees. Confirmed cancellation uses existing PMS cancellation policy and never automatically refunds or issues a second voucher. Financial sync and refunds remain separate work.

CI runs actual installed whitelist/scope/ORM entrypoints on disposable `test.localhost`; network, mail and queues are blocked. A second explicit CI-only site tests committed concurrent requests on separate database connections. No populated property or real guest is used. Local source checks are not tenant smoke.
