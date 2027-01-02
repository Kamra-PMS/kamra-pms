# Front desk - arrivals, check-in and check-out

The Front Desk app is where the desk runs the day: who is arriving, who is
leaving, who is in which room, and the paperwork in between. Front Desk,
Night Auditor and Hotel Admin users see it. Making bookings is covered in
[Reservations](/reservations).

![The Today screen: counts for arrivals, departures, in-house, occupancy, revenue and open tasks; the arrivals and departures lists on the left; the room board by floor on the right](/img/front-desk/today.png)

## Before you start

1. **Set your check-in and check-out times.** **Settings → Stay policies →
   Check-in & check-out**. They print on the registration card and on the
   guest's online check-in page.
2. **Decide which messages guests get by themselves.** **Settings → Front
   Desk → Guest messages**. Leave the pre-arrival message off to copy each
   check-in link by hand, or turn it on to send it every morning (see
   [Send guest messages automatically](#send-guest-messages-automatically)).
3. **Open your till before you take money.** A walk-in that pays at the
   desk, or a deposit, goes through your cashier session: **Finance →
   Cashier → My Till**. See [Billing](/billing).

## Read the Today screen

**Front Desk → Today** is the home screen. It refreshes itself every 30
seconds.

- The six counts across the top: **Arrivals**, **Departures**,
  **In-house**, **Occupancy**, **Revenue** (with RevPAR) and **Open tasks**
  for housekeeping. Each one opens what is behind it: the first three open
  [In House](#see-everyone-in-house) on that tab, Occupancy the room
  board, Revenue the Revenue dashboard, Open tasks housekeeping.
- Under them, **New bookings** (made today), **Cancellations** (cancelled
  today) and **No-shows** (arrivals due today marked No Show). Click one
  to open **Reservations** filtered to those bookings; click the chip
  above the list to clear the filter.
- Below those, the money row: **Collected today**, **Outstanding**, **Open
  folios** and month-to-date **ADR**, **RevPAR** and **Occupancy**, each a
  link to the till board, ledgers, billing or the report.
- **Occupancy** is rooms occupied now over the rooms you can sell (out of
  order rooms left out). Under the cards, **Occupancy on the books, next
  90 days** shows one cell a night, darker when fuller, with the 30, 60
  and 90 day averages. Rooms **held for groups** (a group block's rooms
  not yet named into reservations) sit on top of the booked rooms in a
  lighter shade; once the block's cutoff passes they are released and
  drop off. Hover a cell for the rooms booked and held that night and the
  occupancy without and with holds, or open **By week** for a table with
  a held column. Check it before taking a large booking.
- Revenue and the money row are for Finance, Revenue, the night auditor
  and managers. A receptionist sees **Arrivals**, **Departures**,
  **In-house**, **Occupancy**, the 90-day forecast and **Open tasks**,
  never revenue, ADR, RevPAR, collections or outstanding. The Revenue
  dashboard and Manager's flash stay closed to them, and the occupancy
  report leaves out its money columns for them.
- **Arrivals** and **Departures** list today's stays. Each row shows the
  source (Website, Phone, OTA, AI Agent…), a payment chip (**Paid**,
  **₹… due** or **Unpaid**) and **Pre-checked-in** when the guest has filled
  in the online form. "via Priya (Assistant)" means someone booked on the
  guest's behalf; hover it for the booker's phone.
- **Room board** shows every room by floor. Click an occupied room (dark
  green) for a menu: **Check out**, **Folio and billing**, **Guest
  requests**, **Registration card** or **Room details**. A room whose guest
  arrives today shows **Arriving**; click it for **Check in**. Click any
  other room to move its housekeeping status on one step: Dirty → Clean →
  Inspected → Out of Order → Dirty. **Open full view** opens the
  [Rooms](/rooms) screen.
- **In-house guests** lists everyone staying, their balance and when they
  leave. Click a row for the registration card.

![The New bookings, Cancellations and No-shows tiles on the Today screen](/img/front-desk/today-booking-tiles.png)

![The arrivals list: each guest with source and payment chips, the room, nights and party size, the GRC and copy check-in link shortcuts, and a Check in button](/img/front-desk/arrivals.png)

## See everyone in house

**Front Desk → In House** puts the day's guests in one list, with three
tabs: **Arrivals**, **In house** and **Departures**, each with its count.
Step the date with the arrows (click the date to come back to today). A
row opens the stay; the buttons on it check in today's arrivals, check out,
or open the folio. **View all** on Today's lists opens the same page.

![In House: the Arrivals, In house and Departures tabs with counts, and the guests in a table with their room, stay, source, amount due and actions](/img/front-desk/in-house.png)

## Choose what Today shows

Each person can pick which panels Today shows and in what order. Click
**Customize** (next to the date).

1. Tap a panel to show or hide it: **Key numbers**, **Booking requests**,
   **Arrivals**, **Departures**, **Room board**, **In-house guests**,
   **Housekeeping** and **Open tasks** (rooms with housekeeping work still
   open, and who has it).
2. Use the up and down arrows to change the order, and the two-way arrow to
   move a panel between the narrow and the wide column.
3. Click **Save for me**. Your layout is saved on the server, so it follows
   you to any computer or tablet you sign in on.

**Use the hotel default** drops your own layout. A Hotel Admin also sees
**Hotel default**: **Make this the hotel default** sets what everyone at the
hotel sees until they customise their own Today, and **Reset the hotel
default** goes back to the standard layout. If nobody customises anything,
Today looks the way it always has (Open tasks starts hidden).

## Check a guest in

Check-in is a short list of steps, one screen each, in the order your
property set. The same steps open from every **Check in** button: the
arrival on **Today**, the booking under **Reservations**, a stay on the
**Tape Chart**, an arrival in **Night Audit**, and a walk-in.

1. On **Today**, find the guest under **Arrivals** and click **Check in**.
2. Work through the steps at the top of the panel. Each step says what to
   do. A **Required** step has no **Skip** button. An **Optional** step
   does.
3. Click **Done, continue** when a step is finished. Kamra checks it: for
   example, it will not move on from **Guest and IDs** while an ID is
   still missing.
4. On the last screen, read the summary and click **Check in to room 205**
   (the button names the room). A red step in the summary is required and
   not done yet: click **Go to step** to finish it.

![The check-in panel for Nikhil Rao: the steps along the top, open on Guest and IDs](/img/front-desk/checkin-sheet.png)

The room turns occupied, the guest folio opens, and any deposit taken
before arrival moves onto the stay's bill. The last screen links to the
registration card to print.

### The steps

| Step | What you do | Required by default |
| --- | --- | --- |
| **Guest and IDs** | Check the name and phone, then the ID for the guest and everyone staying. You get one card per person on the booking (adults plus children): take each person's **Photo**, an **ID picture**, and the ID details, or press **Scan ID** to fill them from a scanner. Every adult needs an ID; a child only where your country's register asks for it. If the guest checked in online you see **Done online**: check what they sent against the person. | Yes |
| **Who pays** | Pick who pays: the OTA (already paid, or guest pays here), the guest, the company, or the group. You see the stay total, what is paid and what is left. When the OTA already collected the room and the booking has no company, Kamra offers the OTA's company account: pick it, or open it in one click. See [OTA collected the room](#ota-collected-the-room). | Yes |
| **Room** | Keep the assigned room, or pick a free room of the booked type. Clean rooms come first. **Upgrade or another type** shows the new price before you confirm. | Always |
| **Deposit and advance** | Take the security deposit, or waive it with a reason, and any advance still owed. Shown only when your property asks for a deposit or the booking owes an advance. | Yes |
| **Registration card** | Open the card to show or print. The guest signs on the screen, or on the printed card. | Yes in India, optional elsewhere |
| **Keys** | Note how many keys you gave and, if you like, the card numbers. | No |
| **Wi-Fi and stay info** | Tell the guest the Wi-Fi, breakfast and check-out times. **Print** it or **Send on WhatsApp**. Shown once you fill in **Settings → Front Desk → Guest info at check-in**. | No |
| **Anything needed?** | Tap what the guest asks for: extra bed, wake-up call, airport drop, dietary needs, special occasion. Each one becomes a task for the right team. | No |
| **Charges to the room** | Allow or block charges to the room. Blocked: the restaurant, laundry and minibar cannot put anything on this room, and the guest pays at the outlet. For an OTA prepaid stay with nothing held for extras, Kamra suggests blocking. | Yes |

Kamra records who did each step and when. The booking shows who assigned
the room, who gave the keys and who checked the guest in, and every step
is in the **Activity Log**.

### OTA collected the room

When the booking says the OTA prepaid it and has no company, the **Who pays**
step offers the OTA's company account, so the room is settled with the OTA
and the guest pays only the extras.

- **The account exists:** it is already picked, matched on the OTA's name
  whatever the letter case. Press **Bill the room to this account**, or pick
  another account from the list, then confirm with **Yes, bill the room**.
  The list holds the accounts you are allowed to see.
- **There is no account yet:** press **Open an account for the OTA and bill
  the room to it**. Kamra opens a company account on credit with no billing
  rules, and your next booking from that OTA finds it. Only Finance and a
  Hotel Admin can open accounts; Front Desk can pick one that exists.
- **Skip it** and nothing changes: the room stays on the guest's bill, as
  before. **Change company** on the bill still works later.
- **Credit control blocks the account** (the property is set to **Block** and
  the account is overdue, over its limit or restricted): nothing is billed,
  and the screen says why. Carry on with the check-in and take no money for
  the room. Finance or a Hotel Admin can bill it to the account later with
  **Change company** on the bill, giving a reason.

Once the room is billed, **Who pays** reads **Company pays**, the guest
sees only the extras, and check-out gives two invoices: the extras to the
guest and the room to the OTA's account. The OTA's payout is then recorded
on that account under **Finance → Receivables**. For a guest who pays the
OTA's price at the desk, keep **OTA booking, guest pays here**.

### Choose which steps are required

**Settings → Front Desk → Check-in steps** (Hotel Admin). Tick
**Required** for each step your staff must never skip. **Room** is always
required. A required step cannot be skipped at the desk, and Kamra will not
check the guest in until it is done, whoever asks: the desk, the API or an
AI agent.

### Small things at the desk

- **Expected arrivals over several days:** on **In House**, the Arrivals tab
  has an **Until** date: pick up to two weeks ahead to see everyone due.
- **Market segment:** a booking can carry its segment (Corporate, Leisure,
  Group, MICE, Government, Wedding, Long Stay, Airline Crew, Complimentary,
  House Use). A company booking is Corporate unless you pick another.
- **Requests with a price:** at check-in, an extra bed, an airport drop or
  a special occasion can take a price; it goes on the guest's bill (an
  airport drop as **Taxi**). A wake-up call or dietary note is never charged.
- **Room change** shows the room type the guest is in now and the one they
  move to.
- **Folio:** when the guest has paid more than has been charged so far, the
  folio shows it as **Advance**, not as a negative balance.
- **Reservation numbers** restart each financial year: in India in April
  (RES-2026-… runs April 2026 to March 2027), elsewhere in January.

### Scan an ID

**Scan ID** fills the guest's details from the ID itself, so nobody types
a passport number.

- **Passport or ID card**: the two or three lines of letters and `<` at the
  bottom of the photo page. Kamra checks the check digits, so a misread
  line is refused instead of saved wrong.
- **Aadhaar** (Indian properties): the QR code on the card or the e-Aadhaar
  print. Only the last 4 digits of the Aadhaar number are kept.

Any USB or Bluetooth scanner that works in **keyboard mode** (most 2D
barcode scanners, and passport readers with a keyboard setting) works
with no driver: press **Scan ID**, then scan. On a tablet or Mac, **Use
camera** reads the QR with the camera instead. Always compare what was
read with the person at the desk, and still take the **ID picture** where
your register needs a copy.

### ID pictures: the guest's profile and each stay

An ID picture can be added on the check-in screen, on the booking, on the
registration card, by the guest in online check-in, or on the guest's
profile. When the guest is checked in, the picture is kept in two places:

- **On the stay**, for good. An old stay always shows the ID used then.
- **On the guest's profile**, which holds the latest one. The next check-in
  shows **ID photo received**, so there is nothing to take again.

If the guest brings another ID, press **Replace**: the new picture takes
over on the profile and the old stays keep the old one. A picture added on
the profile page is not copied to earlier stays.

Deleting the picture on a booking also deletes that same picture from the
profile. Only a Hotel Admin can delete one, unless you change **Delete id
picture** in the permissions.

Nothing is copied when the picture could be someone else's:

- **Two rooms at the same time.** If one person books both, each stay keeps
  only the ID taken for it. When a picture is taken, Kamra asks **Does this
  ID belong to (guest)?** **Yes, save to profile** keeps it on the guest's
  profile, so it does not need to be taken again for the other room or for
  future reservations. With **No, another person's**, or no answer, the
  picture stays on that booking only. This is asked at check-in and on the
  booking. An ID added on the registration card always goes on the guest's
  profile, so add only the guest's own there.
- **Sent online, not checked yet.** Press **Verify identity** first: the
  picture then goes on the profile.

If your property is on **Verify & Discard**, nothing is copied to the
profile and the picture is deleted at check-out. If you run several
properties, one that stores IDs does not copy the profile's picture while the
guest still has a stay at one that discards them.

### Check in a whole group

Open the group under **Front Desk → Groups & Blocks**. Under **What to do
next**, press **Check in all**, or on the **Guests** tab press **Check in**
with no rooms ticked (tick rooms to check in only those), and confirm. Every room arriving today goes in at
once; a room not given yet gets a free room of the booked type. If no
room is free for someone, they are listed and the rest still go in.

IDs, deposits and the registration card can then be finished room by room
with **Finish** on each row, while the group is already on its way up.

### Several stays at once from Today

On **Today**, tick the stays under **Arrivals** or **Departures** (or
**Select all**), then press **Check in**, **Cancel** or **Check out** in
the bar above the list. Cancel asks you to confirm and applies the
cancellation policy to each booking. Each stay goes through the same checks
as it would on its own, for example a room must be assigned to check in.
When Kamra finishes, it lists every stay with **Done**, or the reason that
stay didn't go through. One stay that fails never stops the others.

## Check in a walk-in

For a guest standing at the counter with no booking, use **Walk-in** in
the top bar. One screen books the stay, records the ID, assigns the room
and takes the payment. The check-in steps open right after.

1. Click **Walk-in** (or switch **New booking** to **Walk-in**).
2. Type the **Guest name**. If the guest has stayed before, pick them from
   the list so the stay joins their profile. Add the **Phone**.
3. Choose the **ID type**, type the **ID number** and check the
   **Nationality**. The ID types come from your country pack.
4. Pick the **Room type**, then the **Room**. The list shows rooms free
   tonight, clean ones first.
5. Set **Nights** and the party size. For a few hours' stay, switch
   **Overnight** to **Day use** and set the time slot.
6. Under **Payment**, pick how the guest pays and the **Amount collected**.
   It starts at the full total; lower it for a part payment, or set it to 0
   to put everything on the bill.
7. Click **Collect ₹2,940 and continue to check-in** (or **Continue to
   check-in** when nothing is collected).
8. The check-in steps open. **Who pays**, the **Room** and the ID you typed
   are already done; finish the rest and click **Check in to room 105**.

![The walk-in screen filled in: guest, phone, Aadhaar ID, Deluxe room 205, one night, and the live quote with Continue to check-in on the right](/img/front-desk/walkin.png)

If the room was just taken, or your till is closed, nothing is saved and
the screen tells you why. If you close the check-in steps before the end,
the booking stays booked with its room: click **Finish check-in**, or check
the guest in from **Today**.

## Check in and out automatically

For rentals without a reception, turn on **Check in arrivals automatically**
in Settings → Stay policies → Check-in & check-out (off by default).

- A Confirmed stay that has a room is checked in on its arrival date as soon
  as the property's check-in time has passed (on the property's own clock).
  A stay without a room is left as it is.
- A missing ID, registration card or payment does not block it. They stay
  open on the stay as check-in steps to finish later.
- The night audit does not mark No Shows for this property. Mark the few
  guests who never came with **No Show** on the stay; the dates go back on
  sale from then on.
- Each automatic check-in is written to the activity log as done by the
  system, with the reason "automatic check-in".

**Check out departures automatically** does the same on the departure date
after the check-out time. A stay that still owes money (or is owed a refund,
or has an open bill) is not checked out: it stays in house, a note is added to
the activity log, and staff settle it.

## Send the self check-in link

Guests can fill in their registration before they arrive: ID type and
number, a photo of the ID, address, arrival time, and a signature on the
registration card.

- **By hand:** on **Today**, click **copy check-in link** on the arrival
  row and paste it into your message to the guest. Hover the link first:
  it tells you whether to send it to the guest, the booker, or both. The
  link shows for confirmed arrivals that have not filled the form yet.
- **Automatically:** turn on **Pre-arrival message by email** or **on
  WhatsApp** in **Settings → Front Desk → Guest messages**. Each morning
  Kamra sends the link to guests arriving within **Send links this far
  ahead** (2 days by default).

![The guest's online check-in page on a phone: stay summary, ID type and number, ID photo, address proof, contact details, house rules and a signature box](/img/front-desk/precheckin.png)

When the guest submits the form, the arrival shows **Pre-checked-in**.
Before you hand over the key, compare the ID with the person: open the
booking (**Reservations** → click it) and click **Verify identity** in the
**Identity** card. After that, the guest can no longer change what they
sent.

### What else the guest can do on the link

![The guest's check-in link on a phone: Your bill with the amount left and Pay online, Add to your stay with add-ons, and Ask the hotel requests](/img/front-desk/guest-link-self-service.png)

The same link stays useful until the stay ends. Below the stay summary the
guest sees three things:

- **Your bill.** What they have paid and what is left to pay. If a
  payment gateway is connected (**Settings → Payments**), they type an
  amount, up to what is due, and click **Pay online**. The payment posts to
  the bill when the gateway confirms it, as with a payment link. When a
  company or group pays the stay, the guest sees and pays only their own
  bill.
- **Add to your stay.** The experiences you show on the booking page
  (**Revenue → Experiences**, **Show on the public booking page**). When
  the guest clicks **Add**, it goes on their bill at your price, with tax.
- **Ask the hotel.** Extra pillow, fresh towels, room cleaning, late
  check-out, or something else. Each request becomes a ticket in
  **Operations** with the **QR** badge, linked to the booking and room. A
  late check-out is only a request: you decide.

The link stops working when the guest checks out or the booking is
cancelled. If you change the booking's guest, the old link stops working
too.


## Send guest messages automatically

![Settings, Front Desk, Guest messages: the switches for each message by email and WhatsApp, and the booking confirmation subject and text](/img/front-desk/guest-messages-settings.png)

Kamra can message guests by itself at four points of the stay:

| Message | When it goes |
| --- | --- |
| Booking confirmation | When a booking is confirmed. |
| Pre-arrival message | Each morning at 09:00, to arrivals within **Send links this far ahead** who have not checked in online. It has the self check-in link. |
| Welcome at check-in | Within 15 minutes of check-in. |
| Thank-you at check-out | 10 to 25 minutes after check-out. The email has the invoice attached. |

To set them up:

1. Go to **Settings → Front Desk → Guest messages**.
2. Tick each message on **email**, **WhatsApp** or both. Email is off at
   first. The booking confirmation on WhatsApp is on at first when your
   WhatsApp line is Meta's, and off on another WhatsApp gateway.
3. Change the subject and text if you want. Click **Save**.

In the text you can use these placeholders. Kamra fills them in for each
guest:

| Placeholder | Becomes |
| --- | --- |
| `{guest_name}` | The guest's name |
| `{property_name}` | Your property's name |
| `{booking_ref}` | The booking number |
| `{check_in}`, `{check_out}` | The arrival and departure dates |
| `{room}` | The room number |
| `{checkin_link}` | The guest's self check-in link |
| `{invoice_number}` | The invoice numbers (check-out only) |

Good to know:

- Each guest gets each message **once** on each channel, even if a booking
  is confirmed twice or the job runs again. Every message is listed in
  **Stay Message** (Desk), with **Sent** or **Failed**. A failed message is
  not sent again; send it by hand.
- Email needs your outgoing email account. WhatsApp needs a WhatsApp
  connection. Without one, that channel is skipped.
- On a Meta WhatsApp number, WhatsApp sends your approved templates, not
  this text (see [WhatsApp](/whatsapp)). A template that is not set means
  no WhatsApp message.
- The stay's **Contact for this stay** decides who gets them. **Booker**:
  WhatsApp goes to the booker's phone and no email is sent, because Kamra
  has no booker email.
- These are messages about the stay, not offers. A guest who opted out of
  offers still gets them.
- Close the bills at check-out (the **Check out** dialog does this when your
  till is open), so the invoice is ready when the thank-you goes out.

## Ask for payment before arrival

Kamra can send guests a payment link before they arrive, for all of the stay
or a share of it. It is off until you turn it on, and it needs a live online
payment gateway.

1. Go to **Settings → Front Desk → Payment requests**.
2. Tick **Payment request by email**, **on WhatsApp** or both.
3. Set **Ask for this share of the stay**. 100% asks for everything still
   owed.
4. Set how many days before arrival to ask, and a reminder if you want one.
   Click **Save**.

To ask guests from one source differently, open **Settings → Booking sources**
and set **Payment link before arrival** on it: **Ask for a share** with its own
%, or **Do not ask**.

- Requests go out at 09:00, once per booking, with at most one reminder. A
  booking made after 09:00 is asked the next morning.
- What the guest has already paid counts. If it covers the share, nothing is
  sent.
- Bookings an OTA has collected, company bookings and group bookings are
  never asked.
- When the guest pays, the money is on the booking as an advance. Kamra does
  not cancel a booking that is not paid.
- The booking shows the date the guest was asked.
## Report foreign guests (Form III)

For hotels in India. Since 1 September 2025 Form C is called **Form III**
(Immigration and Foreigners Rules, 2025, rule 17). It covers every foreign
guest, OCI cardholders included.

1. **Online check-in** asks a guest with a foreign nationality for their visa
   or OCI card, where they arrived from, the purpose of the visit, the previous
   place of stay and the next destination. Indian guests never see it.
2. **At the desk**, the same questions are in the check-in, under the visa.
3. Open the **Registration card** and click **Form III**. Add what is still
   missing, including the visa of each other foreign guest in the room, and
   click **Save**.
4. Click **Print**. One page prints for each foreign guest.

Kamra does not send the form. Enter it on the government's immigration portal
within 24 hours of arrival, and the departure within 24 hours of check-out.

Under *Settings → Front Desk → Foreign guests*, **Ask in online check-in** is
**Optional** (the guest may leave it for the desk), **Required** or **Off**.

The rules ask you to keep the record for at least one year. With *Settings →
Privacy & data → Guest ID retention* on **Verify & Discard**, Kamra keeps a
foreign guest's passport and visa numbers for one year after check-out, then
cuts them to the last 4 digits. ID photos are deleted at check-out, and Indian
guests' numbers are cut at check-out, as before. Erasing a guest's data clears
the form too, so print it first if the year is not over.

## Complete the registration card

Every stay has a printable guest registration card (GRC). Open it from
**GRC** on an arrival row, from a room on the room board, from an
in-house guest, or with **Registration card** on the booking.

![The registration card for Priya Nair: guest and stay details on the printable card, and the registration checklist, documents and money on the right](/img/front-desk/grc.png)

1. Work down the **Registration checklist** on the right: **Guest ID on
   file**, **Address proof** (optional), **Occupants registered** and
   **Signature**.
2. Under **Documents**, click **Capture** next to **Guest ID** or
   **Address proof**. On a tablet or phone this opens the camera. The ID is
   kept on the guest's profile, and on this stay once the guest is checked
   in. A stay that is over keeps the ID it already had.
3. To correct the guest's nationality, click **edit** next to
   **Nationality**.
4. If the guest arrived or left at a different time than planned, click
   **edit** next to **Actual check-in** or **Actual check-out**. To move
   check-in earlier than when you checked the guest in (the guest arrived
   at 09:00 and you pressed Check-in at 12:15), type why and enter your
   cashier PIN (asked even if your hotel doesn't otherwise use PINs); it can't go back further than the day before the booked
   arrival. Neither time can be in the future or put check-out before
   check-in. Day-use
   hours are billed from the booked time, so this edit doesn't change the bill.
5. Below the card, fill the **Occupant register**: one row per person in
   the room, with their own ID. Click **Add occupant** for more rows, then
   **Save register**. Once a row is saved, **Capture ID** on that row takes
   the occupant's ID. A child's row asks for name and age only, unless your
   country's register needs children's IDs too.

   Guests sharing a room don't always arrive together. Each row has its
   own **Arrived** time: at check-in everyone already on the register gets
   the check-in time, and a guest added while the stay is in house gets
   the time they were saved. Correct it in the row, or press **Arrived
   now**. When one guest leaves before the others, set **Left** (or
   **Left now**). The GRC prints each guest's arrival, and the booking's
   **Stay** card lists who is in the room.
6. Click **Print GRC** and have the guest sign. A guest who signed online
   already has their signature on the card.

![The occupant register: full name, age, gender, nationality, ID type and number for each person, with Add occupant and Save register](/img/front-desk/grc-occupants.png)

The **Money** box shows charges, payments and the balance; **Open bill**
goes to the folio.

## Move a guest to another room

1. Open the move from any of these:
   - **Change room** on the registration card,
   - **Change room** (or **Assign room**) in the booking's **Room** card,
   - the guest's bar on the [tape chart](/reservations#move-a-stay-on-the-tape-chart).
2. Pick a room. **Same type** lists rooms of the booked type; **All types
   (upgrade)** shows every type. Free, clean rooms come first; booked rooms
   are greyed out.
3. Moving to another room type, choose the price under **Rate**:
   - **New room's rate**: the stay is priced as the new type.
   - **Keep current price**: the guest keeps the rate they booked, for
     example for a free upgrade. If the dates or the meal plan change later,
     the nights already booked keep that room rate and added nights are priced
     as the new type. A change to the guests, rate plan or extra beds prices
     the stay again, as does any change to a stay with a voucher, an amount
     rate plan or a holiday package.
   - **Enter a rate**: type a nightly rate agreed with the guest. Only
     Revenue Manager and Hotel Admin see this option.

   The price line at the bottom shows the difference and the new total
   before anything changes. The folio bills the price you chose.
4. Pick a reason (**Guest request**, **Upgrade**, **Maintenance**, **Noise
   / complaint**, **Other**), add a note if you like, and click **Move to
   303**.

![The Change room window with All types (upgrade) selected, room 303 picked, and the price line showing what the Suite adds to the stay](/img/front-desk/change-room.png)

When the guest is already in-house, the old room is marked Dirty for
housekeeping. Every move is written to the activity log with its reason.

## Check a guest out

Check-out is a short guided sheet. Open it from any of these:

- **Today → Departures**: **Check out** on the guest's row.
- **Today → Rooms**: tap an occupied room, then **Check out**.
- **Tape chart**: click the stay, then **Check out**.
- The booking's detail panel: **Check out**.
- The command palette (Ctrl+K or Cmd+K): type **check out** and the room
  number or the guest's name.

![The departures list with a Check out button on each row](/img/front-desk/departures.png)

The sheet shows only the steps this stay needs, in this order. A guest
leaving before the booked date starts with **Leaving early**:

0. **Leaving early.** Shows how many booked nights the guest won't use
   and what your **Early departure charge** makes of them: **No charge**,
   **One night** or **All unused nights**, each with its amount (room rate
   of those nights). Type the reason and press **Shorten the stay**. The
   stay now ends today, through the same path as changing dates on the
   booking, so the room goes back on sale, the channel manager is told and
   the price is worked out again for the nights stayed; check-out then
   bills only those nights, plus an **Early departure** line for the
   charge, on the bill that pays the room (the company's, when it pays
   the room). Each unused night is taxed as its room charge would have
   been, so nights in different tax slabs get one line per rate. The line
   is its own charge type, **Early Departure** (transaction code 1220,
   revenue group Other): it shows as other income on the flash and day
   reports, never as a room night, so occupancy, ADR and RevPAR count only
   the nights the guest stayed. Finance and Hotel Admins can pick a different charge for this
   stay; everyone else gets the property's policy. The booked date and the
   reason stay on the booking and show in the **Early departures** report.
   With the policy at **All unused nights** you can **Skip** the step and
   every booked night stays on the bill, as before; with any other policy
   the stay must be shortened before check-out.

![The check-out sheet on the Bill step: the amount to collect, who pays, the stay summary and the charges by type](/img/front-desk/checkout-sheet.png)

1. **Bill.** Every folio of the stay with its lines, as it will stand at
   check-out: nights the night audit has not posted yet are counted in.
   Restaurant or room-service orders and laundry that are not on the folio
   yet are listed here, each with a line on what to do:
   - a restaurant bill: **Post to room** adds it to the bill; **Settle
     separately** takes payment for it at the outlet instead.
   - laundry still at the laundry (Collected or In Process) can't be billed
     yet. When the bag is back at the desk, press **Bag is back: mark
     ready**, then **Hand back and post to room**.
   - laundry that is Ready: **Hand back and post to room** marks every
     piece returned and adds it to the bill.

   Open bills never stop the check-out. If one is still open at the
   **Check out** step, the sheet lists it under **Still not on the bill**:
   posted later, it lands on the departed stay's folio and has to be
   collected separately. Moving laundry along is for Front Desk and
   Housekeeping; a role that can't do it is told who can.
2. **Late check-out.** Only when the guest leaves after your check-out
   time. Enter the fee your hotel charges and press **Add late check-out
   fee**, or **Skip** to waive it. Kamra never suggests an amount.
3. **Company bill.** Only when a company with credit pays part of the
   stay. It shows which folio moves to the company's account (the city
   ledger) and the company's credit check. Tick the box once the guest
   agrees. If the company's credit is blocked, Finance or a Hotel Admin
   can type a reason to override it; the reason is logged with their name.
   If the company changed, press **Change company** here (or under **Who
   pays** on the first step); see
   [Bill a company](/billing#bill-a-company).
4. **Payment.** Only when money is still owed either way.
   - The guest owes money: pick the payment mode, add a reference if you
     like, and press **Collect**.
   - The guest paid too much: Kamra shows where the money comes from (a
     held security deposit, or a payment above the bill) and the mode it
     goes back by (the mode it came in by). Keep or change the reason and
     press **Refund**. A security deposit goes back through the deposit's
     own refund, so the deposit record and its ledger are released.
   - Damage to the room? **Withhold for damage** keeps part of the
     deposit first.

   Money goes through your till. If it is closed, the sheet shows **Your
   till is closed**: count the cash in the drawer, enter it as the
   **Opening float** (0 if it is empty) and press **Open my till**. You
   stay in the sheet. Front Desk, Finance and Hotel Admins can open their
   own till; you close it at the end of your shift under **Finance →
   Cashier**. The cashier PIN is asked when your hotel requires it.
5. **Guest moment.** Your hotel's check-out routine (ask for feedback, say
   goodbye). Tick each one, or **Skip**.
6. **Check out.** Press **Check out**. Front Desk and Hotel Admins can
   check a guest out. Finance can settle the bill in this sheet, but the
   **Check out** button stays off for them and says who can press it.
7. **Invoice.** Press **Close and generate invoice** for each folio (or
   **Generate all invoices**), then **View or print**. The invoice comes
   after check-out on purpose: check-out may still post the last night and
   move the company's share, and a folio invoiced before that is frozen.
   Issuing an invoice also needs your till open; the same **Open my till**
   card shows here when it is closed.

If anything stops a step, the reason shows inside the sheet next to that
step, with what to do about it (open the till, open the folio). A failed
step changes nothing, and the sheet reloads the bill after every action.

For a group, the sheet checks out one room at a time and lists the other
guests of the group who are still in house, each with its own **Check
out**.

After check-out the room is marked Vacant and Dirty, and housekeeping gets
a high-priority checkout clean. Every step (payment, refund, check-out,
invoice) is written to the activity log with the name of the person who
did it.

### Express check-out

For a guest whose bill is already paid, turn on **Express check-out**
(**Settings → Front Desk → Desk extras**). When the bill is settled and
nothing else stops the check-out, the **Bill** step of the check-out sheet
shows an **Express check-out** box:

1. Choose how to send the invoice: **Email**, **WhatsApp** or **Do not
   send**. For email, type an address or leave it blank to use the one on
   the guest's profile.
2. Press **Express check-out**. Kamra checks the guest out, closes each
   paid bill with its invoice number and sends the invoice.

Express check-out is refused while anything is owed or owed back, a
company's share goes to its account, or the guest is leaving early. Use
the steps of the sheet then. Your till must be open, as for any invoice.
The email carries the invoice as an attachment. WhatsApp sends the
**Template: invoice** message (guest, invoice number, total, property);
set it on the WhatsApp connection first ([WhatsApp](/whatsapp)).

### Undo a checkout

Checked out the wrong room, or the guest is staying after all? Open the
stay and press **Undo checkout**, then say why. The guest is in house
again in the same room:

- the invoice made at checkout is cancelled and kept in the cancelled
  invoice register (where the country needs it, a credit note is issued);
  the next checkout gets a new number
- a bill that went to the company's account comes off it
- the room is occupied again and the checkout clean is dropped

It works until the night audit runs. It is refused if someone else is in
the room, or if the company has already paid part of the bill; Finance
corrects those on the account.

## Log a turnaway

A guest asks for a room you cannot sell them: you are full, the rate is
too high for them, or a minimum stay stops it. Turn on **Log turnaways**
(**Settings → Front Desk → Desk extras**) and record it, so you can see
the demand you lost.

1. Open the booking screen and fill in the dates, room type and guests.
2. Press **Could not book? Log a turnaway**.
3. Pick the **Reason** and the **Source** (phone, walk-in, email and so
   on), then press **Log turnaway**.

The reason starts as **Sold out** when the room type has nothing left to
sell. No guest name or phone is kept. See them in **Reports → Custom
reports**, dataset **Turnaways** ([Reports](/reports)).

## Give and spend loyalty points

Turn on **Loyalty points** (**Settings → Front Desk → Desk extras**) and
set **Points earned per 1 of currency spent** and **Value of 1 point**.

- **Earn.** At check-out the guest earns points on what their own bills
  charged before tax. Company and group bills do not count. If the
  check-out is undone, the points come off again.
- **Spend.** On the guest's open bill, the **Loyalty points** line shows
  the balance and what it is worth. Type the points and press **Redeem**.
  The credit goes on the bill as an allowance with a voucher number. It
  cannot be more than the bill owes, and it does not change the tax on the
  charges.
- **Adjust.** Finance or a Hotel Admin can add or take away points, with a
  reason, on the bill or on the guest's profile (**Guests**, open the
  guest). The balance cannot go below zero.
- **History.** Press **Points history** to see every earn, spend and
  adjustment.

Points belong to one property.

## Look up a guest

**Front Desk → Guests** lists every guest with their bookings, stays,
nights, lifetime value and last stay. Search by name or phone, and **click a
guest to open their profile**. In versions up to 2.8.13 this menu is called
**Guest History**.

Kamra makes the profile when you take a booking for a new guest, so there is
nothing to add first.

- **Columns** picks which columns show. Your choice is kept in this
  browser.
- **Export** downloads the list as a CSV file with the columns you see.
  The list shows up to 200 guests, so search first for a longer list.

![The guest list: each guest with phone, bookings, stays, nights, lifetime value and last stay](/img/front-desk/guests.png)

The profile shows the guest's journey (every stay and event), with:

- **Book a stay** to start a booking already attached to this guest,
- **Documents**: the ID, its scan and the address proof. If a guest asks
  you to remove their ID picture, a Hotel Admin presses **Delete from all
  stays** here: it goes from the profile and from every stay. The name, the
  stays, the bills, the typed ID number and the ID pictures of other people
  in the room are kept,
- **Notes & preferences** and the **VIP** tick (VIP guests get a star on
  every screen),
- **Profile actions**: **Blacklist guest**, **Merge a duplicate**,
  **Anonymize profile** and **Export guest data**.

![A guest's profile: stay history, totals, notes and preferences, VIP, and profile actions](/img/front-desk/guest-journey.png)

## Thank guests after the stay

Kamra can send two messages to past guests: a **thank-you** the day after
they leave, and a **come-back** message some months after their last stay.
Turn them on in **Settings → Front Desk → After the stay**:

- **Thank-you and come-back messages**: **Off** (default), **Draft for
  review** or **Send**.
- **Send the come-back message after**: how many months after the last
  stay (default 6). A guest who is booked again does not get one.

Only guests who agreed to marketing get these messages (the **Offers on
WhatsApp** toggle on the guest, or the box on the booking page). Each guest
gets at most one thank-you and one come-back message per stay. A guest who
has stayed with you before gets different wording from a first-time guest.
The messages are in your booking page language.

They go by WhatsApp when the WhatsApp connection has the two templates (see
[WhatsApp](/whatsapp#step-4-register-your-message-templates)), otherwise by
email.

With **Draft for review**, nothing is sent on its own. The messages wait in
**Messages to review** at the top of **Front Desk → Guests**. Read
each one, then press **Send** or **Discard**. If the guest withdrew consent
since, **Send** does not send it.

## Change the rate of a guest in house

Extending a stay can change its rate: five nights may reach a long-stay
discount that four nights did not. Kamra never re-prices a night already
charged to the folio. Your property's rate-change setting decides what
happens to those nights:

- **Keep charged nights** (default): charged nights keep their rate; only
  the nights still to come take the new rate. The booking total and the
  folio stay equal. When you change the dates on the tape chart, the price
  line says how much the guest would have saved on the charged nights; you
  can give it back with an [allowance](/billing#correct-a-charge) and a
  reason.
- **Credit the difference**: when the new rate is lower, Kamra posts a
  **Rate Adjustment** credit for each charged night, dated today, on the
  folio the night went to, and credits a room levy that is a percentage of
  the rate on a **Room Levy** line, at the percentage it was charged at (a
  levy split between folios is credited on each in proportion).
  The credit is taxed at the night's original
  rate, even when the lower rate would fall in a lower tax slab: it
  corrects the original supply. A higher rate is never added to a charged
  night. Rate adjustments count as room revenue (ADR, RevPAR, flash) but
  not as rooms sold.
- **Correct back-dated rates**: dates change as with Keep. Finance or a
  Hotel Admin can then correct the charged nights from the folio, see
  [Correct charged nights](/billing#correct-charged-nights).

## Settings

| Setting | Where | Default | What it does |
| --- | --- | --- | --- |
| Check-in time / Check-out time | Settings → Stay policies | 14:00 / 11:00 | Printed on the GRC and the online check-in page. |
| Check in arrivals automatically / Check out departures automatically | Settings → Stay policies → Check-in & check-out | Off | See [Check in and out automatically](#check-in-and-out-automatically). With check-in on, the night audit marks no No Shows. |
| Guest messages (confirmation, pre-arrival, check-in welcome, check-out thank-you) | Settings → Front Desk → Guest messages | Email off; WhatsApp confirmation on for a Meta WhatsApp line, the rest off | See [Send guest messages automatically](#send-guest-messages-automatically). |
| Send links this far ahead | Settings → Front Desk → Guest messages | 2 days | How far ahead of arrival the pre-arrival message goes out. |
| Require pre-check-in before access details | Settings → Front Desk → Arrivals | Off | Holds back the **Access instructions** (door codes, Wi-Fi) until the guest has checked in online. |
| Guest ID retention | Settings → Privacy & data | Verify & Discard | Verify & Discard masks ID numbers to the last 4 digits and deletes ID photos at check-out. In India, foreign guests' numbers are kept for one year first. Store keeps them. |
| When a stay's rate changes after nights are charged | Settings → Stay policies → Rate changes in house | Keep charged nights | See [Change the rate of a guest in house](#change-the-rate-of-a-guest-in-house). |
| Security deposit | Settings → Stay policies → Deposits | 0 | A refundable amount to hold during the stay. When set, check-in has a **Deposit and advance** step. While it is held, the booking warns you before check-out. |
| Check-in steps | Settings → Front Desk → Check-in steps | See [The steps](#the-steps) | Which check-in steps are required. Required steps cannot be skipped and block the check-in until done. |
| Early departure charge | Settings → Stay policies → Cancellation & no-show | All Nights | What a guest leaving before the booked date pays for the unused nights: None, One Night or All Nights (room rate). Finance or a Hotel Admin can change it for one stay, with a reason. |
| Thank-you and come-back messages / Send the come-back message after | Settings → Front Desk → After the stay | Off / 6 months | See [Thank guests after the stay](#thank-guests-after-the-stay). |
| WhatsApp the guest when a charge is posted to the room | Settings → Front Desk → Guest alerts | Off | Sends the room charge template (see [WhatsApp](/whatsapp)) when a restaurant, laundry, minibar or desk charge reaches an in-house guest's bill. |
| Wi-Fi name, Wi-Fi password, Breakfast times, Emergency number, Anything else for guests | Settings → Front Desk → Guest info at check-in | Empty | Shown in the **Wi-Fi and stay info** step, to tell, print or send on WhatsApp. The password is never written to the activity log. |
| Log turnaways, House accounts, Express check-out, Loyalty points | Settings → Front Desk → Desk extras | Off | Turn each desk extra on. See [Log a turnaway](#log-a-turnaway), [Express check-out](#express-check-out), [Give and spend loyalty points](#give-and-spend-loyalty-points) and [House accounts](/billing#open-a-house-account). |
| Points earned per 1 of currency spent / Value of 1 point | Settings → Front Desk → Desk extras | 1 / 0.01 | How many points a guest earns, and what one point takes off the bill. |

## Good to know

- Check-in waits for the steps your property marks **Required**. With the
  defaults, that includes the ID for the guest and everyone staying.
- A walk-in always arrives today. For a future date, make a normal
  booking.
- A booking needs a room before check-in. Whole-villa stays check in as
  one unit.
- The balance on **Today** includes nights the night audit has not posted
  yet, so it matches what the guest owes at check-out.
- A room whose guest is due out today but still checked in is not offered
  for a check-in or a walk-in until that guest checks out.
- **Blacklist guest** is for Hotel Admins. A reason is needed both to add
  and to lift it, and it goes to the activity log.

## Troubleshooting

**"Cannot check out: … is still owed."** Use the **Check out** button:
its **Payment** step collects the amount. For a company that pays later,
transfer the balance to the city ledger on the folio.

**"Invoice … is issued, its charges are frozen"** at check-out. The folio
was invoiced before every night was posted. The check-out sheet says so on
its first step: open the folio, cancel the invoice, then check out. The
sheet issues the invoice for you afterwards.

**"Finish these check-in steps first: …"** A required step is not done.
Open the check-in from **Today** and finish the steps the message names.
To change which steps are required, see
[Choose which steps are required](#choose-which-steps-are-required).

**"… is required at this property and cannot be skipped."** Only optional
steps have **Skip**. Do the step, or ask a Hotel Admin to make it optional.

**"Room 204 cannot take charges to the room (set at check-in)."** The desk
blocked charges to the room. Take payment at the outlet, or open the
booking's check-in steps and allow charges in **Charges to the room**.

**"Assign a room before check-in."** The booking has no room. Use **Assign
room** on the booking or the GRC, or check in from **Today**, where you pick
the room in the same step.

**"NO_OPEN_SESSION: open your till under Finance → Cashier first."** You
tried to take money without an open till. The check-in, walk-in and
check-out sheets show **Your till is closed** with an **Open my till**
button in place: enter the opening float and press it. You can also open
it under **Finance → Cashier → My Till**, or set a walk-in's **Amount
collected** to 0. A small place with no cash drawer can turn tills off:
**Settings → Finance → Cashier controls → Take money through cashier
tills**. Payments and refunds are then recorded without a till; paid-outs,
cash drops, petty cash and currency exchange still need one.

**The Collect, Refund or Continue button is greyed out.** The reason is
written next to it: open your till, tick the company confirmation, write
an override reason, or take (or waive) the deposit.

**"Your role can't open a till."** Your role (for example Housekeeping or
Revenue) does not take money. Ask Front Desk, Finance or a Hotel Admin.

**"Checking a guest in is for Front Desk or a Hotel Admin."** Finance and
other roles can see an arrival but not check it in.

**A laundry bag shows "Still at the laundry".** It can't be billed until it
is back. Press **Bag is back: mark ready** when it is at the desk, then
**Hand back and post to room**. If the guest leaves first, check out
anyway: post the bag later from **Laundry** and collect it separately.

**"Room … is still occupied by … Check them out first, or choose another
room."** The guest before is still checked in to that room. Check them out
on **Today** (under **Departures**), or pick another room.

**The check-in panel says "No free room of this type for these dates".**
Every room of the type is taken. Open the [tape chart](/reservations#move-a-stay-on-the-tape-chart)
to move another stay or upgrade this one.

## For developers

The check-in steps are `kamra.checkin.checkin_flow` and one endpoint per
step (`save_guest_details`, `confirm_billing`, `assign_checkin_room`,
`sign_registration_card`, `issue_keys`, `log_checkin_requests`,
`set_room_charges`, `complete_checkin_step`, `skip_checkin_step`), then
`kamra.api.check_in`, which refuses while a required step is open
(`kamra.checkin.check_in_readiness` lists what is missing). The steps and
which are required live in the property's check-in SOP (`kamra.sop`). The
walk-in is `kamra.api.walk_in` (`defer_check_in=1` books and hands over to
the steps); check-out is `kamra.api.check_out` (with `early_reason` /
`early_fee` it shortens an early departure first); the early departure
on its own is `kamra.api.early_departure` and its plan is
`early_departure` in `kamra.api.checkout_context`; room
moves use `kamra.api.movable_rooms`, `kamra.api.room_move_preview` and
`kamra.api.move_reservation`. The Today layout is
`kamra.today_layout.get_today_layout`, `save_today_layout`,
`reset_today_layout` and `save_today_layout_default` (Hotel Admin). AI agents use the `front_desk_today`,
`check_in_readiness`, `check_in`, `check_out`, `early_departure`, `move_room`, `guest_lookup`, `guest_journey` and
`update_occupants` tools. The desk extras are `kamra.desk_extras`:
`log_turnaway`, `express_check_out`, `loyalty_account`, `redeem_points`
and `adjust_points` (each refused while its setting is off). See [MCP tools](/mcp-tools) and the
[API reference](/api-reference).
