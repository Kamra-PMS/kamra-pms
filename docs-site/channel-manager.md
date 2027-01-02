# Channel manager (OTA sync)

Kamra syncs availability and rates to the OTAs - and receives their
bookings - through a channel manager. The integration is a provider
seam: adapters ship for **Channex.io** and **Nestiz** (usable today,
self-serve), **STAAH** and **AioSell** (ready; they activate with the credentials
those companies issue to connectivity partners).

## Recommended: Channex.io, bring your own account

[Channex.io](https://channex.io) is API-first channel-manager
infrastructure - self-serve signup, per-property pricing paid directly
to them, certified with Booking.com, Agoda, Expedia, Airbnb and more.

1. Create a Channex account, add your property and rooms, connect your
   OTA channels in their dashboard.
2. In Kamra: *Revenue → Channel Manager → New*: provider **Channex**,
   your Channex **user API key**, the Channex **property id**, and a
   **webhook secret** you invent. Tick Active.

   ![The New Channel Manager form with provider Channex, the API key, the Channex property ID, a webhook secret and 90 days to push](/img/channel-manager/new-connection.png)

3. *Revenue → OTA Room Mappings*: one row per room type - your room
   type against the Channex `room_type_id` and `rate_plan_id`. The
   **Connection** and **Room type** lists only show the property you are
   working in. Kamra refuses a mapping whose room type belongs to another
   property than the connection.

   ![The New OTA Room Mapping form: the connection, a room type and the Channex room and rate plan IDs](/img/channel-manager/room-mapping.png)

4. In Channex, register a **booking webhook** pointing at
   `https://YOUR-SITE/api/method/kamra.channel_manager.webhook?connection=CMC-XXXXX`
   sending your secret in the `X-Webhook-Secret` header. `CMC-XXXXX` is
   the connection's ID: it's the value you picked in the **Connection**
   field of the room mapping in step 3 (for example `CMC-00001`).

That's the whole setup. On a Channex staging account, also set **API
Endpoint Override** to `https://staging.channex.io/api/v1`.

### What Channex sends

Channex does not get a fresh copy of the whole calendar every hour.
Kamra sends **only the dates that changed**, joined into ranges:

- A booking, a season, a rate plan, a room going out of order, or a
  mapping queues those dates. A worker sends them within about a
  minute. Rate edits made inside the **Rate batch window (seconds)**
  (default 30) go out together.
- Availability and restrictions are separate calls. **ARI calls per
  minute** (default 10, which is what Channex allows) caps each of
  them. If Channex answers 429, that kind pauses and retries.
- A full copy of the horizon (500 days) goes out only when a Revenue
  Manager or Hotel Admin presses **Full sync** on the connection. If
  the last full sync was less than 24 hours ago, Kamra asks you to
  confirm. Channex admits one a day.
- Once a night, at 06:20, a sweep sends only the differences: the new
  day entering that horizon, and anything a trigger missed. It is not
  a full sync.

Open the connection under **Revenue → Channel Manager**. The panel
**Availability and rates sync** shows **Changes waiting**, **Failed
changes**, **Last push** and **Last full sync**. **Import mapping**
reads Channex's rooms and rate plans, shows a preview, and writes the
rows you apply. Anything it cannot place stays unmatched so you can
map it by hand.

### Rate parity

Open the connection under **Revenue → Channel Manager**. In the panel
**Rate parity and content**, press **Check rate parity**.

- Kamra reads the rates Channex holds for the next 30 days. Channex
  sends these rates on to the OTAs.
- Kamra compares them with the rates it last sent, per room type, rate
  plan and day.
- Each break is listed with the date, the room type, the rate plan,
  **Kamra sent** and **Channel manager has**. **Missing** means Channex
  has no rate for that day.
- Days that Kamra sent as closed (stop sell), or never sent, are not
  compared.

A break usually means someone changed the rate in Channex itself, or a
change was refused. Press **Full sync** to send Kamra's rates again.

The check compares Kamra with Channex. It does not read the price an
OTA shows on its own website: Channex has no API for that.

AI agents and other tools can run the same check: the MCP tool
`channel_rate_parity`, or `kamra.channel_manager.rate_parity` over the
API.

### Content: photos, descriptions, amenities

In the same panel, press **Push content**. Kamra sends to Channex:

- **The property:** the description from the booking page, the hero
  image and the photo gallery, and the amenities list.
- **Each mapped room type:** its description, its image and media
  images, and its amenities.

Kamra then lists each item as **Accepted** or **Rejected**, with the
reason. Good to know:

- Kamra's photos **replace** the photos in Channex. Photos added in
  Channex itself are removed. Where Kamra has no photos, no
  description or no amenities, Channex keeps its own.
- Channex keeps at most 30 property photos and 10 photos per room
  type. Extra photos are rejected.
- Amenities are matched to Channex's facility list by name, for
  example "Free WiFi" or "Parking". A name Channex does not know is
  rejected. Rename it in Kamra to match.
- A photo saved as a private file is rejected. Channex cannot fetch
  it. Upload it again as a public file.

The MCP tool `push_channel_content` does the same.

### Bookings that arrive

- **Channex bookings are fetched, not pushed.** Its webhook only says
  that something changed. Kamra then reads the unconfirmed bookings
  from Channex with your API key, saves them, and confirms each one.
  The same check runs every five minutes, so a lost webhook loses no
  booking. A booking with an unmapped room is not confirmed: it is
  listed in the Error Log and tried again until the room is mapped.
- **OTA bookings arrive as reservations**: source OTA, the channel's
  name and booking reference kept, the guest matched by phone or email
  or created, the OTA's sell price preserved (never re-priced), and the
  same capacity and double-booking rules a front-desk booking obeys.
  Modifications and cancellations match on the OTA reference.
- **The bell tells the front desk when an OTA booking needs a person.**
  "Needs action" means Kamra kept the booking as **Requested** because no
  room is free or the currency is not the property's: give it a room, or call
  the guest. "NOT saved" means the booking is not in Kamra, because its
  room is not mapped or it could not be read. Enter it by hand with its OTA
  booking ref, and map the room for the next one.
- The connection row shows the **last push and its result**. Failures
  land in the activity log. Rates still come from the pricing engine,
  with demand premiums and hurdle floors applied.
- **AI agents can read sync problems.** The `channel_sync_issues` MCP
  tool (`kamra.channel_manager.sync_issues` in the API) lists, per
  connection, the errors (a failed push, failed changes, Error Log
  entries) and warnings (rejected changes, retries, pauses, no mapped
  rooms) of the last days. It only reads. Anyone who may see the
  Channel Manager screen may use it.

## Nestiz

[Nestiz](https://nestiz.fr/editeurs) is a channel manager without a
screen of its own: the rooms, the prices and the booking sites are all
set up from Kamra. You pay Nestiz directly.

1. Sign up at Nestiz as a software publisher and create a **test key**
   (`nz_test_...`). With a test key no real booking site is touched.
2. In Kamra: *Revenue → Channel Manager → New*: provider **Nestiz** and
   the key. Tick Active, save, and open the connection again.
3. Press **Create rooms on Nestiz**. Kamra creates the property, one
   room per room type and one price per rate plan, maps them under *OTA
   Room Mappings*, and sends the prices and the rooms left. Press it
   again after adding a room type or a rate plan. Set any markup in *OTA
   Room Mappings* now: once connected, a site sells at the price it was sent.
4. Wait until **Changes waiting** is 0, then press **Show booking sites**.
   Choose the room type and the site, enter your property's ID there, and
   press **Find its rooms**. Choose which of the site's rooms gets each
   price and press **Put on sale**.
   - Booking.com, Expedia, Agoda and the like ask you to choose the
     connectivity provider shown on the screen in their own account first.
   - Airbnb shows a link where you give access instead.
5. When everything works, ask Nestiz for a **live key**, put it in place of
   the test key, and do steps 3 and 4 again: the live account starts empty.
   Cancel the test bookings in Kamra.

Nestiz opens live mode only when it can call Kamra, so the site needs a
public `https` address. Kamra registers the webhook and its secret by
itself. Where Nestiz cannot reach Kamra, bookings are read every five
minutes instead.

Good to know:

- Changes go out as for Channex: only the dates that changed, with the same
  **Full sync**, **Import mapping** and **Check rate parity**.
- Nestiz counts the rooms left itself, from its own bookings. Kamra records
  the rooms sold or closed here as bookings named *Not for sale (Kamra)*.
  Leave them alone: Kamra adds and removes them as needed.
- Bookings a site took before you connected it arrive too, when the site
  sends them (Agoda does not). If one was already keyed in, check that its
  **OTA booking ref** is the site's own, or it is saved twice.
- **Disconnect** stops the sending. The site keeps selling with the last
  prices and rooms it was sent, so close them there as well. Do this before
  you delete or switch off a connection.
- Nestiz takes one amount per extra guest and one per guest fewer for each
  rate plan, not for each night. Kamra sends the difference most nights
  have. Booking.com (for a room with one price whatever the guests),
  Expedia (priced per room) and Vrbo only use the price for the guests
  included.
- When you cancel a booking site's guest in Kamra, mark a no-show, shorten
  the stay or move it to another room type, the nights go back on sale. The
  site is not told: report the no-show or the cancellation there too.
- Photos, descriptions, guest messages and reviews stay on the booking
  sites: Kamra does not exchange them with Nestiz.

## STAAH and AioSell

Both adapters ship in the codebase with the transport isolated to one
function each. To activate: join
[STAAH's connectivity-partner program](https://www.staah.com) or ask
[AioSell](https://aiosell.com/connect-to-aiosell/) for PMS-connect
access, then enter the credentials and endpoint they issue on the
connection row. No code changes needed for the standard flows; field
name adjustments against their partner docs are expected on first
certification.

STAAH and AioSell keep the hourly push of the whole window in **Days
to push**. They do not use the Channex outbox, **Full sync** or
**Import mapping**. The **ARI calls per minute** and **Rate batch
window** fields are for Channex and Nestiz.

## Answer guest messages and reviews

Open **Operations → Channel inbox**. Guest messages and reviews from the
booking sites land here, read through your channel manager. Kamra checks
for new ones every 15 minutes, and at once when the channel manager's
webhook tells it.

Today this works with **Channex**. Turn on the **Messages & Reviews** app
for the property in Channex, and add the `message`, `review`, `updated_review`,
`message_thread_booking_assigned` and `message_failed` events to the webhook
that already sends your bookings. Without the app, the inbox says it is not enabled, and Kamra
looks again once a day. If you have just added the app, save the connection
in Kamra to look again at the next check. STAAH and AioSell do not offer messages or
reviews to Kamra, and the inbox says so.

**Messages.** Each conversation sits under its stay: pick it on the left,
type your answer and press **Send**. It goes back to the guest on the site
they booked on. **Open stay** opens the stay.

A new message or review shows in the bell, and the screen refreshes itself. To
write before the guest has, open the booking and press **Message guest** (for
bookings that arrived or changed after this update). With more than one
property, tick **All properties** to see every conversation in one list. If the
booking site refuses a message or a review reply, it is marked **Failed**.

Photos a guest sends show in the conversation. Kamra reads them from the
channel manager when you open them and keeps no copy.

A guest can write before booking, for example an Airbnb enquiry. The
conversation then shows the guest's name and the site, and a notice with
the dates, guests and payout. When the guest books, the whole conversation
moves to the stay.

**Reviews.** Each review shows the site, the score out of 10, the text and
the stay it is about.

1. Choose a **Draft style**: Formal, Friendly or Casual.
2. Press **Draft a reply**. Kamra writes a draft from the review: what the
   guest wrote about (room, staff, food, cleanliness and so on), a tone
   that fits the score, and the stay (room type, nights, month).
3. Read and edit the draft. **Save draft** keeps it for later.
4. Press **Approve and send**. The reply goes to the site.

A draft never sends on its own, and the AI agent cannot send a review
reply: a person approves every one. Drafts are in English.

Messages and reviews are guest data: a guest's data export includes them,
and erasing a guest erases their words.

STAAH and AioSell publish no API to read rates back or to receive
photos and descriptions. **Check rate parity** and **Push content**
say so for these connections. Keep their content up to date in the
STAAH or AioSell dashboard.

## No channel manager? Key it in from the email

When an OTA booking reaches you only as an email, open **New booking**
and set **Booked via** to the site. A site that is not in the list is
added in **Settings > Booking sources**. Then enter:

- **OTA booking ref** - the reference in the email. Kamra refuses the
  same reference twice, so one email cannot be booked twice.
- **Sold for (incl. tax)** - the total the OTA charged. The stay is
  billed at that price, split across the nights, not at your rate card.
  Leave it empty to bill the rate card.
- **Commission %** - what the site keeps. It is prefilled from the
  site's default and you can change it per booking.

**Several rooms in one OTA booking:** add the rooms as usual. All of
them share the one OTA booking ref, and the sold total is split across
the rooms in proportion to their rate card prices. **Walk-ins** booked
on an OTA the same day work the same way: set **Booked via** in the
walk-in form.

**Your own list of sources:** **Settings > Booking sources** holds
everything Booked via offers. A Hotel Admin adds a **Direct** source
(Phone, WhatsApp, Email...) or an **OTA**, renames it, or hides it from
staff. A direct source never counts as an OTA: no commission, and your
normal no-show policy. Reports show it by its own name.

**Default commission per site:** set **Commission %** on the site in
**Settings > Booking sources**. Link its **AR account** there too: at
check-in, Kamra offers to bill a room the site has collected to that
account.

New bookings from that site,
keyed in or from the channel manager, record the commission on the
pre-tax room price unless the channel sends its own amount. **Revenue
Reports > Contribution analysis** shows it in the **Commission**
column; choose **By channel** to see it per site.

The booking is then tagged exactly like one that arrived through the
channel manager: the site's name shows on Today, In House and the tape
chart, and reports group it with the same site's API bookings (site
names from the channel managers are matched up, so "BookingCom" and
"Booking.com" count as one).

## Channel prices, room limits and rooms kept for direct sales

These settings change only what goes to the channel manager. The desk
and the booking page keep the plain price and every free room.

- **Channel markup.** Open the row in **Revenue → OTA Room Mappings**.
  Set **Channel markup** to **Percent** or **Amount**, then the **Markup
  value**. Percent 15 sends 115 for a 100 night. Amount adds the value
  to each night. To price one OTA differently, give it its own rate
  plan in the channel manager and map that rate plan on its own row.
- **Most rooms for sale.** On the same row, the most rooms of that
  type the channel may sell each night. Kamra sends the lower of this
  and the rooms really free. Empty or 0 means no limit. If several rows
  share one provider room, the smallest limit counts.

  ![An OTA room mapping row with Channel markup set to Percent, a markup value of 15 and at most 3 rooms for sale](/img/channel-manager/room-mapping-markup.png)

- **Rooms kept for direct sales.** Open the room type in **Revenue →
  Room Types**. Kamra takes this many rooms off what it sends to every
  channel. The desk and the booking page can still sell them.

  ![The Rooms kept for direct sales box on a room type, set to 2](/img/channel-manager/room-type-direct-sales.png)

A saved change goes to the channel manager by itself. The rate parity
check compares the channel manager's price with the marked-up price,
because that is the price Kamra sent.

## Is any of this gated?

No. The integrations are open source like everything else. You pay the
channel manager directly for their service; with an
[implementation](https://kamrapms.com/implementation/) we can set it up for you.
