# Revenue - rates, seasons and offers

The Revenue app holds everything that decides what a room costs: room type
prices, rate plans, seasons, meal plans, vouchers, experiences, the
owner's rate guardrails and demand pricing, plus the companies and travel
agents who sell your rooms. Revenue Managers and Hotel Admins see it.
**Room Types** is in the Revenue app and in the Admin app.

![The Seasons list: the sample hotel's seasons, among them a year-end peak at +25% and a monsoon saver at -400 on Standard rooms](/img/revenue/seasons.png)

## How Kamra works out a price

Every quote - on the desk booking form, on the [booking page](/booking-engine),
from the AI assistant or over the API - comes from the same code. No AI
model ever calculates money. For each night of a stay:

1. **Room type price.** The base price covers the adults included in it;
   extra adults and children add their own nightly price. A single guest
   pays the single occupancy price when one is set.
2. **Season.** The season covering that date lifts, lowers or replaces the
   price. A season for one room type wins over a house-wide one; inside
   each group the highest **Priority** wins.
3. **Demand.** When the house is filling up, the demand premium is added
   and the hurdle (minimum rate) holds. See
   [Price by demand](#price-by-demand-hurdle-rates). A night whose price
   was [typed in the Rate calendar](#price-nights-in-the-rate-calendar) skips
   this step.

Then, for the whole stay:

4. **Long-stay discount.** A stay long enough for a
   [long-stay discount](#give-a-long-stay-discount) takes its percentage
   off each night, never below that night's guardrail floor. Nights typed in
   the Rate calendar are left as typed.
   Then an [early-bird or last-minute discount](#give-an-early-bird-or-last-minute-discount)
   comes off each night the same way.
5. **Rate plan.** Its modifier works on the stay's room total.
6. **Meal plan.** Price per adult and per child, per night.
7. **Voucher.** Comes off the room and meal total.
8. **Fees and tax.** Cleaning fee, pets, room levy, then tax. Tax rates
   and whether your prices include tax come from **Settings → Finance**
   and your [country pack](/country-setup).

Once a booking is confirmed, its nightly rates are locked. A later season,
rate change or demand premium never changes what a confirmed guest pays.

## See the rate for any date

A room type's base price is its **BAR**, the best available rate: the price
before a season, a demand rule, a rate plan or a voucher touches it.

- **Rate calendar** (Revenue, Rate Calendar) shows every room type's rate
  for the next 7 to 31 days. Amber nights are above BAR and blue nights are
  below it. A dot means a season or a busy-house rule moved the night;
  select it to see which one and by how much. The page also links to where
  each layer is changed.
- **On a booking or a walk-in**, the form has a Rates for these dates panel.
  It lists each night's rate and what moved it, the whole stay under each
  rate plan next to the standard rate (select one to use it), and whether
  the voucher is valid and what it takes off.

The panel on a booking explains a price and never sets one. So does the
calendar, apart from the one thing below. Every figure comes from the same
code as the quote, so what you see is what is charged.

## Price nights in the Rate calendar

Someone who may set room rates (the **Rate Plan: Set rates** right, which
Revenue Manager and Hotel Admin hold unless you change it in Role Permission
Manager) can price one night or many from **Revenue → Rate Calendar**:

1. Click a night. To pick several, drag across them, or Ctrl-click (Cmd on a
   Mac) to add them one at a time. On a touch screen, turn on **Pick several**
   and tap them. A panel opens below the table.
2. Choose **Price** and type one price for all of them, or choose **Percent**
   and type a percentage. A minus lowers the price.
3. Click **Save**. **Reset** takes the picked nights back.

Two more tabs in the same panel work on the picked nights:

- **Occupancy**: the price for **One guest** and for **Each extra adult**
  (each adult beyond the room's base occupancy), on these nights only. Leave
  one blank to keep the room type's price. See
  [Occupancy prices for one night](#occupancy-prices-for-one-night).
- **Restrictions**: minimum and maximum nights, cut-off, max advance, closed
  to arrival, closed to departure and stop-sell, for every rate plan. See
  [Set stay restrictions](#set-stay-restrictions).

![The Rate calendar panel for one Deluxe night on the Occupancy tab, with a one-guest price and an extra adult price](/img/revenue/rate-calendar-occupancy.png)

Each night is kept as a one-night season named like
`Calendar · DLX · 2026-12-07` (priority 1000), so it shows under **Revenue →
Seasons**, and the booking page and the channel manager read it like any
season. Bookings already made keep their prices. If another season for the
room type has a priority above 1000, it still sets the price, and Kamra says
so after you save. If you change that season's dates, room type or priority
by hand, it becomes one of your own seasons, and **Reset** leaves it alone.

- You can save up to 400 nights at once, from the business date up to 500
  days ahead.
- A save is refused, and nothing changes, when a night would break a
  [guardrail](#set-the-floor-and-ceiling-guardrails), or when a typed price
  is under the [hurdle](#price-by-demand-hurdle-rates) of a busy night. A
  percentage has to fit the guardrails both before and after the busy-house
  rule, for two adults.
- Kamra removes these seasons once their night is more than 90 days past. It
  keeps one while a confirmed or checked-in stay of that room type still
  covers the night.

### A typed price is final

- A busy-house premium or minimum and a long-stay discount leave it alone. A
  holiday package still prices its own stays. A rate plan and a voucher still
  apply to the stay, and a price typed on a booking beats it.
- It is the price of the room for the guests its base price covers. Extra
  adults and children pay their own price on top, as set on the room type.
  The single occupancy price and the small-group price don't apply: one guest
  or a small group pays the typed price.
- Type it as you type any room price: with the tax and the levy inside it or
  before them, as set in **Settings → Finance**. The line under the box says
  which.
- It must be above zero, with at most 2 decimals, and in whole numbers where
  the currency has no decimals.

### A percentage works like any season

- It is taken from the BAR for the party, so extra adults and children are
  included.
- It replaces any other season on that night and does not add to it. On a
  night a +20% weekend season covers, +10% here sells at BAR +10%.
- Saving it again does not add up: it is always taken from the BAR.
- Busy-house and long-stay rules still apply on top.

### Occupancy prices for one night

- They replace the room type's **Single occupancy price** and **Extra adult
  / night** on that night only. Two adults (the base occupancy) still pay
  the night's room price.
- They also apply under a typed price: one guest pays the night's one-guest
  price, if you set one, and each extra adult the night's extra adult price.
- The desk, the booking page, the API, the AI assistant and the channel
  manager all use them. A Channex rate plan that sells several occupancies
  gets a price for each one. Click **Import mapping** on the channel manager connection again so Kamra
  learns which occupancies each plan sells.
- To take them back, pick the nights, open **Occupancy**, and click
  **Reset**.


## Export and import the Rate calendar in Excel

Below the Rate calendar table is the **Excel** bar.

1. Choose how many days the sheet holds: 31, 62 or 92. The sheet starts on
   the first date the calendar shows.
2. Click **Export to Excel**. The sheet has one row per room type and night.
3. In Excel, change **Price** (a night's own price, as typed in the calendar),
   **Percent** (a change on the BAR), or the restriction columns: **Min
   nights**, **Max nights**, **Closed to arrival**, **Closed to departure**
   and **Stop-sell** (write Yes or leave it blank). **Selling rate** is only
   there to read.
4. Save the file and click **Import Excel**. Kamra shows every change, and
   every row it cannot take with the reason. Nothing is saved yet.
5. Click **Apply**. Kamra saves all the changes, or none if a row is wrong.

![The Excel bar under the Rate calendar after an import: three changes read from the sheet, with Apply and Cancel](/img/revenue/rate-sheet-preview.png)

Good to know:

- Leave **Price** and **Percent** both blank to take a calendar price away.
- Delete a column and Kamra leaves that value as it is.
- A price or a percentage from the sheet is checked exactly as one typed in
  the calendar: guardrails, the busy-house minimum and the dates you may
  price.
- A restriction from **Stay restrictions** can only be made stricter in the
  sheet. To loosen it, change it on the **Stay restrictions** screen. A
  restriction set in the sheet is kept as a one-night stay restriction named
  like `Sheet · DLX · 2026-12-07`, for every rate plan.
- Only someone who may set room rates can import. Anyone who can see the
  calendar can export.

## Set room type prices

1. Open **Revenue → Room Types** (or **Admin → Room Types**) and pick a
   room type, or click **New**.
2. Set **Base price / night** and **Adults included in base price**.
3. Set **Extra adult / night**, **Extra child / night** and, if you sell the
   room to one person for less, **Single occupancy price**.
4. Set **Max adults** and **Max children**. The booking page won't sell
   more guests than this.
5. Click **Save**.

![The Room Types list with base price, base occupancy, extra adult price and tax rate](/img/revenue/room-types.png)

![The Deluxe room type: name, code, listing slug and category, then the prices (base price, adults included, single occupancy, extra adult and child, Tax %) and the capacity fields together](/img/revenue/room-type-form.png)

Two optional prices:

- **Small-group threshold (adults)** and **Small-group price / adult**:
  below that many adults, charge per person instead of the room rate.
  Limit it to some days with **Small-group days**.
- **Public listing URL slug (/stay/…)** gives the room type its own page
  on the booking engine, for example `/stay/deluxe`.

### Price one room type from another

![A room type set to follow the Standard room type's price plus 20 percent](/img/revenue/room-type-follows.png)

A room type can follow another one's price. For example, Deluxe always sells
for 20% more than Standard.

1. Open the room type that should follow, for example Deluxe.
2. In **Price follows room type**, pick Standard.
3. In **Difference in**, choose **Percent** or **Amount**, and type the
   **Difference**: `20` for 20% more, `-500` for 500 less.
4. Click **Save**. Kamra sets the base price for you.

Every night, Deluxe now sells at Standard's price for that night, with
Standard's seasons and Rate calendar prices, plus the difference. This holds
for the desk, the booking page, the API and the channel manager. A season or
a Rate calendar price set on Deluxe itself still wins for its dates. The
Rate calendar shows **Follows STD +20%** under the room type.

- The room type you follow must be priced on its own: one level only.
- Busy-house rules for Deluxe still apply to its price.

## Add a season

A season moves the nightly price between two dates.

1. Open **Revenue → Seasons → New**.
2. Give it a **Name**, a **Start date** and an **End date (inclusive)**.
3. Pick a **Room type (blank = all)**, or leave it blank for the whole
   house.
4. Pick an **Adjustment**:
   - **Percent** - `20` adds 20%, `-10` takes 10% off.
   - **Amount** - adds (or, if negative, takes off) a fixed amount per
     night.
   - **Absolute** - sets the nightly price to this value.
5. Optional: **Days of week (e.g. fri, sat)** to apply it only on those
   days. `weekend` means Saturday and Sunday; `weekday` means Monday to
   Friday.
6. Optional: **Minimum nights** (shortest stay on these dates) and
   **Non-refundable** (a stay touching these dates can't be cancelled
   free of charge).
7. Optional: **Advance % at booking**: the advance a booking on these
   dates owes, for example 100 over New Year and 25 in the monsoon. `0`
   keeps the property's usual **Deposit expected at booking**. A stay that
   crosses seasons owes the highest one. The desk's Deposit box, the
   booking page (when it takes an advance online) and trips all use it.
   To set an advance for dates without changing the price, make a season
   with **Percent** `0`.
8. Set a **Priority** and click **Save**.

![Filling in a new season: name, dates, Percent, 20, priority and minimum nights](/img/revenue/season-new.gif)

![The year-end peak season: +25%, priority 10, a two-night minimum and non-refundable](/img/revenue/season-form.png)

## Create a rate plan

A rate plan changes the whole stay's room total: Best Available Rate,
non-refundable, corporate.

1. Open **Revenue → Rate Plans → New**.
2. Enter a **Name** and a **Code**.
3. Pick a **Modifier type** and a **Modifier value**: **Percent** with
   `-10` is 10% off; **Amount** adds a fixed amount to the stay;
   **Absolute** replaces the room total.
4. Optional: a **Cancellation policy** line, and **Default plan**.
5. Click **Save**.

![The rate plans: Best Available Rate, Non-refundable, Corporate negotiated and an unpublished Package, each with its modifier](/img/revenue/rate-plans.png)

A booking uses a rate plan when it names one. On the desk **New
booking** form, pick it in **Rate plan**; **Standard rate (no plan)**
uses none. Bookings made through the AI assistant, the
[MCP tools](/mcp-tools), the API and a connected
[channel manager](/channel-manager) can name one too. The public booking
page has no rate plan picker.

A booking for a company with a **Negotiated rate plan** gets that plan
when no other plan is picked. The form then shows **Company rate: …** in
**Rate plan**. The plan is saved on the booking, so a later change to the
company's contract doesn't re-price it.

### A rate plan with its own nightly prices

By default a rate plan follows the room type's price: a season or a
price typed in the Rate calendar moves every plan, each by its modifier.
To give a plan prices of its own (a B&B rate set by hand, say), tick
**Own nightly prices** on the plan. Then:

- In the **Rate calendar**, pick the plan in the list next to the days
  shown and type its nights' prices, as you do for a room type.
- A night you have not priced sells at the room type's standard price.
- The modifier no longer applies, and a room type's season does not move
  the plan.
- The quote, the booking page and the channel manager read the same
  price. Channex gets only the plan whose price changed.

A hotel season can also price such a plan: fill **Rate Plan** on the
season.

## Set stay restrictions

A stay restriction limits which stays can be booked on a rate plan, room
type and dates. Use it for a minimum stay over a festival, a maximum stay
on a promotional plan, no arrivals on a Saturday, or to stop selling a
plan for a few days.

1. Open **Revenue → Stay restrictions → New**.
2. Give it a **Name**, a **Start date** and an **End date (inclusive)**.
3. Pick a **Rate plan (blank = all)** and a **Room type (blank = all)**.
   A blank rate plan also covers the standard rate and the booking page.
4. Optional: **Days of week (e.g. fri, sat)** to apply it only on those
   days. To ask for something different on other days, add a second
   restriction for them.
5. Set one or more:
   - **Minimum nights** and **Maximum nights**, for a stay that arrives on
     these dates. `0` means no limit.
   - **Closed to arrival**: no stay may start on these dates.
   - **Closed to departure**: no stay may end on these dates.
   - **Stop-sell**: no stay may include a night on these dates.
   - **Cut-off (hours)**: no new booking for an arrival on these dates in
     the last hours before check-in time. `24` with check-in at 14:00 closes
     sales for Friday at 14:00 on Thursday. `0` means none.
   - **Max advance (days)**: no new booking for an arrival on these dates
     more than this many days ahead. `0` means none.
6. Click **Save**.

You can also set restrictions for single nights in the **Rate calendar**:
pick the nights, open **Restrictions**, fill in the boxes and click
**Save**. **Reset** takes them back. These one-night restrictions are
named like `Calendar · DLX · 2026-12-07` and show in the Stay restrictions
list.

![The Rate calendar panel on the Restrictions tab: minimum and maximum nights, a 24-hour cut-off, 180 days max advance and the closed and stop-sell boxes](/img/revenue/rate-calendar-restrictions.png)

When restrictions overlap, the strictest one applies. A quote that breaks
a restriction is refused and says why. That applies on the desk, the
booking page, the AI assistant and the [MCP tools](/mcp-tools). On the
desk **New booking** form, a rate plan the stay breaks is greyed out,
with the reason. Bookings that are already saved keep their dates.

Cut-off and max advance are different for the desk. The booking page, API
keys and the AI assistant are refused. The desk sees a yellow warning in
the quote and can still book. The booking is logged as a
`lead_time_override`. A saved booking is checked again only when its
arrival date changes.

The [rate calendar](#see-the-rate-for-any-date) marks a restricted night
with **R**. Select the night to see the restrictions.

A [channel manager](/channel-manager) that takes changes (Channex) gets
the restrictions with the rates: minimum stay on arrival, maximum stay,
closed to arrival, closed to departure and stop-sell. Cut-off goes as the
minimum days in advance, rounded up to whole days (6 hours becomes 1 day),
and max advance as the maximum days in advance. They are sent only
once the property has a stay restriction, so restrictions you keep in the
channel manager itself are not overwritten until then. Kamra does not
refuse a booking that comes in from a channel.

Season **Minimum nights** still works as before, and is not sent to the
channel manager.

## Change many dates in one go (API and AI)

An AI agent or a connected app can set prices and stay restrictions for
many room types and date ranges in one call: the `bulk_update_rates` MCP
tool, or `kamra.rates.bulk_update` in the [API reference](/api-reference).
Each row is a room type, a start and end date and, if you like, some days
of the week. A row can set a price, a percentage or clear a price, as the
Rate calendar does. It can also add a stay restriction, as **Revenue →
Stay restrictions** does. Stop-sell closes the nights for sale.

Kamra checks every row the same way as the Rate calendar: the
guardrails, the busy-house minimum and the dates. If one row is wrong,
nothing is saved, and the answer lists each wrong row and why. It needs
the same right as typing a price in the Rate calendar.

## Add meal plans

1. Open **Revenue → Meal Plans → New**.
2. Pick a **Code**: EP, CP, MAP or AP.
3. Give it a **Label** guests understand, such as "Bed & breakfast".
4. Enter **Price per adult / night** and **Price per child / night**.
5. Tick **Default** for the plan the desk booking form should start with.
6. Click **Save**.

![The meal plans: Room Only, Breakfast Included and Breakfast + Dinner, priced per adult and per child per night](/img/revenue/meal-plans.png)

The booking page lists every meal plan, plus **Room only**.

## Make a voucher

1. Open **Revenue → Vouchers → New**.
2. Enter a **Code**. Guests type it in any case; Kamra stores it in
   capitals.
3. Pick a **Type** - **Percent** or **Amount** - and a **Value**.
4. Optional: **Valid from**, **Valid to**, **Minimum nights** and
   **Max uses (0 = unlimited)**.
5. Click **Save**.

![The vouchers, among them WELCOME500 for 500 off and STAYLONGER for 10% off stays of three nights or more](/img/revenue/vouchers.png)

Guests enter a voucher under **Have a code?** on the booking page; the
desk enters it on the booking form, or on an open folio under **Give a
discount** (see [Billing](/billing#give-a-discount)). **Used** counts each
booking or folio that redeemed it. **Max uses** 0 means a code can be used
any number of times.

## Give a long-stay discount

Long stays can pay less per night without anyone typing a code.

1. Open **Revenue → Long-stay Discounts → New**.
2. Enter **Stays of at least (nights)** and the **Discount % off the room
   rate**, for example `7` and `10`.
3. Optional: a **Room type**. Blank applies to every room type.
4. Click **Save**. Add more tiers the same way, for example 28 nights at
   25%.

A stay gets the highest tier it reaches: with 7 nights at 10% and 28
nights at 25%, a 30-night stay gets 25%. At the same tier, a rule for the
room type wins over a house-wide one. The discount comes off each room
night before tax, so the quote, the booking's locked nightly rates and the
folio all agree. The desk quote shows it as **Long stay N% off**. No night
goes below its [guardrail](#set-the-floor-and-ceiling-guardrails) floor.
It applies on the desk, the booking page and the API alike, stacks with a
rate plan and a voucher, and is skipped when the desk agrees a rate by
hand. Existing bookings keep their price.

## Give an early-bird or last-minute discount

![The Early-bird and last-minute screen with a 10 percent early-bird rule at 30 days and a 500 last-minute rule for the Suite](/img/revenue/early-bird.png)

Guests who book well ahead, or at the last minute, can pay less without a
code.

1. Open **Revenue → Early-bird and last-minute → New**.
2. Choose the **Rule**: **Early bird** (booked at least so many days before
   arrival) or **Last minute** (booked at most so many days before).
3. Type the **Days before arrival**, for example `30` for early bird or `3`
   for last minute.
4. Choose **Percent** or **Amount** and type what comes off each night, for
   example `10`.
5. Optional: a **Room type**. Blank applies to every room type.
6. Click **Save**.

When several rules fit, the guest gets the biggest discount. A rule for the
room type wins over a house-wide one. The discount comes off each room
night after a long-stay discount and never below the night's guardrail
floor. The desk quote shows it as **Early booking discount** or
**Last-minute discount**. It applies on the desk, the booking page and the
API. It is not sent to the channel manager. It skips prices typed in the
Rate calendar or on a booking, and rates the desk agrees by hand. A booking keeps it when it is
changed later: the days count from the day it was booked.

## Add experiences

Experiences are add-ons sold with a stay: a spa ritual, a tour, a
candlelit dinner, an airport transfer.

1. Open **Revenue → Experiences → New**.
2. Enter the **Name**, pick a **Category** (Spa, Tour, Dining, Activity,
   Transport, Other), and enter the **Price** and **Tax %**.
3. Optional: **Duration (e.g. 90 min, half day)**, **Description (shown
   to guests)** and a **Photo**.
4. Tick **Show on the public booking page** to offer it on `/book`.
5. Click **Save**.

![The Experiences list: spa, tour, dining, activity and transport add-ons with their price, duration, and a 1 where each shows on the booking page](/img/revenue/experiences.png)

Tick **Disabled** to stop selling one without deleting it. See
[Booking engine](/booking-engine#offer-experiences) for what guests see.

### Credits: vouchers and package credits

Set **Posts as** to **Credit** for an add-on that takes money off the
bill, such as a gift voucher or a credit that comes with a package. The
price is the amount before tax. A credit is never shown on the booking
page or the booking screen: the desk gives it on the folio (see
[Billing](/billing#add-an-add-on-or-a-credit)). Leave **Posts as** on
**Charge** for everything you sell.

## Set the floor and ceiling (guardrails)

Guardrails are the owner's limits on rate changes.

1. Open **Revenue → Guardrails → New**.
2. Pick a **Room type (blank = all)**.
3. Enter **Floor price / night** and **Ceiling price / night**.
4. Optional: **Days of week (e.g. fri, sat)**, so a weekend floor can sit
   above the midweek one.
5. Click **Save**.

![Three guardrails: a house-wide 2,200 to 15,000, Deluxe 3,500 to 9,000, and Deluxe on Friday and Saturday 4,500 to 11,000](/img/revenue/guardrails.png)

When more than one rail covers a day, the most specific one wins: room
type and days, then room type, then house-wide with days, then
house-wide.

Guardrails check **rate changes made through the AI assistant, the MCP
`set_room_rate` tool, the API or the
[Rate calendar](#price-nights-in-the-rate-calendar)**. A change outside the
rails is refused with the reason. Each accepted `set_room_rate` change is
saved as a season named "Rate set …" with priority 100, so you can see it
and undo it on the Seasons screen. Guardrails don't check seasons that staff
create by hand.

## Price by demand (hurdle rates)

1. Open **Revenue → Settings**.
2. Under **Demand pricing (hurdle rates)**, click **Add tier**.
3. Enter **Occupancy ≥** (for example `80`), a **Premium +** percentage
   and, if you want a floor, a **Hurdle** amount.
4. Under **For**, keep **All room types**, or pick one room type.
5. Click **Save**.

![Revenue settings: overbooking allowance and three demand tiers, at 70% (+10%) and 85% (+20%, minimum 6,500) for all room types, and at 85% (+25%) for Deluxe only](/img/revenue/settings.png)

For each night, Kamra counts confirmed and checked-in bookings against
the property's rooms. When that occupancy reaches a tier, the quote adds
the premium on top of the season price, and the night never sells below
the hurdle. The highest tier reached applies. A room type with its own
tiers uses those: a room-type tier that is reached beats the all-types
tiers. An AI or API rate change that undercuts the hurdle is refused, and so
is a price typed in the Rate calendar.

Guardrails don't cap the demand premium. They bound a rate at the moment it
is set through `set_room_rate` (Kamra Agent, MCP or the API) or the Rate
calendar, not premiums that rise later, staff seasons or quotes.

### Try the tiers before you rely on them

![Try the tiers for the Standard room over a week: the price before the tiers, at 0, 70 and 85 percent, and at the occupancy on the books now](/img/revenue/tier-simulator.png)

Under the tiers, **Try the tiers** shows what they do to a price. Nothing
is saved.

1. Pick a room type and the dates (up to 31 days).
2. Click **Show prices**.

Each date shows the price before the tiers, the price at 0% and at each
tier's occupancy, and the price at the occupancy on the books now. A date
marked `*` has a price typed in the Rate calendar: the tiers leave it alone.

The same page holds **Overbooking allowance**: how far above capacity
unassigned bookings may sell. `0` never oversells.

## Add a company or travel agent

**Companies** are corporate accounts:

1. Open **Revenue → Companies → New**.
2. Enter the **Company name**, tax number and a contact.
3. Optional: a **Negotiated rate plan**. Bookings for the company get
   it when no other plan is picked.
4. Tick **Credit allowed (city ledger)** if the company settles on
   account.
5. Click **Save**, then open the company again to set its **Billing
   rules** - which charge types go on the company folio. See
   [Billing](/billing).

![A company record with contact, negotiated rate plan, credit allowed and billing rules](/img/revenue/company-form.png)

**Travel agents** are booking sources with a commission. Open
**Revenue → Travel Agents → New**, enter the **Agent name**, **Type**
(Travel Agent, OTA, Tour Operator, Corporate Desk) and **Commission %**.
The desk picks the agent on the booking form, and Kamra works out the
commission on that agent's bookings.

## This year against last year

The **Revenue Dashboard** (Finance, Revenue Manager, the night auditor and
managers) has a **This year against last year** table. Pick **Today**,
**Month to date**, **Year to date** or **Next 90 days**; each row shows
occupancy, rooms sold, room revenue, total revenue, ADR and RevPAR for
this year, for the same dates one year back, and the change in percent.

- **Year to date** starts at the country pack's financial year: 1 April in
  India, 1 January where the pack sets none.
- **Next 90 days** compares rooms on the books (confirmed and in house)
  with what actually sold on the same dates last year. Future revenue is
  not shown: it is posted night by night.
- Last year's figures come from posted folio charges, the same numbers as
  the Manager's flash. **n/a** means nothing was sold last year.

## See which bookings may fall through

Kamra can tell you which bookings are likely to be cancelled, how far a night
can be overbooked and how much of a group's block will fill. It learns only
from your own past bookings and gives a reason with every number. There is no
screen for it yet: ask a [connected AI assistant](/ai-and-mcp), or use the API.

| Ask | What you get |
| --- | --- |
| **Which bookings may fall through?** | Every confirmed booking arriving in the next 14 days (up to 60) with a score from 0 to 100, the likeliest first. The score looks at how far ahead it was booked, the channel, whether a deposit was paid, the guest's earlier bookings and the number of nights. |
| **How far can we overbook?** | For each room type and night, the rooms over capacity that are safe: the bookings that should drop out in all but 5% of cases. It never goes above the **Overbooking allowance** in **Settings → Revenue**, so at 0% it is always 0; the number before that limit is shown next to it. |
| **Will the group fill its block?** | For each block still held, the room nights expected by the cutoff date, and how many rooms can go back to sale before then. |

- A booking is compared with past bookings **at the same point before
  arrival**. One that arrives in 5 days is held against bookings that were
  still standing 5 days before their arrival.
- Kamra says when it has **too little history**: below 50 past bookings at
  that point, or 5 past groups, you get no score and no forecast.
- With a **short history** the overbooking number is more careful: the less
  Kamra has to go by, the lower it is.
- Guests in house, holds and rooms booked together (a group, an itinerary, one
  guest with several rooms) count as certain to come when Kamra works out
  how far to overbook. Rooms booked together fall through together.
- It is advice. Kamra changes no allowance, releases no room and cancels
  nothing.

## Settings

| Setting | Where | Default | What it does |
| --- | --- | --- | --- |
| Overbooking allowance | **Settings → Revenue** | 0% | How far above capacity unassigned bookings may sell. |
| Demand tiers | **Settings → Revenue** | none | Premium and hurdle by forecast occupancy, for all room types or one. |
| Displayed rates include tax | **Settings → Finance** | off | When on, your prices are tax-inclusive and Kamra backs the tax out. |
| Displayed rates include the levy | **Settings → Finance**, Fees & levies | off | When on, your prices already contain the room levy and Kamra backs it out, showing it as its own line. Needs a room levy above 0%. |
| Tax mode, slab threshold and rates | **Settings → Finance** | from the country pack | The tax on room nights. |
| Cleaning fee, pet charge, room levy | **Settings → Finance** | 0 | Extra lines on every quote. |

## Good to know

- A season with **Absolute** sets the price before the demand premium, so
  a busy night can still sell above it. A night with a price [typed in the
  Rate calendar](#price-nights-in-the-rate-calendar) is the exception: no
  demand premium is added to it.
- **Minimum nights** and **Non-refundable** on a season apply to any stay
  that touches those dates, not only stays inside them.
- A voucher can't discount more than the room and meal total. It doesn't
  discount cleaning, pet or levy lines.
- A demand tier applies to the whole house unless you pick a room type
  under **For**.
- A company's **Negotiated rate plan** applies to a new booking for that
  company when the booking names no other plan. At a sister property,
  the plan with the same **Code** applies; with none, the stay is priced
  without a plan.
- When your prices include tax, the levy, or both, the guest is shown one
  price and the bill comes to exactly that price. Kamra splits the price
  into room, levy and tax by division and keeps the room rate to 6
  decimals, so the pieces add back up (100 with 10% tax inside is 90.909091,
  not 90.91). With both settings off nothing changes: rates and the levy
  stay in whole cents.
- Turning **Displayed rates include tax** or **…include the levy** on or
  off changes what your price list means for every new quote. Bookings
  already made keep the rates they were made with.
- The tax slab reads the price without the levy, so a levy inside the price
  doesn't push a night into the next slab.
- Channel Manager: when the levy is inside your prices, the price pushed to
  a channel carries the levy too, because the channel adds its own tax but
  knows no levy. An OTA booking's total is treated as the guest's price, with
  the levy and the tax both backed out of it.

## Troubleshooting

**A season isn't changing the price.** Check the dates (the end date is
inclusive), **Days of week**, **Disabled**, and whether a season for that
room type, or one with a higher **Priority**, covers the same night.

**"Voucher … needs a stay of at least … nights".** The voucher has a
**Minimum nights** larger than the stay. Other refusals name the reason:
not started, expired, fully redeemed or no longer active.

**The AI assistant or the Rate calendar says a rate is "Blocked by
guardrail".** The rate is outside a guardrail for that room type and day. Change the rate, or the
guardrail on **Revenue → Guardrails**.

## For developers

Quotes come from `kamra/pricing.py` (`quote`). Stay restrictions are
the `Rate Restriction` doctype, checked by `pricing.stay_restriction_error`
inside `quote` and on a reservation save, and sent with ARI by
`channel_ari.restriction_cells`. Rate changes go through
`kamra.api.set_room_rate`, which checks guardrails and hurdles. AI agents
use the `quote`, `booking_options` and `set_room_rate` tools. The advice on
cancellations, overbooking and groups is in `kamra/revenue_advice.py`: the
`cancellation_risk`, `overbooking_level` and `group_pickup_forecast` tools. See
[MCP tools](/mcp-tools) and the [API reference](/api-reference).
