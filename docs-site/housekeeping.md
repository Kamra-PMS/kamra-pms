# Housekeeping - rooms, cleans and laundry

The Housekeeping module keeps every room's status current and gets rooms
cleaned in the right order. Supervisors and the front desk watch the
**Housekeeping Board**; attendants work from the **phone app**, where they take
rooms, mark them done, post minibar charges and log lost property.
Guest laundry runs from the same module.

![The Housekeeping Board: every room by floor, coloured by status, with the guest in it and the open task and its assignee](/img/housekeeping/room-board.png)

## Before you start

1. **Give staff the right role.** In **Settings → Staff & access**:
   - **Housekeeping** for attendants. They get the phone app, the task
     list, laundry and lost & found, and can mark rooms **Clean** or
     **Dirty**.
   - **Housekeeping Supervisor** for supervisors. It includes everything
     Housekeeping can do, plus the **Housekeeping Board**, the right to mark rooms
     **Inspected**, **Ready** or **Out of Order**, to pass inspections and
     to assign tasks, and **Settings → Housekeeping**.
   - The **Front Desk** and **Hotel Admin** roles can also use the Room
     Board and set any status.
2. **Set the task deadlines** in **Settings → Housekeeping → Task
   deadlines** (see [Settings](#settings)). Kamra uses them to flag late
   cleans and escalate them.
3. **Put a mobile number on each manager's user** if you want escalations
   on WhatsApp. Alerts go out over the property's WhatsApp connection
   ([WhatsApp setup](/whatsapp)).
4. **Fill in the laundry rate card** if you take guest laundry:
   **Housekeeping → Laundry → Price menu** (see
   [Set up the laundry price menu](#set-up-the-laundry-price-menu)).

## Where cleaning tasks come from

- **Check-out.** When the desk checks a guest out, Kamra marks the room
  **Dirty** and creates a **Checkout Clean** task with **High** priority.
  A room that is **Out of Order** gets no task.
- **Maintenance tickets.** When someone starts a guest request in the
  **Maintenance** category for a room, Kamra adds a **Maintenance** task
  to that room (see [Operations](/operations)).
- **Inspections.** With **Inspect after every checkout clean** on, a
  finished checkout clean creates an **Inspection** task.
- **By hand.** **Housekeeping → Tasks → New**: pick the room, the type
  (**Checkout Clean**, **Stayover Clean**, **Deep Clean**, **Inspection**,
  **Maintenance**), the priority and an optional note.

![The New Housekeeping Task form with room, type, priority, status and notes](/img/housekeeping/new-task.png)

Every task gets a deadline when it is created: its priority's minutes
from **Task deadlines**.

## Check every room on the Housekeeping Board

1. Open **Housekeeping → Housekeeping Board**.
2. Each tile shows the room number, its status, the guest staying in it,
   and the open task with its type and assignee. A bed icon means the
   room is occupied; an arrow icon means the guest is due out today.
3. Use the buttons along the top to show only **Dirty**, **Clean**,
   **Inspected**, **Ready** or **Out of Order** rooms, rooms **Due out**
   today, or rooms that **Has task**. Each button shows its count. The
   **Ready** button only appears while at least one room is **Ready**.
4. Use **All Floors** / **Floor 1** … to show one floor.

The board updates by itself when someone changes a room or a task. Press
**Refresh** to reload now.

For one room's whole story (who stayed, who cleaned it and when, tickets,
the next weeks) and per-room numbers, open [Rooms](/rooms).

## Change a room's status

1. On the Housekeeping Board, click the room.
2. Pick **Mark Clean**, **Mark Dirty**, **Mark Inspected**, **Mark
   Ready** or **Mark Out of Order**.

![A room's menu on the Housekeeping Board with the Mark options and, below them, the list to assign the room's task to a housekeeper](/img/housekeeping/room-board-menu.png)

**Ready** means the room passed its inspection, for hotels that inspect
every checkout clean (see [Settings](#settings)). Those hotels use
**Clean** for "cleaned, waiting for the supervisor" and **Ready** for
"passed, sell it", so **Mark Inspected** is not offered there. Attendants only see
**Mark Clean** and **Mark Dirty**. Passing a room (**Inspected** or
**Ready**) or taking it **Out of Order** is for a supervisor, the front
desk or a Hotel Admin. Kamra checks this on the server too, and logs every
change.

## Change many rooms at once

![The Housekeeping Board in select mode: three rooms ticked, and the bar with Select all, Clear selection, the Mark buttons, Assign open tasks to and Clear assignment](/img/housekeeping/bulk-select.png)

1. On the Housekeeping Board, press **Select rooms**.
2. Tap each room you want. Press **Select all** to pick every room the
   board shows now (after your filters), or **Select floor** above a floor.
3. Pick **Mark Clean**, **Mark Dirty** or another **Mark** button to set
   every selected room to that status.
4. Supervisors can also pick a housekeeper in **Assign open tasks to…**, or
   press **Clear assignment** to put the rooms' open tasks back in the pool.
5. Press **Done** when you finish.

Each room follows the same rules as one room at a time. If a room is
refused (for example an attendant marking a room **Inspected**, or a room
with no open task to assign), the board lists that room and the reason.
The other rooms still change, and the refused rooms stay selected.

## Work from the phone app

The phone app is made for one hand on a housekeeping trolley. Open
**Housekeeping → Phone App**, or go to `/kamra/hk` on your Kamra address,
and sign in. Add it to the phone's home screen so staff open it like an
app.

![The phone app's My Tasks tab: room 203 assigned and waiting to be accepted, room 104 ready to start](/img/housekeeping/hk-my-tasks.png)

The app has four tabs along the bottom:

| Tab | What it shows |
| --- | --- |
| **My Tasks** | Tasks assigned to you or taken by you |
| **Available** | Tasks nobody has taken yet |
| **Rooms** | Every room and its status; tap an occupied room to post a charge |
| **Laundry** | Pickup requests and bags in hand (same as the desk's laundry board) |

Tasks are sorted so the right room comes first: rooms with a guest
arriving today, then checkout cleans, then by priority (**Urgent**,
**High**, **Medium**, **Low**), then oldest first. Each card shows:

- a star for a VIP guest,
- **arrival today** (with the guest's arrival time when the booking has
  one),
- the guest's requests from the booking, and any task note,
- **overdue** once the task is past its deadline.

### Get a ring when a room needs a check

When the front desk asks for a room check before check-out, phones can ring
so the room is taken quickly. Turn it on under **Settings → Housekeeping →
Check-out → Alert housekeeping phones for room checks** (it works together
with **Require a room check before check-out**). It needs an `https`
address, and the server's `scheduler_tick_interval` set to 60: Frappe's
default tick is 4 minutes, so the rings would come that far apart.

Each phone turns it on once. On **My Tasks** or **Available**, press
**Turn on alerts** in the amber bar and allow notifications. The bar then
reads **This phone rings for room checks.** On an iPhone, add the app to
the Home Screen and open it from there first, or the browser can't ring.
Each person can have alerts on for their 5 most recently used phones or
devices (room checks and kitchen orders together). Turning them on for a
sixth turns off the one used longest ago. A phone that was someone else's
becomes yours when you turn alerts on, and starts with only what you turned
on.

- Every phone with alerts on rings when the check is asked for. A room
  given to one attendant rings only their phone, right away, and that ring
  counts as one of the 10. Only people who may do housekeeping at that
  property ring.
- The alert names only the room number, because it can show on a locked
  phone. Tapping it opens the app on **Available**, where you take the room.
- It rings again once a minute until someone takes the room, 10 times at
  most. Taking the room, or the guest checking out, stops it.
- After the 10th ring with no answer, the front desk gets a notification
  (**No answer from housekeeping**). Giving the room to someone, or
  clearing its assignment, doesn't give the 10 rings back and doesn't clear
  that notice. Only an attendant declining the room does: it goes back to
  everyone with a fresh 10.

The front desk sees the same on the check-out screen: **Phone alert 3 of
10 sent**, or **No housekeeping phone has alerts on. Please call
housekeeping.** when nobody has turned them on. After an unanswered round,
**Alert again** starts a fresh ten rings.

### Take a room from the pool

1. Open **Available**.
2. Tap **Take this room** on a card. The task moves to **My Tasks**.

![The Available tab with three unassigned rooms, one of them a VIP stayover that is overdue](/img/housekeeping/hk-available.png)

If someone else took the room a moment earlier, Kamra refuses the second
tap, shows *Already taken by …* at the top, and the card leaves
**Available**.

### Accept or decline a room you were given

A task assigned to you shows **assigned to you** with **Accept** and
**Decline**.

- Tap **Accept** to keep it.
- Tap **Decline**, type a reason if you want (it's optional), and tap
  **Send back**. The task goes back to **Available** and the reason is
  kept on the task. **Keep** cancels.

### Clean a room

1. On **My Tasks**, tap **Start** when you begin. The card shows **In
   progress…**.
2. To keep proof of the clean, tap **Add photo / video** and take a photo
   or pick one. Add as many as you need; tap the red **×** on a thumbnail
   to remove it.
3. Tap **Done ✓**.

![A housekeeper takes room 105 from Available, starts it, marks it done, and the room shows Clean](/img/housekeeping/hk-take-and-finish.gif)

When a clean is done, the room turns **Clean** on every screen. If the
clean finishes after its deadline, the task is marked as a missed
deadline. If a guest is arriving today in that room, the front desk gets
a WhatsApp message that the room is ready.

### Tick the cleaning checklist

![A checkout clean of room 205 on the phone app, with a five-step checklist, two steps ticked and Done greyed out](/img/housekeeping/hk-checklist.png)

When the property has a checklist for the clean, the card shows it under
**Checklist**. Tick each step as you do it. **Done ✓** stays greyed out
until every step is ticked. An **Inspection** card shows the same list,
with the steps the housekeeper ticked, so the supervisor checks against it.

To set up the lists, open **Housekeeping → Cleaning Checklists** and press
**New**. Pick the **Clean** (Checkout Clean, Stayover Clean or Deep Clean)
and a **Room type**, and type the **Steps**, one per line. Leave **Room
type** blank for a list that every room type without its own list uses.
Only a Housekeeping Supervisor or Hotel Admin can change the lists.

![The Cleaning Checklists screen: a checkout clean list for every room type, one for the Suite and a stayover clean list](/img/housekeeping/cleaning-checklists.png)

To have every checkout clean checked by a supervisor, turn on **Inspect
after every checkout clean** in **Settings → Housekeeping**. A finished
clean then waits for an **Inspection**: the room shows **Clean** with an
open inspection task, and turns **Ready** only when a supervisor passes it.

### Pass an inspection

An **Inspection** card has **Pass inspection ✓** instead of **Done ✓**.
Only a supervisor (Housekeeping Supervisor, Front Desk or Hotel Admin)
can tap it; an attendant sees the button greyed out as **Supervisor
passes**. Passing the inspection marks the room **Ready** when **Inspect
after every checkout clean** is on, and **Inspected** otherwise. It never
sets the room back to **Clean**.

![An inspection card for room 106 on the phone app with the Pass inspection button](/img/housekeeping/hk-inspection.png)

If the server refuses a tap, the app says why at the top of the screen,
for example *Already taken by …* when someone else took the room first.

The front desk sees the photos from the room's latest clean on **Today**
(the camera button on the room), and on the task in **Housekeeping →
Tasks**.

### Fail an inspection

A supervisor who finds the room not ready presses **Fail** on the
inspection and says what failed. The room goes back to Dirty and a
re-clean is handed to the housekeeper whose clean failed, with the reason
on it. The failed inspection counts against that housekeeper's pass rate.

## Room status cases

When the front office and housekeeping disagree on a room (the board shows
Occupied with no guest in house, a guest is in a room the board shows
Vacant, or an out-of-order room has a guest), the **Housekeeping Board**
lists it under **Room status cases**. Press **Open case** to give it an
owner (you, or a housekeeper you pick). One room has one open case at a
time. Whoever sorts it out presses **Close case** and says what was found;
the reason stays on the record and on the Activity log. Switch it off in
**Settings → Housekeeping → Room status cases**.

## Inspection pass rate and turn time

Supervisors see, on the **Housekeeping Board**, each housekeeper's and
each room type's inspection pass rate over the last 30 days, with the
average checkout-clean turn time (from the task being made to it being
done). An inspection counts for the housekeeper whose clean it checked.
Switch it off in **Settings → Housekeeping → Inspection pass rate and
turn time**.

## Assign a room to a housekeeper

Staff take rooms from the **Available** pool themselves. A supervisor can
also hand a room's open task to a named person:

1. On the Housekeeping Board, click the room.
2. Under **Assign *task* to** (for example **Assign Checkout Clean to**),
   pick the person in **Choose a housekeeper…**.

The task then shows on that person's **My Tasks** as **assigned to you**
until they accept or decline it. The list only has enabled users with the
**Housekeeping** or **Housekeeping Supervisor** role who work at this
property. Kamra refuses the assignment if you aren't a supervisor (Housekeeping
Supervisor, Front Desk or Hotel Admin), if the person isn't housekeeping
staff here, or if the task is already **Done** or **Verified**. AI agents
connected over MCP use the `hk_assign_task` tool, with the same rules.

## See all tasks

**Housekeeping → Tasks** lists every task, newest first, with its room,
type, priority and status. Click a task to change it or to see its
photos.

![The Housekeeping Tasks list: five pending cleans and one done](/img/housekeeping/tasks.png)

A task's status goes **Pending → In Progress → Done**. **Verified** is
for an inspection: setting a task to **Verified** marks the room
**Inspected** (or **Ready** when **Inspect after every checkout clean**
is on). From the phone app, **Done** on an inspection counts as
**Verified**, and only a supervisor can verify. Setting an inspection to
**Done** here closes the task without changing the room. Use the
**Status** filter to show one status.

## Late tasks and escalation

Every 15 minutes Kamra looks for open tasks past their deadline:

1. As soon as a task is overdue, it is marked as a missed deadline and
   everyone with the **Front Desk** role gets a WhatsApp message: *room,
   task, priority, minutes past due*, ending *escalated to the front
   desk*.
2. If it is still open after another full deadline (for example, a
   **High** clean still open 45 minutes after it was due), everyone with
   the **Hotel Admin** role gets a second message, ending *escalated to
   the hotel admin*.

Messages go to the mobile number on each user's record, over the
property's WhatsApp connection. Without a connected WhatsApp number the
escalation is only written to the activity log.

## Post minibar and laundry charges from the room

1. In the phone app, open **Rooms**.
2. Tap an occupied room (rooms with a bed icon).
3. Pick **Minibar** or **Laundry**, write what was used ("2 cola, 1
   water") and the amount.
4. Tap **Post**.

![Posting a minibar charge of 240 to room 103 from the phone app](/img/housekeeping/hk-post-charge.png)

The charge goes on the in-house guest's folio. Housekeeping can only post
**Minibar** or **Laundry**, the amount must be more than zero, and the
room must have a checked-in guest. Tax on the line is worked out by
Kamra, not by the housekeeper: laundry at your country's rate for
services, minibar at its food and drink rate (see
[Country setup](/country-setup)). For counted laundry bags, use the laundry
board instead (below): it prices from the rate card.

## Handle guest laundry

**Housekeeping → Laundry** (also under **Finance → Laundry**) is the
laundry board. **Pickup requests** waits to be collected, **In hand**
are bags out with the laundry, **Recent** are the last delivered or
cancelled bags.

![The laundry board: a pickup request for room 101 and two bags in hand, one ready and one in process](/img/housekeeping/laundry-board.png)

1. **Log the request.** Press **Log pickup request**, pick the room, press
   **Standard service** to switch it to express if the guest wants it, add a note ("bag on the door after
   3 pm"), and press **Add to pickup queue**. Guests can also ask for a
   pickup themselves from their online check-in page once they are
   checked in.
2. **Collect and count.** At the door, press **Collect & count** on the
   request. Use **+** and **−** on each item and service, with the guest.
   Prices come from the price menu; you can't type a price. Press
   **Collect … pieces**. To take a bag with no request first, press
   **Collect now**.
3. **Send it.** Press **Send to laundry**, and **Mark ready** when it
   comes back.
4. **Return and deliver.** Press **Return & deliver**, count each item
   back in (or press **Everything came back**), and press **Deliver &
   bill**.

![Counting a bag with the guest: blazer, dress and jeans added, then collected](/img/housekeeping/laundry-collect.gif)

![Returning a bag to room 102 with one saree short and a note saying why](/img/housekeeping/laundry-return.png)

When the bag is delivered, Kamra posts the laundry bill to the guest's
folio. If a piece is missing, you must write why in the shortage box
before you can deliver; the note stays on the order.

Each bag gets a **Ready by** time: 8 pm today for express, 8 pm tomorrow
for standard. A bag past that time shows **overdue**. **Docket** prints
a slip for the bag on the thermal printer.

**House laundry and free bags.** In **Collect now**, choose **House
(uniforms / linen)** for hotel items, or tick **Complimentary - don't
bill the guest**. Kamra counts these bags but never bills them.

**Cancel** a bag that won't be done. You must give a reason; it is saved
on the order.

The **Billing** tab shows laundry revenue for the last days: billed
orders, pieces, revenue by service, and how many bags were house or
complimentary.

## Set up the laundry price menu

1. Open **Housekeeping → Laundry → Price menu**.
2. Press **Add rate**. Enter the item (Shirt, Saree…), the service
   (**Wash & Iron**, **Dry Clean** or **Iron Only**), the rate and,
   optionally, the express rate.
3. Press **Save**.

![The laundry rate card with items, services, rates and express rates](/img/housekeeping/laundry-price-menu.png)

A blank express rate uses the **Express price** multiplier in
**Settings → Housekeeping** (1.5 × the rate by default). The same card
is in **Settings → Housekeeping → Laundry rate card**, with **Import
CSV** and **Export CSV** for loading a whole list. Front Desk, Finance
and Hotel Admin can change rates; housekeepers can only read them.

## Log lost, missing and damaged items

From the phone:

1. Tap the box icon at the top of the phone app.
2. Choose **Found**, **Missing** or **Damaged**.
3. Write what it is, pick the room if you know it, and tap **Log it**.

![Logging a found grey hoodie from room 204 on the phone app](/img/housekeeping/hk-log-item.png)

The item lands in **Housekeeping → Lost & Found** as **In Storage**, with
today's date and your name. The desk can also add items there with
**New**.

![The Lost & Found register: found and missing items with their room, the day they were logged and In Storage](/img/housekeeping/lost-found.png)

When the guest collects the item, open it and set **Status** to
**Returned**, the **Guest** and **Returned on**. Use **Disposed** for
items you throw away or donate. Filter the list by **Kind** and
**Status**.

## Hand over a shift

**Finance → Shift Handover** keeps a record per shift (**Morning**,
**Evening**, **Night**): opening cash, cash collected, payouts, closing
cash, who you handed over to, and notes for the next shift. Press
**New**, fill it in, and set **Status** to **Closed** when the next shift
has taken over.

![The Shift Handover list: one row per shift with its date, slot, status and closing cash](/img/housekeeping/shift-handover.png)

It is a plain record: Kamra doesn't calculate the cash figures. For the
till count with variance, use the cashier's **My Till** and **Shift
Report** (see [Billing](/billing)).

## Settings

**Settings → Housekeeping** (Hotel Admin or Housekeeping Supervisor).
**Module on** hides or shows the whole module.

![Settings → Housekeeping: task deadlines, room turnover and the laundry express multiplier](/img/housekeeping/settings.png)

| Setting | Where | Default | What it does |
| --- | --- | --- | --- |
| **Urgent** / **High** / **Medium** / **Low** | Task deadlines | 20 / 45 / 90 / 180 min | Minutes from creation until a task of that priority is overdue and escalates |
| **Inspect after every checkout clean** | Room turnover | Off | When a checkout clean is done, creates a **High** **Inspection** task; passing it marks the room **Ready** |
| **Inspection takes** | Room turnover | 30 min | The deadline of that inspection task |
| **Express price** | Laundry | 1.5 × regular | Express price for rate card lines with no express rate |

## Good to know

- A task's deadline is set when it is created. Changing a deadline in
  Settings only affects new tasks.
- **Done** on a clean sets the room to **Clean**. An inspection never
  sets a room back to **Clean**: passing it marks the room **Inspected**,
  or **Ready** when inspections are on.
- Photos and videos on a task can be up to 25 MB each.
- The phone app updates by itself every 20 seconds. The Housekeeping Board
  updates as soon as a room or task changes, or every minute when the live
  connection is down; tap **Refresh** to reload now.
- A laundry pickup request needs a checked-in guest in the room. A guest
  can't request a second pickup while one is still waiting.

## Troubleshooting

**"Only a housekeeping supervisor can set a room to Inspected."** (or
**Ready**, or **Out of Order**) The user has the Housekeeping role only.
Give them **Housekeeping Supervisor**, or ask a supervisor or the desk to
pass the room. The same goes for *"Only a housekeeping supervisor can
pass an inspection or verify a clean."* and *"Only a housekeeping
supervisor can assign tasks."*

**"… is not housekeeping staff at this property."** The person you picked
has no Housekeeping role, is disabled, or is limited to other
properties. Check them in **Settings → Staff & access**.

**"No checked-in guest in that room to bill."** The minibar or laundry
post needs a guest who is checked in. Check the room on the front desk's
**Today** screen.

**"No rate for … add it to the rate card first."** That item and service
isn't on the price menu, or it was disabled. Add it in **Laundry → Price
menu**.

**"Still pending: …"** when delivering laundry. Count the missing pieces
back in, or write a shortage note.

**Escalations don't arrive on WhatsApp.** Check that the property has an
active WhatsApp connection in **Operations → Channels**, and that the
Front Desk and Hotel Admin users have a mobile number on their user
record.

**The phone app shows nothing assigned.** Open **Available**: tasks wait
there until someone takes them.

## For developers

The phone app, Housekeeping Board and tasks run on `kamra.api` endpoints
(`hk_queue`, `hk_update_task`, `hk_claim_task`, `hk_accept_task`,
`hk_reject_task`, `hk_assign_task`, `hk_staff`, `hk_post_consumable`, `hk_log_item`,
`room_board`, `set_housekeeping_status`); laundry runs on `kamra.laundry`.
Escalation is the scheduled job `kamra.housekeeping.escalate_overdue_tasks`
(every 15 minutes). AI agents use the same calls as MCP tools - see the
[MCP tools](/mcp-tools#housekeeping) ([laundry](/mcp-tools#laundry)) and
the [API reference](/api-reference#laundry-housekeeping).
