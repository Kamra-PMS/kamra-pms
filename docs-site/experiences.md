# Experiences - tours, excursions and classes

**Experience bookings** runs the things guests book for a set time with a
limited number of places: a reef tour at 09:00 with 12 seats, a cooking
class on Tuesdays and Fridays, an airport transfer, a sunset cruise. Gym,
pool and spa stay in [Recreation](./recreation), which has not changed.

You find it in the **Front Desk** menu, right after **Recreation**. Staff
see it when their role can read **Experience Booking** (Front Desk, F&B
Manager, Revenue Manager, Finance and Hotel Admin can, out of the box).
The screen has four tabs: **Today**, **Schedule**, **Bookings** and
**Catalogue**.

## Your price list has not moved

The **Experiences** price list is still under **Revenue → Experiences**,
with the same items, prices and tax. The **Catalogue** tab shows the same
list. An experience with no sessions keeps working exactly as before: it
is sold as an add-on on a guest's bill, on the booking page and on the
guest's check-in link.

## Before you start (Hotel Admin or Revenue Manager)

Open an experience in the price list and fill in the session fields:

- **Places per session**: how many people a session takes, unless you
  set it per session.
- **Child price**: what a child pays. Leave it at 0 to charge children the
  adult price, or tick **Children go free**.
- **Free cancellation (hours before)**: a guest can cancel for free up to
  this many hours before the start.
- **Late cancellation and no-show fee %**: the share of the price charged
  for a later cancellation or for not turning up.
- **Hotel's commission %**: when an outside company runs the tour, the
  share the hotel keeps. The rest is shown as owed to them in the report.

## Add sessions

On **Schedule → Add session**, pick the experience, when it starts and
ends, the number of places, the meeting point, the guide and, if an
outside company runs it, the operator. To fill a season at once, tick the
weekdays under **Repeat on** and choose **Until**: one session is added
on each of those days up to that date. Switch between **Day** and **Week**
to see what is booked and how many places are left. A session with no
place left shows **Full**.

## Book a guest

Press **Book** on a session.

- **A hotel guest**: choose them under **Hotel guest**. Nothing is paid
  now. When they turn up, press **Check in** and the price goes on their
  room bill, with the bill's own tax.
- **A walk-in**: type their name and phone. They pay the price plus the
  same tax a guest's bill would add, now (**Pays now**) or when they turn
  up. The money goes in the till.

Adults pay the experience's price and children the child price. Kamra
refuses a booking when the session has too few places left, even if two
people book the last seats at the same moment.

## Cancel or no-show

**Cancel** inside the free window costs nothing. Later than that, or
**No show**, costs the fee percent: on a hotel guest's room bill, kept
from what a walk-in paid (the rest is refunded from the till), or owed by
a walk-in who had not paid yet (press **Take payment**).

## Guests book from their check-in link

When an experience is ticked **Show on the public booking page** and has
upcoming sessions, the guest's check-in link shows its times with the
places left. The guest picks how many adults and children and a time;
the booking is charged to their room when they turn up. Without sessions
it shows the usual **Add** button.

## The assistant and MCP

Two tools: `experience_sessions` lists the sessions of a day or a week
with places left, and `book_experience` books places for a hotel guest or
a walk-in. They follow the same permissions as the screen. See the
[MCP tools](./mcp-tools) list.

## Today and the report

**Today** shows the sessions of the day, places booked and left, and the
experience revenue. The report (`kamra.experiences.report`) gives the
revenue by experience and by operator for any dates, with the commission
the hotel keeps and what each operator is owed. Revenue counts the price
once the guest has come or paid, and the fee for a late cancellation; tax
is not revenue.

## What's new tour

After this update, each staff member sees a short tour the first time
they open Kamra: the new screen, adding a session, booking a guest and
where the price list is. **Skip** or **Done** hides it for good on every
device. **Show again later** brings it back next time they sign in.
