# Desk scenarios

Real situations at the front desk, and what good looks like in each one.
Every scenario is proved by a case in the front desk eval,
[`kamra/scripts/frontdesk_eval.py`](https://github.com/Kamra-PMS/kamra-pms/blob/develop/kamra/scripts/frontdesk_eval.py).
The eval signs in as a real Front Desk user and works through the same
calls the screens use, so a broken scenario fails the eval.

Run it on a test site:

```bash
bench --site your-site.localhost execute kamra.scripts.frontdesk_eval.execute
```

It runs inside a transaction and rolls back, so it leaves no data behind.

**Severity** says how bad it is when the scenario goes wrong:

- **High**: money, tax or the law is wrong, or a guest is turned away.
- **Medium**: the desk cannot finish the job without a manager or a workaround.
- **Low**: the job gets done, but slower or with confusion.

## Company GST invoice

- **Guest situation:** A guest stays on a company's account. The company
  pays the room and needs a tax invoice in its own name, with its GSTIN.
- **Staff job:** Book the stay as **Corporate** for the company, check the
  guest in, settle the company bill at the end.
- **Delights:** The room goes to the company bill by itself, and the invoice
  carries the company's name and GSTIN with no typing.
- **Annoys:** Having to move the room charge by hand, or retype the GSTIN.
- **Blocks:** The invoice shows the guest as the buyer, so the company
  cannot claim the input tax.
- **Severity:** High
- **Eval case:** `f14` "company GST invoice"

## Cash variance at shift close

- **Guest situation:** None. The shift ends and the cashier counts the drawer.
- **Staff job:** Count the drawer and close the till from the **Cashier** card on Billing (see [Billing](/billing#count-the-drawer-and-close-the-till)).
- **Delights:** The till closes in one step, shows the difference, and a
  manager sees it flagged when it is more than the property allows.
- **Annoys:** Not seeing what the drawer should hold before counting.
- **Blocks:** A short till that cannot be closed, or closes with no record
  of the difference.
- **Severity:** High
- **Eval case:** `f15` "cash variance at shift close"

## Banquet advance

- **Guest situation:** A customer comes to the desk to pay an advance for a
  wedding, plus a refundable security deposit for the hall.
- **Staff job:** Record both receipts on the function.
- **Delights:** The balance due drops by the advance at once. The deposit
  is held, not counted as payment.
- **Annoys:** Having to send the customer to the banquet office.
- **Blocks:** The deposit counts as payment, so the function looks paid
  when it is not.
- **Severity:** High
- **Eval case:** `f16` "banquet advance"

## POS bill to a room

- **Guest situation:** An in-house guest eats at the restaurant and asks
  to sign the bill to their room.
- **Staff job:** Use **Charge to room** on the bill, then deliver it.
- **Delights:** The bill lands on the guest's folio once, with the outlet's
  tax, and the guest pays everything at check-out.
- **Annoys:** Having to look up which reservation the room belongs to.
- **Blocks:** The bill posts twice, or to the wrong guest.
- **Severity:** High
- **Eval case:** `f17` "POS bill to a room"

## Arabic desk

- **Guest situation:** A guest with an Arabic name is checked in by staff
  who work in Arabic.
- **Staff job:** Book the guest with their name in Arabic script, find them
  again later, and work the bill in Arabic.
- **Delights:** The name is stored as typed and search finds it. Kamra's
  messages, such as a refusal, come back in Arabic.
- **Annoys:** Messages that fall back to English.
- **Blocks:** An Arabic name that cannot be saved or found.
- **Severity:** Medium
- **Eval case:** `f18` "Arabic desk"

## Agent-run check-in

- **Guest situation:** An AI agent, connected over MCP with the desk's
  access, is asked to check a guest in.
- **Staff job:** Let the agent do it, but only when the stay is ready.
- **Delights:** The agent first asks what is missing, says so plainly, and
  checks the guest in once a room is given. The action is in the activity
  log as an MCP action.
- **Annoys:** The agent tries and fails without saying why.
- **Blocks:** The agent checks in a guest with no room, or skips a step the
  desk has to do.
- **Severity:** High
- **Eval case:** `f19` "agent-run check-in"

## Morning no-show release

- **Guest situation:** A guest booked for last night never arrived.
- **Staff job:** In the morning, use **Mark no-show** on the arrival in Today.
- **Delights:** The confirm step shows the fee the policy will charge, the
  fee posted is the same, and the room is free to sell straight away.
- **Annoys:** A fee on screen that differs from the fee posted.
- **Blocks:** The room stays held, so a walk-in is turned away.
- **Severity:** High
- **Eval case:** `f20` "morning no-show release"

## Due-out with a balance

- **Guest situation:** A guest leaving today still owes money on the bill.
- **Staff job:** Open check-out, collect what is owed, check the guest out.
- **Delights:** Check-out shows the exact amount owed up front, and lets the
  guest go as soon as it is paid.
- **Annoys:** Finding out about the balance only when check-out fails.
- **Blocks:** A guest checked out with money still owed.
- **Severity:** High
- **Eval case:** `f21` "due-out with a balance"

## Add a scenario

1. Copy the template below to the end of the list above.
2. Add a case to `kamra/scripts/frontdesk_eval.py`: a function decorated
   with `@check("<scenario name>: <what must be true>")`, numbered after the
   last one (`f22`, `f23`, ...). Do the staff job inside `with at_the_desk():`
   so it runs as a Front Desk user. Set up anything the desk does not own
   (a company, an outlet, a hall) as Administrator before it.
3. Add the function to the list in `execute()`.
4. Run the eval and check your case passes. Then break the behaviour on
   purpose and check it fails.
5. Open a pull request with the page and the case together.

```md
## <Scenario name>

- **Guest situation:** What the guest wants or what happened.
- **Staff job:** What the desk has to do, naming the screen and the button.
- **Delights:** What good looks like.
- **Annoys:** What slows the desk down but still works.
- **Blocks:** What stops the job, or gets money, tax or a guest wrong.
- **Severity:** High, Medium or Low
- **Eval case:** `fNN` "<scenario name>"
```
