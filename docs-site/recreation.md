# Recreation - gym, pool, spa and members

The **Recreation** app runs the gym, pool, spa, sauna, studio or court:
in-house guests come in free or on their bill, outside customers come in
on a membership or pay at the desk, and spa treatments and pool sessions
are booked so nothing is double-booked. Front Desk, F&B Manager and Hotel
Admin staff use it; Finance can read it.

The screen has seven sections along the top: **Overview**, **Facility
desk**, **Schedule & bookings**, **Members**, **Membership plans**,
**Treatments & therapists** and **Reports**. On a tablet or phone, swipe
the row of sections sideways.

## Before you start (Hotel Admin)

1. **Add each facility.** On **Facility desk → Add facility**: the
   **Facility name**, the **Category** (Gym, Pool, Spa, ...), the
   **Capacity**, the **Session price** an outside customer pays per
   visit, the opening and closing time, and who may use it free. A
   **Spa** room has capacity 1, so it takes one treatment at a time. For
   a pool or court booked by the hour, enter **Session minutes**: the
   day is cut into sessions of that length between opening and closing.
2. **Add the plans** members buy, on **Membership plans → Add plan**: a
   **Plan name**, **Day / Week / Month / Year**, the price and the
   number of **Visits**. Enter 10, 20 or 30 for a visit package; 0 means
   unlimited. Tick the facilities it opens; tick none and it opens every
   facility. A monthly plan bought on the 15th runs through the 14th;
   bought on 31 January, through the last day of February. For a
   family plan, enter the **People covered** (2 or more, the holder
   included).
3. **Spa:** on **Treatments & therapists**, add each **treatment**
   (name, minutes, price and its **Treatment room**) and each
   **therapist**. Give a treatment a **Category** (Massage, Face, ...)
   to group the list. Its **Kind** is one of:
   - **Treatment**: one treatment.
   - **Package of treatments**: several treatments sold together for
     one price. Tick what it **Includes**. It is booked as one block, as
     long as its treatments added up.
   - **Add-on to a treatment**: an extra (hot stones, a longer massage)
     sold on top of a treatment booking. Its minutes and price are added
     to the booking. It can take 0 minutes.
4. **Therapists' treatments and week** (Hotel Admin): pick a therapist,
   tick the treatments they give (none ticked: every treatment) and set
   their week. Each row is **Work**, **Break** or **Day off**, on one
   weekday, **Every day**, or **One date only**, with a from and to
   time. For example: Work, Every day, 09:00 to 17:00; Break, Every day,
   13:00 to 14:00; Day off, Sunday. Press **Save**. A therapist with no
   Work rows can be booked whenever the room is open.

## Overview

**Overview** shows today: visitors, who is checked in now, hotel guests
against outside customers, active memberships, memberships ending in the
next 7 days, today's treatments and sessions, and today's recreation
revenue. Each facility has a card with its category, how many are inside
out of its capacity, places free, opening hours and its status:

- **Open**: room to come in.
- **Near capacity**: 80% or more of the places are taken.
- **Full**: no place left.
- **Closed**: outside opening hours, or under maintenance.

## Let someone in

On **Facility desk**, tap the facility's card. Then find the person:

- **Search** by a guest's name or room, or a customer's name or phone,
  and tap them; or
- **Scan a pass** (a scanner types the code and presses Enter). A pass
  that was not made by your Kamra is refused.

Kamra checks them before they come in and shows:

- who they are: a **Hotel guest** (with the room) or a **Customer**;
- each membership: its dates, status, visits left and the facilities it
  opens, marked **Not for this facility** when it does not open this one;
- how many are inside out of the capacity;
- how they come in: on the membership, free (**Complimentary**), on the
  guest's folio, or paying at the desk;
- in red, every reason they can't come in: closed, full, not checked in,
  or complimentary on a paid facility.

Press **Admit** to let them in. **Admit** stays off while there is a red
reason. A customer who pays picks how (**Cash**, **Card**, ...). They
pay the session price with the tax on services added (and your levy,
where extras carry it): the same total a guest's bill shows for the same
session. The money goes in your till like any payment, and a **receipt**
opens to print, with the price, the tax and the total (and the
rounding, when you round bill totals). It is a receipt, not a tax
invoice.

A guest comes in free (tick **Complimentary**) or on the folio at the
session price, with the tax on services added, as for laundry. A
customer's membership is used when it opens this facility: a plan for
this facility before an every-facility plan, and the one ending soonest
first. A plan with a visit limit stops covering once it is used up, and
a frozen membership covers nothing.

**Inside now** lists who is in. Press **Check out** when they leave.

## Schedule & bookings

**Book a treatment or a session**: pick the facility and who it is for.

- **Treatment:** pick the treatment (its room is picked for you), the
  therapist and the time, and press **Book**. The treatment's minutes
  set the end. The list only shows therapists who give the treatment.
- **Free times:** with a treatment picked, Kamra shows the times it can
  start that day: its room is free and a therapist who gives it is
  working, not on a break and not booked. Each time names that
  therapist; press it to book. Pick a therapist first to see only their
  times.
- **Add-ons:** tick any add-ons. They add their minutes and price to the
  booking. Then enter the time and press **Book**.
- **Session:** a facility with session minutes shows each session and
  how many places are free; press one to book it.
- Tick **Pending (not confirmed yet)** to hold the place before the
  person confirms.

Kamra refuses a booking that would overlap: a room never takes two
treatments at once, a therapist is never booked twice at the same time,
and a pool or court never takes more bookings at once than its
capacity. A pending booking holds its place too. It also refuses a
therapist for a treatment they don't give, outside their working
hours, during their break and on their day off, and says which.

Below the form, pick **Day** or **Week**, and **By facility** or **By
therapist**. The arrows move a day (or a week) back and forward. **Day**
and **By therapist** also show each therapist's hours, breaks or day
off above their bookings.

The **Booking list** shows each booking: the date and time, who (hotel
guest or customer), the facility, the treatment or session, the
therapist, the status and how it was paid. Filter it by facility,
therapist or status. A booking moves through these statuses:

| Status | Meaning |
|---|---|
| Pending | Held, not confirmed yet. Press **Confirm**. |
| Confirmed | Booked. |
| Checked In | They arrived: press **Check in** on the booking. It becomes a visit and is paid like one (a guest's treatment goes on the folio at the treatment's price). |
| Completed | They checked out of the visit. |
| Cancelled | Press **Cancel**. The place is free again. |
| No Show | Press **No show**. The place is free again. |

## Therapists' day

On **Treatments & therapists**, **Therapists' day** shows each
therapist for the day you pick: their working hours (or **No set
hours**), their breaks, **Day off**, and their appointments in time
order with the customer, the treatment, the room and the status.

## Sell, freeze, extend and renew memberships

On **Members → Sell a membership**, add the customer (name, phone and
email), pick the plan and how they paid, and press **Sell membership**.
The fee goes in the till with a receipt.

- **Voucher code:** enter a **Discount Voucher** code (the same
  vouchers as room bookings). A percent or an amount
  comes off the plan's price, and the voucher counts one use. Its dates,
  use limit and active flag apply. A voucher that asks for a minimum of
  more than one night is refused.
- **Discount** (Hotel Admin, or a role given **Give discount** on
  Recreation Membership in Role Permission Manager): instead of a
  voucher, type an amount or a percent off and the reason. The reason is
  kept on the membership. A discount can't be more than the price, and
  the AI assistant can't give one.
- **Family plan:** when the plan covers 2 or more people, tick the
  family members (customers you have added). They share one membership
  and its dates. The plan's **The visit limit is for** says how visits
  count. **Each person** (the default for a new plan): on a 20 visit
  family plan for 3 people, each of them has 20 visits, and once one of
  them has used theirs they pay for the next visit while the others
  still come in on the membership. **The whole family, shared**: the
  family has 20 visits between them. Family plans made before this
  option existed were set to the whole family, so memberships already
  sold count as they did.
- **Bill to a company** (Hotel Admin): pick a company that is allowed
  credit. The desk takes no money. The membership goes on the company's
  account like a restaurant bill sent to a company: a bill with the
  membership on it, moved to the company's receivables with the
  property's credit control, and closed with its invoice. Finance
  collects it from **Receivables**.

**Ending in the next 7 days** lists memberships about to end. Press
**Open** to see the member and renew.

Pick a customer to see their profile: each membership with its dates,
visits left and facilities, their QR pass (**Show pass**) and their
ledger. On each membership:

- **Freeze** pauses it (for travel or illness, for example). A frozen
  membership lets nobody in. **Unfreeze** starts it again and adds the
  days it was frozen to its end.
- **Extend by ... days** (Hotel Admin) adds free days, for example
  when the pool was closed. Enter the **Days to extend by** first. An
  expired membership extended past today is active again.
- **Renew** sells the same plan again from the day after it ends (or
  from today, if it has lapsed), with the same family members and
  company.
- **Add to family** / **Remove**: change who a family membership covers,
  up to the plan's people covered.
- **Transfer to them** (Hotel Admin): give the membership to another
  customer, as it is: the same dates, visits used and family. The old
  holder is no longer covered.

Write a **Note** first to say why. Every freeze, unfreeze, extension,
transfer and family change is kept in the member's ledger with the
date, the days and the new end; a transfer notes who had it before.
Memberships past their last day are marked Expired each night.

## Reminders before a membership ends

In **Settings → Front Desk → Recreation members**, switch on
**Membership ending: email**, **Membership ending: WhatsApp** or both
(both are off at first), and set how many days ahead to send it (7 by
default). Each morning at 09:00, members whose membership ends within
that many days get one reminder, once per membership. Edit the subject
and text there; you can use `{customer_name}`, `{plan_name}`,
`{ends_on}` and `{property_name}`.

The email goes to the customer's email and needs outgoing email set up.
WhatsApp goes to their phone and needs a WhatsApp line. On Meta's
WhatsApp Cloud API a free text message may not reach someone who has not
written to you in the last 24 hours; use email there. A member with no
email or phone gets nothing, and is tried again the next morning.

## Members and their ledger

The ledger on **Members** shows everything one customer bought and used, oldest first:
each membership and renewal with its fee, each freeze, unfreeze and
extension, each visit with the visits left
on a limited plan, what they paid, and the receipt for each payment.

## Reports

**Reports** covers a date range (this month by default): visits and
attendance by day, hotel guests against outside customers, active and
expired memberships and those ending in the next 7 days, revenue from
guests (on the folio), walk-in payments and membership fees, and visits
and revenue per facility.

Below the summary, pick a **report**, the dates and, if you like, one
facility. Each report is a table you can sort, choose columns for and
export with **Export CSV**.

| Report | What it shows |
|---|---|
| Daily attendance | Visits per day and facility, hotel guests against outside customers, and the average minutes a visit lasted. |
| Facility utilisation | Per facility: visits, the hours people spent inside, the hours it could hold them (capacity x opening hours x days) and the share used. Blank opening hours count as all day. |
| Revenue by facility | Money per facility, split into folio, cash and membership fees. |
| Revenue by treatment | Money from booked treatments, per treatment. |
| Revenue by therapist | Money from booked treatments, per therapist. |
| Membership sales and renewals | Each membership starting in the range: new or renewal, plan, amount, paid or not. |
| Walk-in revenue | What outside customers (not hotel guests) paid: cash at the desk and membership fees. |
| Complimentary guest access | Hotel guests let in free, with the facility price they did not pay. |
| Memberships expiring | Active or frozen memberships whose last day is in the range, and whether each was renewed. |
| Customer visit history | Search for a customer to see every visit: when, how long, where, how it was paid. |

Every money line shows where it came from. Press **Receipt** to open a
walk-in's or a membership's receipt, or **Folio** to open the guest bill
a paid visit was posted to. The revenue reports list these lines under
**Where the money came from**.

How long a visit lasted is the time from **Check in** to **Check out**.
A visit nobody checked out has no length: utilisation counts it as a
visit but not as hours, and lists it under **Not checked out**. Press
**Check out** when people leave so these reports stay right.

A membership's fee counts on the day it starts, as in the summary. With
one facility picked, the revenue reports count a membership only when
its plan is for that facility alone, so no fee is counted twice. The
membership reports list every plan that opens the facility.

## Good to know

- Recreation money from outside customers is an operational receipt in
  the till, not a room folio and not a tax invoice. A guest's paid access
  and treatments are on their bill. The reports count a session at its
  price before tax, whether it was paid at the desk or on a bill.
- Registering a customer does not create a stay.
