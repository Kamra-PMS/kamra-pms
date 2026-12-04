<p align="center">
  <img src="https://www.anvirexmoranta.com/assets/logo-D0UYuP-7.png" width="160" alt="ANVIREX MORANTA" />
</p>

<h1 align="center">ANVIREX MORANTA</h1>

<p align="center">
  <b>Property management for hotels, resorts, villas and serviced stays.</b><br/>
  A complete operations platform for reservations, front desk, housekeeping, billing, reporting and guest services.
</p>

<p align="center">
  <a href="https://www.anvirexmoranta.com/">Official website</a> ·
  <a href="https://github.com/ANVIREXMORANTA-HOLDING-PRIVATE-LIMITED/kamra-pms-updated">Source repository</a>
</p>

## Product

ANVIREX MORANTA brings day-to-day property operations into one application, including:

- Reservations, availability, front desk and guest check-in/check-out.
- Housekeeping, room status, guest requests and task workflows.
- Folios, billing, payments, finance and operational reports.
- Booking engine, channel integrations and multi-property operations.
- AI-assisted workflows and governed API/MCP access.

The application is built on Frappe with a React frontend. The customer-facing product identity is ANVIREX MORANTA and uses the official logo and website above.

## Installation

This repository's current default branch is `develop`. The internal Frappe app slug remains `kamra` for backward compatibility with existing sites, imports, routes and database migrations; it is an implementation identifier, not the customer-facing product name.

```bash
bench get-app kamra https://github.com/ANVIREXMORANTA-HOLDING-PRIVATE-LIMITED/kamra-pms-updated --branch develop
bench --site your-site install-app kamra
```

After installation, open `/kamra` and complete the application setup. Preserve the existing app slug and route unless you plan and test a full migration of installed sites.

## Branding

Customer-facing surfaces should use:

- **Name:** ANVIREX MORANTA
- **Website:** https://www.anvirexmoranta.com/
- **Logo:** https://www.anvirexmoranta.com/assets/logo-D0UYuP-7.png

This includes the sign-in page, app navigation, Frappe app launcher, browser title and icons, PWA metadata, email templates and public documentation.

## License and notices

The repository's license and all third-party notices remain in force. Retain upstream copyright notices, dependency licenses and attribution required by the applicable licenses when modifying or distributing this software.
