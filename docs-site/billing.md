# Billing - folios, payments and the cashier

Every stay has a folio: the running bill where room nights, restaurant
bills and extras land, and where payments are recorded against them. This
page covers the folio, the cashier's till, deposits, invoices, company
accounts and the ledgers. Front Desk and Finance staff work here; credit
notes, company payments and the accounting export are for Finance and
Hotel Admin.

![A guest folio: the action bar at the top, the provisional bill with each charge, its tax and total, a summary by charge type and the tax summary](/img/billing/folio.png)

Amounts, tax rates and payment modes on this page come from the sample
hotel in India. Yours come from your country pack: see
[Country setup](/country-setup).

## Before you start

1. **Open your till.** Payments, refunds and invoices are refused until
   you have an open cashier session: see [Open and close your till](#open-and-close-your-till).
2. **Decide on a cashier PIN.** **Settings → Finance → Cashier controls →
   Require cashier PIN on money actions**. When it's on, each person sets a
   PIN the first time they take money, and money actions ask for it again
   after the unlock window runs out. It's off by default.
3. **Connect a payment gateway** if you want to send payment links:
   **Settings → Payments**. The gateways on offer depend on your country
   pack.
4. **Set corporate billing** if you have credit companies:
   **Settings → Finance → Corporate billing** (see
   [Company folios](#bill-a-company)).

## Find a folio

Open **Finance → Billing**. The **Folios** list shows every folio for the
property, newest first, with its status, invoice number, total, paid and
balance. Click a row to open the folio. You can also reach a stay's folio
from the reservation.

**Finance → Folio History** lists closed bills and invoices. Search by
guest, invoice or folio, filter by status, or set **Closed from** and
**To** to see the bills closed in a date range.

![The Billing screen: the Night Audit card with its recent runs and Open Night Audit, the Guests left owing list, the Cashier till card, and the list of folios with their balances](/img/billing/billing-list.png)

A folio opens by itself at check-in. Until it is settled it is a
**Provisional Bill** with no invoice number.

## Post a charge

1. Open the folio and scroll to **Post a charge**.
2. Pick the charge type (**Food & Beverage**, **Minibar**, **Laundry**,
   **Spa**, **Early Check-in**, **Late Checkout**, **Pet Charge**,
   **Discount** or **Misc**).
3. Type a description and the amount.
4. Pick the tax rate. For food, drink and minibar charges there is no
   choice: the form shows the F&B rate from your country pack, for
   example **GST 5% (F&B rate)**. Tick **Alcohol** for drinks with
   alcohol; they take a rate you pick. The tax name (GST, VAT…) follows
   your country pack.
5. Tick **GST inclusive** (or **VAT inclusive**) when the amount already
   has the tax in it, the price on your laundry or spa list for example.
   Kamra takes the tax out, so the bill shows the amount you typed. It
   starts ticked when your property quotes room rates with tax in them.
   Leave it clear to add the tax on top.
6. Press **Post**.

![The Post a charge and Record a payment cards under the bill: a minibar charge shows the fixed GST 5% F&B rate, with the allowance row below](/img/billing/post-charge.png)

Room nights, meal plans and room levies are not posted by hand: the
[night audit](/night-audit) posts them every night. Restaurant bills
charged to a room arrive from the [POS](/fnb).

## Add an add-on or a credit

![The Add-on picker on a folio with a gift voucher credit picked and the Give credit button](/img/billing/addon-credit.png)

Your add-ons (**Revenue → Experiences**) can go straight on the bill.

1. Open the folio and find **Add-on** under **Post a charge**.
2. Pick the add-on and type how many.
3. Press **Post** for a charge, or **Give credit** for a credit (a
   voucher or package credit, marked "credit" in the list).

A charge adds to the bill with tax on top. A credit is an allowance: it
posts a minus line and takes the tax off at the add-on's tax rate. It
follows the same rules as **Pass an allowance**: the same users may
give it, above your approval line a manager approves it or signs it with
their PIN, and it gets a voucher serial.

## Notes, documents and history

![Folio notes and history on the Notes tab, with one note for the team and who wrote it](/img/billing/folio-notes.png)

At the bottom of every folio is **Folio notes and history**, with three tabs.

- **Notes**: type a note for the team, such as "Company pays room only",
  and press **Add note**. Each note shows who wrote it and when.
- **Documents**: press **Attach a file** to add a company PO, an ID or a
  voucher. Files are private. Anyone who can open the folio can open them;
  anyone who can bill it can add or remove them.
- **Audit**: everything that happened on this folio, newest first: charges
  posted, voids, transfers, payments, allowances and invoices, with who
  did it, when, and who approved it. It is read-only.

![The Audit tab: payments, an allowance, a void and charges on the folio, newest first, with who and when](/img/billing/folio-audit.png)

## Take a payment

1. Open the folio and scroll to **Record a payment**.
2. Pick what the money is:
   - **Payment**: against the bill.
   - **Advance**: taken before or at check-in. It pays the stay.
   - **Security Deposit**: held and refundable, not revenue. See
     [Security deposits](#take-and-return-a-security-deposit).
3. Pick the mode (cash, card and the other modes your country pack lists).
   The amount is filled in with the balance; change it for a part payment.
4. Add a reference (card slip, transfer number) if you have one.
5. Press **Record**. The balance at the foot of the bill updates.

![Recording a UPI payment for the balance on a folio, and the balance dropping to zero](/img/billing/take-payment.gif)

**A way to pay that is not in the list.** If guests pay through a service
your country pack does not list (for example Alipay through a payment
provider), add it under **Settings → Finance → Payment methods**, one per
line. The desk can then pick it when it records or refunds a payment. It
counts as **Other** (not cash) in the till, and its name shows in the
payment's reference.

**A surcharge on cards issued overseas.** Banks charge more for a card
issued abroad. To pass that on, set **Overseas card surcharge** (a percent)
under **Settings → Finance → Payment methods**, and **Tax on the card
surcharge** if your accountant says it is taxed. Then, when you record a
card payment (on the bill or in the check-out sheet), tick **Card issued
overseas** (it shows on a payment against the bill, not on an advance or
a security deposit). Kamra shows the surcharge and what to charge the card,
for example *Bill gets ₹10,000. Surcharge ₹300 + tax ₹54. Key ₹10,354 into
the card machine* for ₹10,000 at 3% and 18% tax. A tax-exempt bill carries
the surcharge with no tax, and each figure is rounded to your currency's
decimals. Put that total through the card machine and press **Record**:

- the surcharge goes on the bill as its own **Card Surcharge** line, so it
  shows on the folio and the invoice,
- the payment is recorded for the total, which is what the card machine
  and the till show,
- the balance falls by the ₹10,000 that went against the bill.

Each part payment carries its own surcharge. Voiding the payment voids its
surcharge too. A refund gives the money back but leaves the surcharge, as
the bank keeps its fee: refunding that payment offers only the amount that
went against the bill. The desk can't type a Card Surcharge line by hand,
nor void, move or split one on its own: void or refund its payment instead.
With the percent at 0 the tick box does not show.

Every payment also goes into your till session, so the
[shift report](#count-the-drawer-and-close-the-till) and the ledgers include it.

**Send a payment link instead.** When the folio has a balance and a
gateway is connected, **Payment link** in the action bar opens an amount
box. It starts at the balance. Type a smaller amount to ask for part of
it, such as a deposit. The amount must be more than zero and no more than
the balance. **Copy link** creates the link and copies it, ready to paste
to the guest (or the booker, if the booking says to contact the booker).
When the guest pays, the payment posts to the folio by itself.

![The folio's action bar with the payment link amount box set to 500 next to Copy link](/img/billing/payment-link-amount.png)

**Void a payment posted in error.** A payment typed twice, put on the
wrong folio or entered with the wrong amount can be voided on the same
business day. In the payments list, press **Void** on that payment, type
why it was wrong, and press **Void payment**. A supervisor approves: if
you are one, you approve it yourself (with your PIN when the property
asks for PINs). If not, pick the supervisor and they type their PIN. The
payment stays on the folio, marked **Voided**, with a line for the same
amount taken back. The till and the ledger are taken back too, and the
void goes in the activity log with the reason and who approved it.
You can't void:

- a payment from an earlier business day (after night audit closed it),
- money paid through a payment link (the gateway took it),
- a payment moved to a company account, or a security deposit,
- a payment that was already partly refunded.

Refund those instead.

![The payments list with a cash payment being voided: the reason typed, the supervisor picked and the Void payment button](/img/billing/void-payment.png)

**Refund money.** At check-out you don't need this: the check-out sheet's
**Payment** step works out the refund, suggests the mode the money came in
by, and sends a held security deposit back through the deposit's own
refund (see [Front desk](/front-desk)). For any other refund, under the
payments list, **Refund money (deposit return / over-collection)** opens a
refund row: amount, mode and a reason, then **Refund**. The link shows
only when the guest is in credit (the folio reads **Advance**), and the
amount starts at what is due back: a guest who still owes settles first.
You can't refund more than the guest is owed or more than was collected,
and a closed folio can't be refunded. Every refund is written to the
activity log with your name.

## Give a discount

A discount comes off the room nights already on the bill. Under **Post a
charge**, the **Give a discount** row takes:

- **Percent (%)**: that share of every room night on the bill; or
- **Amount**: **For the whole stay** (one amount) or **Per night** (that
  amount for each room night on the bill); or
- a **Promo code**: a voucher from **Revenue → Vouchers**. Its own type,
  value, dates, minimum nights and **Max uses** apply, and it counts as a
  use. A code can go on a stay once.

Pick a reason (or type one; a promo code needs none) and press **Give
discount**. Before you press it, the row shows what it takes off and from
how many nights. The discount posts as an allowance at the room's tax
rate, so the tax comes down with it, the room nights stay on the bill, and
it gets an allowance voucher number.

Who may give one follows **Allowances need a manager's approval** (see
[When an allowance needs a manager](#when-an-allowance-needs-a-manager)):
above the line the desk asks and a manager approves with their PIN.

At check-out, when the guest still owes and you agreed a discount, press
**Give a discount before collecting** on the check-out sheet's payment
step, then collect the rest.

Nights post at night audit, so a discount given on the day of arrival
has nothing to come off yet: give it after the audit or at check-out.

::: tip Why a discount is not a payment mode
A payment is money received; a discount lowers what the stay earned.
Booked as a payment, a discount would overstate room revenue and tax, and
the till would not match the cash in it. Every discount is an allowance
line, so **Review voids and allowances** lists them all for the manager.
:::

## Correct a charge

**Void** removes a wrong line (wrong amount, duplicate, wrong guest):

1. On the charge line, press **Void**.
2. Type the reason. It is required and goes on the record.
3. Press **Confirm void**.

![Voiding a laundry charge: the reason box and the Confirm void button on the line](/img/billing/void.png)

**Pass an allowance** when the charge was right but you are giving money
back (service recovery, a dispute): under **Post a charge**, fill in the
**Pass an allowance** row with the amount, the tax rate of the charge it
offsets and a reason (pick an **Adjust** reason code, or type one), then
press **Allow**. The original line stays on the bill and the allowance
shows as a minus line, so the trail stays honest.

### When an allowance needs a manager

Turn on **Allowances need a manager's approval** (Settings → Finance →
Cashier controls) and pick who approves: **Hotel Admin**, or **Hotel
Admin or Finance**. **Only allowances above** sets the amount; 0 means
every allowance. A reason code marked **Requires Supervisor** (such as
**Complimentary adjustment**) always asks, even with the setting off.
A new property starts with approval on (Hotel Admin, every allowance).
A property you already run keeps its setting.

1. The desk passes the allowance as usual. Kamra says **Sent to a
   manager**, and the request shows under the allowance row. Nothing is
   off the bill yet.
2. A manager at the desk presses **Manager approves now**, picks their
   name and types their own cashier PIN. Or, later, a manager opens
   **Finance → Allowances to approve**, types their PIN and presses
   **Approve**. The PIN is asked every time, even when the manager is
   the one signed in and the cashier PIN setting is off.
3. To refuse, press **Reject** and say why. The request is kept with who
   rejected it and why.

A manager's own allowance posts straight away, with them as the approver,
once they type their PIN. AI agents can ask for an allowance, never
approve one. **Voids and allowances** shows the approver of each
allowance and every rejection.

### The allowance voucher

Every allowance that goes on a bill gets a serial number, such as
`ALW-KDP-26-00012`: one series per property, given when the allowance
posts (a request that waits or is rejected gets none) and never reused.
`KDP` is the property's **Short code** (**Settings → Property**, 2 to 6
letters or digits, different for every property). Changing it starts a
new voucher series; numbers already given stay as they are. Invoices keep
their existing series (GST and ZATCA numbering), whatever the short code.
The number shows on the bill line, in **Allowances to approve**
(Approved) and in **Voids and allowances**.

Click the number, or **Print voucher**, for the printable voucher: the
property, serial, date and time, guest, room, folio, the amount and the
tax it reverses, the reason code and note, who asked, and the manager
who approved it (name, their job title from **Staff & access**, or their
role when no job title is set, "Approved with PIN" and when), with
signature lines for the approver and the guest or requester. The voucher
is at `/kamra/allowance-voucher/<serial>`.

Voids work only on an open folio. Once the folio is invoiced, use a
[credit note](#cancel-an-invoice-or-issue-a-credit-note) instead.

## Correct charged nights

For a hotel that finds a wrong tariff after nights were charged. It is
there only when **Settings → Stay policies → Rate changes in house** is
**Correct back-dated rates**, and only for Finance and Hotel Admins.

1. Fix the tariff (room type, season or rate plan) first.
2. Open the guest's folio. Under **Post a charge**, **Correct charged
   nights** lists each charged night with its charged and current rate.
3. Type the reason and your cashier PIN, then press **Correct**.

Kamra reverses each night and posts it again at the current rate. Both
lines are **Rate Adjustment** lines dated today, with the night in the
description, each taxed at its own rate. A room levy (service charge or
city tax) that is a percentage of the rate is reversed and posted again
the same way, on **Room Levy** lines, at today's percentage, so the night
comes to the new price. A levy split between folios is reversed on each,
and the new one goes to the folio that held the most. A levy you voided
(waived) is not charged again.
The original night line stays on the folio; nothing posted is edited. The correction goes to the activity
log with the reason, who approved it and every night changed.

When the rate of a stay in house changes for any other reason (new dates,
a room move), charged nights keep their rate or get a credit; see
[Change the rate of a guest in house](/front-desk#change-the-rate-of-a-guest-in-house).

## Bill a guest or company without tax

![A guest profile's Profile actions with the Mark tax exempt form open and a certificate number typed as the reason](/img/billing/tax-exempt-mark.png)

Some guests pay no tax by law: a diplomat, an SEZ unit or a government body
in India, an exempt organisation elsewhere. Only Finance and Hotel Admins
can do this. A hotel can give it to other roles: see
[Roles and access](/roles-and-access) (Folio: **Exempt tax**).

- **A guest**: open the guest's profile and press **Mark tax exempt**.
- **A company**: open the company under **Accounts Receivable** and press
  **Mark tax exempt**.
- **One stay**: open the stay's folio and press **Mark tax exempt**.

Type the reason or the certificate number, then confirm. New stays of an
exempt guest or company start exempt. A stay already booked does not
change: mark it on its own folio.

An exempt folio charges no tax. Every line on it bills 0%, including the
nights already posted, and the stay's total drops the tax. A levy (city
tax, service charge) is still charged; only the tax on it goes. The
invoice shows **Tax exempt** with the reason.

![An exempt folio: the Tax exempt banner with its reason, Charge tax again, lines with no tax, and Tax exempt above the grand total](/img/billing/tax-exempt-folio.png)

To charge tax again, press **Charge tax again** and type why. The same
lines get their tax back. A folio that is already invoiced keeps its tax:
cancel the invoice first. Every change goes to the activity log with the
reason. A group's master folio does not follow one room's exemption.

## Split or move charges to another folio

A stay can have more than one folio: the **Guest** folio, a **Company**
folio, **Extra** folios and, for groups, a **Group** folio. They show as
tabs above the bill, each with its balance.

1. Tick the lines to move, or press **Move** on a line. Payments have tick
   boxes too: tick them on their own or together with lines.
2. To move only part of a single line, type a percent (`30%`) or an
   amount before tax (`1500`) in the box next to **move only**.
3. Under **Send … to**, pick the folio, or **+ New Company folio** /
   **+ New Extra folio** to create one and move the lines into it.

![One spa line selected, 50% typed in the move-only box, and the buttons to send it to a new Company or Extra folio](/img/billing/move-charges.png)

**Split folio** in the action bar adds an empty folio to the stay (a
Company folio first, then Extra folios). An empty Company or Extra folio
can be deleted with the **×** on its tab.

On the **Group** folio you can also send lines and payments to another
room: pick its folio under **Another room's bill…** and press **Send**.

When you move a payment:

- Only the folio changes. The payment keeps its date, method and reference,
  and the till and the day's collections stay the same. The folio it left
  shows the amount as owed again, unless its charges moved too.
- A refund moves with its payment. A card surcharge moves with its card
  payment.
- A security deposit stays a security deposit, still held for its stay. All
  of that stay's deposit money moves together, with any damage it already
  paid. See [A deposit on another folio](#a-deposit-on-another-folio).
- If the folio was billed to a company account, the company's open bill
  moves too. The amount the company owes stays the same.
- A voided payment and its void stay where they were posted.
- Where the hotel uses cashier PINs, you are asked for yours.

## Give each guest in a room their own bill

When guests share a room and each wants their own bill:

1. Add everyone to the stay's guest list (the registration card).
2. On the main guest's bill, press **Bill each guest**. Kamra opens a bill
   for every other guest, with their name on the tab and on the invoice.
3. In **Share charges with the other guests' bills**, keep the even
   split or type a percent for each guest, then press **Share**. The room
   nights (room, meal plan, levy) are shared; tick lines first to share
   other charges. Each part keeps its line's tax rate, and the main
   guest's bill keeps the rest, rounding included.
4. Move extras (a minibar, a spa visit) to a guest's bill the usual way:
   tick the line and pick their bill.

Each bill is settled and invoiced on its own; check-out waits until every
bill is paid. Nights posted later (the night audit) land on the main
guest's bill: share them again before check-out.

## Bill a company

When a stay is booked for a company, Kamra routes each charge to the right
folio as it is posted:

- A company's own **billing rules** decide which charge types it pays
  (set them on the company under **Revenue → Companies**, where **Credit
  allowed (city ledger)** is also ticked). Whoever pays **Room** also
  pays the room's levy and any correction of the room rate. The levy on
  an extra goes with that extra, and tax goes with the line it is on.
- A credit company with no rules uses **Settings → Finance → Corporate
  billing**. The default, **Room and F&B (liquor to guest)**, bills the
  room night, its meal plan, levies, early check-in / late checkout,
  cleaning fee and food to the company; laundry, minibar, spa and misc
  stay with the guest. **Nothing (guest pays unless rules say so)** turns
  the default off.
- Alcohol never goes to a Company or Group folio. Kamra refuses to post
  or move it there.

At checkout, the guest settles their own folio. Whatever the company
owes moves to its **city ledger** account by itself, if the company is
allowed credit.

**Receivables** (Finance → Receivables) is the home of every company
account: who owes what, how late, and how much credit is left. The tiles
on top are filters: **All accounts**, **Overdue**, **Over credit limit**,
**In house, not billed** and **Paid ahead**, each with its count and
amount. The list shows each account's balance by age (not due, 1 to 30
days late, 31 to 60, 61 to 90, 90+). **Columns** adds the contact, credit
limit and more; **Export CSV** downloads what is shown.

![Receivables: the five filters with their counts and amounts, and each company with its terms, balance by age, balance and last payment](/img/billing/receivables.png)

**Work on several companies at once** (Finance and Hotel Admin): tick
them (or **Select all**), then **Email statements**, **Send month-end
bills** for the month you pick, or **Export selected**. Each email goes to
the company's billing contact and is on the Activity log; a company with
no billing email is named and skipped.

On a company's page, **New invoice** and **Record payment** are at the
top; **Statement**, **Month-end bill** and **Account setup** are under
**More**. Below the totals, a bar shows how old what the company owes is,
and the tabs **Open bills**, **All bills**, **Payments** and **Account
history** hold everything on the account.

![A company's account: New invoice, Record payment and More at the top, the totals, the age of what is owed, and the open bills](/img/billing/receivables-account.png)

- **Open an account** (Finance and Hotel Admin): press **New account**,
  pick the company, and set the **Account number**, **Credit limit**
  (0 = no limit), the **payment terms** (the property's, or days to pay
  after the invoice date) and a **Billing address**. Opening an account
  puts the company on credit. Checkout bills into the same account.
- **Rolling credit:** **Credit available** is the limit less what the
  company owes and what its stays in house are running up. Every bill uses
  it up and every payment frees it again. Over the limit, credit control
  (Settings → Property → Company credit) warns or blocks the next bill.
- **Raise an invoice without a stay** (meeting room, contract fee): open
  the account, press **New invoice**, add a line per charge with its
  price, quantity and tax rate, and press **Raise invoice**. It gets an
  invoice number, is due by the account's terms and ages like any bill.
  Food and beverage lines take the hotel's F&B tax rate.
- **Restaurant bills on the account:** an outlet can settle a bill with
  **Bill to company** at the till ([F&B](./fnb.md#settle-a-bill)). It
  lands here as its own invoice, with the bill number as its reference.
- **Transfer a bill** to another company (the parent company or the
  agency pays): press **Transfer** on the bill. What is still owed moves;
  what was paid stays. The bill keeps its number and date.
- **Month-end bill** for corporates billed monthly: **More → Month-end
  bill** opens a preview for a month (last month by default). Press
  **Print or save PDF**, or **Email to the billing contact**. It lists every bill of the
  month with its invoice number, taxable value and tax, the company's
  payments, and the balance brought and carried forward. Each stay keeps
  its own tax invoice; the month-end bill is the summary the company pays
  against, numbered `SOA-<account>-<YYYYMM>`.
- **Restrict an account** under **Account setup** with a reason: it takes
  no new invoices or transfers, and checkout runs it through credit
  control. Payments and statements still work.
**Change the company** during the stay or at check-out (the guest changed
employer, or pays after all):

1. On the bill press **Change company** (at check-out it is under **Who
   pays**).
2. Pick the new company, or **No company: the guest pays**.
3. Choose what happens to charges already posted: move them by the new
   company's billing rules, or move everything on the company bill back
   to the guest.
4. Type the reason and press **Change company**.

Charges posted from then on follow the new company's rules; the room rate
stays as booked. The new company's credit check runs; if it blocks,
Finance or a Hotel Admin can override with a reason. Kamra refuses once a
bill went to the old company (its invoice is issued, or it moved to the
city ledger): cancel that invoice first. Who changed it and why is on the
Activity log.

**Record a company's payment** (Finance and Hotel Admin):

1. Open **Finance → Receivables** and the company.
2. Press **Record payment**.
3. Enter **Amount received**, the **Mode** and the **Reference (UTR /
   cheque no.)**. **Received on** is the date the bank received it; leave
   it blank for today's business date. By default the payment clears the
   oldest bills first; you can type the amount for each bill instead.
4. Press **Review payment**, check what it clears, then **Confirm**.

Money left over stays on the account as unapplied credit and pays the
company's next bill automatically. With **Ask for a PIN on every company
payment** on (Settings → Property → Company credit), the person recording
it confirms with their own cashier PIN.

**Payments an AI agent records** never post on their own. They show under
**Payments to confirm** on the company's account. A Finance user (not the
one behind the agent) checks the amount and the bills it clears and
presses **Confirm** with their PIN, which posts exactly that, or
**Reject** with a note.

**Reverse a payment** (a bounced cheque, or money put on the wrong
account): on the **Payments** tab, press **Reverse**, pick the reason
and add a note. The bills it cleared are owed again with their old due
dates, any credit it left on the account is taken back, and the reason is
on the Activity log. A payment can be reversed once, and AI agents can't
reverse one.

**Disputed bills**: press **Dispute** on an open bill and say what the
company disputes. The bill stays on the account, in aging and on the
statement, marked Disputed, but gets no payment reminders and does not
count towards the overdue credit block. **Clear dispute** ends it.

**Which company to chase first** (API and AI agents): the
`receivables_chase_order` tool (`kamra.receivables.chase_order`) lists the
companies with overdue bills, highest score first. The score is an amount
in the property's currency, and its parts add up:

| Part | What it adds |
| --- | --- |
| Overdue | the overdue bills that are not disputed |
| Days late | 1% of a bill for each day it is late, up to 90 days |
| Credit limit | up to 50% of the overdue amount, by how much of the limit is used; nothing when no limit is set |
| Payment history | 1% of the overdue amount for each day the company usually pays late, up to 50 days |

4,000 that is 100 days late with the credit limit used up scores 4,000 +
3,600 + 2,000 = 9,600. Payment history counts from 5 paid bills; before
that the reason says *not enough history*. Disputed bills are listed apart.
It only reads: no reminder is sent.

**Write off a bill as bad debt** (Finance and Hotel Admin): when a
company will not pay, press **Write off** on the open bill, enter the
amount (up to what it still owes) and pick a reason (an Adjust reason
code such as *Bad debt - the company will not pay*, and/or a note). It
follows the same approval rules as an allowance: above the property's
approval line, or with a reason code that needs a supervisor, the
write-off waits on the company's page and in **Allowance approvals**
until a manager approves it with their PIN. A manager's own write-off
posts at once, signed with their PIN. Once posted, the bill, the
account balance and aging drop by the amount, the account history shows
a **Write Off** line, and the books post an AR credit to transaction
code 9110 *Bad Debt Write-off* (map its GL code to your bad-debt
account). AI agents can ask for a write-off, never approve one.

**Tax the company withheld** (TDS in India): many companies pay a bill
less tax they withhold and send a certificate later. In **Record company
payment**, tick **The company withheld tax**, pick the tax (and rate),
and enter what was withheld on each bill. A payment of 98 with 2
withheld clears a 100 bill: the withheld part comes off the bill and
aging, so it never ages past 90 days or trips the credit block. It is
kept as **tax withheld** - a receivable from the tax authority, posted
to transaction code 9120 *Tax Withheld by Payer* (map its GL code to
your withholding-tax receivable). **Receivables** lists every amount
still waiting for its certificate; press **Record certificate** to add
the certificate number and period when it arrives. Reversing the
payment brings the withheld part back onto the bill. The country pack
names the taxes and rates (India: TDS u/s 194C at 1% or 2%, u/s 194-I at
10%); other countries get a plain *Tax withheld*.

Aging, reminders and the overdue check count days from the property's
business date, so they agree with night audit around midnight.

**Send a company its statement** (Finance and Hotel Admin): on the
company's page, **More → Statement** opens a preview. Press **Print or
save PDF**, or **Email to the billing contact** (the contact email on the
company). To send many at once, tick them on the Receivables list. The
statement lists every open bill with its invoice date, due date, days
overdue, what was billed and paid, any unapplied credit, the balance due
and the aging by days overdue.

**Payment reminders** are off until you turn on **Email payment
reminders** (Settings → Property → Company credit). Each morning Kamra
then emails a company's billing contact 3 days before a bill is due, on
the due date and 15 days after, with the statement attached. Each reminder
goes once per bill and is written to the Activity log. Finance gets an
in-app notice of what was sent, and of companies with no billing email.

**Reports:** **Overdue by company** and **Days sales outstanding (DSO)**
are in **Reports** (and for AI agents through `run_custom_report`). DSO is
the balance at the end of the period divided by what was billed in it,
times the days in the period.

## Bill a group from its main room

A group booked with a main room (see
[Group bookings](/reservations#hold-rooms-for-a-group)) has one
**Group** folio, the group bill, kept on the main room. As each charge is
posted, Kamra sends what the main room pays to the group bill:

- **Room + tax** (the default): the room night, its meal plan, levies,
  early check-in / late checkout, cleaning fee and extra guests.
- **Room and F&B (liquor to guest)**: the same plus food.
- **Everything except liquor**: every charge.

Anything else stays on the guest's own folio. Alcohol never goes to the
group bill. A company group keeps its own billing rules, which come first.

**A room that pays for itself:** on the group's **Bill** tab, tick **Pays
own room** on its row under **Each guest's own bill**. Only new charges stay on that room's folio; move charges
already posted with **Move charges** on the folio.

**Settle the group bill:**

1. Open the group and its **Bill** tab: **Open group bill** shows the
   balance. Once everyone has checked out, **What to do next** offers
   **Settle group bill** too.
2. Click **Settle group bill**. Pick the payment mode and amount, or, for a
   company with credit, tick **Send to the company's city ledger**.
3. Click **Settle**. Once nothing is left on it, the bill closes and gets its
   invoice number.

You can settle while rooms are still in house. Kamra warns you; their later
charges open a new group bill.

**The last room can't leave with the group bill unpaid.** Rooms check out
one at a time, the main room too, and the group bill stays open for the
rest. The last room of the group in house is stopped while the group bill has a
balance: its check-out screen shows what to **Collect** on the group bill,
and the guest checks out once it is paid. When the group's company has
credit, the check-out moves the group bill to the company's city ledger, as
it does for a company stay. A Hotel Admin can let the group leave without
paying by writing a reason on the Payment step; the reason is logged with
their name and the amount. Who may is the **Override group bill** right on
Group Booking (Settings → Roles and access); an AI agent never can.

**In house** means checked in. A room that has not arrived yet does not
count, so the last room checked in is asked for the group bill even while
another is still expected. If two rooms of a group are checked out at the
very same moment, one may be told to check out again.

**A bill left open after an override** is for Finance to follow up. It stays
on the open group bill: night audit lists it under **Balances on departed
stays** once the room it is kept on has checked out, and the group's **Bill**
tab offers **Settle group bill** once everyone has left.

## Take and return a security deposit

A refundable damage deposit (villas, long stays) is held for the guest,
not counted as revenue. The **Security deposit** panel is in the
reservation drawer of an upcoming or in-house stay. The amount the property
expects is set in **Settings → Stay policies → Deposits → Security
deposit** (0 means none is asked for).

![The Security deposit panel: required, held, withheld and refunded amounts, and the Collect more, Withhold for damage and Refund deposit buttons](/img/billing/security-deposit.png)

- **Collect deposit**: amount, payment mode and an optional card slip or
  transfer reference. It goes through the till like any payment.
- **Waive deposit**: no money taken; a reason is required.
- **Withhold for damage**: posts a damage charge to the folio with your
  reason; the held deposit pays it.
- **Refund deposit**: returns what is still held, before check-out.

A deposit taken from the folio's **Record a payment** form (kind
**Security Deposit**) shows up in the same panel.

### A deposit on another folio

A deposit moved off a room's folio, to the Group folio for example, stays
that room's deposit. The line there is marked **Security Deposit** with the
room and guest, and the room's deposit panel says which folio holds it.

- **Withhold for damage** posts the damage charge to the folio holding the
  deposit.
- **Refund deposit** gives it back in full, even while that folio still has
  money owing: the deposit never paid it.
- The room can't check out until the deposit is refunded or withheld. The
  check-out sheet lists it under the refunds.
- A folio holding another room's deposit can't be closed, and that folio's
  own **Refund money** can't give the deposit back.
- Moved onto another room's folio, it becomes that room's deposit.

**Booking deposits** (an advance before arrival) are taken from the
**Deposit** panel on the booking: see [Reservations](/reservations). The
percentage owed can differ by dates (a season's **Advance % at booking**).
A trip across properties can take one advance for all its stops: Kamra
splits it and posts each share as an Advance on that stop's own folio and
till. See [Book a trip across properties](/reservations#book-a-trip-across-properties).

## Round the bill to a payable total

A bill is always a whole number of the currency's smallest unit: 1 for yen and rupiah, 0.01 for dollars, 0.001 for dinar. Kamra adds up the charges and tax, then rounds the total to the nearest unit (half up). The difference shows as a **Rounding** line on the folio. For example, a night of Rp333.333 with 10% tax is Rp366.666,30, so the bill is Rp366.666 and Rounding is -Rp0,30.

- The Rounding line is outside the tax. Tax never changes because of it.
- It posts to its own transaction code, **9200 Rounding**, so you can map it to its own GL account in Transaction codes.
- Quotes and booking totals are rounded the same way, so a booking says what its bill will. A POS bill carries the rounding in its tax line, and refunds add up to the rounded amount paid.
- A closed invoice keeps the total it was issued with.
- Close, check-out and the group bill treat a bill as settled when what is left is under a cent (half the unit for yen and rupiah, under a fil for dinar).

To keep every decimal, go to Settings, Finance, Bill rounding and turn off **Round the bill total**. It is on by default. A three-decimal currency (KWD, BHD, OMR, JOD) is rounded to its third decimal even with it off, because a smaller amount cannot be paid. A rounding unit per payment method (cash to 0.05, for example) is not part of this yet.

## Open a house account

A house account is a bill with no stay: a walk-in guest buying something,
or internal charges such as staff meals. Turn on **House accounts**
(**Settings → Front Desk → Desk extras**).

1. Open **Billing**. Under **House accounts**, type a name, for example
   *Staff meals* or *Walk-in: Asha*, and press **Open house account**.
2. The bill opens. Post charges and take payments on it like any folio.
   To write off internal charges, pass an allowance with a reason.
3. When the balance is zero, press **Close & generate invoice**.

Open house accounts are listed under **House accounts** on **Billing**.

## Close the folio and print the invoice

1. Make sure the balance is zero: collect what is owed, refund an
   overpayment, or let the company's share go to the city ledger.
2. Press **Close & generate invoice**. Kamra assigns the next invoice
   number from the property's series and the bill becomes a **Tax
   Invoice**.
3. Press **Print invoice**, or choose **Save as PDF** in the print dialog.

**Close & generate invoice** refuses the Guest folio of a stay that is
still checked in. Tonight's charges need an open bill, and closing it
stops the night audit for the property. When that bill is fully paid
and you want the invoice now, press **Settle & continue stay**. Kamra
issues the invoice and opens a fresh Guest folio for the rest of the
stay. Any other open folio, including the company's, still closes when
its balance is zero. At check-out, **Check out** closes the bills.

The invoice's title, tax lines and wording come from the country pack. In
Saudi Arabia a settled bill prints as a *Simplified Tax Invoice* with the
ZATCA QR code; set up the seller details once under **Settings → ZATCA
e-invoicing** ([Country setup](/country-setup)).

![A closed folio printed as a Tax Invoice with its invoice number, lines, summary and tax summary](/img/billing/tax-invoice.png)

Other buttons in the action bar:

- **Print folio** prints the provisional bill of an open folio.
- **Proforma** saves a proforma copy of the bill as it stands and prints it.
- **Advance bill** posts the remaining room nights of the stay now,
  ahead of the night audit (for a guest who wants to pay everything up
  front).
- **Settle & continue stay** appears when an open folio is fully paid. It
  issues an interim invoice for what is on it and opens a fresh folio for
  the rest of the stay: the long-stay pattern of settling every few days.
  The settled folio's tab then shows **Guest ·** followed by its invoice
  number; the new folio's tab is **Guest**.
- **Group folio** (group stays) opens one consolidated company bill for
  every room of the group.

### Whose name is on a company stay's invoices

- The company's bill (and a group's bill) is made out to the company, with
  its tax ID.
- The guest's own bill is made out to the guest once the company pays part
  of the stay on a bill of its own.
- When the guest pays everything (the company is only recorded on the
  stay), the guest's bill carries the company's name and tax ID, so they
  can claim it back.
- A guest bill moved to the company's account is made out to the company.
  In a shared room, a named guest's separate bill always keeps that name.

An invoice keeps the name it was issued with, even if the stay's company is
changed or removed afterwards. To change it, cancel the invoice and issue it
again. (Invoices issued before this version still follow the stay's company.)
A credit note on a guest's own invoice takes nothing off the company's
account.

## Cancel an invoice or issue a credit note

**Cancel invoice** (on a closed folio): type the reason and press
**Confirm cancel**. The invoice number goes on the cancelled-invoice
register, the old bill stays printable, and the folio reopens so you can
correct it and close it again under a new number. Where the country does
not allow cancelling (Saudi Arabia), the pack issues a credit note
instead.

**Credit note** (Finance and Hotel Admin, on an invoiced folio): enter the
amount and the reason. Kamra numbers the credit note against the original
invoice. On a company stay that has already moved to the city ledger, the
credit reduces the company's balance.

## Open and close your till

Each cashier has one till session per business date.

1. Open **Finance → My Till**.
2. Enter the **Opening float** (the cash in the drawer) and press
   **Open session**.

![The Open till card on My Till with the opening float and the Open session button](/img/billing/open-till.png)

While the session is open, **My Till** shows the float, cash, card and
other takings, paid-outs, drops, petty cash and the **Expected cash** in
the drawer, with the session's recent transactions below.

![My Till with an open session: float, cash in, card, paid outs, petty cash and expected cash, the Paid out and Cash drop forms, and Close till](/img/billing/my-till.png)

- **Paid out**: cash leaving the drawer for a guest or vendor. Amount and
  reason, then **Post**.
- **Cash drop**: move cash to the safe. Amount, then **Drop to safe**.

## Count the drawer and close the till

1. In **Close till**, type the cash you counted. Kamra shows the
   **Variance** against the expected cash as you type.
2. Press **Close session**.

Finance and the night auditor can also close someone else's till, in the
open tills check of [Night Audit](/night-audit). **Finance →
Sessions** lists every session with its float, expected and counted cash
and variance.

**Shift Report** (**Reports → Shift report**) lists every session of a
business date with its cash, card and variance, and a journal of the day's
transactions by kind and mode. Set the second date to cover several
business dates (up to 92 days).

![The Shift Report: one cashier's session and the journal by kind and mode](/img/billing/shift-report.png)

## Pay small expenses from petty cash

1. Open **Finance → Petty Cash** (or **Petty cash →** on My Till).
2. Fill in the **Payee**, **Amount**, a category (**Supplies**,
   **Maintenance**, **Transport**, **Staff Welfare**, **Miscellaneous**)
   and the **Reason**.
3. Press **Post voucher**. The cash comes out of your open till.

![The Petty Cash screen with the New voucher form and a posted voucher](/img/billing/petty-cash.png)

A supplier who sends a bill and is paid later is not petty cash: enter it
under **Finance → Payables** (see [Books](/books)).

## Change foreign currency

1. Open **Finance → Currency Desk**.
2. Pick the currency and the direction: **Buy (guest sells FX)** or
   **Sell (guest buys FX)**, and the foreign amount.
3. Press **Calculate** to see the rate and the local amount, then **Post
   exchange**. The local cash goes through your till.

![The Currency Desk: the calculator showing 100 USD at the buy rate, the rate table and today's exchanges](/img/billing/currency-desk.png)

Finance and Hotel Admin set the buy and sell rates in **Set rate**
(currency, buy, sell, then **Save**). A rate is hotel currency per 1 unit
of the foreign currency, and it belongs to today's business date: saving
again the same day updates it.

### Fetch today's rates online

Instead of typing each rate, Finance or a Hotel Admin can press **Fetch
today's rates** on the Currency Desk. Kamra asks a free online service
([Exchange Rate API](https://www.exchangerate-api.com), refreshed once a
day) for the market mid rate of each currency you take. When the
property's country pack defines `market_rates`, that official source is
used instead. No pack ships one yet, so every country still uses
Exchange Rate API until its pack adds the function. The margin, a rate
you typed by hand, and the rest of this desk stay the same either way.
Kamra stores:

- **Buy** = market rate less your margin, **Sell** = market rate plus it.
- **Source** Online, the market rate, and who fetched it.

Set it up under **Settings → Finance → Exchange rates**:

| Setting | Default | What it does |
| --- | --- | --- |
| Foreign currencies taken | From your country pack (see below) | ISO codes the fetch gets. |
| Margin on the market rate | 2% | Taken off for Buy, added for Sell. |
| Fetch rates automatically every day | Off | Each business date, any listed currency still without a rate is fetched (checked hourly, so it also fills in after the night audit rolls the date). |

Until you set the list, it comes from the property's country, never
including your own currency:

| Country | Foreign currencies by default |
| --- | --- |
| India, and countries without their own pack | USD, EUR, GBP, AED, SAR, SGD, AUD, JPY |
| Saudi Arabia | USD, EUR, GBP, AED, INR, PKR, EGP |
| United Arab Emirates | USD, EUR, GBP, SAR, INR, PKR, CNY, RUB |
| Brazil | USD, EUR, ARS, GBP, CLP, UYU, PYG |
| Nicaragua | USD, EUR, CRC, HNL, MXN, CAD |
| Malaysia | USD, SGD, EUR, GBP, AUD, CNY, JPY, IDR |
| Indonesia | USD, SGD, AUD, EUR, JPY, CNY, MYR, SAR |
| Thailand | USD, EUR, GBP, CNY, JPY, AUD, SGD, INR |
| Laos | USD, THB, CNY, EUR, VND, KRW, JPY |
| Philippines | USD, EUR, JPY, KRW, CNY, AUD, SGD, HKD |
| Germany | USD, GBP, CHF, PLN, CZK, DKK, SEK, NOK |

Finance and Hotel Admin can fetch rates or type them in.

A rate typed in by staff is **Manual** and always wins: fetching again the
same day leaves it as it is, and typing over a fetched rate turns it
Manual. The FX tax and per-transaction limit carry over from the
currency's last rate.

If the service is down or slow (Kamra waits 5 seconds), nothing changes
and the desk shows the error: type the rates in by hand. Taking a payment
never calls the internet; it only reads the rate already stored for today.

## Take a payment in a foreign currency

Your books stay in your hotel's currency. A guest or company can still
pay in USD, EUR, AED or any other currency you set a rate for.

1. Set or fetch today's rate on the **Currency Desk** (above). Payments use the
   **Buy** rate, because the hotel is buying the guest's foreign money. A
   rate from an earlier day is not used: set a new one each business day.
2. On the folio, under **Record a payment**, pick the currency next to the
   mode. Only currencies with a rate for today are listed.
3. Pick **Cash** or **Bank Transfer** and type the foreign amount the guest
   hands over. The form shows about how much that is in your currency.
4. Press **Record**. Kamra converts at today's rate and posts your
   currency to the folio and the ledgers. The payment line keeps the
   foreign amount and the rate it used, so later rate changes never
   change it.

Rules worth knowing:

- **Rounding.** The posted amount is rounded half up to the cent. When you
  show a balance in a foreign currency it is rounded **up** to the cent, so
  paying the shown figure always clears the bill.
- **Change and refunds are in your currency.** If the guest overpays,
  refund the difference as usual (mode Cash for notes from the drawer).
- **Foreign notes are kept out of the drawer count.** The till records a
  foreign cash payment under **Other**, with the currency and rate in the
  note, so the expected cash in your own currency stays right.
- **Not for cards or security deposits.** A card terminal charges your
  currency, and a deposit is refunded in your currency, so take both in
  your currency.

**Show a bill in another currency.** Under the grand total, **Show in**
lists the currencies with a rate for today. Picking one adds a line such as
"Approx. USD 120.40 (balance USD 60.20) at 83.10". It is a guide for the
guest only: the tax invoice, its totals and its amount in words stay in
your currency.

## Check the books

**Finance → Books check** shows the four folio ledgers: **Guest** (what
in-house guests owe), **Deposit** (advances and security deposits held),
**AR** (what companies owe) and **Package**. Pick **From** and **To** at
the top: the ledger balances are as of the **To** date, and the journal by
transaction code covers the whole range (this month by default).

One line at the top answers whether the books are right, for the current
business date:

- **Folios and ledgers agree.** The Guest and Deposit ledgers add up to
  what the folios carry. Debits are higher than credits by what guests
  owe; that is expected.
- **N folio(s) do not match the ledger**, with how far apart, and a link
  to each folio. Open it to find the posting that reached one side and not
  the other (see [Troubleshooting](#troubleshooting)).

For an earlier **To** date it shows the balances only.

![Books check: the line saying folios and ledgers agree, the four ledgers, and the journal by transaction code for the dates picked](/img/billing/books-check.png)

Press **Who makes it up** on a ledger to list every folio with a balance
in it, biggest first. The (i) on each ledger explains what it holds and
how a mistake is put right. The list and the journal both sort, choose
columns and **Export CSV**. What each company owes, and how late, is in
[Receivables](#bill-a-company).

Every charge, payment, void, transfer and allowance writes a ledger entry.
A void or a move does not delete history: it posts a reversal.

## Transaction codes and reason codes

**Finance → Transaction Codes** is the chart of folio charge and payment
codes (revenue group, default tax, alcohol flag). Blank property means every
property. Kamra seeds defaults; add a code only when your books need it.
Disable instead of deleting when the journal already used it.

**Finance → Reason Codes** holds coded reasons for voids, refunds,
allowances, rate changes and paid-outs. Defaults ship with Kamra; add
property-specific codes here. A code marked **Requires supervisor** needs
Finance or Hotel Admin when used.

Both screens are also linked from **Settings → Finance**.

## Review voids and allowances

**Reports → Voids and allowances**
lists every void, allowance and cancelled invoice on the property: when,
which folio, who did it and the reason, and each allowance's voucher
serial. Finance and Hotel Admin users see it.

1. Set the dates. It shows the last 30 days to start with.
2. Click **Void**, **Allowance** or **Invoice cancelled** to see one kind;
   **All** shows them all, with the count on each.
3. Search by folio, staff name or reason. Click a folio to open it.
4. Press **Print** for a paper copy.

![Voids & Allowances: the date range, the filters with their counts, and each void, allowance and cancelled invoice with its folio, who did it and the reason](/img/billing/voids-allowances.png)

## Settings

| Setting | Where | Default | What it does |
| --- | --- | --- | --- |
| Take money through cashier tills | Settings → Finance → Cashier controls | On | Staff open their till (with an opening float) before taking or giving back money, and close it with a cash count. The check-in, walk-in and check-out sheets offer **Open my till** in place. Off, for a small place with no cash drawer: payments and refunds are recorded without a till; paid-outs, drops, petty cash and exchange still need one. |
| When a stay's rate changes after nights are charged | Settings → Stay policies → Rate changes in house | Keep charged nights | Keep: charged nights keep their rate. Credit the difference: a lower rate is credited per charged night. Correct back-dated rates: Finance or a Hotel Admin can [correct charged nights](#correct-charged-nights). |
| Require cashier PIN on money actions | Settings → Finance → Cashier controls | Off | Payments, invoices, allowances, voids, refunds and till actions ask for the cashier's PIN. AI agents are exempt; their actions are logged instead. |
| Lock a PIN after | Settings → Finance → Cashier controls | 5 wrong tries | Locks the PIN after this many wrong entries. |
| Lock for / stay unlocked for | Settings → Finance → Cashier controls | 15 min | How long a locked PIN stays locked, and how long money actions stay unlocked after a correct PIN. |
| When a credit company has no billing rules | Settings → Finance → Corporate billing | Room and F&B (liquor to guest) | Which charges a credit company pays when it has no rules of its own. |
| Allowances need a manager's approval | Settings → Finance → Cashier controls | Off (Hotel Admin on new properties) | Who approves an allowance: Hotel Admin, or Hotel Admin or Finance. Until approved, it stays off the bill. |
| Only allowances above | Settings → Finance → Cashier controls | 0 | Smaller allowances post straight away. 0 means every allowance needs approval. |
| Email payment reminders | Settings → Property → Company credit | Off | Emails each company's billing contact 3 days before a bill is due, on the due date and 15 days after, once per bill per stage. |
| Payment gateway | Settings → Payments | None | The gateway and keys used for payment links. |

## Good to know

- **A folio closes only at zero.** Kamra refuses to close a folio while
  money is owed, or while the guest is owed a refund.
- **Taxes are the hotel's rule, not the cashier's.** Food, beverage and
  minibar charges take the F&B rate from your country pack, so the form
  shows that rate instead of a choice. A charge must be a positive amount
  at one of your pack's tax rates; to reduce a bill, void or pass an
  allowance.
- **Every void, allowance and invoice cancellation needs a reason** and is
  logged with who did it. Finance can list them all on
  [Voids & Allowances](#review-voids-and-allowances).
- **Charges move only within a stay** (or within a group), and only
  between open folios.
- **A Guest or Group folio can't be deleted**, and no folio with charges
  or payments on it can.
- **The unlock window is per person.** After a correct PIN, that person's
  money actions stay open for the unlock time on any screen.

## Troubleshooting

**"NO_OPEN_SESSION: open your till under Finance → Cashier first."** Open
your till on **Finance → My Till**, then try again.

**"Cannot close the folio: … is still owed."** Collect the balance, or
move the company's share to its folio so it goes to the city ledger at
checkout.

**The Payment link button is missing.** It shows only on an open folio
with a balance, in a country whose pack has payment gateways. If pressing
it says no gateway is configured, set one up under **Settings → Payments**.

**"Alcohol cannot be billed to a company folio."** Post or move the drink
to the guest's own folio.

**Books check says "folios do not match the ledger".** The line
checks that the Guest and Deposit ledgers agree with every folio's
balance, for the current business date. When they don't, it lists each
folio that differs, with the folio balance and the ledger balance: a
posting reached the folio but not the ledger, or the other way round.
Open the folio from the link and compare its lines with the journal.
Debits being higher than credits is not a problem on its own: it is what
guests still owe.

## For developers

The folio actions are MCP tools for AI agents (`get_folio`,
`add_folio_charge`, `record_payment`, `void_charge`, `apply_allowance`,
`move_charges`, `split_folio_charge`, `close_folio`, `send_payment_link`,
`collect_security_deposit`, `exchange_rates`, `folio_in_currency` and more): see [MCP tools](/mcp-tools#billing).
`allowance_requests`, `open_guest_bills`, `share_folio_charges`,
`change_stay_company`, `move_charges`, `split_folio_charge`, `close_folio`, `send_payment_link`,
`collect_security_deposit` and more): see [MCP tools](/mcp-tools#billing).
The REST endpoints live in `kamra.api` (folios, payments, deposits),
`kamra.cashier` (till sessions, petty cash, shift report) and
`kamra.ledger` (ledgers, city ledger, credit notes, proforma, FX desk) and
`kamra.statements` (company statements and payment reminders). The
**Voids & Allowances** screen reads `kamra.reports.void_allowance_report`
(Finance, Hotel Admin). See the
[API reference](/api-reference#core-front-desk-folios-guests-rooms) and
[Books check](/api-reference#ledgers-trial-balance-city-ledger-ar-fx-desk).
