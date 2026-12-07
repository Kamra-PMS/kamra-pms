# Mobile coverage

Synthetic Playwright smoke across every route in `frontend/src/App.tsx` (staff, public, `/login`, `/hk`, `/book`, `/checkin/:token`, detail routes with fixture IDs, redirects and the not-found page). It starts Vite locally and answers every API call from fixtures — it never contacts a live site.

```bash
cd frontend && npm run mobile:coverage
MOBILE_COVERAGE_ROUTE=/tape npm run mobile:coverage   # one route, no report rewrite
MOBILE_COVERAGE_PORT=4219 npm run mobile:coverage     # if 4218 is busy
```

Install the browser once if Playwright asks: `npx playwright install chromium`.

Each route is visited at 320, 360, 390 and 430 px wide (844 tall); Today, Tape, Hotel Finance, Housekeeping Board and Reservations also run at 1440 for desktop regression. Every visit checks:

- no page-level horizontal overflow (`scrollWidth - clientWidth <= 1`, and the root is not hiding it with `overflow-x: hidden`)
- no uncaught page errors or screen crashes
- visible text inputs, textareas and selects are at least 16px (mobile widths)
- the viewport meta does not set `user-scalable=no` or `maximum-scale=1`

The booking dialog is opened from Today and Tape at 390 and its guest field focused; the field must be at least 16px.

Results: **Pass**, **Fail** (exit code 1), **Blocked** (reported, not fatal). Blocked means the screen needs a dedicated fixture: it crashed with the generic catch-all answers (safe empty shapes, then `[]`, then a server error), so its layout could not be judged. [MATRIX.md](./MATRIX.md) has the route × width grid with access notes; [results.json](./results.json) has overflow px, failing fields, errors and catch-all methods; `shots/` holds failure evidence plus Today, Tape, Hotel Finance, HK and booking-focus shots at 390.

Follow-up hardening (PR branch): sticky/fixed chrome uses `env(safe-area-inset-*)` on public booking/listing headers, connection banner, POS bill bar, settings/banquet save bars and Tape range preview; wide tables on Laundry, settings rates/hurdles, Group Quotation, Registration Card, banquet Economics and BanquetDocument scroll inside `overflow-x-auto` wrappers (no root `overflow-x: hidden`).

This harness does **not** claim real iPhone Safari or Android Chrome keyboard / `visualViewport.scale` verification. Chromium emulation Pass is not a hardware Pass.
