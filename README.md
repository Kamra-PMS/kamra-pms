<p align="center">
  <img src="branding/png/kamra-mark-512.png" width="96" alt="Kamra, free open-source hotel PMS" />
</p>

<h1 align="center">Kamra PMS: the free, open-source hotel PMS</h1>

<p align="center">
  <b>Stop renting your hotel software.</b><br/>
  A complete property management system for hotels, resorts, villas and short-term rentals.<br/>
  No licence fee, no per-room pricing, no renewal hikes. You own the software and the data, for good.<br/>
  And it is ready for AI: Claude or ChatGPT can work the front desk under the same rules as your staff.
</p>

<p align="center">
  <a href="https://demo.kamrapms.com"><img src="https://img.shields.io/badge/demo-live-1E7B4F?style=flat-square" alt="Live demo" /></a>
  <a href="https://github.com/Kamra-PMS/kamra-pms/releases/latest"><img src="https://img.shields.io/github/v/release/Kamra-PMS/kamra-pms?style=flat-square&label=release" alt="Latest release" /></a>
  <a href="license.txt"><img src="https://img.shields.io/badge/license-Apache--2.0-blue?style=flat-square" alt="Apache-2.0" /></a>
  <img src="https://img.shields.io/badge/licence%20fee-%240%20forever-1E7B4F?style=flat-square" alt="Licence fee: $0 forever" />
  <a href="https://cloud.frappe.io/marketplace/apps/kamra"><img src="https://img.shields.io/badge/Frappe%20Cloud-Marketplace-ed8936?style=flat-square" alt="Frappe Cloud Marketplace" /></a>
  <a href="https://github.com/Kamra-PMS/kamra-pms/stargazers"><img src="https://img.shields.io/github/stars/Kamra-PMS/kamra-pms?style=flat-square" alt="GitHub stars" /></a>
  <a href="https://www.youtube.com/@KamraPMS?sub_confirmation=1"><img src="https://img.shields.io/badge/YouTube-subscribe-FF0000?style=flat-square&logo=youtube&logoColor=white" alt="Subscribe on YouTube" /></a>
</p>

<p align="center">
  <a href="https://demo.kamrapms.com"><b>Try the live demo</b></a> ·
  <a href="#install"><b>Install free</b></a> ·
  <a href="https://kamrapms.com/compare/"><b>Compare PMS</b></a> ·
  <a href="https://kamrapms.com/docs/"><b>Docs</b></a> ·
  <a href="https://www.youtube.com/@KamraPMS?sub_confirmation=1"><b>Videos</b></a>
</p>

![Kamra's Today screen: arrivals, departures, KPIs, the room board and in-house guests](docs-site/public/img/front-desk/today.png)

---

## Why are you still paying for a PMS licence every year?

Most hotels pay their PMS vendor again every year, for the same software. The bill grows with every room you add and every module you switch on, it tends to go up at renewal, and at the end of it you still own nothing. Want your own data out, an API for a new tool, or AI on the front desk? That is often another fee, another quote, or "on the roadmap".

A PMS is the system your whole hotel runs on. It should belong to the hotel.

Kamra is that PMS. It is open source under Apache-2.0, so every feature is in the free app: no editions, no locked modules, no per-room or per-user fees. You can host it yourself, on Frappe Cloud, or let us host it for you on [Kamra Cloud](https://cloud.kamrapms.com/signup?utm_source=github&utm_medium=readme&utm_campaign=kamra_cloud&utm_content=intro). If you ever leave, the code and the data leave with you.

| | Typical licensed PMS | Kamra |
|---|---|---|
| **Licence** | Paid every year, again and again | **0**, forever |
| **Pricing grows with** | Rooms, users, properties, modules | Nothing. 10 rooms or 500, same licence: free |
| **Renewal** | The vendor sets the new price | Nothing to renew |
| **Your data** | On the vendor's servers; export may be limited | Your database, your server, export any table |
| **Integrations and API** | Often extra, or partner-only | 560+ REST endpoints, all included |
| **AI** | A chatbot add-on, or a roadmap slide | Built-in assistant and a governed MCP layer for Claude and ChatGPT today |
| **If the vendor changes course** | You migrate on their timeline | You keep running the code you have, and anyone can support it |

**What does cost money?** Being honest about it: a server to run on (your own, a small VPS, or Frappe Cloud), and, if you want them, setup, migration, training and support from us or a [partner](https://kamrapms.com/partners/). AI usage is billed by the AI provider you choose, with no markup from us. None of these is a licence, and you choose whether you need them. How we fund the project: [kamrapms.com/how-kamra-makes-money](https://kamrapms.com/how-kamra-makes-money/).

**Is open source safe for a hotel?** Your guest data sits on a server you control, not in a vendor's shared cloud. The code is public, so anyone can check it, and it is: every pull request runs Semgrep security rules and a large suite of hotel-flow checks (double booking, folio math, tax, property scope), and outside researchers have reported issues privately and had them fixed and credited (see [Security](#security)). Access is role-based per property, and every change by staff or AI is logged with who, what and why.

[![Star Kamra on GitHub](https://img.shields.io/badge/%E2%AD%90%20Star%20Kamra-help%20other%20hotels%20find%20it-1C3F38?style=for-the-badge)](https://github.com/Kamra-PMS/kamra-pms/stargazers)
[![Subscribe to Kamra PMS on YouTube](https://img.shields.io/badge/Subscribe%20on%20YouTube-setup%20walkthroughs%20and%20feature%20videos-FF0000?style=for-the-badge&logo=youtube&logoColor=white)](https://www.youtube.com/@KamraPMS?sub_confirmation=1)

---

## Switching from eZee, Cloudbeds, IDS, Opera or another PMS

- **Bring your bookings.** CSV import with ready presets for eZee and Cloudbeds exports, plus an auto mode for anything else. Preview first, then import.
- **Keep your channel manager.** Kamra connects to Channex.io, STAAH and AioSell, so Booking.com, Expedia, Airbnb and other OTAs keep flowing.
- **Go live with a checklist.** Opening balances, staff and roles, tax setup and a [go-live checklist](https://kamrapms.com/docs/go-live).
- **Get help if you want it.** Our [implementation service](https://kamrapms.com/implementation/) or a local [partner](https://kamrapms.com/partners/) can do migration, setup and training on a fixed quote.

Side-by-side with other systems: [Kamra vs Mews, Cloudbeds, Apaleo, OPERA, eZee](https://kamrapms.com/compare/).

---

## What Kamra does

Everything below is in the free, open-source app.

**Front desk**
- Today screen with arrivals, departures, in-house guests, balances due and a live room board.
- One-screen walk-ins, guided check-in with an ID card per guest, group check-in, and online self check-in by link.
- Tape chart and calendar: book from an empty cell, move rooms, extend or shorten a stay.
- Groups with a rooming list, group rate, deposit and quotation; central reservations across several properties.

**Housekeeping**
- Room Board for supervisors and a phone app (`/hk`) for floor staff: claim a room, start, finish with a photo.
- Tasks with deadlines and escalation, guest requests with an SLA report.
- Guest laundry from collection to folio, minibar posting, lost and found, shift handover.

**Billing and finance**
- Folios with a tax rate per line, split and routed billing (the company pays the room, the guest pays the bar), payment links and security deposits.
- Cashier tills, shift reports, petty cash and a currency desk; bills paid and shown in another currency.
- Night audit on one page: only what needs you, one Close button, and an audit pack with every table exportable to CSV; it also runs by itself at 03:00.
- Accounts receivable as a work queue: overdue and over-limit filters, aging, statements and month-end bills to many companies at once.
- Books check that says whether folios and ledgers agree, plus accounts payable, P&amp;L and balance sheet.

**Restaurant POS, F&amp;B and banquets**
- Restaurant POS with a table map, room charges to the folio, kitchen display and network kitchen printers.
- Kitchen stock and recipes that move when an order is sent.
- Banquets from enquiry to quotation, event order (BEO), receipts and close-out, with a venue diary.

**Revenue and reports**
- Room types, rate plans, seasons, meal plans, vouchers, negotiated company rates and rate guardrails.
- Manager flash, property and portfolio dashboards (occupancy, ADR, RevPAR), budget against actual.
- Custom report builder with save and email, and report packs per department.

**Booking engine and short-term rentals**
- Your own commission-free booking page at `/book` with live rates, add-ons, instant booking or request to book.
- Villas and holiday homes: a catalogue of units sold as rooms or the whole place, cleaning fees and refundable deposits.
- Channel manager adapters for Channex.io, STAAH and AioSell. Channex sends only the dates that changed.

**AI and MCP**
- Kamra Agent, the in-app assistant, with action cards to check in, collect or open a folio.
- 178 MCP tools for Claude, ChatGPT or any MCP client. See [Run your hotel with AI](#run-your-hotel-with-ai).

The staff UI is in English, German, Spanish, Arabic (right to left), Portuguese (Brazil), Indonesian, Filipino, Vietnamese, Swahili, Hindi, Tamil, Kannada, Thai, Lao, Turkish and Simplified Chinese. Module by module, with screenshots: [Features](https://kamrapms.com/docs/features).

---

## Run your hotel with AI

**Why "first":** [Kamra 1.0](https://github.com/Kamra-PMS/kamra-pms/releases/tag/v1.0.0) shipped on 5 July 2026 as open source, free, and MCP-driven. We know of no open-source PMS that shipped all three earlier. MCP (Model Context Protocol) is the open standard that lets an AI assistant use a system's tools, here with the same permissions as a member of staff.

![Kamra Agent: a reply with a stay card and Check out, Collect, Open folio and Waive deposit actions](docs-site/public/img/ai/agent-cards.png)

- **Kamra Agent** is built in and on by default. Bring your own key from OpenAI, Gemini, Groq, OpenRouter, Ollama, Azure or any OpenAI-compatible provider. No markup: requests go from your server to your provider.
- **MCP for Claude and ChatGPT.** Open **Kamra Agent → Connect your AI** and click **Connect Claude**, or add your site's `/mcp` URL as a connector in ChatGPT. Claude Code works too:

  ```bash
  claude mcp add --transport http kamra https://pms.yourhotel.com/mcp
  ```

- **One write path.** The desk, the REST API, Kamra Agent and MCP clients all call the same governed functions. Each call is checked against the person's roles and property, and every change lands in the Activity Log with who, what and why.
- **Prices always come from Kamra.** Quotes, tax, deposits and availability are computed by Kamra's pricing code. An AI can ask for a quote or post a charge; it never invents a number, and rate guardrails refuse anything outside the floor and ceiling.
- **You decide who uses it.** A hotel admin gives each person MCP Read or MCP Manage, can make a property read-only for AI, or block single tools.

Guide: [Connect your AI (MCP)](https://kamrapms.com/docs/ai-and-mcp) · [MCP tool reference](https://kamrapms.com/docs/mcp-tools) · [REST API reference](https://kamrapms.com/docs/api-reference)

Kamra is built and maintained by [HeyKoala](https://heykoala.ai) (Koala AI Solutions Pvt Ltd). HeyKoala also offers hosted AI services for hotels, such as guest calls and WhatsApp; they are separate and optional, and Kamra works fully without them.

---

## Country packs: tax and compliance built in

The property's country picks its pack. The pack decides tax, invoice wording, ID types, payment modes, the privacy notice and any country-only integrations, so one country's integrations never show up in another.

| Country | Highlights |
|---|---|
| India | GST by tariff slab, CGST + SGST or IGST, GSTR-1 export, Razorpay and Cashfree payment links, Form III (earlier Form C) for foreign guests |
| Argentina | IVA 21%, ARS, CUIT, Mercado Pago payment links |
| Saudi Arabia | VAT 15%, municipality fee, ZATCA Phase 1 e-invoices with QR, Shomoos register |
| United Arab Emirates | VAT 5%, municipality fee, TRN on the tax invoice |
| Germany | 7% MwSt on lodging, USt-IdNr. on invoices |
| Malaysia | SST on rooms and F&amp;B, tourism tax note |
| Thailand | VAT 7%, service charge as its own line |
| Indonesia | Regional hotel tax (PB1 / PBJT) |
| Philippines | VAT 12%, TIN, peso. Senior citizen and PWD discount is calculated in the pack and posted by hand |
| Brazil | ISS, BRL, CNPJ / CPF, NFS-e reference |
| Nicaragua | IVA 15%, NIO |
| Laos | VAT 10%, LAK, TIN |
| Samoa | VAGST 15%, WST, TIN |
| China | Alipay and WeChat Pay, CNY. Flat tax rate from property settings |
| Anywhere else | One flat rate from property settings |

Rates are defaults you can change per property or room type. A new country is one Python module: [Write a country pack](https://kamrapms.com/docs/write-a-country-pack).

---

## Install

| Method | Best for | Guide |
|---|---|---|
| **Kamra Cloud** | We host, back up and update it for you; no server to run | [Start on Kamra Cloud](https://cloud.kamrapms.com/signup?utm_source=github&utm_medium=readme&utm_campaign=kamra_cloud&utm_content=install_table) |
| **Frappe Cloud Marketplace** | Managed hosting, no server to run (needs a private bench) | [Install via Frappe Cloud](https://kamrapms.com/docs/self-hosting/frappe-cloud) |
| **Docker on a VPS** | Hostinger, DigitalOcean, Linode, AWS or your own box | [Quickstart](https://kamrapms.com/docs/quickstart) |
| **Bench** | Teams already running Frappe or ERPNext | [Bench install](https://kamrapms.com/docs/self-hosting/bench) |

**Docker** (2 vCPU / 4 GB minimum, three prompts: domain, admin email, admin password):

```bash
curl -fsSL https://raw.githubusercontent.com/Kamra-PMS/kamra-pms/main/deploy/install.sh | bash
```

Cheapest path in India and South-East Asia: a Hostinger KVM 2 through the [Kamra referral link](https://www.hostinger.com/in?REFERRALCODE=kamrapms) (20% off, or coupon `KAMRAPMS`; it helps keep Kamra going). [Hostinger guide](https://kamrapms.com/docs/self-hosting/hostinger).

**Bench:**

```bash
bench get-app payments --branch version-16
bench get-app kamra https://github.com/Kamra-PMS/kamra-pms --branch main
bench --site your-site install-app kamra
```

Then open `/kamra`, sign in as Administrator with the password you set (there is no default) and finish `/kamra/setup`. Production installs track `main`; `develop` is the nightly channel. Release notes: [CHANGELOG.md](CHANGELOG.md) and [what's new](https://kamrapms.com/docs/releases).

Rather not run a server or set it up yourself? [Start hosting on Kamra Cloud](https://cloud.kamrapms.com/signup?utm_source=github&utm_medium=readme&utm_campaign=kamra_cloud&utm_content=install_text): we run the server, backups and updates. Frappe Cloud also hosts, backs up and updates it, and our [implementation service](https://kamrapms.com/implementation/) covers migration, setup and training. Implementers can list themselves on [kamrapms.com/partners](https://kamrapms.com/partners/).

---

## FAQ

**Is Kamra really free?**
Yes. The full PMS is open source under Apache-2.0, with no licence fee, no per-room or per-user charges and no paid edition of the open-source app. You pay only for what you choose on top: hosting, and optional setup or support.

**What does it cost to run?**
A small server is enough for most independent hotels (2 vCPU / 4 GB). Self-host on your own VPS, use Frappe Cloud, or ask us for a managed install. AI features use your own key from your chosen provider.

**Can I move from eZee, Cloudbeds or another PMS?**
Yes. Import bookings by CSV (eZee and Cloudbeds presets included), keep your channel manager, and follow the [go-live checklist](https://kamrapms.com/docs/go-live). We or a partner can do it for you.

**Does it connect to Booking.com, Expedia and Airbnb?**
Through your channel manager. Kamra has adapters for Channex.io, STAAH and AioSell, and its own commission-free booking engine at `/book`.

**Is it only for big hotels? Only for India?**
Neither. Kamra fits a 10-room guesthouse, a resort with a restaurant and banquet hall, a group of properties, or a portfolio of villas. Country packs cover India, the Gulf, South-East Asia, Germany, Brazil and more, with a flat-tax fallback anywhere else.

**What if HeyKoala stops working on it?**
The code is Apache-2.0 and on GitHub. You keep running what you have, any Frappe developer can support it, and the community can carry it on. That is the point of owning your PMS.

More answers: [FAQ](https://kamrapms.com/docs/faq).

---

## Docs and help

- **Manual:** [kamrapms.com/docs](https://kamrapms.com/docs/) (guides by role, every module, self-hosting, FAQ), also in [Spanish](https://kamrapms.com/docs/es/) and [Arabic](https://kamrapms.com/docs/ar/)
- **Videos:** [youtube.com/@KamraPMS](https://www.youtube.com/@KamraPMS?sub_confirmation=1): setup walkthroughs and a video for each feature. Subscribe to get new ones.
- **Developers:** [REST API reference](https://kamrapms.com/docs/api-reference), [Postman collection](https://kamrapms.com/docs/kamra.postman_collection.json), [How Kamra works](https://kamrapms.com/docs/how-it-works)
- **Why Kamra, and how we fund it:** [kamrapms.com/why-kamra](https://kamrapms.com/why-kamra/) and [kamrapms.com/how-kamra-makes-money](https://kamrapms.com/how-kamra-makes-money/)
- **Bugs and ideas:** [GitHub issues](https://github.com/Kamra-PMS/kamra-pms/issues)
- **Email:** [hello@kamrapms.com](mailto:hello@kamrapms.com)

## Security

Please report vulnerabilities privately, not in a public issue. See [SECURITY.md](SECURITY.md).

## Contributing

Issues and PRs are welcome. Branch from `develop`, use [Conventional Commits](https://www.conventionalcommits.org/), and put anything country-specific in that country's pack, not the core. The full guide, including the eval checks a backend fix needs, is in [CONTRIBUTING.md](CONTRIBUTING.md).

### Quickstart (development)

```bash
bench init --frappe-branch v16.55.0 frappe-bench && cd frappe-bench
bench get-app payments --branch version-16
bench get-app kamra https://github.com/Kamra-PMS/kamra-pms
bench new-site kamra.localhost --admin-password admin
bench --site kamra.localhost install-app kamra
bench serve --port 8000
cd apps/kamra/frontend && npm install && npm run dev   # hot-reload UI on :5173
```

More in [docs-dev.md](docs-dev.md).

## License and trademark

The code is **Apache-2.0**: free to use, change, host and sell, including in proprietary products, with attribution and patent protections as the license requires. Releases published before this change remain AGPL-3.0. The Kamra name and mark are covered by [TRADEMARK.md](TRADEMARK.md): run and resell Kamra freely, show your own hotel or partner logo next to ours, and give a changed fork its own name. See [Kamra is Apache-2.0](https://kamrapms.com/docs/apache-2.0).

If Kamra saves your hotel a licence bill, [star the repo](https://github.com/Kamra-PMS/kamra-pms/stargazers) so the next hotelier searching for a PMS finds it too.

---

## Contributors

Thank you to everyone who has written code, translated a screen, reported a problem from the front desk, or disclosed a security issue. Kamra is a better hotel system because of that work. The same names also live on the docs site: [Contributors](https://kamrapms.com/docs/contributors).

**Country packs and localization**

- [@ricardocasares](https://github.com/ricardocasares): Argentina country pack and Mercado Pago payment links
- [@SandroG1977](https://github.com/SandroG1977): Brazil country pack, Portuguese (pt-BR) staff UI and a Portuguese wording review; holiday packages, multi-room booking, and MCP rate and package tools
- [@ernestoruiz89](https://github.com/ernestoruiz89): Spanish staff UI, the Nicaragua country pack, international guest phone prefixes, the assistant using the property currency, and the MCP OAuth discovery fix
- [@baiyu0616a](https://github.com/baiyu0616a): Simplified Chinese staff UI and hotel-term refinements
- [@andreasnewuser](https://github.com/andreasnewuser): complete German translation, and a native-speaker review of the German strings
- [@CymonMachera](https://github.com/CymonMachera): Swahili staff UI
- [@mfkaptan](https://github.com/mfkaptan): Turkish staff and guest screens, and separate words for a vacant room and a free request
- [@RyusakiChan](https://github.com/RyusakiChan): Thai wording on the front desk screens
- [@caseylee-TC](https://github.com/caseylee-TC): [Write a country pack](https://kamrapms.com/docs/write-a-country-pack) tutorial

**Front desk and hotel operations**

- [@kentrick22](https://github.com/kentrick22): Bahasa Indonesia; restaurant till, inventory, booking, billing, housekeeping and sign-in work across dozens of merged changes
- [@Kruthikagowda12](https://github.com/Kruthikagowda12): AioSell channel manager, housekeeping, group rooming lists, Kannada, the fiscal event register, and many front-desk fixes
- [@pmwanje2](https://github.com/pmwanje2): property-scope and inventory fixes, manager flash, guest names, voids as reversal lines, reversing a same-day check-in, and the hotel's own name and logo
- [@madhukarah](https://github.com/madhukarah): outlet bills booked with tax, blocked rooms kept out of capacity, an in-house guest's own bill left open, and early arrivals moved to today
- [@ShaikhAmerPasha](https://github.com/ShaikhAmerPasha): voucher kept on saved bookings, charge validation, void with a reason, room assignment at booking, split payments at check-out, booking times, and card network on card payments
- [@Mohammed-Muneef](https://github.com/Mohammed-Muneef): laundry, kitchen display, inventory and recipes, menu import, and ID-document checks
- [@muneef-m](https://github.com/muneef-m): laundry pickup, and kitchen stock recipes that deduct when a KOT fires
- [@faresalslahi-collab](https://github.com/faresalslahi-collab): booking guest and room summary
- [@monlex13](https://github.com/monlex13): availability dates stay on the right day outside UTC
- [@michakfromparis](https://github.com/michakfromparis): a stay that names only its room counts against that room's own unit
- [@msranjana](https://github.com/msranjana): built-in agent engines with manual, suggest and autopilot modes, and new tape chart, booking window and group performance screenshots
- [@vyuhahq](https://github.com/vyuhahq): cancellation risk, overbooking level and group pickup advice, and mailbox settings on Frappe 17

**Finance, billing and reports**

- [@neerajkalwani](https://github.com/neerajkalwani): hotel phones, recreation tax on room charges and walk-ins, and levies in the currency's own decimals
- [@davidcelekli](https://github.com/davidcelekli): receivables chase order that skips disputed bills and reversed payments, and forecast nights before the hotel's first sale
- [@leishen8806](https://github.com/leishen8806): whole-unit currency tax rounding cases and tests
- [@skavenger06-hash](https://github.com/skavenger06-hash): payment references for group deposits and direct settlements
- [@Shivani193](https://github.com/Shivani193): sortable columns on the manager flash trend table

**Integrations, AI and platform**

- [@diegolweb](https://github.com/diegolweb): Channex sends only the dates that changed, a country pack can supply exchange rates, missing Spanish front-desk strings, day-use times, and keeping an OTA booking when a phone or email is refused
- [@Himanshu72](https://github.com/Himanshu72): AioSell webhook checks, multi-room tax, commission and pay-at-hotel
- [@ankit-sharmx](https://github.com/ankit-sharmx): Frappe payments dependency moved to v16
- [@jperla](https://github.com/jperla): TrustedRouter in the AI provider presets

**Reports, reviews and security**

Also thanks to [@lhertig](https://github.com/lhertig), [@atomic-glitch](https://github.com/atomic-glitch), [@ali-qa-sudo](https://github.com/ali-qa-sudo), [@omar99elnemr](https://github.com/omar99elnemr), [@Syzygy2048](https://github.com/Syzygy2048), [@GashawKB](https://github.com/GashawKB), [@augustinussent](https://github.com/augustinussent), [@superd0g](https://github.com/superd0g) and [@yuzzihe](https://github.com/yuzzihe), whose reports led to fixes, and to [@archnexus707](https://github.com/archnexus707) and [@kta1kri](https://github.com/kta1kri) for responsible security reports.

Want to help? Read [CONTRIBUTING.md](CONTRIBUTING.md), open a pull request, or say hello in [Discussions](https://github.com/Kamra-PMS/kamra-pms/discussions).

---

*Kamra means "room". The door in our logo is open on purpose.*
