# Calendar sync with Airbnb, Vrbo and Booking.com (iCal)

Most booking sites can share a listing's calendar as a link (an iCal or
.ics link). Kamra reads that link to bring the site's bookings in, and
gives you its own link that closes the nights you have sold elsewhere.
It needs no channel manager and costs nothing.

Set it up once per listing and site. Open **Booking Engine → Calendar sync
(iCal)**.

## Connect a listing

1. In Kamra, click **New**. Pick the **Site** (Airbnb, Vrbo, Booking.com
   and so on) and the **Room type** that is this listing. Save.
2. Copy **Kamra's calendar link** from the form, with **Copy**.
3. On the site, import that link:
   - Airbnb: **Calendar → Availability → Connect calendars → Import
     calendar**. Paste the link and give it the name Kamra.
   - Vrbo: **Calendar → Import/Export → Import calendar**.
   - Booking.com: **Rates & Availability → Sync calendars → Add calendar
     connection**.
4. On the same page of the site, export its calendar and copy that link.
5. Back in Kamra, paste it into **The site's calendar link** and save.
   Click **Sync now** to read it straight away.

Do this for each listing on each site. Two listings on Airbnb are two rows.

## What Kamra does with the site's calendar

Every 15 minutes Kamra reads each link.

- A booking on the site becomes a reservation on that room type, with the
  site as its channel and **OTA** as its source. It follows the same rules
  as a booking made at the desk.
- The calendar carries no price and no guest name. The reservation shows
  "Airbnb guest" (or the site's name) and a room charge of 0, because the
  guest paid the site. Add the guest's name at check-in, and the payout if
  you want it in your reports.
- If the guest changes dates on the site, the reservation moves. If the
  new dates are already taken in Kamra, it is kept as **Requested** with a
  note to resolve, the same as a new overbooking.
- If the booking disappears from the site's calendar, Kamra cancels the
  reservation with no fee.
- If the dates are already taken in Kamra, the booking is kept as
  **Requested** with a note that it is an overbooking to resolve, for you to sort out.
- Dates you blocked on the site ("Not available", "Blocked") are not
  turned into reservations.
- If a link comes back empty, Kamra keeps your reservations and says so in
  **Result**. Cancel them at the desk if they really were cancelled.

**Result** and **Last read** on each row show what happened the last time.

## What the site sees from Kamra's link

Only which nights have nothing left to sell, for the next 365 days. No
names, prices or contact details. Anyone holding the link can see those
dates, so keep it private. To change the link, delete the row and add it
again.

## Limits

- Sites read calendar links on their own schedule, often every few hours.
  Two sites can sell the same night in that time. A channel manager
  closes that gap: see [Channel manager](./channel-manager).
- Rates, minimum stays and photos do not travel through a calendar link.
  Set those on each site.
- Booking.com writes a booking and a closed date the same way ("CLOSED -
  Not available"). Kamra imports one only when it still has a room on those
  nights; when it has none, the entry is most likely Kamra's own closed
  nights coming back and is skipped. A real Booking.com booking on nights
  Kamra has already sold is therefore not imported: Booking.com's own
  booking email is your signal. A channel manager has no such gap.
