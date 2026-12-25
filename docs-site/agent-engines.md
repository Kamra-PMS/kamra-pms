# Built-in engines

Kamra has a few built-in engines that look at the property and recommend
what to do next. They are plain rules in code, not an AI model, and they
work without any AI key. Each one can also act on its own, as far as the
property allows.

| Engine | What it does | Risk | Can be undone |
| --- | --- | --- | --- |
| Room allocation | Gives today's arrivals without a room the room that fits their requests best (VIPs, views, floors, accessible rooms, connecting rooms). | Operations | No |
| Demand pricing | Moves a night's price 10% up when the house is 80% full, or 10% down when it is under 30% full within the next 7 days. Always inside the Rate Guardrails. | Money | Yes |
| Come-back messages | Drafts the come-back message to past guests who agreed to hear from the hotel. | Guest-facing | No |
| Cancellation risk | Flags stays in the next 14 days likely to cancel (35% or more), from lead time, channel, deposit, guest history and stay length. | Advice | - |
| Overbooking level | Per night, the rooms it is safe to sell over capacity, from the stays on the books and how often stays like them cancel or don't turn up. Never more than the property's overbooking allowance. | Advice | - |
| Group pickup | Each group block's expected final pickup, from how much of their blocks past groups used, and the rooms to release before the cutoff. | Advice | - |
| Receivables chase order | Overdue company bills ranked 0-100: amount overdue (40), age (30), credit limit used (15) and payment habit (15). Disputed bills don't count as overdue, and a reversed payment doesn't count as a payment. | Advice | - |

The four advisors never act on their own, whatever the mode: each
recommendation waits for a person, and approving it records that someone
acted on it. Every score lists the factors behind it. Until the property has
50 finished stays in the last year (5 finished groups for pickup), the
advisors use standard starting rates and say so (`calibration.calibrated`
is false). After that they use the property's own history.

## Modes

Each engine has its own mode at each property. A Hotel Admin sets it on
**Kamra Agent > Recommendations**.

| Mode | What happens |
| --- | --- |
| Off | The engine does not run. Every engine starts here. |
| Manual | The engine recommends. A person approves or rejects each recommendation. |
| Suggest | The engine acts on its own when its confidence reaches the property's threshold (0 to 1, default 0.8). It leaves the rest for a person. |
| Autopilot | The engine acts on its own and logs every action. |

Two rules hold whatever the mode:

- **Money needs more confidence.** Demand pricing never acts below 0.9
  confidence, even when the threshold is lower.
- **A guest is never messaged by an engine alone.** Come-back messages
  always wait for a person, even on autopilot.

## How an action runs

An engine acts through the same function a person uses for the same
change. A price goes through the Rate calendar's own check, so it can never
leave the floor and ceiling of the Rate Guardrails or undercut a hurdle
rate. A room goes through the same check as assigning rooms from the tape
chart, so a room that is taken or of another type is never given.

When the engine acts on its own, it acts as the Kamra Agent user. When a
person approves, it runs under that person's own role. If a guardrail, a
role or a check refuses the action, the recommendation is marked
**Failed** with the reason, and nothing changes. The same recommendation is not
tried again for 24 hours.

## The decision log

Every recommendation is kept as a decision with:

- the reason, in one sentence;
- the records it read (the reservation, the room type, the guardrail);
- the inputs (occupancy, the current price, the guest's requests);
- its confidence;
- what happened: Pending, Executed (the engine acted), Approved, Rejected,
  Reverted, Superseded (no longer recommended) or Failed;
- who approved, rejected or reverted it.

Each decision has a row in the activity log on **Kamra Agent**, so the
engines' work shows next to every other action on the property.

**Undo** puts a night's price back to what it was, as long as nobody has
changed it since.

## Who can do what

| Permission (Agent Decision) | Default roles |
| --- | --- |
| View decisions | Hotel Admin, Revenue Manager, Front Desk, Finance, Kamra Agent |
| Decide (approve, reject, undo, check now) | Hotel Admin, Revenue Manager, Front Desk |
| Configure engines (set modes) | Hotel Admin |

Approving also needs the right for the action itself: a price needs
**Set rates**, a room needs **Plan stays**, and a message needs **Handle
guests**. An AI agent's own identity never approves a recommendation.

Change these in Role Permission Manager, as for any Kamra action.

## API and MCP

| Endpoint | What |
| --- | --- |
| `kamra.agents_api.engine_settings` | Every engine with its mode and threshold |
| `kamra.agents_api.set_engine_mode` | Set an engine's mode and threshold |
| `kamra.agents_api.decisions` | Decisions, by default those waiting for a person |
| `kamra.agents_api.decision_detail` | One decision |
| `kamra.agents_api.run_engines` | Ask the engines for their recommendations now |
| `kamra.agents_api.decide` | Approve or reject a decision |
| `kamra.agents_api.reverse_decision` | Undo a decision |
| `kamra.revenue_advice.cancellation_risk` | Stays most likely to cancel, with their factors |
| `kamra.revenue_advice.overbooking_levels` | Safe overbooking per night |
| `kamra.revenue_advice.group_pickup` | Group pickup forecast and release advice |
| `kamra.revenue_advice.receivables_chase` | Company bills in the order to chase them |

Over MCP, a connected AI can list recommendations (`agent_recommendations`,
`agent_decision_detail`) and approve or reject one on the user's say-so
(`agent_decide`). The advisors' figures are also read-only tools:
`cancellation_risk`, `overbooking_levels`, `group_pickup_forecast` and
`receivables_chase_order`. It cannot change an engine's mode, so an AI can never give
itself more freedom to act.

The engines run every hour. **Check now** runs them at once.
