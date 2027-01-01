# F&B - restaurant POS and kitchen

The F&B module runs your restaurants, bars and room service: captains take
orders on the **Restaurant POS**, the kitchen works from the **Kitchen
display** and **kitchen printers**, and bills are settled at the outlet or
posted to the guest's room. Front Desk, Finance and F&B Manager staff can
use the POS; Hotel Admin, Finance and the F&B Manager set it up.

**The F&B Manager role** runs the restaurant side without the rest of the
hotel. They open the whole F&B app (POS, kitchen display, menu, outlets,
tables, waiter list, F&B dashboard, kitchen stock read-only, F&B reports
and the F&B pack), change **Settings → F&B**, and approve voids of food the
kitchen has started. They don't open folios, the cashier till, Finance,
the front desk or Revenue. Give the role under **Settings → Staff &
access**; like every role, it reaches only the properties ticked there.

![The restaurant POS: open bills along the top, the menu by category in the middle and the running bill for Table T2 on the right](/img/fnb/pos-bill.png)

## Before you start

1. **Turn the module on.** **Settings → F&B → Module on**. When it's off,
   the F&B screens and the F&B tools for AI agents are hidden.
2. **Add your outlets.** **F&B → Outlets → New**: a name, the type
   (Restaurant, Room Service, Bar, Spa, Other), the tax rate, and the
   tables. Write one table per line as `name:seats`, and group them with an
   area in brackets:

   ```
   [Main Hall]
   T1:2
   T2:4
   [Patio]
   P1:2
   ```

   ![An outlet record with its name, type, tax rate, the KOT on send setting and the Waiters list](/img/fnb/outlet-form.png)

   Under **Waiters** on the outlet, add the people who serve there. The
   till offers them first in its **Waiter** box; they don't need a login.
   Hotel Admin, Finance and F&B Manager keep this list.

3. **Set the menu master lists (once).** **Settings → F&B → Menu master
   lists**: allergens and dietary tags (Egg, Dairy, Nuts…), prep stations,
   courses and category suggestions. Edit the lists here; every **New Menu**
   form and the kitchen display use them. Add Egg, Jain, Gluten-free or
   whatever your kitchen needs - no code change.

4. **Build the menu.** **F&B → Menu**. Each dish has a price, an outlet, a
   category, veg or non-veg, a photo, a **course**, a **prep station**, and
   **allergen chips** from the master list. The station decides which kitchen
   printer gets the dish and which station filter shows it on the kitchen
   display. To load a whole menu at once, use **Bulk upload** on the Menu
   screen: upload a spreadsheet, check the preview, then run it. For milk,
   size or extras on a dish, see [Choices on a dish](#choices-on-a-dish).
   A dish can be a **package**: set Package components so one tap posts
   every part, each at its own tax rate. A German breakfast is food at 7%
   and drinks at 19%. Voiding one part voids the package.

   ![The menu list: each item with its outlet, category, price and whether it is available, with Recipes, Bulk upload and New](/img/fnb/menu.png)

5. **Decide how KOTs reach the kitchen.** See
   [Kitchen printers](#kitchen-printers) and
   [Auto-accept and print](#auto-accept-and-print-kot) below. With nothing
   set up, the kitchen works from the kitchen display and each till can
   print its own KOTs.

## Take an order and send it to the kitchen

1. Open **F&B → Restaurant POS** and pick the outlet at the top.
2. Press **New Bill** (or **F2**). Choose **Dine In**, **Room Service**,
   **Takeaway** or **Delivery** at the top right.
3. For dine-in, pick the table (from the table map or the **Table…**
   list) and the number of guests. For takeaway and delivery, enter the
   customer's name and phone, and the address for delivery.
   Type the **Waiter** who serves the table if it is not you. Names used
   before are suggested. Left blank, the bill shows the captain who took
   the order. You can change it on a running bill.
4. Tap dishes to add them. Use **+** / **−** on a line to change the
   quantity, and add an instruction to a line ("less spicy") if needed.
5. Press **Send to kitchen** (or **F6**). The order gets a KOT number, shows
   up on the kitchen display, and prints where your printers are set up.

![Taking a dine-in order for table T7 and sending it to the kitchen](/img/fnb/send-order.gif)

The bar under the menu shows what happened: *"KOT 4 sent to Main kitchen"*,
or *"KOT 4 printed and on the kitchen display"* when the till prints it.

**Another round** on a running bill: open the bill (tap its tile, or **F3**
to cycle through open bills), add the dishes and press **Send round**.
Only the new lines go to the kitchen.

Dishes you add to an open bill but don't send **stay with that bill** when
you open another one, leave the till or reload it, and the bill is marked
**1 not sent**. They are kept on that device only. **Settle** asks about
them. If the bill is closed on another till first, they are removed and the
till says so. A new order you haven't saved is not kept.

**Hold a bill** without sending it (**F5**) when the guests are still
deciding. It stays in **Open bills → Open, not sent to kitchen**, with how
long it has waited. After 15 minutes (change it in **Settings → F&B**) the
bill turns red on the till and a red dot shows on **Orders**, so a
forgotten order gets sent or cancelled. Night Audit lists it as *open, not
sent to kitchen*.

## Choices on a dish

Choices are what the captain asks when a dish goes on the bill: which milk,
how much ice, any extras. Each choice can add to the price. Finance, F&B
Manager and Hotel Admin set them up on **F&B → Menu → Choices**.

1. Press **New group** and name it (Milk, Size, Extras). A group belongs to
   one outlet.
2. Tick **Must choose** if the dish cannot go on the bill without an answer.
   Tick **Several choices allowed** if the guest may take more than one, and
   set **Most choices** (0 means no limit).
3. Add the choices. Each has a name and what it adds to the price (0 is
   free). A choice that uses stock (an extra shot: 18 g of beans) has a
   **Uses stock** button: add its ingredients, and they leave stock with the
   dish's recipe when the KOT is sent.
4. Under **Dishes that ask for it**, tick the dishes of that outlet. The
   search box and **Tick all shown** pick a whole category at once.
5. Press **Save group**.

You can also pick a dish's groups from the dish itself: open it on **F&B →
Menu**, click groups under **Choices** at the bottom of the form to add them
(click one again, or its ×, to take it off - the same as the allergens), then
**Save**. Both ways change the same list, so they always agree. The form shows
the groups of the dish's outlet only; move a dish to another outlet and the
old outlet's groups come off it.

On the till, a dish with a **Must choose** group opens its choices first. A
dish with only optional groups is added at once; its line has a button to add
choices before you send it. The line's price is the dish's price plus its
choices, and the same dish with different choices is a separate line.

The kitchen display, the KOT and the bill show the choices under the dish.
The bill keeps what was sold: renaming a choice or changing its price later
does not change a bill that is already written, and deleting a group takes it
off every dish without touching past bills. A line that was already sent
cannot change its choices; void it and add it again.

Bulk upload does not set choices. A group with no choices is not asked for,
so it never blocks a dish.

## Guest QR ordering

![Guest QR ordering switched on for an outlet: the outlet's QR code, its link, the number of table codes and Print QR codes](/img/fnb/outlet-qr-ordering.png)

Guests can order from their phone. They scan a QR code, see the outlet's
menu and send an order. They do not pay on the page.

To turn it on, open **F&B → Outlets**, open the outlet and switch on
**Guest QR ordering**. Press **Print QR codes** to print one code for the
outlet and one for each table in the outlet's table list. Put each table
code on its table. Switching it off makes every printed code stop working;
switching it on again makes new codes.

A guest at a table sends the order to that table. A guest who wants food
in their room gives their room number and last name, and Kamra checks that
they are checked in. A checked-in guest also sees **Order food and drinks**
on their online check-in page, which orders to their room without typing.

Anyone who knows a room number and the guest's last name could type them,
so an order sent that way is marked **Room charge not verified** in the
POS. Call the room to confirm it before you charge it to the room. An order
sent from the guest's stay page is verified and has no mark. To take room
orders only from the stay page, switch on **Room charge needs the guest's
stay link** under **Guest QR ordering** for the outlet. It is off by
default; table orders are not affected.

![The guest's order page on a phone for table T4: the menu by section and Your order with two dishes and Send order](/img/fnb/guest-order-page.png)

The order shows in the POS under **Open, not sent to kitchen**, marked
**QR**. Open it, check the dishes and press **Accept and send**: it goes to
the kitchen like any KOT. Press **Decline** to cancel it with a reason. A
guest can send at most 10 orders an hour from one phone.

![A QR order in the POS: the note that a guest sent it, the Accept and send and Decline buttons, and the dishes not sent yet](/img/fnb/pos-qr-accept.png)

## The table map

Each table tile shows its state: **Vacant**, **Running** (bill open, not
sent), **In kitchen**, **Ready**, **Reserved** or **Cleaning**, with the
running total, guests and minutes since the order. Filter by area (Main
Hall, Patio…) or search a table.

- **Several bills on one table.** Two parties sharing a table each get
  their own bill: open the table and press **+ bill**.
- **Temp tables.** **+ Temp table** names a table on the spot (a walk-in
  on the lawn). It shows as a tile until it's settled.
- **Reservations.** **+ Reserve** books a table for a guest, phone, party
  size and time. The tile shows "Res 19:30" from an hour before (you can
  change the window in **Settings → F&B**), with **Seat**, **No-show** and
  **Cancel** actions.
- **Cleaning.** A settled table turns to **Cleaning** until someone marks it
  clean, or 30 minutes pass.

## Settle a bill

1. Open the bill and press **Settle** (or **F4**). If anything on the bill
   hasn't gone to the kitchen, the till asks first: **Send to kitchen**,
   **Don't send** (settle without sending) or **Back**. Items you added but
   hadn't sent go on the bill with either of the first two, so they are
   charged. A new order you settle straight away is sent without asking.
2. Pick how the guest pays: **Cash**, **Card**, **Bank Transfer** or your
   country's instant mode (**UPI** in India, **QRIS** in Indonesia, **Alipay** or **WeChat Pay** in China). Or post it to an
   in-house guest's room with **Charge to room**.
3. **Print bill** prints the bill on the till's printer, with the tax split
   your country uses. The bill shows **Served by** (the waiter, or the
   captain) and **Cashier** (whoever took the payment or closed the bill),
   by name.

- **Room charges** need a guest who is checked in to that room. A room
  with nobody in house is refused - take it as a walk-in bill instead.
  The bill posts to the guest's folio when it's delivered; alcohol always
  goes to the guest's own folio, never to a company paying for the room.
- **Room charges blocked at check-in.** If the desk turned off room
  charges for a stay, the room shows *(no room charges)* in every room
  list and cannot be picked, and the guest panel says so. Take payment at
  the outlet. The server refuses the posting too, so no till can get round
  it.
- **Wrong room?** Open the bill and press **Move to room**, pick the
  right room and say why. The charge leaves the first guest's bill and goes
  on the right guest's, with liquor kept off a company bill. This works the
  same business day the bill was posted; after the night audit, Finance
  corrects both bills instead.
- **Bill to a company.** A company that pays later (its staff eat, the
  company is invoiced) can take the bill on its account. In the **Settle**
  window, under **Bill to a company**, pick the company and press **Bill to
  company**. A supervisor approves: a Hotel Admin, Finance or F&B Manager
  signed in on the till, or one who picks their name and types their PIN.
  The bill goes on the company's account in **Receivables**, with its own
  invoice number, and shows on the company's statement and aging like any
  other bill. The printed bill names the company, its tax ID and the
  invoice, with a line to sign.
  - Only companies with an open account on credit, not restricted, are
    listed. Finance opens the account in **Receivables**.
  - Credit control runs as at check-out: over the credit limit or with
    overdue bills, the till warns or refuses. Finance or a Hotel Admin can
    override a refusal with a reason.
  - A bill on a room can't go to a company. Post it to the room instead.

  ![The Settle window for table T7: cash, card, UPI and bank transfer, Charge to the guest's room, and Bill to a company with Northwind Analytics picked](/img/fnb/settle-bill-to-company.png)

- **Split** moves chosen items onto a new bill, with their kitchen status
  kept. The totals always add up to the original.
- **Discounts**: **Add discount** takes an amount off the bill.
- **Complimentary** (NC, no charge) needs the name of whoever authorised
  it, and takes an optional reference (the occasion, a complaint). The KOT and bill print "NC - NO CHARGE", and the bill
  closes at zero without touching a folio.
- A dine-in or takeaway bill can't be closed unpaid, and serving it
  doesn't settle it. To close a bill nobody will pay, cancel it (below).

## Menu prices that include tax or the levy

Some outlets print prices the guest pays as they stand. Each outlet has two
switches (**F&B → Outlets**), both off to start with. They read like the room
ones under Settings → Finance.

| Switch | On |
| --- | --- |
| **Menu prices include tax** | Your menu prices already contain the tax and Kamra backs it out. |
| **Menu prices include the levy** | Your menu prices already contain the levy and Kamra backs it out. |

For a dish at 100,000 with 10% tax, a 10% levy and the levy taxed: both on, the
guest pays 100,000; one on, 110,000; both off, 121,000.

- The till buttons and a new bill's lines show the menu price. A saved bill and
  its print read like a room bill: lines before tax and levy, then the levy,
  the tax and the total.
- With both on, the total is exactly the menu price.
- A discount is money off what the menu says.
- A bill keeps the switches it was started with, even if the outlet is switched
  while it is open. The percentages follow the outlet until it is closed.
- Recipe margins are worked on the price before tax and levy.
- Not available where every bill is e-invoiced (Saudi Arabia).

## Cancel a bill, remove or void an item

What you can undo depends on what the kitchen already has. Each line on
the bill says **not sent**, **In kitchen** or **Prepared**.

| The bill | What you do | Who |
| --- | --- | --- |
| Nothing sent to the kitchen | **Cancel** with a reason. The table is free at once. | The captain |
| A line not sent yet | The bin icon on the line takes it off. No reason needed: nothing was cooked. | The captain |
| Lines the kitchen has | **Void** the line, or **Cancel** the bill, with a void reason and a supervisor's approval. | A supervisor |
| Billed to a company | Open the bill in **Orders** and press **Cancel bill**, with a reason and a supervisor's approval. A credit note takes it off the company's account. Once the company has paid any of it, Finance corrects it in **Receivables**. | A supervisor |
| Paid, posted to a room or NC | Closed. A bill paid at the outlet can be [refunded](#refunds); a room bill is corrected on the room's bill. A bill on the wrong room moves with **Move to room** the same day. | Supervisor / Finance |

**When an app approves voids.** If your hotel has a
[connected app that approves voids](/connected-apps#take-over-approvals),
a void of food the kitchen has goes to that app. The till says **Sent for
approval**, and the line shows **Void waiting for approval** until the app
answers. A cancelled bill stays open until then.

**Nothing sent yet.** Open the bill, press **Cancel**, type why ("guests
left before ordering") and press **Cancel bill**. The bill closes as
cancelled, the reason and your name stay on it, and the table goes back to
vacant.

**The kitchen already has items.** Food the kitchen has started is never
deleted. When you cancel the bill, or void a line with the cross icon:

1. Pick a void reason (the same list the front desk uses for folio voids)
   and add details if you like.
2. A supervisor approves. A Hotel Admin, Finance or F&B Manager user picks their name
   and types their own cashier PIN on your till. A supervisor signed in on
   the till approves with their PIN pad.
3. The lines stay on the bill, struck through, with who voided them and
   who approved. A **VOID** slip prints where the KOT printed (see
   [Settings](#settings)), and the kitchen display keeps the ticket, marked
   cancelled, until the cook acknowledges each line. Cooked food that is
   voided counts as wastage in kitchen inventory.

A wrong supervisor PIN is refused and counts towards that supervisor's PIN
lock. Supervisors set or change their PIN from the account menu (**Set my
cashier PIN**), or the first time a money action asks for it.

Every cancel and every void is in **Reports → Voids & Allowances** as
*POS bill cancelled* or *POS void*, with who did it, who approved it and
why, and on the F&B dashboard.

## Refunds

A bill **paid at the outlet** can be refunded from the bill view (**Orders**
or **Order history**): press **Refund**.

1. Pick **Whole bill** (everything left), **Chosen items** (quantities) or
   **An amount**. Items give back their share of what was actually paid,
   discount, service charge and tax included; the refund of the last item
   takes whatever is left, so a full refund equals exactly what was paid.
2. Pick the reason (**Other** needs a note) and how the money goes back: cash
   for cash, the card machine for a card, otherwise the same way by hand,
   cash or a bank transfer.
3. The refund is approved by someone with the **Approve refunds** right
   (Hotel Admin, F&B Manager, Finance and System Manager at first). The
   property's **Require cashier PIN on money actions** setting decides
   whether an approver signed in on the screen types a PIN:

   | Signed in | Setting off | Setting on |
   |---|---|---|
   | Someone who can approve | Refunds directly, no PIN | Types their own PIN |
   | Someone who can't (Front Desk, say) | An approver picks their name and types their PIN | The same |

   An approver sets their PIN at any time from the account menu, **Set my
   cashier PIN**, whether the setting is on or off: without one they can't
   approve at someone else's screen. AI agents can't refund.

- The money comes out of **your own open till**, even if the sale's till is
  closed. Without tills, the refund record is the money record.
- Hand over what the button says. If another refund on the bill changed the
  figure meanwhile, nothing is paid: the window shows the new one to confirm.
- If the connection drops, press again: the same refund is never paid twice.
  Once the window shows it went through, close it before refunding more.
- Items with [their own stock](#items-with-their-own-stock) can be ticked
  **Back to stock**: the item itself returns, not what its choices took.
  Dishes made from a recipe never return stock.
- The bill shows **Partly refunded** or **Refunded** and lists each refund,
  with a slip to print. A refund can't be edited or deleted, and the bill's
  payment mode can no longer be changed.
- Reports count a refund on the day the money went back: the F&B dashboard,
  order history and its CSV, guest spend, the night audit's outlet figures,
  profit and loss, custom reports (**POS refunds**) and **Voids &
  Allowances**. Saudi sites issue a credit note per refund.
- Bills paid before refunds existed can be refunded when the till records
  what they took (or, without tills, at the tax rate on the day of the
  upgrade). A room-charged bill is corrected on the room's bill instead.

## Orders list

Press **Orders** at the top of the till. A panel slides over the till, so
you never leave the POS.

- **Today by default**, newest first, with each bill's table or room, who
  it was for, amount, time, KOT number and state: **Not sent**, **In
  kitchen**, **Paid**, **Posted to room**, **Billed to company**,
  **Complimentary**, **Closed** or
  **Cancelled** (with its reason).
- **Bills still open from earlier days** show at the top of today's list,
  marked with the day they were opened.
- **Search** by bill number, KOT number, table, room, customer name or
  phone, or the in-house guest's name. Tap a state to show only those.
- **Pick another day** with the date box.
- **Staff** shows who served each bill and, once it is closed, the
  cashier.
- **Tap a bill.** An open bill opens on the till. A closed one opens
  read-only, with its lines, voids and who approved them, each line's
  kitchen times (ordered, started, plated, picked up), and **Reprint
  bill**.

The list only shows this outlet's bills.

## Who the bill is for: the guest panel

The line under the table name on the bill says who the bill is for. Tap it
to open the **Guest** panel.

**In-house guest** (room service, or a dine-in bill charged to a room):

- name and VIP star, room number and stay dates
- whether the stay can take room charges, as decided at check-in
- the guest's notes (preferences, allergies) and the bill's allergy note
- what they had at this outlet before, with dates and amounts

**Walk-in or outside visitor:** type a phone number or a name.

- Matches come from the same guest records the front desk uses. Each shows
  the last digits of the phone, how many bills they have here, and whether
  they are in house now. Tap one to attach it to the bill.
- **Add a new customer** keeps only a name and a phone. A phone that is
  already on file (typed with or without the country code or spaces)
  reuses that guest instead of making a second one.
- Once attached, the panel shows their notes and their past visits and
  bills here. **Remove from bill** takes the customer off.

What the till shows is only what service needs. Phone numbers show their
last four digits (supervisors see the full number). ID documents, email,
address, date of birth and nationality never show on the POS. A guest is
visible only where the hotel's property access allows it.

## Run the kitchen display

Open **F&B → Kitchen Display** on a screen at the pass. Every sent order
appears as a ticket, newest chiming in (turn the sound off with **Sound
on**).

![The kitchen display with three tickets: one being cooked and two waiting to start](/img/fnb/kitchen-display.png)

1. Filter by outlet and by station (**Kitchen**, **Tandoor**, **Bar** …) so
   each section sees only its own dishes.
2. Press **Start** when the kitchen starts cooking. The ticket shows
   **WAITING** until then, and the cook's clock runs from the moment the
   order was sent. Another round on the same ticket waits for its own
   **Start**. If nobody presses **Start** within 10 minutes, the card
   flashes and the screen sounds a two-tone alarm for about six seconds,
   once per ticket (and once more for a later round). Tickets already late
   when you open the screen don't ring. It follows the same **Sound on**
   switch: turning sound off stops an alarm that is playing.
3. Press **Mark ready** on each dish, or **All ready** for the ticket. The
   POS tile turns **Ready** so the captain knows to pick it up.
4. On the till, the dish shows **Ready at the pass**. The waiter taps
   **Picked up** on the line when they take it.
5. Bumped a dish too soon? Press its **Ready** button again, or open the
   ticket and press **Recall** for all of them. It goes back to cooking and
   its ready and pickup times are cleared.

A ticket with every dish ready says **READY** and stays for 15 minutes,
after the tickets still cooking, so a wrong tap can be undone.

Paying a bill, charging it to a room or making it complimentary doesn't
take its ticket off: it stays until its dishes are ready. On such a closed
bill, dishes never sent don't show, unfinished dishes drop off 12 hours
after they were sent, and undo works only while the ticket is on the
screen. A bill refunded in full leaves the screen.

![Starting a ticket and marking it ready on the kitchen display](/img/fnb/kitchen-flow.gif)

Tickets age from green to amber to **LATE**. Each card shows the table,
guests, who serves it, when it was sent and started, the stations
involved, and instructions in red. If the
order has an allergy note, dishes whose allergens match are highlighted;
treat it as a reminder, not a guarantee. A line voided after it was sent
shows an alert on the ticket.

If an order is sent one course at a time (an AI agent or the API can do
this with a course), the held courses show on the ticket with a **Fire
mains** (or starters, desserts) button for the kitchen to send when
ready.

## Auto-accept and print KOT

For a busy kitchen that doesn't want to press **Start** on every ticket:
**Settings → F&B → Kitchen orders (KOT) → Auto-accept and print KOT**.
When a captain sends an order, the KOT prints at once and the ticket shows
on the kitchen display already started. Off (the default), the kitchen
presses **Start** and each till decides whether to print with its **KOT
printer** switch.

![Settings → F&B: auto-accept and print KOT, and void slips](/img/fnb/settings-kot.png)

Each outlet can override this under **F&B → Outlets → KOT on send**:

| KOT on send | What happens when an order is sent |
| --- | --- |
| Use F&B setting (default) | Follows Settings → F&B |
| Auto-accept and print | Prints the KOT and marks the ticket started |
| Kitchen presses Start | The kitchen accepts each ticket; the till's printer switch decides printing |

So the bar and room service can auto-accept while the main restaurant's
pass still starts each ticket by hand. A second round on the same bill
prints its own KOT but doesn't reset the first one's start time.

## Ring a device for new orders

The kitchen display chimes only while it is open on a screen. To ring a
phone or tablet that is asleep or showing something else, turn on
**Settings → F&B → Kitchen orders (KOT) → Alert kitchen devices for new
orders**. It needs an `https` address, and the server's
`scheduler_tick_interval` set to 60: Frappe's default tick is 4 minutes, so
the rings would come that far apart.

Each device turns it on once: open **F&B → Kitchen Display**, press **Turn
on alerts** in the amber bar and allow notifications. The bar then reads
**This device rings for new orders.** On an iPhone, add the app to the Home
Screen and open it from there first, or the browser can't ring.

- The device rings when an order is sent to the kitchen, then once a minute
  while a dish still waits for **Start**, 10 times at most. A later round on
  the same bill starts its own ten.
- With **Auto-accept and print KOT** on there is no **Start** to press, so
  each order rings once.
- The alert names the table, room or order type, the KOT number and the
  outlet, never a guest's name, because it can show on a locked screen.
  Tapping it opens the Kitchen Display.
- Only people who are allowed to take orders at that property ring. An order
  that is cancelled or refunded in full stops ringing.
- Pressing **Start** stops the rings. If nobody has by the 10th, F&B gets a
  notification (**Nobody has started the kitchen order**).

This works beside the screen's own alarm above: the phone rings in the first
ten minutes wherever it is, and the open screen sounds its alarm and
flashes the card at 10 minutes.

## Kitchen printers

Without kitchen printers, a KOT prints on the till that sent it. Set up
kitchen printers to send each KOT to the printer that cooks it, whichever
till sent the order: two restaurants can share one kitchen printer, the
bar's drinks can print at the bar, and the tandoor can have its own.

![F&B → Printers, with a main kitchen printer and a bar printer, both printing](/img/fnb/kitchen-printers.png)

### Add a printer

1. **F&B → Printers → Add printer.**
2. Name it ("Main kitchen") and choose the **Connection** (see below),
   **Paper width** (80 mm or 58 mm) and **Copies** (1-3).
3. Optionally pick a **Fallback printer**: where its tickets go if it
   fails.
4. Under **Prints KOTs for**, tick what it prints: **All stations** for an
   outlet, or single stations. Tick the same outlet and station on two
   printers to print a copy on each.
5. **Save printer**, then **Test print**.

![Adding a tandoor printer that prints the restaurant's tandoor dishes](/img/fnb/printer-setup.gif)

![The printer form: name, connection, paper, copies, fallback and the outlets × stations grid](/img/fnb/printer-form.png)

When an order is sent, Kamra splits it by each dish's station and sends
each printer only its own lines, with the outlet, station, table and KOT
number at the top. Lines no printer is set up for print at the till as
before.

### Connect the printer: print station

Works with any printer - USB, network (LAN/Wi-Fi) or Bluetooth - and with
Kamra in the cloud.

1. Put a device next to the printer (a tablet, mini-PC or old laptop) and
   install the printer on it as its **default printer**.
2. Start Chrome on that device with silent printing
   (see [Print without a dialog](#print-without-a-dialog)).
3. Sign in, open **F&B → Kitchen Display**, and in the header choose
   **Print for → Main kitchen**.

![The kitchen display header set to print for the main kitchen printer](/img/fnb/kitchen-print-for.png)

That screen now prints the printer's tickets as soon as they're sent, and
still works as a kitchen display. The choice is saved on the device. A
green dot means it's printing; **F&B → Printers** shows
"A kitchen screen is printing for it".

One device prints for one printer. Three printers need three devices, or
three Chrome profiles on one computer, each with its own default printer.
Because the kitchen screen connects out to Kamra, the printer can be
anywhere with internet - a central kitchen in another building works the
same as one next door.

### Connect the printer: direct IP

When Kamra runs on a server **on the hotel's own network**, it can send the
ticket straight to a network thermal printer (ESC/POS on port 9100). Choose
**Direct IP** and enter the printer's IP address and port. A Kamra server in
the cloud can't reach a printer on a private network (`192.168.x.x`); use a
print station there.

### When a printer fails

- A ticket a printer couldn't print moves to its **fallback printer**,
  marked "for Bar". Without a fallback it stays failed; reprint it from
  the bill.
- A ticket a print station took but never confirmed is offered again
  after a minute.
- Finished print jobs are kept for 7 days for reprints and disputes, then
  deleted, because tickets carry guest names and delivery addresses.

## Print without a dialog

A browser normally shows a print dialog for each ticket. On tills and
print-station devices, start Chrome with `--kiosk-printing` so tickets go
straight to the default printer. The POS shows a one-time tip if it sees a
print waiting on a dialog.

- **Windows:** right-click the Chrome shortcut → **Properties**, and add
  ` --kiosk-printing` at the end of **Target**. Close every Chrome window,
  then start Chrome from that shortcut.
- **macOS:** quit Chrome, then in Terminal run
  `open -a "Google Chrome" --args --kiosk-printing`.
- Set the thermal printer as the system's default printer, with 80 mm (or
  58 mm) paper and no margins.

## Ingredients

**F&B → Ingredients** is the store cupboard master: name, unit, category,
cost per unit and whether it is active. Add ingredients here before you
stock them or put them on a recipe.

- **Unit** is the one unit stock, recipes, counts and wastage use: kg, g, L,
  ml, pc, or any short word such as *shot* or *slice*. It locks once the
  ingredient has stock history or is on a recipe, because the quantities
  already stored are plain numbers in that unit.
- **Buying unit** (optional) is how it is bought, such as a *box* holding 24
  pc or a *sack* holding 25,000 g. Fill both the name and how many it holds.
  You can change it later; past deliveries keep the size they came in.
- **Cost / unit** is what one stock unit costs. It is updated as stock is
  received (see [Ingredient cost](#ingredient-cost)); change it here to set
  it yourself. Saving the form without touching the cost leaves it as it is.

### Made here (semi-finished)

Something your kitchen makes first and uses later, such as a syrup or a
sauce, can be **made here**. Tick **Made here (semi-finished)**, say how much
**one batch makes** (in its unit) and list what a batch is **made from**, for
example 1,000 ml of syrup from 500 g sugar and 600 ml water.

- It is made from **bought** ingredients only: one made item cannot go into
  another. Dishes and banquet dishes then use the syrup like any ingredient,
  so selling a latte takes syrup stock, not sugar.
- Its **cost** is worked out from the recipe and cannot be typed: the cost of
  one batch divided by what it makes. It follows when a part's cost or the
  recipe changes, a moment after the change is saved. While any part has no
  cost it has none, and the recipe screen names the part.
- It **cannot be received** as a delivery. If you sometimes buy it ready, keep
  the bought one as a second ingredient.
- **Made here** cannot be switched once there is stock history, and the unit
  locks while it has a recipe.

**Record a batch** with **Produce** in Kitchen inventory: pick the outlet,
what was made, how much, and when. The window shows what it will use and
warns when there is not enough; it still saves, and that stock goes below
zero. The batch adds the made quantity and takes each part in proportion (to 3
decimals). Producing needs the right to manage stock.

## Kitchen inventory

**F&B → Kitchen Inventory** is stock at each outlet: on hand, par level,
**Receive**, **Stock take**, **Wastage**, **Produce** (for what is
[made here](#made-here-semi-finished)) and the **Ledger**.

![Kitchen inventory: each ingredient's stock on hand, par level and status, with Receive, Stock take and Wastage](/img/fnb/inventory.png)

The table lists what the outlet holds. **Receive** also lists every other
active ingredient, so a new one can be received straight away. **Stock
take** and **Wastage** start from what this outlet holds. Search that
list, or use **Add ingredient**, to count or write off one it has never
held. Writing off an ingredient the outlet has never held warns that the
balance will go below zero; the write-off still saves, because a shortage
is allowed to go negative.

Each row shows status (OK, low, out or negative) against its par level.
To set that level, select the figure (or **Set**) in the **Par** column;
0 means no warning. Recipes are set on the **Menu** screen (**Recipes**).

Each dish with a recipe shows there what one portion **costs** today and the
**margin** left from its menu price (before tax and service charge). The cost
is each line's quantity times that ingredient's cost, added up. If any of its
ingredients has no cost yet, no total is shown and the screen names it. Costs
show to people who can see stock. Nothing is saved on the dish or on bills.

### Items with their own stock

Something sold as it is bought, such as bottled water, can **track its own
stock**. In **Recipes**, pick the item and choose **Track this item's own
stock**: make a new stock item (unit, cost, buying unit), or use one that
exists, such as the same bottle at another outlet. Its recipe is then fixed at
one of that item, so receiving, stock takes, wastage and cost work on it as on
any ingredient. A dish already made of one of something can adopt it. **Stop
tracking** removes the link and the recipe; the stock item and its history
stay. The till says when such an item has nothing left, and still sells it.
Switching it needs the rights to edit the menu and to manage stock.

- Ingredients leave stock when the KOT is sent - when cooking starts - not
  when the bill is paid. A line **never sent** to the kitchen (a bottle sold
  and paid at the counter, say) leaves when its bill closes: paid, charged
  to a room, or complimentary.
- A line voided after it was sent counts as **wastage**, not a reversal:
  the food was made.
- A shortage never blocks an order. It's reported, and a dish is never
  switched off automatically.
- A stock count is a deliberate entry, not a silent overwrite.

**Receive** offers the buying unit first, with how many it holds (change that
for one delivery if a box came with 20). The price is for whatever unit you
pick, per box or per piece, and the last column shows what goes into stock and
what it costs. Leave the price empty to keep the cost; enter 0 for free goods.

The **Ledger** has two tabs. **All movements** is this outlet's history, with
the price on delivery lines. **Purchases** lists every outlet's deliveries:
what was bought, the price, the supplier and invoice, and the cost after each.

### Dating and cancelling entries

**Receive**, **Stock take**, **Wastage** and **Produce** take a **Date and
time**. Leave it
empty for now, or pick a moment in the past. A stock take is true for its
moment: if something dated earlier is entered or cancelled afterwards, the
counted figure stays and its difference is worked out again. A stock take
with no difference is saved for the same reason. The history is ordered by
when things happened and says when a line was typed later, and by whom.

Whoever holds **Cancel Stock** (Hotel Admin and System Manager at first) can
**Cancel** a delivery, a stock take, a wastage or a batch from the ledger. A
delivery, stock take or batch goes as a whole; enter it again if only one line
was wrong. The
cancelled lines stay, struck through, with who, when and why. Kitchen and
banquet usage is put right with a stock take instead.

A back-dated delivery is costed with the stock and cost as they are now;
with **Last price paid** it does not replace the price of a newer-dated
delivery. Cancelling a delivery takes its price out of the cost only while the
cost is still the one it set. Otherwise the screen asks you to check the cost.

### Stock summary

The **Summary** tab shows a period for one outlet or **All outlets** (one row
per ingredient per outlet): **Beginning** stock, **Purchases** (deliveries),
**Production** (batches made, and what they used), **Used** (kitchen and
banquet usage, less bottles returned by refunds), **Wastage**, **Adjustment**
(stock-take differences), and **Ending**, which is the beginning plus those
five. Pick Today, Yesterday, This or Last week (weeks
start Monday), This or Last month, or Custom; days are the dates entries are
dated, so a back-dated entry changes its past period. **Low only** keeps what
is at or below its low-stock level now. Select a row to see its history for the
period, or **Export CSV**.

### Ingredient cost

**Settings → F&B → Kitchen stock → Ingredient cost** decides how a priced
delivery changes an ingredient's cost, which values wastage, banquet
ingredient needs and banquet dish costs. An ingredient has one cost for all
outlets.

- **Last price paid** (default): the delivery's price becomes the cost.
- **Average of purchases**: the weighted average of the stock held at every
  outlet and what arrived. 2,000 g costing 200 a gram, plus 1,000 g at 260,
  gives 220. With no stock (or none priced yet) the new price becomes the
  cost; free goods lower the average only while priced stock is held.

A banquet dish keeps its saved cost until it is saved again or re-costed from
today's ingredient prices.

## F&B dashboard

**F&B → F&B Dashboard** shows one outlet's day (or set the second date for
a range of up to 92 days): gross sales, average bill,
covers, open bills, complimentary bills, the kitchen's average send-to-ready
time, sales by order type and by payment, top items, and every NC bill,
voided line and cancelled bill with its reason. When money was given back in
the period it also shows **Refunds** and **Net sales**, takes them off the
payment totals and drops refunded items from the top items.

![The F&B dashboard](/img/fnb/dashboard.png)

**Kitchen times.** Every line keeps four times: sent to the kitchen,
started, plated (marked ready) and picked up. The **Kitchen times** report
(**Reports → Custom reports**) lists them per line with the minutes for
each step: order to start, start to plated, plated to pickup and order to
pickup. The **F&B pack** has a **Kitchen turnaround** section with the
averages by outlet. A step nobody tapped stays blank. With auto-accept on,
a line starts the moment it is sent.

## Settings

All under **Settings → F&B** (Hotel Admin, Finance and F&B Manager can change them):

| Setting | Default | What it does |
| --- | --- | --- |
| Auto-accept and print KOT | Off | Sending an order prints the KOT and starts the ticket. Outlets can override it. |
| Print void slips in the kitchen | On | A line voided, or a bill cancelled, after its KOT was sent prints a VOID slip on the printer that had it. |
| Flag a bill not sent to the kitchen after | 15 min | An open bill nobody sent turns red on the till and in the orders list. |
| Show a reservation from | 60 min before | When a table reservation starts showing on the table map. |
| Keep showing it until | 240 min after | When it stops showing. |
| Ingredient cost | Last price paid | Whether a priced delivery replaces an ingredient's cost or averages into it. |
| Kitchen printers | Not a toggle | Managed under **F&B → Printers**. |

## Troubleshooting

**The KOT didn't print.**
1. Is a kitchen printer set up for that outlet and the dish's station?
   The bar under the menu says where the KOT went.
2. Print station: is the kitchen screen open, set to **Print for** that
   printer, with a green dot? **F&B → Printers** shows
   whether a screen is printing for it.
3. Is the printer that device's default printer, with paper?
4. No kitchen printers: is the till's **KOT printer** switch on, or
   auto-accept on?

**A print dialog opens every time.** Start Chrome with `--kiosk-printing`
([how](#print-without-a-dialog)).

**Orders take a while to reach the kitchen display.** Run **Settings → F&B
→ POS speed check** on the slow till. It reports the network round trip,
how long the server takes, and whether live updates reach the browser.

![The POS speed check flagging that live updates aren't reaching the browser and no background workers are running](/img/fnb/speed-check.png)

| What it flags | What to do |
| --- | --- |
| Network round trip over 300 ms | The server is far from the hotel or the connection is weak. Host in a region near the hotel. |
| Server work over 300 ms | The server is busy or too small. Add CPU or gunicorn workers. |
| Live updates not arriving | socket.io isn't running or isn't proxied by the web server (`/socket.io`). Until it is, the kitchen display checks every 5 seconds. |
| No background workers | Start the bench workers; direct-IP printing and other jobs wait for them. |

**"Add at least one available item."** The dish is marked unavailable on
the menu, or it belongs to another outlet.

## For developers

The POS and kitchen run on whitelisted endpoints in `kamra/pos.py` and
`kamra/printing.py`; AI agents use the same calls as MCP tools
(`pos_send_order`, `pos_send_round`, `pos_fire_kot`, `pos_kitchen_queue`,
`pos_pay_order`, `pos_orders`, `pos_cancel_order`, `pos_remove_item` and
more). See the [MCP tool reference](/mcp-tools) and the
[API reference](/api-reference#restaurant-pos-kitchen).

The cancel and void rules live on the server, not in the till:
`kamra.pos.cancel_order` and `void_item` refuse lines the kitchen has
unless a supervisor approves (`supervisor` + `supervisor_pin`, checked
against that user's cashier PIN), and always refuse an agent. An agent can
cancel a bill with nothing sent (`pos_cancel_order`, logged) and remove an
unsent line, but never voids food the kitchen has started.

Kitchen times live on each POS Order Item: `fired_at`, `started_at`
(`accept_ticket`, or the fire time with auto KOT), `prepared_at`
(`mark_prepared`) and `picked_up_at` (`mark_picked_up`). `kot_status`
stays `New`, `Fired` or `Prepared`. The waiter is `waiter` on the POS
Order (free text, `set_waiter`), and `settled_by` is stamped when the bill
closes; `order_detail`, `orders_list` and `bill_data` return them as
`served_by` and `cashier`, by name. The orders list
(`orders_list`) and guest panel (`guest_panel`, `find_customer`,
`attach_customer`) are scoped to the outlet's property.
