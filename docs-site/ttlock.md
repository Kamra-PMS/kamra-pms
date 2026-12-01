# TTLock Cloud timed guest PINs

This optional integration is **off by default**. It provisions custom timed
room PINs using the official TTLock Cloud API; no White Label, eKey, unlocking,
lock pairing, firmware, vendor outreach or paid service is included.

Settings -> Integrations -> TTLock is IT-only and scoped to one PMS Company
and Property. It stages a confirmed EU TTLock account reference, write-only
Password credentials, token expiry, dedicated PMS service user and room mapping.
Saving enabled/disabled also selects TTLock/manual in Front Desk door locks.
The separate server flag `kamra_ttlock_live_enabled` defaults to false and must
remain off until the pilot gates below are reviewed. Nothing in the settings UI
contacts TTLock. A lock ID is unique within the EU region across connections;
mapping/account changes are blocked while credentials are outstanding.

An approved developer Web application is only the developer-app gate. The
TTLock App lock-owning account, appropriate regional API access, token lifecycle,
physical model capability and reachable gateway/Wi-Fi remain separate gates.
This version accepts a securely provisioned access token and fails closed when
expired; it does not log in, register users, create application secrets or refresh
tokens using a stored account password.

## Authority and lifecycle

The existing permission-checked staff check-in, room move and stay-time/date
entry points mark issuance internally. The adapter recomputes scope from the
persisted reservation, assigned Room, property/company binding and verified
mapping; request-supplied lock IDs and windows are never trusted. Missing
company, staff property grant, actual check-in, assigned room or mapping refuses
issuance. Generic reservation changes alone cannot mint access.
The staff marker uses an internal object identity, so JSON document flags cannot
forge it. Outstanding credentials also block reservation/connection deletion.

A durable journal queues work after the PMS transaction commits. The worker
serializes on the stay and locks the reservation DB row around side effects.
One deterministic credential identity covers the stay/guest/room/lock/window;
repeated check-in events cannot mint another PIN. Issuance is always
`keyboardPwdType=3`, `addType=2`; revocation is always `deleteType=2`. Defaults
that merely sync after Bluetooth are never used. Only the documented EU custom
PIN add/delete endpoints are permitted. No lock-opening endpoint exists.

Actual check-in is interpreted in the Frappe site timezone. Departure uses the
reservation's planned checkout time (including day-use/late checkout), otherwise
the property's configured checkout time, in the property timezone. Validity is
rounded inward to minute precision. Invalid, missing, ambiguous or nonexistent
DST times are rejected. PIN use is bounded by the device clock: clock correctness
is a hardware pilot prerequisite, not something a mock can prove.

Checkout, cancellation, reverse check-in, guest/room/window changes and disabled
connections trigger reconciliation. Old access must be revoked before a
replacement is issued. Failed revocation leaves the new PIN queued. `Adding`,
`IssueUnknown`, `Revoking`, `RevokeUnknown` and uncertain delivery never cause a
blind retry. An explicit provider refusal leaves a failed issue or pending
revocation; a timeout is not success. Settings shows these states without codes.
At expiry the journal marks Expired and removes the local encrypted PIN; that
is a validity boundary, not proof of a physical delete or recovered lock storage.
Unknown journals remain blocked for reconciliation after expiry, but their local
encrypted PIN is also erased.

The minute sweep recovers queued work and checks expiry/changes. Disabling one
connection stops its new access and queues provider revocation while the global
site flag remains enabled. A **global pause** (site flag off) stops provider and
guest-delivery calls, including revocation, but keeps local expiry erasure running.
The paused sweep queues only expired nonterminal journals that still have a local
PIN. The worker uses the same stay lock, reservation row lock and committed secret
erasure; it does not load a connection, credentials or the delivery bridge. It
leaves all journal/delivery statuses unchanged, including uncertain or interrupted
outcomes, and leaves unexpired records untouched. Local erasure is not evidence of
physical revocation. After resuming, normal reconciliation continues; disabling a
connection during a global pause cannot revoke device access until calls resume.
Unknown outcomes require staff reconciliation; this version does not expose a
force-retry or override endpoint. Pilot acceptance must separately verify global
pause cleanup without any outbound call and connection-disable revocation while
the site is live, including unexpired and uncertain records.

## Guest delivery API and missing production gate

`POST /api/method/kamra.ttlock.request_guest_pin_delivery` accepts only
`company`, `property`, `reservation`, `request_id`. Frappe authenticates a
dedicated API-token service user, then the `guest.pin_delivery` scope,
explicit property grants and connection's bound service identity are checked.
The API cannot mint access: a staff-authorized journal record must already exist.
Requests are limited per service and per stay and audited with fixed outcomes.

An opaque proof in `X-Kamra-Guest-Proof` must be supplied by trusted server code,
outside model messages/tool arguments. The current pre-check-in token, contact
ID, booking reference, phone/email field and submitted ID form are **not** proof
of a verified guest delivery channel. No fallback uses those values.

No production identity/delivery bridge ships in this PR. With none installed,
all delivery requests are denied, even if someone enables the feature flag.
A future reviewed Frappe app must register exactly one `kamra_guest_pin_bridge`
factory implementing:

- `verify(proof, service_user)`: validate a trusted authenticated guest-session
  proof, freshness/revocation, and return verified company/property/reservation/
  guest/service_user, opaque binding_ref/channel_ref and expires_ms.
- `resolve(binding_ref, service_user)`: revalidate the same durable binding and
  channel ownership immediately before delivery; never accept a caller address.
- `deliver(binding_ref, pin, idempotency_key)`: trusted server-only confidential
  delivery to that established channel, with deduplication and positive receipt.
  Return True only when accepted by that channel. Never feed the PIN to an LLM,
  chat transcript, tool output, general notification queue or logs.

The worker rechecks the booking/window/room, service account and verified channel
before sending. A changed channel binding cannot inherit a previous delivered
status. One delivery per credential is allowed; repeats return only status.
The allowlisted response is `{ "outcome": "denied|pending|delivered|needs_staff" }`
inside Frappe's `message` envelope. Credentials, PIN, proof, recipient and provider
response are never returned. Request/proxy tracing must redact Authorization,
X-Kamra-Guest-Proof and write-only settings; Password data is not exposed by the
allowlisted settings/status API. No production secrets belong in fixtures.

## Lock records callback

Set this URL in the TTLock Open Platform application detail page (Callback URL):

`https://<site-host>/api/method/kamra.ttlock.lock_record_callback`

For the dev site this is `https://travigo-pms-dev.travigo.tech/api/method/kamra.ttlock.lock_record_callback`.

TTLock sends `notifyType=1`, `lockId`, `lockMac` and `records` as a form POST and expects the raw body `success`. TTLock only sends these for WiFi or gateway-connected locks whose administrator has an access token for this application's clientId. The endpoint is public and unsigned by TTLock, so it reads only the lock ID and aggregate counts, stores no usernames, passcodes or record payloads, and acknowledges unknown locks without effect. Callbacks do not change PIN state.

## TTHotel integration (no developer application)

A hotel that runs the TTHotel client can use its own integration credentials instead of a TTLock Open Platform application. The API calls are the same, but the host, the credentials, the account and the callback setting come from TTHotel. In the PMS, choose **Integration source: TTHotel integration (EU)**, which stores region `TTHOTEL-EU` and calls `https://euapi.sciener.com`.

### What to request from TTHotel and the lock supplier

| Item | Where it comes from | Used for |
| --- | --- | --- |
| Integration switched on | TTHotel client, Settings, Integration (update TTHotel first if the menu is missing) | Prerequisite |
| `client_id` | TTHotel client, Settings, Integration, Copy | Token call and every API call |
| `client_secret` | Same Copy action | Token refresh |
| `username` | Same Copy action (integration account, not the hotel login) | Token call |
| `password` | Same Copy action, 32-character code generated by TTHotel | Token call. Paste as exported, do not re-encrypt |
| Callback URL | Set in TTHotel client, Settings, Integration (not in the Open Platform application page) | Lock records notify: `https://<site-host>/api/method/kamra.ttlock.lock_record_callback` |
| Supplier number | Lock supplier (for TT Electronic Lock 8256 Series, the reseller), or TTHotel customer service | Required to create the hotel in TTHotel |
| Host | Confirm with TTHotel or the supplier that the hotel account is served from `https://euapi.sciener.com` (EU) | The PMS region `TTHOTEL-EU` calls only this host |
| Gateway | Physical TTLock gateway added in TTHotel and connected to 2.4 GHz Wi-Fi | Remote custom PIN add and delete |

### What to set in the PMS (Settings, Integrations, TTLock)

| PMS field | Value |
| --- | --- |
| Enable this property's connection | Tick only after every room mapping is verified |
| Integration source | `TTHotel integration (EU)`. Fixed once the connection is created |
| Confirmed TTLock account reference (EU region) | The integration `username` |
| PMS service account for PIN delivery | A PMS service user with `guest.pin_delivery` scope bound to this property (PMS side, not from TTHotel) |
| Client ID (write only) | `client_id` |
| Client secret (write only) | `client_secret` |
| Access token (write only) | `access_token` from the token response |
| Refresh token (write only, optional) | `refresh_token` from the token response |
| Access-token expiry (epoch milliseconds) | Current time in ms plus `expires_in` in seconds times 1000 |
| Room and lock mapping, TTLock lock ID | Room, and `lockId` from the lock list call |
| Lock prerequisites verified | Tick after checking gateway connection, lock clock and PIN capability |

The `password` is only needed for the first token call. The PMS does not store it and does not log in with it. Run that call outside the PMS and do not paste the password into chat or tickets.

### Obtain the token and lock list (outside the PMS, once)

1. `POST https://euapi.sciener.com/oauth2/token` with form fields `clientId`, `clientSecret`, `username`, `password`. Response: `access_token`, `refresh_token`, `expires_in`.
2. `GET https://euapi.sciener.com/v3/lock/listByHotel` with `clientId`, `accessToken`, `pageNo=1`, `pageSize=20`, `date` (current time in ms). `type` defaults to 1 (hotel lock). Use `lockId` from each item and confirm `hasGateway` is `1`. The list also returns `buildingNumber` and `floorNumber`, which the PMS does not use.

### Open items

- The TTHotel token response must include `refresh_token` and `expires_in`. Without them the PMS cannot refresh the token and will fail closed when it expires.
- The token, refresh and lock list calls against `https://euapi.sciener.com` have not been run against a live TTHotel account. If the host or response shape differs, the PMS will fail closed rather than guess.
- Locks added through TTHotel are stored in the TTHotel database and are not visible in the TTLock App. Decide this before the first lock is added.

Lock records from a TTHotel integration connection (region `TTHOTEL-EU`) are accepted by the same callback. Whether TTHotel forwards records to a callback set in its own Integration page is not verified.

## Verification and pilot gates

Mock tests execute the actual PMS delivery endpoint and worker with synthetic
rows and mock transport, covering unauthorized staff/service, wrong tenant,
unverified/wrong guest, missing bridge/proof/mapping, unassigned room, status and
validity gates, rate limits, duplicate events, expiry, room/time changes,
revocation failure, ambiguous effects and no secret output. They do not prove
real Frappe HTTP authentication, MariaDB locking, provider access or hardware.
The eval harness adds a real bench default-deny/storage-schema check; CI must
also pass fresh install and existing backend checks before merging.

Before a separately authorized pilot: verify the deployed branch and migrations,
complete the guest proof/private-delivery bridge and token provisioning, validate
the exact lock model's timed keypad PIN support, ownership and firmware,
clock/timezone and online gateway/Wi-Fi. Wi-Fi sleep/asynchronous mode is not
implemented in this synchronous MVP. Use an authorized test door/bench and a
human operator to verify rejection before start, acceptance during validity,
rejection after expiry and actual early revocation, plus offline/timeout handling.
Mock success and a provider API acknowledgment are not a physical acceptance test.

The supplied GREAT GL 9792 Black Madrid sheet identifies GREAT LOCK Hotel lock
system with RFID/infrared, not verified TTLock Cloud PIN hardware; exclude it
from this inventory. Korn also remains unverified without the exact model.
Guest phone access can separately use a TTLock App eKey on compatible hardware;
Bluetooth opening inside a custom Travigo app requires a separate SDK project.

Official references: [Getting started](https://euopen.ttlock.com/document-pages/en/userGuide/getStarted),
[Passcode guide](https://euopen.ttlock.com/document-pages/en/userGuide/passcode),
[Custom PIN add](https://euopen.ttlock.com/document-pages/en/cloud/passcode/add),
[PIN delete](https://euopen.ttlock.com/document-pages/en/cloud/passcode/delete),
[Wi-Fi modes](https://euopen.ttlock.com/document-pages/en/userGuide/wifiLock),
[Send eKey](https://euopen.ttlock.com/document-pages/en/cloud/ekey/send).
