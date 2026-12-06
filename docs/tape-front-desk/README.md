# Tape front-desk booking speed

Scoped UX work on `/tape` and the Create Reservation sheet when opened from an empty tape cell. Visual direction follows a warm paper desk (FROMAS-style inventory rows for data layout only — not a visual clone). Global sidebar and logo are unchanged.

## Screenshots

| | Before | After |
|---|---|---|
| Tape desktop | [before/tape-desktop.png](before/tape-desktop.png) | [after/tape-desktop.png](after/tape-desktop.png) |
| Tape mobile 320 | — | [after/tape-mobile-320.png](after/tape-mobile-320.png) |
| Tape mobile 375 | — | [after/tape-mobile-375.png](after/tape-mobile-375.png) |
| Tape mobile 390 | — | [after/tape-mobile-390.png](after/tape-mobile-390.png) |
| Booking from tape (desktop) | — | [after/booking-desktop.png](after/booking-desktop.png) |
| Booking from tape (mobile 390) | — | [after/booking-mobile-390.png](after/booking-mobile-390.png) |
| Booking focus (keyboard sim) | — | [after/booking-mobile-keyboard-sim.png](after/booking-mobile-keyboard-sim.png) |

## Test notes

- Playwright: `node frontend/scripts/tape-chart-ui-check.mjs` — includes confirm booking from cell → reservation id, day spans 7/15/30, floor filter, cancel/idempotent create.
- Screenshots: `node frontend/scripts/tape-front-desk-shots.mjs` (synthetic data; Thai UI).
- Real device keyboard: **not tested on physical hardware** — mobile keyboard coverage checked via layout (single scroll for form + quote) and simulated focus screenshot only.
- Overlap: server still uses `validate_no_overlap` for reservations and `_available_rooms_raw` Room Block exclusion (including Active apartment leases). No sales/OTA stock rule changes in this PR.
