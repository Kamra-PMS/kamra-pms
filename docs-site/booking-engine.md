# Booking engine - your direct booking page

The booking engine is your hotel's own booking page. Guests open
`/book`, pick dates, see live prices and book without an account. Each
booking lands in Kamra like any other, with **Website** as its source.
Revenue Managers and Hotel Admins set it up in the **Booking Engine** app.

![The booking page for Kamra Demo Palace: dates and guests and the language dropdown at the top, the photo gallery, the hotel's details and amenities, and Your stay](/img/booking-engine/book.png)

## Before you start

1. **Turn the page on.** **Booking Engine → Settings**: switch on
   **Public booking page is live** and pick a **Booking mode**. The
   **Engine Live** box on the console does the same.
2. **Fill in the hotel profile.** **Booking Engine → Hotel Profile**:
   name, description, contact details, address and map position, and
   driving directions. Click **Save Changes** at the bottom.

   ![The Booking Engine Console: Engine Live, Preview Page, and the hotel profile form](/img/booking-engine/console.png)

3. **Add photos.** **Booking Engine → Photos**: **Logo**, **Hero
   showcase image**, the photo gallery and the **Accent colour** the page
   uses. Uploads save on their own.
4. **Write the policies.** **Booking Engine → Policies**: check-in and
   check-out times, the free cancellation window, the late-cancellation
   and no-show charge, the deposit, and house rules, pets, children and
   extra-bed policies. These show on the page and are quoted with every
   booking.

   ![The Policies section: check-in and check-out times, cancellation window and fee, no-show charge, deposit and house rules](/img/booking-engine/policies.png)

5. **Optional:** **Amenities** (one per line), **FAQ** (questions and
   answers), **SEO** (**Meta Title**, **Meta Description**, share image,
   and the **Booking engine language**). The title, description and image
   are what link previews and search results show.
6. Room types, prices, meal plans and vouchers come from
   [Revenue](/revenue). Give a room type a **Public listing URL slug** to
   give it its own page.

Click **Preview Page** to open `/book` in a new tab.

## Choose how bookings confirm

**Booking Engine → Settings → Booking mode**:

- **Instant** - the booking is made at once. With nothing to pay now it
  is **Confirmed**. If an advance is due, it is **Pending Payment** and
  the room is held for 2 hours (**Settings → Front Desk → Hold
  unconfirmed bookings for**). A hold that isn't paid in time is
  released.
- **Request to Book** - the guest sends a request. It holds no room until
  you accept it. Open the booking and click **Accept** (Kamra checks
  availability again and gives it a room) or **Decline** with a reason
  (cancelled, no fee). See [Reservations](/reservations).

![Booking Engine settings: the page is live, Instant booking mode, guests pay at the hotel](/img/booking-engine/settings.png)

## Optional booking check

**Booking Engine → Settings → Booking check** can ask Cloudflare Turnstile
before a public booking is created. It is off until you add a site key and
a secret. The secret is stored encrypted and is never sent to the booking
page. Guests can still search and see rates without the check. Staff
bookings, API-key partners, OTA imports and channel managers are not asked.

Add every custom booking domain to the Turnstile widget, and list those
hostnames under **Custom booking domains**. If the check expires, the form
keeps what the guest typed and asks them to try again.

## Choose what guests pay online

**Booking Engine → Payments → Collect on booking** (or **Guests pay** in
Settings):

| Option | What the guest pays when booking |
| --- | --- |
| **Pay at hotel** | Nothing. The whole stay is paid at the hotel. |
| **Advance percent** | The **Advance percentage** of the total; the rest at the hotel. |
| **Registration fee** | A fixed amount; the rest at the hotel. |
| **Full online** | The whole stay. The button reads **Confirm & pay**. |

![The Payments section with Collect on booking set to Pay at hotel, and the note about the payment gateway](/img/booking-engine/payments.png)

Online payment uses the gateway under **Settings → Payments**, where your
country pack offers one. Until a gateway is connected, the advance is
recorded as due and the desk collects it. Each booking keeps the payment
terms it was made under; a later change only affects new bookings.

## What the guest does

1. Open `/book`. The dates and guests sit in the bar at the top; click
   it to change **Check-in**, **Check-out**, **Adults** and **Children**,
   or enter a code under **Have a code?** and click **Apply**, then
   **Check availability**.
2. Each room lists its rates: **Room only** and one per meal plan, each
   with the total for the stay (taxes and fees included), the price per
   night and the cancellation terms. A promo code shows the old price
   struck through. Filter by meal plan, or switch on **Available only**.
3. Click **Select** on a rate, then **Continue** in the summary (the
   sidebar on a computer, the bar at the bottom on a phone).
4. Enter **Full name** and **Phone**; **Email (optional)**.
5. Optional: **Add experiences** and **Special requests**.
6. Click **Book now**. (On a short-term rental the button reads **Book
   this listing**; in Request to Book mode, **Request to book**.) The
   page shows the booking number and what's due now and at the hotel.

Guests pick their language from the dropdown at the top right. It lists
only the languages switched on under **Settings → Languages**. The
**Booking engine language** (Booking Engine → SEO) is what they see first
on the booking page and the self check-in page, and it has to be one of
those languages. **Guest's browser language** keeps the browser's when
that language is switched on. Your own screen language doesn't change.

The notes under the hotel name come from your settings: free
cancellation when the policy allows it, pay at the hotel when that is
the payment mode, instant confirmation in Instant mode, and the check-in
and check-out times.

![A guest books a Deluxe room for two nights on /book, adds Yoga at Dawn, and gets a booking number](/img/booking-engine/guest-booking.gif)

![Each room type with what it sleeps, its amenities, the total for the stay and the deposit](/img/booking-engine/rooms.png)

![Complete your booking: the room and rate, name and phone, and experiences to add, with Yoga at Dawn added](/img/booking-engine/booking-sheet.png)

![Booking confirmed: the booking number and the total, payable at the hotel](/img/booking-engine/confirmed.png)

The dates and guest count are part of the address, for example
`/book/2026-11-18/2026-11-20/2/0`, so you can link straight to a stay.
A date in the past opens today, and a link that is not a date (such as
`/book/your-hotel`) opens that property with tomorrow's dates.

## Offer experiences

Experiences are add-ons such as a spa ritual, a safari or a candlelit
dinner. Add and edit them in **Revenue → Experiences** (see
[Revenue](/revenue#add-experiences)). Each has a name, a category, a
price, a duration, a description and a photo. Tick **Show on the public
booking page** to offer it on `/book`. The guest only picks how many; the
price is always yours. Experiences are added to the guest's bill at the
hotel.

## Listing pages (/stay)

A room type with a **Public listing URL slug** has its own page at
`/stay/<slug>`, for example `/stay/deluxe`: photos, what it sleeps, a map,
and a booking box with **Check availability** and **Reserve**.

![The listing page for Deluxe: room details, map, and the booking box with the price for two nights](/img/booking-engine/stay-room.png)

For villas and homestays (property kind **Short Term Rental**), each
listing is a place: a room, or the whole house. Booking the whole house
takes its rooms off sale. Quotes add the cleaning fee and show the
refundable deposit.

![The listing page for the Entire Property at Kamra Lakeside Villa, with the price for two nights](/img/booking-engine/stay-villa.png)

When a property has only one listing with a slug, `/book` goes straight
to its `/stay` page.

## Several properties on one booking page

When more than one property on the same Kamra has its booking page live,
`/book` first shows **Places to stay**: a card per property with its
photo, city, type, description and lowest base price per night. The guest
clicks **View & book →** to open that property's page, with any dates
already in the address kept.

![Places to stay: cards for Kamra Beach Homestay, Kamra Demo Palace and Kamra Lakeside Villa, each with its photo, type, city and price from per night](/img/booking-engine/properties.png)

### Search across your properties

Above the cards, guests can search every live property at once. They type
a place in **Where** (a town, an area or a property name), pick
**Check-in**, **Check-out**, **Adults** and **Children**, and click
**Search**. Each result shows the room type, the property, how far it is
from the place, and the all-in price for the stay (the same price the
property's own page quotes). A map shows a numbered pin for each property.
Clicking a result opens that property's page with the dates, guests and
room type already picked. Properties with the booking page off never show.
A site with one live property has no search; nothing changes there.

A place matches when every word is in a property's name, city, state or
address, or in a room type's location. The pin is the room type's
latitude and longitude, or the property's when the room type has none.

To let guests add places nearby, switch on **Settings → Booking Engine →
Guests can search by distance**. The search then has a **Distance** list:
**Within 5, 10, 25 or 50 km**. Off: guests search by place name only.

**Place lookup** finds a typed place on the map, so distances also work
from a town where you have no property. It is off by default. Every
guest's search goes to it, so it is a choice for the whole site, made by
whoever runs the server in site config, not on a property's settings page.
To use it, run your own [Photon](https://github.com/komoot/photon) or
[Nominatim](https://nominatim.org) server, then set:

| Site config key | What it is |
| --- | --- |
| `kamra_place_lookup` | `Photon` or `Nominatim`. Anything else, or empty: no place lookup. |
| `kamra_place_lookup_url` | Its search address, for example `https://photon.example.com/api` or `https://nominatim.example.com/search`. |
| `kamra_place_lookup_allow_private` | `1` when the geocoder runs on the same server or private network. |

For example: `bench --site <site> set-config kamra_place_lookup Photon`
and `bench --site <site> set-config kamra_place_lookup_url
https://photon.example.com/api`. The address must be public https://
unless `kamra_place_lookup_allow_private` is set. Kamra waits at most a few
seconds for an answer and remembers each place for a day. Without an
answer the search still works by place name.

Not included yet: suggesting several nearby units together for a group.

To link straight to one property, use `/book?property=<slug>` or
`/stay/<slug>`. The slug is the **Page Slug Prefix** under **Booking
Engine → SEO**, or, when that is empty, the property's name in lower case
with dashes (for example `kamra-demo-palace`).

## Online check-in (/checkin)

Every booking gets a private check-in link, `/checkin/<code>`. The desk
copies it from the arrivals list on **Today** (**copy check-in link**,
see [Front desk](/front-desk)) and sends it to the guest.

On that page the guest enters their ID type and number (the types your
country pack accepts), can add a photo of the ID and an address proof,
fills in email, nationality, address and arrival time, signs the
registration card, and clicks **Sign & complete check-in**. The desk sees
the details as submitted and verifies them on arrival.

![The online check-in page: stay summary, ID type and number, ID photo, address proof, contact details and the signature box](/img/booking-engine/checkin.png)

## Share booking links with a source tag

**Booking Engine → Booking links** builds a link to your booking page that
opens a room type, dates and a plan already picked, with a **source tag**
(for example `instagram-bio` or `newsletter-nov`). A booking made from the
link keeps the tag (Reservation → Source Tag). A link with `utm_source`
and no `src` keeps that instead. The same page lists bookings, room nights
and booked value per tag over the last 90 days. Link parameters:
`room=<room type>`, `plan=<meal plan>`, `src=<tag>`, dates in the path
(`/book/<check-in>/<check-out>/<adults>/<children>`). Switch tags off in
**Settings → Booking Engine → Booking links with a source tag**.

A link without a tag still says where the guest came from when an AI
assistant (ChatGPT, Claude, Perplexity, Gemini, Copilot, Meta AI) or a
search engine (Google, Bing, DuckDuckGo) sent them: the booking gets a tag
such as `chatgpt` or `google-search`.

## Found by search engines and AI assistants

While a booking page is live, your site serves these by itself, from what
you entered in **Booking Engine** and your room types:

| Address | For | What is in it |
| --- | --- | --- |
| `/robots.txt` | Search engines | Points to the sitemap. A robots.txt you wrote in Website Settings is kept. |
| `/hotel-sitemap.xml` | Search engines | Your booking page and each room type's page. |
| `/llms.txt` | AI assistants | Your hotel, rooms, policies and FAQ in plain text, with how to look up a live price and build a booking link. |
| `/mcp/guest` | AI assistants | An [MCP](/ai-and-mcp) server without a key: `hotel_info` and `search_stay`. It only reads. |

The booking page's own HTML also carries your hotel, rooms, prices and FAQ
as schema.org data and as text, for readers that do not run JavaScript.

An assistant gives the guest a link with the dates, room and plan filled
in, and **the guest confirms on your page**, so a program cannot fill your
rooms. To let an assistant you trust book by itself, make a
[service account](/connected-apps) with the `guest.booking` scope.

**Booking Engine → Booking links** shows bookings per tag, and how often
each assistant or search engine read your pages in the last 90 days. That
count goes by the name each program gives itself. A site in demo mode does
not serve the three files.

What helps most: a clear description, photos, amenities, policies and a
few real questions and answers. Assistants can only repeat what is there.

## Settings

| Setting | Where | Default | What it does |
| --- | --- | --- | --- |
| Public booking page is live | **Settings → Booking Engine** | on | Shows or hides `/book` and `/stay` for this property. |
| Booking mode | **Settings → Booking Engine** | Instant | Instant or Request to Book. |
| Guests pay | **Settings → Booking Engine** | Pay at hotel | What is collected online. |
| Advance | **Settings → Booking Engine** | 0% | Used with Advance percent. |
| Registration fee | **Settings → Booking Engine** | 0 | Used with Registration fee. |
| No hourly booking limit for API key partners | **Settings → Booking Engine** | off | Lets a partner calling `book` with an API key for this property skip the per-IP limit. |
| Guests can search by distance | **Settings → Booking Engine** | off | Adds 5/10/25/50 km to the search across properties. |
| Place lookup | site config `kamra_place_lookup` | none | Photon or Nominatim finds the typed place on the map. Set by whoever runs the server, for the whole site. |
| Place lookup address | site config `kamra_place_lookup_url` | empty | Your own Photon or Nominatim search address (public https://). |
| Hold unconfirmed bookings for | **Settings → Front Desk** | 120 min | How long a Pending Payment booking holds its room. |

## Good to know

- Prices on the page come from the same pricing as the desk: seasons,
  demand pricing, meal plans and vouchers apply. Rate plans don't; see
  [Revenue](/revenue#create-a-rate-plan).
- A guest can only add experiences you have ticked **Show on the public
  booking page**, and that aren't disabled, at your price.
- Kamra stores the guest's ID photo privately. Under the **Verify &
  Discard** retention setting it is deleted at checkout.

## Troubleshooting

**`/stay/...` says "Listing not found."** Check that the room type has
that **Public listing URL slug**, isn't disabled, and that its property's
booking page is live. `/stay/<slug>` also accepts a property's slug, but
only for a property whose booking page is live.

**The booking stays Pending Payment.** An advance is due and no gateway
took it. Collect it at the desk and confirm the booking, or it is
released when the hold runs out.

**A room says "Sold out for these dates".** Every room of that type is
taken for at least one night of the stay, or blocked. A booking with no
room number yet, such as one from a channel, counts as taken too. **Book
now** stays greyed out until the guest picks other dates.

**A room type is missing from the page.** It's disabled, or it belongs to
another property.

## For developers

The public pages call guest endpoints in `kamra/public_api.py`
(`catalog_index`, `showcase`, `search_stay`, `book`, `check_voucher`,
`precheckin_info`, `precheckin_submit`); `/stay` slugs resolve in
`kamra/booking_slugs.py`. See the
[API reference](/api-reference#public-no-auth-booking-page-qr-menu) and,
for accepting requests, the `booking_requests` and
`accept_booking_request` [MCP tools](/mcp-tools).

`book` takes at most 10 calls and 10 rooms an hour from one IP address.
A partner such as a booking site posts every guest's booking from one
server, so it would hit that limit. Turn on **Settings → Booking Engine →
No hourly booking limit for API key partners** and have the partner send
its API key (`Authorization: token <key>:<secret>`). The key's user must
be a System User with access to the property. Guests on the page, and
staff signed in through the browser, are still limited.

### Search limits

`search_stay` and `search_properties` are limited per hour. A search
across properties counts once, however many properties it quotes.

| Who | `search_stay` | `search_properties` |
| --- | --- | --- |
| A guest (not signed in, or signed in with no Kamra role) | 120 per IP | 60 per IP |
| Signed-in staff or a unit owner | 3000 per user | 3000 per user |
| A trusted caller (see below) | no limit | no limit |

Whoever runs the server can change these numbers in site config:

| Site config key | Default | What it does |
| --- | --- | --- |
| `kamra_search_rate_limit` | 120 | `search_stay` calls per hour from one guest IP. |
| `kamra_search_properties_rate_limit` | 60 | `search_properties` calls per hour from one guest IP. |
| `kamra_search_staff_rate_limit` | 3000 | Calls per hour, per endpoint, for one signed-in staff user. |
| `kamra_search_rate_limit_allow` | empty | IPs or networks that are not limited, e.g. `["10.0.0.5", "192.168.0.0/24"]`. |

For example: `bench --site <site> set-config kamra_search_rate_limit 500`,
or `bench --site <site> set-config --parse kamra_search_rate_limit_allow '["10.0.0.5"]'`.

A trusted caller is a request from an IP or network in
`kamra_search_rate_limit_allow`, or a
[service account](/connected-apps) with the `guest.booking` scope, which
may call both searches. Use one of these for a search service that runs on
your own server, since every visitor then reaches Kamra from that one IP.
Only use the IP list behind a proxy that sets `X-Forwarded-For` itself
(nginx `proxy_set_header X-Forwarded-For $remote_addr;`); otherwise a
caller can claim an allowed IP. The list is checked against the client IP
Frappe takes from `X-Forwarded-For`, so the proxy in front of Kamra must
overwrite that header, not add to what the caller sent. The nginx template
in frappe_docker does this. If you set `UPSTREAM_REAL_IP_ADDRESS` there,
give it only your own load balancer's address or network, never
`0.0.0.0/0`: that would trust a client IP any caller can claim.
