# Settings

Everything a property configures lives in **Settings** (the gear in the
side bar). Each part of Kamra has its own page, and each page says who may
change it. Every change is checked against its limits and written to the
**Activity Log** with the old and new values.

![The settings hub: pages grouped as Property, Modules, Access, Integrations and You](/img/settings/hub.png)

## Find a setting

Type in **Search settings** (or press **/**) and pick the result. It opens
the right page and scrolls to the setting.

![Searching settings for no-show and jumping to it](/img/settings/search.gif)

## Change a setting

1. Open the page (for example **Front Desk**).
2. Change the values. Each changed setting gets an amber dot, and a bar at
   the bottom counts the unsaved changes.
3. Press **Save changes** in that bar (or **Discard**). If a value is out of range
   ("can't be above 60"), nothing is saved and the page says which one.

A setting that isn't at its default shows **Reset to default** under it.

![A module settings page with its sections and the module switch](/img/settings/module-page.png)

You only see the pages your role may change. The **Changed by** line under
each page title lists those roles; Hotel Admin can change all of them.

## The pages

| Page | What's on it | Guide |
| --- | --- | --- |
| Property | Name, legal name, short code (numbers allowance vouchers; changing it starts a new series, invoice numbers are not affected), logo, country (which selects the tax and invoicing pack), currency, time zone, address, tax registration number, invoice footer (your own lines under the tax note on every invoice, such as a company's CIN and bank details for transfers) | [Country setup](/country-setup) |
| Stay policies | Check-in and check-out times, minimum stay, free cancellation window, cancellation, no-show and early departure charges, deposits | [Reservations](/reservations) |
| Privacy & data | How long guest data and messages are kept, the privacy contact | |
| Front Desk | Arrivals, guest messages, guest alerts (WhatsApp room charge messages), messages after the stay, holds, no-shows and the day view | [Front desk](/front-desk) |
| Housekeeping | Task deadlines, room turnover and laundry pricing | [Housekeeping](/housekeeping) |
| Operations | Guest request deadlines by priority | [Operations](/operations) |
| F&B | Auto-accept KOT, void slips, table reservation window, kitchen printers, POS speed check | [F&B](/fnb#settings) |
| Banquets & Groups | Quotation margins, payment milestones, follow-ups | [Banquets](/banquets) |
| Revenue | How far the house may oversell, demand pricing | [Revenue](/revenue) |
| Finance | Room tax, fees, cashier controls (PIN, cash refund limits) | [Billing](/billing) |
| Booking Engine | The public `/book` page: on or off, instant or request to book, how guests pay | [Booking engine](/booking-engine) |

Pages for the parts of Kamra you can switch off (Housekeeping, Operations,
F&B, Banquets, Revenue, Booking Engine…) have a **Module on** switch at the
top. Only Hotel Admin can switch modules. A module that's off disappears
from the side bar for everyone, and its tools are hidden from AI agents.

## Add staff and give access

**Settings → Staff & access** lists everyone who can sign in, with their
roles and the properties they can reach.

![Staff & access: each person's roles and property access](/img/settings/staff.png)

1. Press **Add staff**.
2. Enter their **Full name** and **Email** (they sign in with it), and
   their **Job title** if you like (pick a suggestion such as Duty Manager
   or type your own). It is printed on the allowance vouchers they approve.
3. Tick their **Roles**. Each role says what it opens.
4. Choose **Property access**: all properties (including ones added
   later), or only some.
5. Leave **Email them a link to set a password** on to send an invite, or
   turn it off and share access yourself.

![The Add staff panel with the role descriptions](/img/settings/add-staff.png)

To change someone later, press **Manage** on their row. From there you can
change roles and properties, **Reset cashier PIN**, or **Deactivate** them.
Deactivated staff can't sign in, and their history stays. You can't change
your own access (on your own row you can change only your name and job
title), and only IT can change an IT administrator.

## What each role can do

**Settings → Roles & permissions** shows which apps each role opens and
which settings pages it may change. Every screen, API call and AI tool
checks the role's permissions on the server. IT can create roles and
change what each role may do in Desk (Role Permission Manager): see
[Roles and access](/roles-and-access).

| Role | Day to day |
| --- | --- |
| Hotel Admin | Runs the property: every app, all settings, staff and access |
| Front Desk | Bookings, check-in and out, guests, folios, the cashier till |
| Revenue Manager | Rates, seasons, guardrails, channels, the booking engine, banquet sales |
| Finance | Billing, ledgers, night audit, exports, tax and cashier controls |
| Night Auditor | Night Audit: arrivals, departures, closing tills, the audit pack |
| F&B Manager | Outlets, the menu, waiters and tables, the kitchen display, F&B reports and settings, approving POS voids. No folios, till or finance |
| Housekeeping Supervisor | The Housekeeping Board, inspections, task deadlines, laundry pricing |
| Housekeeping | Their own tasks, room status, lost & found, usually on the phone app |

IT (System Manager) also manages developer keys and adds properties.

## Simple or Advanced

Kamra has two sizes of menu. You pick one when you set the property up, and
a Hotel Admin can change it any time in **Settings → Property → Simple or
Advanced**.

| Mode | For | The menu |
| --- | --- | --- |
| Simple | A small hotel, guesthouse or villa | Bookings, calendar, in-house guests, housekeeping, billing, night audit, reports, rates, the booking page, the till and, if you run a restaurant, the POS |
| Advanced | A bigger hotel | Everything, including groups, banquets, guest requests, phones, revenue tools, ledgers and payables |

- Simple only makes the menu shorter. Nothing is deleted, nobody's access
  changes, and search and **All modules** still open every page.
- Today opens without the row of figures at the top in Simple.
- A new hotel set up as Simple starts without the restaurant. Tick it in
  the guided setup, or switch on F&B under Modules later.
- Banquets, guest requests, WhatsApp and phones are in the menu only in
  Advanced.
- Housekeepers, cooks and other staff with one app see the same menu in
  both modes.
- Properties that were set up before this choice existed are on Advanced.

## Switch modules off

**Settings → Modules** lists every module with its switch, so you can turn
off what this property doesn't run (a guesthouse with no restaurant turns
F&B off). Its apps leave the launcher, search and the AI agent's tools for
everyone. Front Desk and Admin are always on. Nothing is deleted;
switching a module back on brings it back as it was.

![Settings → Modules](/img/settings/modules.png)

## Integrations

- **Payments**: the gateway used for payment links (advances, deposits,
  folio settlement). Which gateways are offered depends on the country
  pack. See [Billing](/billing).

  ![Payments settings](/img/settings/payments.png)

- **AI assistant**: bring your own AI key (any OpenAI-compatible service)
  for **Kamra Agent** in the console. Guest contact and ID fields are
  removed before anything is sent to the model.

  ![AI assistant settings: provider, model and key](/img/settings/ai.png)

- **AI access (MCP)** (under Access): who may connect Claude, ChatGPT or
  another MCP client (No access, MCP Read or MCP Manage, per person),
  whether AI access is on here, **Block write tools**, single blocked
  tools, the connected clients with **Disconnect**, and extra OAuth
  sign-in addresses (IT only). See
  [Who can use MCP](/ai-and-mcp#who-can-use-mcp).

  ![AI access (MCP): the property switches, each person's MCP role, connected clients and blocked tools](/img/settings/ai-access.png)
- **ZATCA e-invoicing**: shown for Saudi Arabia only. See
  [Country setup](/country-setup).

## Languages

**Settings → Languages** lists every language Kamra ships. Switch off
the ones this site does not use. Sign-in, the staff app, the booking
page and self check-in then offer only the ones left on. English stays
on. Hotel Admin only.

The choice is for the whole site, not one property. A language you
switch off is kept: a browser that had it selected comes back to it if
you switch it on again. Until then the staff app uses the site's own
language, or English. Guests
fall back to the property's booking language when that one is still on,
then to English. A language added in a later release is on until you
switch it off.

## Appearance

**Settings → Appearance** sets the theme (light, dark or follow the
system) and the language for this browser only. Until someone picks one,
Kamra opens in the language chosen at sign-up (**System Settings →
Language** in Desk), or English if that language is off. The list is the
languages switched on under **Settings → Languages**. A right-to-left
language, such as Arabic, flips the layout.

![Appearance: theme and language](/img/settings/appearance.png)

**Your hotel's name and logo** show at the top of the sidebar and in the
browser tab, with Kamra PMS beneath, once they are set in Frappe's
**Website Settings** (`/app/website-settings`: **App Name** and **App
Logo**; the logo can also come from **Navbar Settings**). Until then the
sidebar shows the Kamra logo.

## Good to know

- Settings are per property. With several properties, switch property at
  the top of the screen before changing them.
- Nothing else writes these values: the night audit, booking engine and
  POS all read the same settings, so a change takes effect at once.
- The Activity Log (**Admin → Activity Log**) shows who changed which
  setting, when, from what to what.
- To see who signed in to Kamra and when, pick **Staff sign-ins** in the
  Activity Log's filter. It lists sign-ins, sign-outs and failed sign-ins
  for this property's staff. Hotel Admin, Finance and IT only.

## For developers

Pages and values come from one registry in `kamra/settings.py`
(`settings_schema`, `save_settings`); code reads a value with
`get_setting(property, key)`. Staff and roles are in `kamra/staff.py`. See
the [API reference](/api-reference).
