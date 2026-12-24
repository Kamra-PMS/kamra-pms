# Hotel phones (PBX): design

Kamra runs the hotel's phones the way a PMS does with any hotel phone system: Kamra decides, the phone
system obeys, and the phone system reports back what happened. Staff work only in Kamra's screens. A phone
system plugs in through an adapter seam, like door locks (`kamra/door_lock.py`); Kamra ships one adapter,
for Asterisk.

## What it follows

- **The PMS-to-PBX meanings of Oracle Hospitality's FIAS interface**, which most hotel phone systems speak
  (Mitel, Yeastar, Grandstream, 3CX and others): check-in, check-out and room change; four call-permission
  levels (internal, local, national, unrestricted); wake-up results (answered, busy, no answer, failed);
  do not disturb and message waiting per room; call charges posted to the stay. Kamra's records use the same
  meanings, so a FIAS server adapter can be added later without changing the screens. Nothing of Oracle's
  specification text is reproduced here.
- **What hotel phone modules give staff** (Yeastar Hotel, Mitel Guest Services, Grandstream UCM hotel,
  Oracle's wake-up and call-accounting screens, the open-source NethHotel): a live room board, a room
  panel, wake-up calls, the call log with charges, rate tables, extensions and departments, an emergency
  log and settings. No code from GPL or AGPL projects is used; they were read for their features only.
- **Emergency calls follow 47 CFR 9.16 (Kari's Law, RAY BAUM'S Act) as the reference**: the emergency number
  works from every extension with no prefix, whatever its permission, and a notice reaches staff at the
  same moment without delaying the call. The numbers are per property (Oman: 9999 and 112).

## Data (all per property)

| Doctype | What it holds |
|---|---|
| Phone System | The property's connection: adapter, address, user, encrypted password, API user for events, last sync and last error |
| Phone Extension | Every number: kind Room, Staff or Department (a department any room may always call: reception, room service); the room or user; a department's members and ring order; the SIP password (encrypted) of a room or staff extension. A room's live state: the stay in it, the name shown, call permission, do not disturb, message waiting, last apply and its result |
| Wake-up Call | A stay's wake-up: time (property time), once or daily until check-out, status, attempts, next attempt, result, who set it, handled by |
| Phone Call | One finished call: Asterisk `linkedid` (unique), times, extension, room, the stay in house when the call started, number, zone, rate, billable seconds, amount, posting status |
| Phone Rate | A price rule: number prefix and length, zone, line, connection fee, initial period and cost, step and price per step, minimum, priority |
| Phone Emergency Call | An emergency call: time, extension, room, stay, number, acknowledged by and when |

Settings (registry, **Settings → Phones**): the default call permission of a stay, room-to-room calling,
the wake-up ring time, retries and retry interval, who is told about a missed wake-up, the emergency
numbers, the caller name shown (guest or room), and what happens to a call charge whose bill is closed.

## Flows

- **Check-in, check-out, room move, reversed check-in, reinstated stay**: after the stay change commits, a
  job (`frappe.enqueue`, queue short, deduplicated per room) computes the room's desired phone state from
  Kamra's data and hands it to the adapter (`apply_room`). The state is the whole truth for the room: name,
  permission, do not disturb, message waiting, and whether to clear voicemail. Applying it twice changes
  nothing. A vacant room is barred to internal, service and emergency numbers.
- **Resync**: one button (and a job every ten minutes that notices a restarted phone system) applies every
  extension again. Kamra is the master copy.
- **Wake-up calls**: Kamra's scheduler looks every minute for due calls, asks the adapter to ring the room,
  and the phone system reports the result. A call not answered is retried after the set interval; after
  the last try it is marked failed, shown red on the board and sent to the people chosen in settings until
  someone marks it handled. Check-out cancels a stay's pending calls; a room move carries them.
- **Calls**: the phone system reports each finished outside call. Kamra finds the stay that was in the room
  when the call started, prices it from the rate table (answered calls only, longest matching prefix, the
  property currency's own decimals), and posts it to the stay's folio as a Telephone charge, keyed by
  `linkedid` so a repeat report posts nothing. A call whose bill is already closed waits for a duty manager
  to charge it to the guest's account or waive it.
- **Emergency**: the phone system dials the emergency number at once and, in parallel, reports it. Kamra logs
  it and pushes an alert to every signed-in user with the emergency permission, with the room and guest,
  until one of them acknowledges it.
- **Do not disturb from the room**: the room's device sets it through Kamra; Kamra applies it to the phone
  system and shows it on the board.

## The seam

```python
class PbxAdapter(ABC):
    key = ""
    label = ""
    def apply_room(self, line: RoomLine) -> PbxResult: ...       # a room's whole phone state
    def apply_extension(self, line: ExtensionLine) -> PbxResult: ...  # staff and department numbers
    def ring_wakeup(self, call: WakeupRing) -> PbxResult: ...     # start one wake-up attempt
    def status(self, property) -> dict: ...                       # optional: devices online, calls now
```

Rules, as for door locks: the adapter is called after Kamra has decided and never changes a stay; it gets
only what the phone needs (number, name to show, permission); credentials stay in the encrypted Phone
System record; a failure comes back as `PbxResult(ok=False, message=...)` and never raises into the stay.

Events come back to Kamra through `kamra.pbx_api` (an API user with the PBX Integrator role and access to
the property, as the POS interface): `call_finished`, `wakeup_result`, `emergency`, `set_dnd`.

## The Asterisk adapter

Kamra talks to Asterisk through ARI over HTTP on the hotel's network:

- extensions are PJSIP objects pushed with ARI's dynamic configuration (stored in Asterisk's own database,
  so they survive a restart);
- a room's call permission, do not disturb and the department members are Asterisk global variables the
  dialplan reads; message waiting is ARI's mailbox state;
- a wake-up attempt is an ARI originate into the dialplan context `kamra-wakeup`, which reports the result;
- the dialplan reports finished calls, emergency calls and do-not-disturb codes to `kamra.pbx_api` with
  `curl` in the background, so a report never delays a call.

The dialplan and the Asterisk files a hotel needs are in `docs-site/phones-asterisk.md`.

## Screens

Phones in the app menu: **Phone board** (with the room panel), **Wake-up calls**, **Calls and charges**,
**Call rates** (with a box to test a number), **Extensions**, **Emergency calls**; **Settings → Phones** and
the Phone System connection.
