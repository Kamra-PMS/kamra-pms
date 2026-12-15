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

Over MCP, a connected AI can list recommendations (`agent_recommendations`,
`agent_decision_detail`) and approve or reject one on the user's say-so
(`agent_decide`). It cannot change an engine's mode, so an AI can never give
itself more freedom to act.

The engines run every hour. **Check now** runs them at once.
