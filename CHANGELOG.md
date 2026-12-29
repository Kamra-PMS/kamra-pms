# Changelog

All notable changes to Kamra PMS are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/) with a **patch-first** cadence:
PATCH (`2.6.1`, `2.6.2`) is the default for fixes and small features; MINOR
(`2.7.0`) only when a maintainer deliberately cuts a larger train; MAJOR for
upgrade-breaking changes (removed doctypes / API contracts).

## Unreleased

### Features

* **housekeeping:** select many rooms on the Housekeeping Board and set status or assign them at once ([#902](https://github.com/Kamra-PMS/kamra-pms/pull/902))
* **folio:** payment link for part of the balance, and void a payment posted in error with a supervisor ([#903](https://github.com/Kamra-PMS/kamra-pms/pull/903))
* **guests:** the check-in link also shows the bill, takes payment, sells add-ons and sends requests ([#904](https://github.com/Kamra-PMS/kamra-pms/pull/904))
* **desk:** hold a booking as an enquiry with an expiry timer ([#906](https://github.com/Kamra-PMS/kamra-pms/pull/906))
* **billing:** tax-exempt guests, companies and stays, with the reason on the invoice ([#907](https://github.com/Kamra-PMS/kamra-pms/pull/907))
* **guests:** automatic confirmation, pre-arrival, welcome and thank-you messages by email and WhatsApp ([#908](https://github.com/Kamra-PMS/kamra-pms/pull/908))
* **pos:** bill a restaurant bill to a company's account ([#909](https://github.com/Kamra-PMS/kamra-pms/pull/909))
* **rates:** occupancy prices per night, cut-off and max advance restrictions ([#910](https://github.com/Kamra-PMS/kamra-pms/pull/910))
* **tape chart:** day to month views, block a room from a cell, a waiting list and free rooms when one is taken ([#912](https://github.com/Kamra-PMS/kamra-pms/pull/912))
* **revenue:** pickup, booking window, a demand-tier simulator and group KPIs against last year ([#913](https://github.com/Kamra-PMS/kamra-pms/pull/913))
* **channels:** markup per OTA mapping, a room cap per channel and rooms kept for direct sales ([#914](https://github.com/Kamra-PMS/kamra-pms/pull/914))
* **folio:** notes, documents and audit tabs, and add-ons that post as credits ([#915](https://github.com/Kamra-PMS/kamra-pms/pull/915))
* **desk:** cancel and no-show fee choices, check-in held while the night audit is overdue, and today's booking tiles ([#916](https://github.com/Kamra-PMS/kamra-pms/pull/916))
* **housekeeping:** cleaning checklists per room type; **pos:** guest QR ordering that staff accept ([#917](https://github.com/Kamra-PMS/kamra-pms/pull/917))
* **rates:** room types priced from another, early-bird and last-minute discounts, and Excel export and import ([#919](https://github.com/Kamra-PMS/kamra-pms/pull/919))
* **access:** hide guest phone and email from chosen roles, and copy a role ([#920](https://github.com/Kamra-PMS/kamra-pms/pull/920))
* **payments:** a property's own payment methods (Settings → Finance → Payment methods), recorded as Other with the name kept ([#814](https://github.com/Kamra-PMS/kamra-pms/issues/814))
* **booking engine:** search across properties on /book by place, dates and guests, with optional distance and a map ([#868](https://github.com/Kamra-PMS/kamra-pms/issues/868))
* **recreation:** overview dashboard, schedule by facility and therapist, booking statuses, membership freeze and extend, and a check-in desk ([#877](https://github.com/Kamra-PMS/kamra-pms/issues/877))
* **desk:** turnaways, house accounts, loyalty points and express check-out, each behind its own switch ([#535](https://github.com/Kamra-PMS/kamra-pms/issues/535))
* **api:** bulk rate and restriction update in one call, and channel sync errors over API and MCP ([#538](https://github.com/Kamra-PMS/kamra-pms/issues/538))
* **platform:** connected apps can take over allowance, POS void, till variance and vendor bill approvals ([#543](https://github.com/Kamra-PMS/kamra-pms/issues/543))
* **platform:** signed app catalog in Marketplace ([#540](https://github.com/Kamra-PMS/kamra-pms/issues/540))
* **mcp:** read-only connections and a read / write / sensitive class on every tool ([#366](https://github.com/Kamra-PMS/kamra-pms/issues/366))
* **channels:** rate parity check and content push for Channex ([#559](https://github.com/Kamra-PMS/kamra-pms/issues/559))
* **channels:** guest reviews and OTA messages in a Channel inbox, with reply drafts staff approve ([#537](https://github.com/Kamra-PMS/kamra-pms/issues/537))
* **guests:** post-stay thank-you and win-back messages, with marketing consent, draft or send ([#539](https://github.com/Kamra-PMS/kamra-pms/issues/539))
* **banquet:** catering packages, event templates and a signed-contract record ([#67](https://github.com/Kamra-PMS/kamra-pms/issues/67))
* **country packs:** United States, Vietnam and Singapore ([#249](https://github.com/Kamra-PMS/kamra-pms/issues/249), [#250](https://github.com/Kamra-PMS/kamra-pms/issues/250), [#252](https://github.com/Kamra-PMS/kamra-pms/issues/252))
* **i18n:** Thai ([#254](https://github.com/Kamra-PMS/kamra-pms/issues/254))
* **docs:** desk scenarios linked to the front-desk eval, and the Philippines setup guide ([#544](https://github.com/Kamra-PMS/kamra-pms/issues/544), [#251](https://github.com/Kamra-PMS/kamra-pms/issues/251))
* **billing:** Post a charge takes a tax-inclusive amount, starting as the
  property quotes its rates ([#879](https://github.com/Kamra-PMS/kamra-pms/issues/879))
* **banquet:** tax-inclusive pricing on halls, menus and services, per line
  on a quote ([#831](https://github.com/Kamra-PMS/kamra-pms/issues/831))
* **portfolio:** All properties in the header switcher, plus Rooms,
  Calendar and Reports across properties, and an owner-portal preview
  ([#713](https://github.com/Kamra-PMS/kamra-pms/issues/713))
* **admin:** System Health screen — GitHub version check, site diagnostics,
  and upgrade guidance for self-host / bench / Docker (no auto-upgrade)
* **settings:** Time zone on Admin → Settings → Property (syncs site System
  Settings clock for single-property sites)
* **mcp:** expand agent surface to 85 tools — stay find/amend/move, payments,
  void/allowance/close folio, tickets advance, housekeeping, POS, and laundry;
  tools filtered by user roles **and** the property's enabled modules
* **ai:** Settings presets for OpenAI, Gemini, Groq, OpenRouter, and Ollama
  (OpenAI-compatible base URL + Test connection)
* **deploy:** WordPress-easy self-host via `deploy/install.sh` + first_boot;
  fresh installs land on `/kamra` instead of Desk
* **banquet:** Phase 1 enterprise ops (issue #67) — email/WhatsApp send
  quotation, desk-led guest response, department checklists + notify on
  Confirm (Sales/Finance/HK/F&B), and quote no-response chase reminders

## [2.8.17](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.16...v2.8.17) (2026-12-29)


### Features

* **front-desk:** request an extra bed, and charge extra guests on top of a set price ([468c1dc](https://github.com/Kamra-PMS/kamra-pms/commit/468c1dc1029c58cd2e6e64fb75529f4c4b1affe8))
* **menu:** a simple menu for small hotels ([5d7f853](https://github.com/Kamra-PMS/kamra-pms/commit/5d7f853f6798809535e74e2d53babb67d82d8c0c))
* optional Turnstile check on public bookings ([9a7d728](https://github.com/Kamra-PMS/kamra-pms/commit/9a7d728f1b421de05cc46468b9117b2c34172091))
* **receivables:** owed by type - OTAs and companies, each aged ([3415ae7](https://github.com/Kamra-PMS/kamra-pms/commit/3415ae7da58045b9f0d53ff54bde2a73f69f4a3a))


### Bug Fixes

* **aiosell:** migrate legacy bookingId-0 refs and split multi-room commission ([d647274](https://github.com/Kamra-PMS/kamra-pms/commit/d647274ac0db01e459769e098cc416a5616804a1))
* **aiosell:** validate webhooks, include multi-room tax, capture commission and pah ([e5eb9b6](https://github.com/Kamra-PMS/kamra-pms/commit/e5eb9b6847ffe69f31241f7ae322f2a4ccd42a89))
* close remaining pre-check-in feedback from the last test pass ([166b765](https://github.com/Kamra-PMS/kamra-pms/commit/166b765e00a5d6f552ef02bcf4de5e0a8d4bf2ee))
* **demo:** no public System Admin, and shared demo logins cannot be locked ([#1128](https://github.com/Kamra-PMS/kamra-pms/issues/1128)) ([829fd17](https://github.com/Kamra-PMS/kamra-pms/commit/829fd17e46ffad2439ae3c5fa92d1d0e0195547d))
* **demo:** the nightly reset survives a renamed hotel, and the demo gets its sales side ([#1129](https://github.com/Kamra-PMS/kamra-pms/issues/1129)) ([54a3fa6](https://github.com/Kamra-PMS/kamra-pms/commit/54a3fa6bbc6b6e7f64f18325c185eb87abd5c50d))
* **deploy:** a fork or own apps still build; keep the Valkey upgrade help; run seven more test files ([45dfe9c](https://github.com/Kamra-PMS/kamra-pms/commit/45dfe9cd4ea89818201964e385346f296d7d56e5))
* **inbox:** open the mailbox settings on Frappe 17 ([857d585](https://github.com/Kamra-PMS/kamra-pms/commit/857d5854589aef71258a90312b52746ec9fbca82))
* look up the booking-check verifier when a token is checked ([7e16eae](https://github.com/Kamra-PMS/kamra-pms/commit/7e16eae7924d11ac5651c821407cb651881692bc))
* pre-check-in UX, occupant count, and wide sheet layout ([fec4dff](https://github.com/Kamra-PMS/kamra-pms/commit/fec4dffa69130c576b62e421bb1da4e9f626a140))
* **precheckin:** one clear return in the retry loop ([b6a3e8a](https://github.com/Kamra-PMS/kamra-pms/commit/b6a3e8aa69561ecedfa03e014da0b0d483378b9b))
* review findings on the combined pull requests ([a29ca45](https://github.com/Kamra-PMS/kamra-pms/commit/a29ca455ad1fffb74d20a27dd659cd799c710c31))
* **security:** keep linked guests and dishes within the user's properties ([0d80112](https://github.com/Kamra-PMS/kamra-pms/commit/0d80112035e6fc962bc69baf51d05f22630af3fd))
* **ui:** full phone number and meal plan name in narrow boxes ([#1124](https://github.com/Kamra-PMS/kamra-pms/issues/1124)) ([9faf457](https://github.com/Kamra-PMS/kamra-pms/commit/9faf4571f280726b88df3d1a66099e821e872641))

## [2.8.16](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.15...v2.8.16) (2026-12-28)


### Bug Fixes

* **guests:** a no-show is not a stay in Guest History ([#1114](https://github.com/Kamra-PMS/kamra-pms/issues/1114)) ([2680b4f](https://github.com/Kamra-PMS/kamra-pms/commit/2680b4f42262cc0cce6895a1256f7683a57e08cf))
* **marketplace:** Kamra apps follow Settings and the Cloud plan ([#1098](https://github.com/Kamra-PMS/kamra-pms/issues/1098)) ([6ecc02a](https://github.com/Kamra-PMS/kamra-pms/commit/6ecc02adb3db8dfd720f7f8e04d60fa087df48c3))
* **payments:** post a payment and its ledger entry together or not at all ([#1113](https://github.com/Kamra-PMS/kamra-pms/issues/1113)) ([3861b35](https://github.com/Kamra-PMS/kamra-pms/commit/3861b35be7f30060d683e46c9fea98a3be22b54f))
* **rounding:** channel total bills exactly with tax on top ([#1101](https://github.com/Kamra-PMS/kamra-pms/issues/1101)) ([#1112](https://github.com/Kamra-PMS/kamra-pms/issues/1112)) ([460633d](https://github.com/Kamra-PMS/kamra-pms/commit/460633d2a531fdfa965167ab40fe21df664630fe))
* **tax:** a No tax switch, and setup asks whether the property charges VAT/GST ([#1110](https://github.com/Kamra-PMS/kamra-pms/issues/1110)) ([13fbab7](https://github.com/Kamra-PMS/kamra-pms/commit/13fbab70fd0252b6d6e8f7ebb96a5b81b2acfd82))

## [2.8.15](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.14...v2.8.15) (2026-12-26)


### Bug Fixes

* **quality:** clear the 7 open CodeQL code-quality findings ([#1092](https://github.com/Kamra-PMS/kamra-pms/issues/1092)) ([9ab8021](https://github.com/Kamra-PMS/kamra-pms/commit/9ab8021440e83c7a2a5c01634648d105ab21896f))

## [2.8.14](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.13...v2.8.14) (2026-12-26)


### Features

* **auth:** sign-in groups decide roles and properties (part 2 of [#531](https://github.com/Kamra-PMS/kamra-pms/issues/531)) ([#1045](https://github.com/Kamra-PMS/kamra-pms/issues/1045)) ([228cbbe](https://github.com/Kamra-PMS/kamra-pms/commit/228cbbe4fc82e436942cf5f588d096b74956cfc3))
* **backups:** list backups in System Health and go back to one from the server ([#1052](https://github.com/Kamra-PMS/kamra-pms/issues/1052)) ([21911ac](https://github.com/Kamra-PMS/kamra-pms/commit/21911ac418774db49bf62d2f4711face5929b95e))
* **cloud:** modules outside the plan are locked, with Unlock; an upgrade switches them on ([#1084](https://github.com/Kamra-PMS/kamra-pms/issues/1084)) ([ebad70c](https://github.com/Kamra-PMS/kamra-pms/commit/ebad70c3051743fd892ae1302361021dcfbe2b98))
* **experiences:** sessions and bookings for tours, excursions and classes ([#1061](https://github.com/Kamra-PMS/kamra-pms/issues/1061)) ([45b9e17](https://github.com/Kamra-PMS/kamra-pms/commit/45b9e175676b3990f39be33b5a41628a7556e1eb))
* **health:** hotels on managed hosting are not asked to update ([#1060](https://github.com/Kamra-PMS/kamra-pms/issues/1060)) ([d80a1bc](https://github.com/Kamra-PMS/kamra-pms/commit/d80a1bc2b8b066000dda4baeeffc928b12bc4846))
* **i18n:** the staff app opens in the site's own language ([#1074](https://github.com/Kamra-PMS/kamra-pms/issues/1074)) ([711d84c](https://github.com/Kamra-PMS/kamra-pms/commit/711d84cf8661966aed72df30d0d449eef1cbbf1d))
* **laos:** add Lao Kip to amount-in-words ([#1048](https://github.com/Kamra-PMS/kamra-pms/issues/1048)) ([22a3868](https://github.com/Kamra-PMS/kamra-pms/commit/22a3868e287900f74abe3a63371bded4f4b634d2))
* **localization:** Samoa country pack (VAGST 15%, WST) ([#997](https://github.com/Kamra-PMS/kamra-pms/issues/997)) ([9cb68b7](https://github.com/Kamra-PMS/kamra-pms/commit/9cb68b773a8785048a5afb1557bb03dca7abf9d6))
* **marketplace:** integration requests become leads; HeyKoala listed as an app ([#1071](https://github.com/Kamra-PMS/kamra-pms/issues/1071)) ([020795c](https://github.com/Kamra-PMS/kamra-pms/commit/020795c36a62ce0c3755b1e36a8942e78142a306))
* **messaging:** a provider seam for guest messaging, Meta WhatsApp built in ([#1054](https://github.com/Kamra-PMS/kamra-pms/issues/1054)) ([261da1c](https://github.com/Kamra-PMS/kamra-pms/commit/261da1c3f1fa19aea91711e5206567391881d6ff))
* **revenue:** cancellation risk, overbooking level, group pickup and receivables chase order ([#557](https://github.com/Kamra-PMS/kamra-pms/issues/557)) ([#1047](https://github.com/Kamra-PMS/kamra-pms/issues/1047)) ([e7da0aa](https://github.com/Kamra-PMS/kamra-pms/commit/e7da0aa39a3c870b53def756de697c0d9fa40533))


### Bug Fixes

* **booking-engine:** saving settings no longer clears the booking language ([#1080](https://github.com/Kamra-PMS/kamra-pms/issues/1080)) ([1a519f5](https://github.com/Kamra-PMS/kamra-pms/commit/1a519f597a6fa7bc9b6f1ff77d252ef536bcf697))
* **booking:** two bookings at the same moment no longer fail on the guest ([#1043](https://github.com/Kamra-PMS/kamra-pms/issues/1043)) ([#1046](https://github.com/Kamra-PMS/kamra-pms/issues/1046)) ([bfe8cb4](https://github.com/Kamra-PMS/kamra-pms/commit/bfe8cb407a9f1aa7d2245229a0060993c26093b0))
* **calendar:** keep availability dates on the right day outside UTC ([#1042](https://github.com/Kamra-PMS/kamra-pms/issues/1042)) ([769afc4](https://github.com/Kamra-PMS/kamra-pms/commit/769afc43c2f6662cbb29c5f68b1fd506c9d96331))
* **desk:** closing Frappe's setup wizard also resets Desk's home page ([#1035](https://github.com/Kamra-PMS/kamra-pms/issues/1035)) ([4716b95](https://github.com/Kamra-PMS/kamra-pms/commit/4716b95531f6955a803cbb1ad3a136d87a1027cd))
* **inbox:** channel message times in UTC, no Error Log flood without the app ([#1051](https://github.com/Kamra-PMS/kamra-pms/issues/1051)) ([#1053](https://github.com/Kamra-PMS/kamra-pms/issues/1053)) ([212662c](https://github.com/Kamra-PMS/kamra-pms/commit/212662c2eed3ac811edd7f48f19c7014200a4f7c))
* **listings:** one MCP Registry name, publish on release, docs at 2.8.13 ([#1070](https://github.com/Kamra-PMS/kamra-pms/issues/1070)) ([0dd57e4](https://github.com/Kamra-PMS/kamra-pms/commit/0dd57e4663953a43d947e88e444403dfc9618ded)), closes [#1065](https://github.com/Kamra-PMS/kamra-pms/issues/1065)
* **mobile:** screens no longer scroll sideways on phones ([#1049](https://github.com/Kamra-PMS/kamra-pms/issues/1049)) ([91a24bf](https://github.com/Kamra-PMS/kamra-pms/commit/91a24bfd2873854ff6c1f2d373d4c1785fda0637))
* **money:** keep every money figure in the currency's own decimals ([#1028](https://github.com/Kamra-PMS/kamra-pms/issues/1028)) ([2cdc8bb](https://github.com/Kamra-PMS/kamra-pms/commit/2cdc8bb3417d68e973c45550e476d4cc456cce69))
* **receivables:** the chase order skips disputed bills and reversed payments ([#557](https://github.com/Kamra-PMS/kamra-pms/issues/557)) ([#1073](https://github.com/Kamra-PMS/kamra-pms/issues/1073)) ([cf6a7bc](https://github.com/Kamra-PMS/kamra-pms/commit/cf6a7bc6a49f3dcb313de8a9eeee456598902e92))
* **recreation:** per-person visits on family plans and a typed discount at sale ([#1062](https://github.com/Kamra-PMS/kamra-pms/issues/1062)) ([21e5c39](https://github.com/Kamra-PMS/kamra-pms/commit/21e5c398e5a7a7a067fc0f2f3afae9b711329a6a))
* **security:** cloud launch hardening ([#970](https://github.com/Kamra-PMS/kamra-pms/issues/970)) ([04f8521](https://github.com/Kamra-PMS/kamra-pms/commit/04f852175079b040659ddecc8c363ec85d1d37eb))
* **web:** the bare site address opens booking or sign-in, not a blank page ([#1072](https://github.com/Kamra-PMS/kamra-pms/issues/1072)) ([ea36289](https://github.com/Kamra-PMS/kamra-pms/commit/ea36289c89222433bda15584a9cd3444a05c6f31))

## [2.8.13](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.12...v2.8.13) (2026-12-24)


### Features

* allow editing guest name in place on reservations and profiles ([#1022](https://github.com/Kamra-PMS/kamra-pms/issues/1022)) ([d8b42b5](https://github.com/Kamra-PMS/kamra-pms/commit/d8b42b5b0969bd0d7caffea68be753c7e5b197aa))
* **auth:** sign in with Google, Microsoft and other providers (part 1 of [#531](https://github.com/Kamra-PMS/kamra-pms/issues/531)) ([#969](https://github.com/Kamra-PMS/kamra-pms/issues/969)) ([f0fa8bf](https://github.com/Kamra-PMS/kamra-pms/commit/f0fa8bfdd4acb8f7d0ef4fa3a0ba1338f28dce89))
* **booking,packages:** allow manager-privileged override for closed holiday packages ([#1021](https://github.com/Kamra-PMS/kamra-pms/issues/1021)) ([b465020](https://github.com/Kamra-PMS/kamra-pms/commit/b4650209c8cd60617fed6cebc9c4dd66c0668d5f))
* Laos country pack (VAT 10%, LAK) and Lao (lo) translation ([#1036](https://github.com/Kamra-PMS/kamra-pms/issues/1036)) ([357136c](https://github.com/Kamra-PMS/kamra-pms/commit/357136cde274d81a57168f02571edb610b1f1ba4))
* **phones:** hotel phones - a PBX seam, an Asterisk connector and the Phones app ([#976](https://github.com/Kamra-PMS/kamra-pms/issues/976)) ([f3adcc8](https://github.com/Kamra-PMS/kamra-pms/commit/f3adcc85dc44b395d250d0b60db9651e123d5bb9))
* **pos:** ring the kitchen's device for a new order ([#954](https://github.com/Kamra-PMS/kamra-pms/issues/954)) ([436d8a7](https://github.com/Kamra-PMS/kamra-pms/commit/436d8a7ba58d5d1901dcd6203c85631a9c1a36a1))
* **pricing:** allow Season rules to override extra adult and extra child nightly prices ([#1010](https://github.com/Kamra-PMS/kamra-pms/issues/1010)) ([b9fb4f3](https://github.com/Kamra-PMS/kamra-pms/commit/b9fb4f31c31ce67d104ceecd9fe617fafd31cfd2))
* **property:** copy settings to other properties ([#1013](https://github.com/Kamra-PMS/kamra-pms/issues/1013)) ([#1032](https://github.com/Kamra-PMS/kamra-pms/issues/1032)) ([9fccb47](https://github.com/Kamra-PMS/kamra-pms/commit/9fccb475b33850d8410b96b2562d40a552ec4314))


### Bug Fixes

* **levy:** keep a levy to the currency's own decimals, not always to the cent ([#1026](https://github.com/Kamra-PMS/kamra-pms/issues/1026)) ([21d4d1e](https://github.com/Kamra-PMS/kamra-pms/commit/21d4d1ec452d24335dc6c30927f0bccdf211af3d))
* **money:** take, refund and check payments in the currency's own decimals ([#1027](https://github.com/Kamra-PMS/kamra-pms/issues/1027)) ([3f420c3](https://github.com/Kamra-PMS/kamra-pms/commit/3f420c36019d8cd1a188e28ea8f201a7aaf8432b))
* **phones:** settle a waiting call once when two people press Charge together ([#1037](https://github.com/Kamra-PMS/kamra-pms/issues/1037)) ([f0a9e0e](https://github.com/Kamra-PMS/kamra-pms/commit/f0a9e0e3459aeb366f94b41d6dcdd5aa77fecedb))
* **pricing:** day ranges on guardrails, restrictions and old seasons ([#1024](https://github.com/Kamra-PMS/kamra-pms/issues/1024)) ([#1029](https://github.com/Kamra-PMS/kamra-pms/issues/1029)) ([1f6b59c](https://github.com/Kamra-PMS/kamra-pms/commit/1f6b59c8775cfbbd697d9cd59210c146dcabcc8c))
* **push:** keep a person's five newest phones, encrypt the auth secret, replace a handed-over phone ([#992](https://github.com/Kamra-PMS/kamra-pms/issues/992)) ([0ec3404](https://github.com/Kamra-PMS/kamra-pms/commit/0ec340433c952c36def9ee445a7a48a1448ce5d4))
* **recreation:** a walk-in pays the tax a guest's bill adds to the same visit ([#1030](https://github.com/Kamra-PMS/kamra-pms/issues/1030)) ([a19b913](https://github.com/Kamra-PMS/kamra-pms/commit/a19b9130346e45afc7b7fa806264476aa32d2624))
* **recreation:** charge a spa or gym visit to a room with the tax on services ([#1025](https://github.com/Kamra-PMS/kamra-pms/issues/1025)) ([1d5bf06](https://github.com/Kamra-PMS/kamra-pms/commit/1d5bf06f5021e51c54139cba888ab813d8e00a8d))
* **ui:** room type dropdowns show the name, not PROPERTY-CODE ([#1007](https://github.com/Kamra-PMS/kamra-pms/issues/1007)) ([#1023](https://github.com/Kamra-PMS/kamra-pms/issues/1023)) ([84612fc](https://github.com/Kamra-PMS/kamra-pms/commit/84612fce8c96e1db2165b34b3597dc4f1176e757))

## [2.8.12](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.11...v2.8.12) (2026-12-21)


### Features

* **mcp,packages:** add create_holiday_package tool with duplicate name guard ([#1011](https://github.com/Kamra-PMS/kamra-pms/issues/1011)) ([ea12ddd](https://github.com/Kamra-PMS/kamra-pms/commit/ea12ddda1c7f5ff78ac71afcb6ba2050173da355))


### Bug Fixes

* **auth:** no 500 on /kamra when two requests make a new session's CSRF token ([#1014](https://github.com/Kamra-PMS/kamra-pms/issues/1014)) ([bd50b2a](https://github.com/Kamra-PMS/kamra-pms/commit/bd50b2a1a1840a37159065baac03f32d7de6b139))
* **channex:** send one changed restriction on its own ([#1012](https://github.com/Kamra-PMS/kamra-pms/issues/1012)) ([593ca4a](https://github.com/Kamra-PMS/kamra-pms/commit/593ca4af14fe3f7965ded2756731e15c6e0e0334))
* **pricing:** add multilingual weekday checkbox selector and normalize days_of_week ([#1009](https://github.com/Kamra-PMS/kamra-pms/issues/1009)) ([062630a](https://github.com/Kamra-PMS/kamra-pms/commit/062630a38a7f9e9559951bba0a230d9d981ea6aa))
* **pricing:** refuse a day range on a season instead of saving Monday alone ([06349ce](https://github.com/Kamra-PMS/kamra-pms/commit/06349ce12d831cd2e75bb10400877023e934388e))

## [2.8.11](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.10...v2.8.11) (2026-12-18)


### Bug Fixes

* **deps:** bump vite to 6.4.6 and semver in the frontend and docs site ([bd7fb75](https://github.com/Kamra-PMS/kamra-pms/commit/bd7fb75614c28a602d849456ee756f385ae6a51e))

## [2.8.10](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.9...v2.8.10) (2026-12-18)


### Features

* **agents:** built-in engines with manual, suggest and autopilot modes and a decision log ([#955](https://github.com/Kamra-PMS/kamra-pms/issues/955)) ([d116006](https://github.com/Kamra-PMS/kamra-pms/commit/d11600638b49ab2474f30362e0a46f9942e1a307))
* **api:** bulk rate and restriction update, channel sync issues over API and MCP ([f7fbfe6](https://github.com/Kamra-PMS/kamra-pms/commit/f7fbfe6982afa13b850f2ed8d46dbcecc6bf30e3))
* **banquet:** catering packages, event templates and the signed contract ([#67](https://github.com/Kamra-PMS/kamra-pms/issues/67)) ([7d94cbc](https://github.com/Kamra-PMS/kamra-pms/commit/7d94cbcfdce85447d4c3638ac76b8b28794b6cdb))
* **billing:** move payments to the group bill or another room's bill ([#979](https://github.com/Kamra-PMS/kamra-pms/issues/979)) ([54e583b](https://github.com/Kamra-PMS/kamra-pms/commit/54e583bb32921c9915e1c877a4cf6afc573dde0a))
* **billing:** show the levy as one total on the bill, per person ([#948](https://github.com/Kamra-PMS/kamra-pms/issues/948)) ([da4ed92](https://github.com/Kamra-PMS/kamra-pms/commit/da4ed928074a92241d454c70ebc76924fdf67ae7))
* **billing:** surcharge on cards issued overseas ([#947](https://github.com/Kamra-PMS/kamra-pms/issues/947)) ([#958](https://github.com/Kamra-PMS/kamra-pms/issues/958)) ([fdb2475](https://github.com/Kamra-PMS/kamra-pms/commit/fdb2475526bc3bd485666a71fa4b088d4b5a2675))
* **billing:** tax-exempt guests, companies and stays ([4241824](https://github.com/Kamra-PMS/kamra-pms/commit/42418241113dbe5d9f16db7511975d386073b153))
* **billing:** tax-inclusive amount on Post a charge ([#879](https://github.com/Kamra-PMS/kamra-pms/issues/879)) ([ea2c597](https://github.com/Kamra-PMS/kamra-pms/commit/ea2c5978f8e853bc78ed877b8b0aeda2f26bfe8a))
* **booking-engine:** search across properties by place, dates and guests ([d217438](https://github.com/Kamra-PMS/kamra-pms/commit/d217438dc6cdd19fc860a585c5fc055aeefbec80))
* **channels:** channel markup, room cap and rooms kept for direct sales ([85195ab](https://github.com/Kamra-PMS/kamra-pms/commit/85195ab503fe4b22caa4a22feaa04d6798c0e487))
* **channels:** rate parity monitor and content push ([555fa6d](https://github.com/Kamra-PMS/kamra-pms/commit/555fa6d2767de2ddfc778883c322625bc8bcff65))
* **desk:** enquiry hold with an expiry timer ([980598c](https://github.com/Kamra-PMS/kamra-pms/commit/980598cb482e695cefb3189a2eb21c6857a79517))
* **desk:** fee choice on cancel and no-show, check-in blocked while the night audit is overdue, Today tiles for new bookings, cancellations and no-shows ([e7367bb](https://github.com/Kamra-PMS/kamra-pms/commit/e7367bbe31b8f17ee7b0da7bbc6665ed473ed1d4))
* **desk:** turnaways, house accounts, loyalty points and express check-out ([3ac5cc0](https://github.com/Kamra-PMS/kamra-pms/commit/3ac5cc07bf9f9e5627ed9ed572d4453824c31795))
* **folio:** notes, documents and audit tabs; add-ons that post as a credit ([11e4121](https://github.com/Kamra-PMS/kamra-pms/commit/11e4121511911704f312a698e106de51641de391))
* **folio:** payment link for part of the balance, and void a payment posted in error ([273cff7](https://github.com/Kamra-PMS/kamra-pms/commit/273cff78cdb94dcc44ff210fbda39b8c5aafa533))
* **front-desk:** change a booking's source before check-in ([#977](https://github.com/Kamra-PMS/kamra-pms/issues/977)) ([f0afec8](https://github.com/Kamra-PMS/kamra-pms/commit/f0afec8131b6fb3f4d0dcf23fcfa8369e2133339))
* **guests:** automatic guest messages by email and WhatsApp ([be90f48](https://github.com/Kamra-PMS/kamra-pms/commit/be90f48fd0c3790d185ca56d6922c6f78737b920))
* **guests:** pay, add-ons and requests on the guest's check-in link ([c4478ec](https://github.com/Kamra-PMS/kamra-pms/commit/c4478ec7680ef6a5e40d77029cc5843370d03869))
* **guests:** post-stay and win-back messages ([be7681b](https://github.com/Kamra-PMS/kamra-pms/commit/be7681b00cc7b07fe76a73bfa221e64417502a9d))
* **guests:** reviews and OTA guest messages in one inbox ([c074877](https://github.com/Kamra-PMS/kamra-pms/commit/c0748778b04e386a4433ce684a811f2c266871b7))
* **housekeeping:** bulk actions on the Housekeeping Board ([39e44a2](https://github.com/Kamra-PMS/kamra-pms/commit/39e44a2f3b50390f16443575ea8dad7ba0ea1932))
* **housekeeping:** require a room check before check-out ([#952](https://github.com/Kamra-PMS/kamra-pms/issues/952)) ([5bcf3ea](https://github.com/Kamra-PMS/kamra-pms/commit/5bcf3ea9d9100370807e190a4e74da34909b02e3))
* **housekeeping:** ring housekeeping phones for a room check ([#953](https://github.com/Kamra-PMS/kamra-pms/issues/953)) ([039da97](https://github.com/Kamra-PMS/kamra-pms/commit/039da979b5c48b8b1d71f340606e02c622318011))
* **i18n:** add Thai (th) for staff and guest screens ([acb1b35](https://github.com/Kamra-PMS/kamra-pms/commit/acb1b359e70ff9ec5c86e958906dc06f753370ca))
* iCal calendar sync with Airbnb, Vrbo and Booking.com ([#870](https://github.com/Kamra-PMS/kamra-pms/issues/870)) ([1eb1b2a](https://github.com/Kamra-PMS/kamra-pms/commit/1eb1b2ae69204d1f6115821d18fd8b3fa1d20ec2))
* **inbox:** guest emails from the hotel's own mailbox in the Guest inbox ([#989](https://github.com/Kamra-PMS/kamra-pms/issues/989)) ([8877343](https://github.com/Kamra-PMS/kamra-pms/commit/8877343486bd064877401fb034a27b3b2a67cbe8))
* **kitchen:** sound an alarm when a ticket waits 10 minutes without … ([#956](https://github.com/Kamra-PMS/kamra-pms/issues/956)) ([de803b1](https://github.com/Kamra-PMS/kamra-pms/commit/de803b1cdfff4e82563fe50345303d2b5abf7b8a))
* **localization:** Singapore pack, 9% GST after the 10% service charge ([41d453b](https://github.com/Kamra-PMS/kamra-pms/commit/41d453bd76ebeea441037d07707728896748c04e))
* **localization:** United States pack with state, county and city lodging taxes ([ea04c64](https://github.com/Kamra-PMS/kamra-pms/commit/ea04c648aecfcb2594b4ed2d5e9d58f0882e0949))
* **localization:** Vietnam pack, 8% VAT to the end of 2026 then 10% ([6a44a2e](https://github.com/Kamra-PMS/kamra-pms/commit/6a44a2e14a752a8495be728e63c618f048d59669))
* **marketplace:** Hotel Admins manage connected apps, and makers submit apps ([#988](https://github.com/Kamra-PMS/kamra-pms/issues/988)) ([8ec7713](https://github.com/Kamra-PMS/kamra-pms/commit/8ec77133f4214789504f8097ca5a961d10c3bd7e))
* **mcp:** expose list_holiday_packages and update_holiday_package tools ([#925](https://github.com/Kamra-PMS/kamra-pms/issues/925)) ([005c27f](https://github.com/Kamra-PMS/kamra-pms/commit/005c27f1ed375c755d06e3845dc20004e3e27d44))
* **mcp:** read-only connection scope and Read / Write / Sensitive write tool classes ([7590fd6](https://github.com/Kamra-PMS/kamra-pms/commit/7590fd6423487fc74f9ae107a34a9c61a51f98d0))
* **ops:** cleaning checklists per room type, and guest QR ordering ([05efda2](https://github.com/Kamra-PMS/kamra-pms/commit/05efda2d852a7aafcd92f177d9d51b8228de2b6d))
* **payments:** a property's own payment methods for manual entry ([#814](https://github.com/Kamra-PMS/kamra-pms/issues/814)) ([0143dfa](https://github.com/Kamra-PMS/kamra-pms/commit/0143dfa3fb16d1278cf613729f3539fa7898c351))
* **platform:** external approval hook for allowances, POS voids, till variances and vendor bills ([7d160ee](https://github.com/Kamra-PMS/kamra-pms/commit/7d160eed4416d20fca1bf3e6e7e3af6f35d50448))
* **platform:** Marketplace lists apps from a signed catalog ([daffaa0](https://github.com/Kamra-PMS/kamra-pms/commit/daffaa01aaa01082b35f9ab87c861cb16e3bf780))
* **pos:** bill a restaurant bill to a company's account ([4f1e74c](https://github.com/Kamra-PMS/kamra-pms/commit/4f1e74c2d06e24d8a7b8f19ef1c2e135f08f9f0c))
* **rates:** derived room types, early-bird and last-minute discounts, rate calendar Excel import/export ([8d9121b](https://github.com/Kamra-PMS/kamra-pms/commit/8d9121b27df987328ea2f7f5282c92175c2b52f8))
* **rates:** occupancy prices per night, cut-off and max advance restrictions ([efefc99](https://github.com/Kamra-PMS/kamra-pms/commit/efefc993e8a5a48ce94d005f47df450350909d32))
* **receivables:** flag OTAs and travel agencies on their accounts ([#983](https://github.com/Kamra-PMS/kamra-pms/issues/983)) ([4a15851](https://github.com/Kamra-PMS/kamra-pms/commit/4a1585152e8a10218d1b3fc0bfd7b2e1de4ce964))
* recreation overview, verified check-in desk, schedule views and membership freeze/extend ([08f8653](https://github.com/Kamra-PMS/kamra-pms/commit/08f865377b353aa6d954760282e389ccbdfb0586))
* **recreation:** reports for attendance, utilisation, revenue and memberships ([#877](https://github.com/Kamra-PMS/kamra-pms/issues/877)) ([810f532](https://github.com/Kamra-PMS/kamra-pms/commit/810f532308e6bfcdfa9e780b2e80b9ba57eb70de))
* **recreation:** therapists' hours, spa packages and add-ons, family and corporate memberships ([#877](https://github.com/Kamra-PMS/kamra-pms/issues/877)) ([0af6d32](https://github.com/Kamra-PMS/kamra-pms/commit/0af6d32ac713b461ac2b67e845d68e565e9fa99a))
* **reservations:** save an enquiry without holding the room, and warn before booking it away ([#993](https://github.com/Kamra-PMS/kamra-pms/issues/993)) ([b9fca0f](https://github.com/Kamra-PMS/kamra-pms/commit/b9fca0fb9ab28cad3235ac44ad9a5bceb43528cc))
* **revenue:** pickup, booking window, demand-tier simulator, group KPIs ([6156ce7](https://github.com/Kamra-PMS/kamra-pms/commit/6156ce7c1d05cbdc9d236cc55824f7f4729dfa09))
* **roles:** copy a role and hide guest phone and email per role ([d2701d0](https://github.com/Kamra-PMS/kamra-pms/commit/d2701d0ac7457c3722c3c0eb7df29d88a208b94c))
* **rooms:** colour-coded Room Board with live room blocks and inspec… ([#981](https://github.com/Kamra-PMS/kamra-pms/issues/981)) ([76c6ca5](https://github.com/Kamra-PMS/kamra-pms/commit/76c6ca5f57c6802a2ce1fa58329dc7198e4230eb))
* **security:** two-step sign-in and a roles page in Kamra's own Settings ([#960](https://github.com/Kamra-PMS/kamra-pms/issues/960)) ([485f73d](https://github.com/Kamra-PMS/kamra-pms/commit/485f73d560edb50aba35fa2e86a6055bfbdc9b32))
* **status-wall:** a live hotel status board for a TV or the front desk ([#878](https://github.com/Kamra-PMS/kamra-pms/issues/878)) ([a880997](https://github.com/Kamra-PMS/kamra-pms/commit/a880997a5af8f3883cfeae6bbbb1a7ab3949e954))
* **tape:** calendar views, block room from a cell, waiting list, free rooms on refusal ([cb6cf40](https://github.com/Kamra-PMS/kamra-pms/commit/cb6cf4085d4cd80a4b19bb12ac15f48f8703ef04))
* **waitlist:** change a waitlisted stay's room type before promoting it ([#995](https://github.com/Kamra-PMS/kamra-pms/issues/995)) ([6fb0267](https://github.com/Kamra-PMS/kamra-pms/commit/6fb0267ac23652e58e39134c0c53b2ac5885842c))


### Bug Fixes

* **banquet:** issue the invoice when a function is closed out and paid ([#927](https://github.com/Kamra-PMS/kamra-pms/issues/927)) ([cb47875](https://github.com/Kamra-PMS/kamra-pms/commit/cb47875a019cad8bc4d8d80285acfbaa4db2c698))
* **banquet:** no row of 0.00 for a rate that charged nothing ([#973](https://github.com/Kamra-PMS/kamra-pms/issues/973)) ([af70291](https://github.com/Kamra-PMS/kamra-pms/commit/af70291f24c5ba154b50a449eeb3d85f81f0945b))
* **banquet:** refuse a second invoice for a function billed on a folio ([bc4bc19](https://github.com/Kamra-PMS/kamra-pms/commit/bc4bc194635790093b48de7aaac31e0647880491))
* **banquet:** show the service charge and its tax on the documents ([#951](https://github.com/Kamra-PMS/kamra-pms/issues/951)) ([79d5b47](https://github.com/Kamra-PMS/kamra-pms/commit/79d5b47366bff3944d3f8268b8f1be5095b7908e))
* **billing:** print the guest bill with the layout the screen shows ([#926](https://github.com/Kamra-PMS/kamra-pms/issues/926)) ([a23f01f](https://github.com/Kamra-PMS/kamra-pms/commit/a23f01fc27b68a5572828f29b089f428f3e71bd4))
* **booking engine:** search limits by caller, not one IP for everyone ([9a88c86](https://github.com/Kamra-PMS/kamra-pms/commit/9a88c868ffab31e8618fad32d252474a30c6b865))
* **channex:** rate plans with their own prices, full restriction updates ([#957](https://github.com/Kamra-PMS/kamra-pms/issues/957)) ([#998](https://github.com/Kamra-PMS/kamra-pms/issues/998)) ([b8f5959](https://github.com/Kamra-PMS/kamra-pms/commit/b8f59595a9181cc72f7ea0854f917e3f6e0ec847))
* close hidden-contact gaps and five bugs from the review ([b2f4db1](https://github.com/Kamra-PMS/kamra-pms/commit/b2f4db129f295829ace8009da94c6e2ab2f15585))
* **day-use:** refuse past hours, show the hours and balance, and drag a slot on the tape ([12867b6](https://github.com/Kamra-PMS/kamra-pms/commit/12867b64db4e8655632f8550296b98e3d56d0385))
* **day-use:** refuse past hours, show the hours and balance, and drag… ([90cf06b](https://github.com/Kamra-PMS/kamra-pms/commit/90cf06b34e921815deb3cb062e32d2d358d15c4f))
* **front-desk:** nightly price box follows an extend or shorten without a reload ([#990](https://github.com/Kamra-PMS/kamra-pms/issues/990)) ([e71d29e](https://github.com/Kamra-PMS/kamra-pms/commit/e71d29e1c25123e4b496663d4bbe7ff0fc216650))
* **grc:** block backdated and impossible actual check-in/out times ([#959](https://github.com/Kamra-PMS/kamra-pms/issues/959)) ([26becde](https://github.com/Kamra-PMS/kamra-pms/commit/26becdeb518e7c4aecf7c536fb57f9674a4d45b9))
* **groups:** capture payment references for deposits and direct settlements ([#986](https://github.com/Kamra-PMS/kamra-pms/issues/986)) ([b95d69b](https://github.com/Kamra-PMS/kamra-pms/commit/b95d69b5f73a15aeef92721a299ad6538d6ca9aa))
* **guests:** merge a duplicate that has log entries, records or ID files ([#975](https://github.com/Kamra-PMS/kamra-pms/issues/975)) ([bdd22f0](https://github.com/Kamra-PMS/kamra-pms/commit/bdd22f090b8d2611afe81416c9dbed21c8456205))
* **housekeeping:** the phone app takes the user's own property before it loads ([#949](https://github.com/Kamra-PMS/kamra-pms/issues/949)) ([07c9dae](https://github.com/Kamra-PMS/kamra-pms/commit/07c9dae33713c6151985dc2acd7b6a3df2cf10c9))
* **housekeeping:** use a theme-defined shade for the bulk bar divider ([7984fa2](https://github.com/Kamra-PMS/kamra-pms/commit/7984fa2cc19635710c50eb763eb0be6ca41be8b5))
* **ical:** keep a date change that no longer fits for the desk; one sync per feed at a time ([#874](https://github.com/Kamra-PMS/kamra-pms/issues/874)) ([fecadb5](https://github.com/Kamra-PMS/kamra-pms/commit/fecadb574ff79c136d2c690b3f3e6bbbbc97eb44))
* log walk-in turnaways; clear Code Quality findings ([#923](https://github.com/Kamra-PMS/kamra-pms/issues/923)) ([61e1a4e](https://github.com/Kamra-PMS/kamra-pms/commit/61e1a4e32ea81081fd0ff0399b15a192d4937c1f))
* **mcp:** URL-decode X-Kamra-Property header to support UTF-8 property names ([#924](https://github.com/Kamra-PMS/kamra-pms/issues/924)) ([0fa3c62](https://github.com/Kamra-PMS/kamra-pms/commit/0fa3c62ccf531ddeb6e792075af9b30ebfe2de57))
* **money:** calculate in the currency's own decimals, not always cents ([#991](https://github.com/Kamra-PMS/kamra-pms/issues/991)) ([1f12a43](https://github.com/Kamra-PMS/kamra-pms/commit/1f12a438bb376f58e1b24bc63c7f3a668afebf9f))
* **money:** show the currency's own decimals in server messages ([#980](https://github.com/Kamra-PMS/kamra-pms/issues/980)) ([18f9da1](https://github.com/Kamra-PMS/kamra-pms/commit/18f9da1edefd69b30fd6c97d434b96a5bfe3613d))
* **recreation:** build the availability query as a constant, as the other overlap queries are ([36cdce1](https://github.com/Kamra-PMS/kamra-pms/commit/36cdce17e56bf9347f18dba18d182790c26e130d))
* **recreation:** plain-string availability query for Semgrep ([005c444](https://github.com/Kamra-PMS/kamra-pms/commit/005c444dec246b26e39601d0f819843c65dd6767))
* **release:** integration fixes for the Stayflexi train ([6fae3f8](https://github.com/Kamra-PMS/kamra-pms/commit/6fae3f88dbe123c9b74aef8179f054c6530c29fb))
* **release:** restore the whitelist on set_night_occupancy; allow list filters in booking links ([acc8da3](https://github.com/Kamra-PMS/kamra-pms/commit/acc8da3577281c433bd1e560033ea086587d7716))
* **reservations:** one lock order on save, and indexed locking reads ([#994](https://github.com/Kamra-PMS/kamra-pms/issues/994)) ([f250853](https://github.com/Kamra-PMS/kamra-pms/commit/f25085346aebdf2045ce1c656abf69d5d13bf0b0))
* **security:** flag unverified QR room charges; place lookup is a site choice ([e584ef5](https://github.com/Kamra-PMS/kamra-pms/commit/e584ef5478e1efd37b2d7b28e71ece72c9ca42da))
* **security:** ID uploads, outbound requests, CSP, assistant confirmation ([#972](https://github.com/Kamra-PMS/kamra-pms/issues/972)) ([afa85b2](https://github.com/Kamra-PMS/kamra-pms/commit/afa85b28ee00c841942b1c2be8f68e56106768eb))
* **tape:** readable text on held bars ([c337027](https://github.com/Kamra-PMS/kamra-pms/commit/c337027d9ec5485c528ff94b59f5a268c2a8f0e3))
* use Kamra favicon and splash instead of Frappe defaults ([#876](https://github.com/Kamra-PMS/kamra-pms/issues/876)) ([55cb118](https://github.com/Kamra-PMS/kamra-pms/commit/55cb11895d663cf478fbd90acedca4f36711d198))


### Performance Improvements

* **pricing:** read night occupancy prices, seasons and parent room type once per priced call ([01a3a25](https://github.com/Kamra-PMS/kamra-pms/commit/01a3a256c777c8b7a7e5e5084a67e685cd6751a8))
* **recreation:** read the day once for treatment availability; batch plan lookups ([54954a6](https://github.com/Kamra-PMS/kamra-pms/commit/54954a65d69af72f96e956a03013e3e32cbf4a93))
* **tape:** project due-out balances without writing ([69abde6](https://github.com/Kamra-PMS/kamra-pms/commit/69abde65427adbc989a44ddb8e8b7f004abdd4ec))

## [2.8.9](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.8...v2.8.9) (2026-12-09)


### Features

* banquet tax-inclusive pricing and All properties views ([#831](https://github.com/Kamra-PMS/kamra-pms/issues/831), [#713](https://github.com/Kamra-PMS/kamra-pms/issues/713)) ([#835](https://github.com/Kamra-PMS/kamra-pms/issues/835)) ([13aeda2](https://github.com/Kamra-PMS/kamra-pms/commit/13aeda2b7401d7f5b854ca8a1b97e784fa3094c8))
* **booking:** let API key partners skip the per-IP booking limit ([544251b](https://github.com/Kamra-PMS/kamra-pms/commit/544251b04b6345f7846370a421dc01457c0caaf7))
* **booking:** let API key partners skip the per-IP booking limit ([7efc2f4](https://github.com/Kamra-PMS/kamra-pms/commit/7efc2f4382bf23073d8f4e9668eff505a367ebff))
* **housekeeping:** room assets sheet, guest-stay item checks and mis… ([9c7875e](https://github.com/Kamra-PMS/kamra-pms/commit/9c7875e5529557db7f2d0bc71c66af2f652571b0))
* **housekeeping:** room assets sheet, guest-stay item checks and missing-item charges at checkout ([5e762dc](https://github.com/Kamra-PMS/kamra-pms/commit/5e762dc726984898b1506f12922e625c15fe2441))
* **mcp,rates:** make set_room_rate idempotent via upsert and expose hurdle rate tools ([#844](https://github.com/Kamra-PMS/kamra-pms/issues/844)) ([1deb65a](https://github.com/Kamra-PMS/kamra-pms/commit/1deb65ae07d35ef435e7a39848daf6e4ed83f3ff))


### Bug Fixes

* billing, checkout, banquet and rate calendar fixes, Indonesian translation (batch 2026-12-08) ([9ba34a1](https://github.com/Kamra-PMS/kamra-pms/commit/9ba34a1d34406677a6fee35adfcbd8278a90f16e))
* **billing:** a voucher's discount follows a stay priced again after check-in ([#842](https://github.com/Kamra-PMS/kamra-pms/issues/842)) ([#858](https://github.com/Kamra-PMS/kamra-pms/issues/858)) ([93a0385](https://github.com/Kamra-PMS/kamra-pms/commit/93a03858f25476b7efbe6711dc82e0adea88a50c))
* **billing:** make the guest's own bill out to the guest, not the company ([#843](https://github.com/Kamra-PMS/kamra-pms/issues/843)) ([b878e38](https://github.com/Kamra-PMS/kamra-pms/commit/b878e380d289d3c09bbbb234bb97b4935640086c))
* **billing:** split and voided levies on a re-priced charged night ([#857](https://github.com/Kamra-PMS/kamra-pms/issues/857)) ([fbcfb64](https://github.com/Kamra-PMS/kamra-pms/commit/fbcfb648e39d073df185a1bfbe706b97514e4c29))
* follow-ups to the OTA company account at check-in ([#829](https://github.com/Kamra-PMS/kamra-pms/issues/829)) ([#856](https://github.com/Kamra-PMS/kamra-pms/issues/856)) ([f653fd8](https://github.com/Kamra-PMS/kamra-pms/commit/f653fd83907dacc9dfca7d26fc73e8862707cd43))
* **print:** keep a document's letterhead when printing or saving as PDF ([#853](https://github.com/Kamra-PMS/kamra-pms/issues/853)) ([1b9278f](https://github.com/Kamra-PMS/kamra-pms/commit/1b9278f67c15740cff1ed274df493c690d983ace)), closes [#827](https://github.com/Kamra-PMS/kamra-pms/issues/827)
* **security:** close the scope bypass and direct edits of money records ([#859](https://github.com/Kamra-PMS/kamra-pms/issues/859)) ([5c9deb5](https://github.com/Kamra-PMS/kamra-pms/commit/5c9deb5b4ab888cf6124cbbc37440e18fb47cf13))
* **security:** keep an MCP connection to its property for trips, transfers and vendors ([#864](https://github.com/Kamra-PMS/kamra-pms/issues/864)) ([1c50ce7](https://github.com/Kamra-PMS/kamra-pms/commit/1c50ce75ddda8fa795fca6b8620c7af193611dfc))

## [2.8.8](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.7...v2.8.8) (2026-12-08)


### Features

* **front-desk:** all-properties Today and Reservations with an owner filter ([#824](https://github.com/Kamra-PMS/kamra-pms/issues/824)) ([a6a5975](https://github.com/Kamra-PMS/kamra-pms/commit/a6a59759ce0a8fd92fef489e997e87596057affb))
* **localization:** Alipay and WeChat Pay for China ([#823](https://github.com/Kamra-PMS/kamra-pms/issues/823)) ([7c29da9](https://github.com/Kamra-PMS/kamra-pms/commit/7c29da9de3fbf992a9db89adb4c667c9b7b87c50))


### Bug Fixes

* **billing:** whoever pays the room pays the room's levy ([#837](https://github.com/Kamra-PMS/kamra-pms/issues/837)) ([e751ecb](https://github.com/Kamra-PMS/kamra-pms/commit/e751ecb295026f660860b71c074ae02ed6b8be74))
* **booking:** give the guest and night counters room in New booking ([#832](https://github.com/Kamra-PMS/kamra-pms/issues/832)) ([8aeb5b9](https://github.com/Kamra-PMS/kamra-pms/commit/8aeb5b9e3a5e21b11789e561e61823699312558d))
* **booking:** let cancel_reservation release an unpaid hold ([#834](https://github.com/Kamra-PMS/kamra-pms/issues/834)) ([53d5252](https://github.com/Kamra-PMS/kamra-pms/commit/53d5252ddd931e379417ab8aef10495ff797fc1b))
* **booking:** price the day-use slot in the live quote ([#848](https://github.com/Kamra-PMS/kamra-pms/issues/848)) ([4d2465e](https://github.com/Kamra-PMS/kamra-pms/commit/4d2465e1c5a5d4b181693d1a6d2004808dd5a1d3))
* **channex:** fetch, save and acknowledge incoming bookings ([#825](https://github.com/Kamra-PMS/kamra-pms/issues/825)) ([24d304f](https://github.com/Kamra-PMS/kamra-pms/commit/24d304f701e09bd7a35ccc3db1d396f4177e54d4)), closes [#813](https://github.com/Kamra-PMS/kamra-pms/issues/813)
* **guests:** show adults and children in words, not 'ad' and 'ch' ([#822](https://github.com/Kamra-PMS/kamra-pms/issues/822)) ([a11eec2](https://github.com/Kamra-PMS/kamra-pms/commit/a11eec23818d89b17cf35599bf64bc638887e527))

## [2.8.7](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.6...v2.8.7) (2026-12-05)


### Features

* add "Levy applies to room only", so the levy can cover extras too ([#761](https://github.com/Kamra-PMS/kamra-pms/issues/761)) ([0a16881](https://github.com/Kamra-PMS/kamra-pms/commit/0a16881a358df064964baf82bf35b4baff8617f2))
* **billing:** bills total an amount somebody can pay ([#753](https://github.com/Kamra-PMS/kamra-pms/issues/753), step 1) ([#805](https://github.com/Kamra-PMS/kamra-pms/issues/805)) ([c88116b](https://github.com/Kamra-PMS/kamra-pms/commit/c88116b2f8c06357d76abd4828b8d7efcf2db58e))
* **booking:** native multi-room booking with dynamic guest allocation and card occupant titles ([#720](https://github.com/Kamra-PMS/kamra-pms/issues/720)) ([821866b](https://github.com/Kamra-PMS/kamra-pms/commit/821866b3ecddc269365e0e9f8e4ca392127811cb))
* **i18n:** add Kannada (kn) for staff and guest screens ([#808](https://github.com/Kamra-PMS/kamra-pms/issues/808)) ([95da287](https://github.com/Kamra-PMS/kamra-pms/commit/95da2877f3871ab7ebcb5c109c34934be05def4e))
* **pos:** let an outlet's menu prices include tax and the levy ([#762](https://github.com/Kamra-PMS/kamra-pms/issues/762)) ([58458b4](https://github.com/Kamra-PMS/kamra-pms/commit/58458b4fc02fda2ddfde5e8901809e978d73a95d))
* **seo:** GA4 and Meta Pixel on the booking pages, loaded only after the guest accepts ([#737](https://github.com/Kamra-PMS/kamra-pms/issues/737)) ([1c593d9](https://github.com/Kamra-PMS/kamra-pms/commit/1c593d93360e871a70597cb9a1266f695bb02909))


### Bug Fixes

* **pos:** keep paid orders on the kitchen screen, and ask before settling unsent dishes ([#767](https://github.com/Kamra-PMS/kamra-pms/issues/767)) ([fd7821b](https://github.com/Kamra-PMS/kamra-pms/commit/fd7821b817257092983e1ab71e8fa72028c8e7a5))

## [2.8.6](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.5...v2.8.6) (2026-12-04)


### Features

* **city-tax:** per-room-type amount, children exempt by age, exemption after booking ([#730](https://github.com/Kamra-PMS/kamra-pms/issues/730)) ([#807](https://github.com/Kamra-PMS/kamra-pms/issues/807)) ([223d9d8](https://github.com/Kamra-PMS/kamra-pms/commit/223d9d8e220a6f123fe675476aceae1cbbd03287))
* **front-desk:** check in arrivals automatically ([#729](https://github.com/Kamra-PMS/kamra-pms/issues/729)) ([#806](https://github.com/Kamra-PMS/kamra-pms/issues/806)) ([8cccfc8](https://github.com/Kamra-PMS/kamra-pms/commit/8cccfc85db0425ddcef98edce78a1195e6173323))
* **guests:** pick the nationality from a list at check-in ([#764](https://github.com/Kamra-PMS/kamra-pms/issues/764)) ([91b43bd](https://github.com/Kamra-PMS/kamra-pms/commit/91b43bde33129cf03239c5b091522e00c20eacd3))
* **settings:** a hotel can stop selling day-use stays ([#788](https://github.com/Kamra-PMS/kamra-pms/issues/788)) ([404bd9d](https://github.com/Kamra-PMS/kamra-pms/commit/404bd9dc2d13b94b3c770f03c7450ba431b97ed3))


### Bug Fixes

* **booking:** let staff retype a guest count on a tablet ([#789](https://github.com/Kamra-PMS/kamra-pms/issues/789)) ([dc356ba](https://github.com/Kamra-PMS/kamra-pms/commit/dc356ba5a6de24ca7417b1f20139951527ad5e16))
* **booking:** pick arrival and departure times from a list ([#787](https://github.com/Kamra-PMS/kamra-pms/issues/787)) ([d480674](https://github.com/Kamra-PMS/kamra-pms/commit/d480674db9e8952694d886e5c37a5aef20ceb0d0))
* **check-in:** "Left to pay" counts the stay after a down payment ([#798](https://github.com/Kamra-PMS/kamra-pms/issues/798)) ([70453c6](https://github.com/Kamra-PMS/kamra-pms/commit/70453c6d681c68771c33eaf83376f364e97164a7))
* **folio:** a per-person city tax counts children the way the quote does ([#801](https://github.com/Kamra-PMS/kamra-pms/issues/801)) ([e92799e](https://github.com/Kamra-PMS/kamra-pms/commit/e92799ea9d5cf0dd7dfab07e07d4a1474c4931d3))
* **folio:** keep the bill and the booked total equal around the room levy ([#795](https://github.com/Kamra-PMS/kamra-pms/issues/795)) ([781c6f1](https://github.com/Kamra-PMS/kamra-pms/commit/781c6f111d84febfb62c8dd14c4c14724b2c7e15))
* **folio:** the charge form sends the tax rate it shows, and no "Discount" charge ([#794](https://github.com/Kamra-PMS/kamra-pms/issues/794)) ([96d97ca](https://github.com/Kamra-PMS/kamra-pms/commit/96d97caa76b0b0dd4f7132790b95dcbedc58ce3f))
* **housekeeping:** read a typed amount in the property's number format ([#797](https://github.com/Kamra-PMS/kamra-pms/issues/797)) ([2b04831](https://github.com/Kamra-PMS/kamra-pms/commit/2b04831ca7678ecbccfc8619ff2ede615ae90add))
* **i18n:** clearer Chinese for the recreation screen, and the gym sentence that read '已点' ([#804](https://github.com/Kamra-PMS/kamra-pms/issues/804)) ([53423cd](https://github.com/Kamra-PMS/kamra-pms/commit/53423cd574485dd76d10cdfc00ec154d6ee130e3))
* **reservation:** a stay priced as a whole follows new dates ([#800](https://github.com/Kamra-PMS/kamra-pms/issues/800)) ([719359f](https://github.com/Kamra-PMS/kamra-pms/commit/719359f09dc13cc5145962f5f8307725c8e78787))
* **rooms:** a move that kept the price keeps it when the dates change ([#799](https://github.com/Kamra-PMS/kamra-pms/issues/799)) ([20c73bc](https://github.com/Kamra-PMS/kamra-pms/commit/20c73bc05eedfc1b155738eb7cd5905c4aca18c5))
* **setup:** a stale browser's property gets a plain not-found, and the nag waits for the user's properties ([#803](https://github.com/Kamra-PMS/kamra-pms/issues/803)) ([d3fe800](https://github.com/Kamra-PMS/kamra-pms/commit/d3fe800544f81b621da78f0249880644eb2f1b56))
* **walk-in:** an exempt stay stays exempt on the walk-in ([#802](https://github.com/Kamra-PMS/kamra-pms/issues/802)) ([15591f1](https://github.com/Kamra-PMS/kamra-pms/commit/15591f188b9265659ed70e010d61a3947a1d56cc))
* **walk-in:** save the extra guests and pets the desk was quoted ([#796](https://github.com/Kamra-PMS/kamra-pms/issues/796)) ([09298c9](https://github.com/Kamra-PMS/kamra-pms/commit/09298c9188375a51cfcc4c24529c45196936e36c))

## [2.8.5](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.4...v2.8.5) (2026-12-03)


### Features

* **enquiry:** email the customer a receipt with the demo booking link ([#782](https://github.com/Kamra-PMS/kamra-pms/issues/782)) ([1f79696](https://github.com/Kamra-PMS/kamra-pms/commit/1f79696f6f84a47e8fb1703c14af1607e4e99319))
* **tickets:** one linked ticket per room for a problem shared by many rooms ([#783](https://github.com/Kamra-PMS/kamra-pms/issues/783)) ([b54ead8](https://github.com/Kamra-PMS/kamra-pms/commit/b54ead8cf2fd578b137510ca19b48d7860ad20a6))


### Bug Fixes

* **rooms:** only list the current hotel's rooms in room pickers ([#784](https://github.com/Kamra-PMS/kamra-pms/issues/784)) ([62d280a](https://github.com/Kamra-PMS/kamra-pms/commit/62d280a59b82b9ed972343f335d1126f51ac4680))


## [2.8.4](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.3...v2.8.4) (2026-12-02)


### Features

* back-date limit, refund confirm step, safer orders export ([#759](https://github.com/Kamra-PMS/kamra-pms/issues/759)) ([df5f81f](https://github.com/Kamra-PMS/kamra-pms/commit/df5f81f1f4021f35330fbe79f76a4bcb4560bf63))
* **checkin:** record a foreign guest's visa or OCI card ([#741](https://github.com/Kamra-PMS/kamra-pms/issues/741)) ([6d81ef5](https://github.com/Kamra-PMS/kamra-pms/commit/6d81ef5c0eeabbdea4d2dc81eb43949b33d33a09))
* **folio:** a Download PDF button, and the saved invoice is named after the customer and date ([#763](https://github.com/Kamra-PMS/kamra-pms/issues/763)) ([e9c17c5](https://github.com/Kamra-PMS/kamra-pms/commit/e9c17c5756e55ec0e7011c3c124ab469a2656327))
* **folio:** a Stolen / Damaged Items charge type ([#740](https://github.com/Kamra-PMS/kamra-pms/issues/740)) ([a06572b](https://github.com/Kamra-PMS/kamra-pms/commit/a06572b2d502ff3d043391c5e391b80dd47b134e))
* **i18n:** complete German translation (frontend + backend) ([#754](https://github.com/Kamra-PMS/kamra-pms/issues/754)) ([91e2741](https://github.com/Kamra-PMS/kamra-pms/commit/91e2741c5f9a99f1de435504201812ec736c666e))
* **inventory:** buying units, an average-cost setting, and purchase prices ([#735](https://github.com/Kamra-PMS/kamra-pms/issues/735)) ([a83ee6c](https://github.com/Kamra-PMS/kamra-pms/commit/a83ee6c8be1ef0714d4224c4a266f30e54cd5bdc))
* **inventory:** costing, corrections, own stock, made items, refunds ([#747](https://github.com/Kamra-PMS/kamra-pms/issues/747)) ([c227241](https://github.com/Kamra-PMS/kamra-pms/commit/c227241184aefb8ae4e2393ee63c8f0a118e5c38))
* **levy:** city tax as a fixed amount per person per night or per night ([#775](https://github.com/Kamra-PMS/kamra-pms/issues/775)) ([9aaaad2](https://github.com/Kamra-PMS/kamra-pms/commit/9aaaad229451328fd1985f83579f365abe986193))
* **property:** a Permit / registration ID, shown on the public booking page ([#774](https://github.com/Kamra-PMS/kamra-pms/issues/774)) ([6d30f87](https://github.com/Kamra-PMS/kamra-pms/commit/6d30f87ec9719fc7e12670effd69a500edf15688)), closes [#731](https://github.com/Kamra-PMS/kamra-pms/issues/731)
* **reservation:** move a booking to a different guest before check-in ([#721](https://github.com/Kamra-PMS/kamra-pms/issues/721)) ([16d2753](https://github.com/Kamra-PMS/kamra-pms/commit/16d275346cb0e0ca7ff6df15cf17981268593710))


### Bug Fixes

* **booking:** count stays with no room number in availability, and sell a whole villa once ([#736](https://github.com/Kamra-PMS/kamra-pms/issues/736)) ([20f037a](https://github.com/Kamra-PMS/kamra-pms/commit/20f037a590b0b6dc56e9904652a67bec334a74d3))
* **booking:** drop the "BAR" label from the room type list ([#739](https://github.com/Kamra-PMS/kamra-pms/issues/739)) ([328510f](https://github.com/Kamra-PMS/kamra-pms/commit/328510fa670b5412f7240076b4de617f46bfd717))
* **booking:** show how many rooms can really be sold on the booking screens ([#744](https://github.com/Kamra-PMS/kamra-pms/issues/744)) ([685d97d](https://github.com/Kamra-PMS/kamra-pms/commit/685d97d299dbf1c4933d6b5da2792a5367e2cfec))
* clear Code Quality findings (+ code-scanning) ([#748](https://github.com/Kamra-PMS/kamra-pms/issues/748)) ([c388b6c](https://github.com/Kamra-PMS/kamra-pms/commit/c388b6ca763b5998e2e22088ee505d8435f96825))
* count a stay that names only its room against that room's own unit ([#773](https://github.com/Kamra-PMS/kamra-pms/issues/773)) ([0687d85](https://github.com/Kamra-PMS/kamra-pms/commit/0687d85fc582b5b6a0f37e8cc22ecc46133db974))
* **crs:** show another hotel's money in its own currency ([63859c8](https://github.com/Kamra-PMS/kamra-pms/commit/63859c8fce2cb2cc10e0ca2ee4a2fc4b7fd2f5f9))
* **crs:** take a trip advance on bills with sen, and keep three-decimal advances whole ([#757](https://github.com/Kamra-PMS/kamra-pms/issues/757)) ([1a76157](https://github.com/Kamra-PMS/kamra-pms/commit/1a761572c7152f2bae681a5c6b6a0ed907ac0b67))
* **deps:** require Frappe 16.50.0 for CVE-2026-137550 ([#770](https://github.com/Kamra-PMS/kamra-pms/issues/770)) ([6341d57](https://github.com/Kamra-PMS/kamra-pms/commit/6341d575b7604313cbfad9257dc563b41fff137f))
* **folio:** correct meal nights on unconfirmed bookings too ([#756](https://github.com/Kamra-PMS/kamra-pms/issues/756)) ([ebd9136](https://github.com/Kamra-PMS/kamra-pms/commit/ebd9136f029b5f2376f76616b90dc41de2cc19c1))
* **folio:** don't add F&B tax twice to meal plans when rates include tax ([#755](https://github.com/Kamra-PMS/kamra-pms/issues/755)) ([91e468a](https://github.com/Kamra-PMS/kamra-pms/commit/91e468a18cedf44c10b1e3467720f28cffd7f798))
* **folio:** don't add tax twice to the extra-guest charge when rates include tax ([#760](https://github.com/Kamra-PMS/kamra-pms/issues/760)) ([489b9f5](https://github.com/Kamra-PMS/kamra-pms/commit/489b9f560627c0e665a2fc9d7708ec8d6fd9790b))
* **groups:** fill the group bill's Settle box with the amount owed ([#758](https://github.com/Kamra-PMS/kamra-pms/issues/758)) ([fd42066](https://github.com/Kamra-PMS/kamra-pms/commit/fd42066257adb476e53650bc9e5d06e645f51dca))
* **housekeeping:** show when a blocked room is back, and flag it when occupied ([#738](https://github.com/Kamra-PMS/kamra-pms/issues/738)) ([64c160f](https://github.com/Kamra-PMS/kamra-pms/commit/64c160f348a7638a3049ec201966ad9fe6646e06))
* **i18n:** fill the missing strings in Hindi, Tamil, Spanish and seven more ([#776](https://github.com/Kamra-PMS/kamra-pms/issues/776)) ([4c6dba4](https://github.com/Kamra-PMS/kamra-pms/commit/4c6dba4fcdc6f71eb4df93b21ebe0081c7b66b88))
* **i18n:** improve Spanish and Portuguese hotel terminology for guardrails, meal plans, and holiday packages ([#725](https://github.com/Kamra-PMS/kamra-pms/issues/725)) ([b62c9fc](https://github.com/Kamra-PMS/kamra-pms/commit/b62c9fc2cb2b72c4a03ac3ac960b3a145fbc4bcf))
* **inventory:** show a locked unit as read-only on the ingredient form ([#746](https://github.com/Kamra-PMS/kamra-pms/issues/746)) ([01734eb](https://github.com/Kamra-PMS/kamra-pms/commit/01734eb5d5d77ad9420dd2bda10697152183a532))
* **inventory:** the indent counts the chosen outlet's shelf, and kitchen stock refuses another property's outlet ([#733](https://github.com/Kamra-PMS/kamra-pms/issues/733)) ([a0f47e6](https://github.com/Kamra-PMS/kamra-pms/commit/a0f47e624886732e799f6b6023a5e1ba619bf076))
* **pos:** round refunds to the currency's own decimals ([#750](https://github.com/Kamra-PMS/kamra-pms/issues/750)) ([c2106bf](https://github.com/Kamra-PMS/kamra-pms/commit/c2106bf9831595ad7b43a4da004615ad07d889d8))
* **reservation:** remove the old guest's online check-in companions on a guest change ([#742](https://github.com/Kamra-PMS/kamra-pms/issues/742)) ([0967a52](https://github.com/Kamra-PMS/kamra-pms/commit/0967a52ae95399f7713ed202876bf669e56679ba))
* **reservation:** say what keeps a listed companion on a guest change ([#749](https://github.com/Kamra-PMS/kamra-pms/issues/749)) ([7486e27](https://github.com/Kamra-PMS/kamra-pms/commit/7486e27045cf2c1d2677db191d487f0557ba2c08))
* **security:** close the leads from the security audit (run 1) ([#765](https://github.com/Kamra-PMS/kamra-pms/issues/765)) ([99499e7](https://github.com/Kamra-PMS/kamra-pms/commit/99499e75a83c92f8db2c7d804347fe08197524da))
* **settings:** renaming a property in Settings now sticks ([#778](https://github.com/Kamra-PMS/kamra-pms/issues/778)) ([41e621d](https://github.com/Kamra-PMS/kamra-pms/commit/41e621d66b462220ab581672179d27eef32371c2))
* **ui:** paint the empty progress bars, and start new records' tick boxes as saved ([#734](https://github.com/Kamra-PMS/kamra-pms/issues/734)) ([a3a1a9f](https://github.com/Kamra-PMS/kamra-pms/commit/a3a1a9fd2d1a804254bc950c65857894f19e9a84))

## [2.8.3](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.2...v2.8.3) (2026-11-26)


### Thank you

@kentrick22 for the POS bill, levy, dish choices, currency decimals and nightly prices work, and @Kruthikagowda12 for the out-of-service rooms on the Housekeeping Board. Hindi and Tamil join the languages, and owners with units at several properties get one overview and statement (#713, asked for by @andreasnewuser).


### Features

* **booking:** price each added room's nights, and re-price a saved stay (follow-up to [#634](https://github.com/Kamra-PMS/kamra-pms/issues/634)) ([#719](https://github.com/Kamra-PMS/kamra-pms/issues/719)) ([5b24524](https://github.com/Kamra-PMS/kamra-pms/commit/5b24524c141f4a765ab96a15fa39cd932486816e)), thanks @kentrick22
* Hindi and Tamil locales for the India pack ([#724](https://github.com/Kamra-PMS/kamra-pms/issues/724)) ([6fe67f7](https://github.com/Kamra-PMS/kamra-pms/commit/6fe67f7ec52aaac3bc8c60a3e09651149f59a16c))
* **owners:** one overview and one monthly statement across all of an owner's properties ([#713](https://github.com/Kamra-PMS/kamra-pms/issues/713)) ([#728](https://github.com/Kamra-PMS/kamra-pms/issues/728)) ([eee3520](https://github.com/Kamra-PMS/kamra-pms/commit/eee352077f16105e72945ca23648c91efaee0f1c))
* **pos:** an outlet service charge (levy), added after discount and optionally taxed ([#707](https://github.com/Kamra-PMS/kamra-pms/issues/707)) ([e582cd2](https://github.com/Kamra-PMS/kamra-pms/commit/e582cd2747d319f958f5a66160a98842888f8445)), thanks @kentrick22
* **pos:** an outlet switch for the bill's barcode, and a stricter receipt logo ([#716](https://github.com/Kamra-PMS/kamra-pms/issues/716)) ([df6513f](https://github.com/Kamra-PMS/kamra-pms/commit/df6513fd47210137d354b70b645c03ebc91247fa)), thanks @kentrick22
* **pos:** choices on a dish (milk, ice, extras) with prices and optional stock ([#722](https://github.com/Kamra-PMS/kamra-pms/issues/722)) ([b098bee](https://github.com/Kamra-PMS/kamra-pms/commit/b098beec76c1817ed8f6b0928ce90e7b1a763332)), thanks @kentrick22
* **pos:** clearer 80 mm bill and tickets, outlet logo, two item layouts ([#705](https://github.com/Kamra-PMS/kamra-pms/issues/705)) ([5281a48](https://github.com/Kamra-PMS/kamra-pms/commit/5281a485b086bfdbf4dbe91919e7dbc361da2efe)), thanks @kentrick22


### Bug Fixes

* clear 15 GitHub Code Quality findings ([#702](https://github.com/Kamra-PMS/kamra-pms/issues/702)) ([7ae2138](https://github.com/Kamra-PMS/kamra-pms/commit/7ae2138f1f1eb358d980d74f812b40f324477d2d))
* **docs:** drop missing roles.png that broke the docs build ([#697](https://github.com/Kamra-PMS/kamra-pms/issues/697)) ([907b1ba](https://github.com/Kamra-PMS/kamra-pms/commit/907b1ba75f37f656f3f6bc9cce77ba026d6cc672))
* **housekeeping:** show out-of-service rooms on the Housekeeping Board ([#717](https://github.com/Kamra-PMS/kamra-pms/issues/717)) ([ea3db00](https://github.com/Kamra-PMS/kamra-pms/commit/ea3db004fca977ba99bdbd17c5c1899f95ce13ee)), thanks @Kruthikagowda12
* **i18n:** fill the new strings in Arabic, Spanish, Portuguese, Chinese, Vietnamese and Swahili ([#709](https://github.com/Kamra-PMS/kamra-pms/issues/709)) ([6434b89](https://github.com/Kamra-PMS/kamra-pms/commit/6434b898e95c39496612e8920c0b9ecfbf79142a))
* **i18n:** plurals use tn(), so no English 's' leaks into translations ([#711](https://github.com/Kamra-PMS/kamra-pms/issues/711)) ([3108e4d](https://github.com/Kamra-PMS/kamra-pms/commit/3108e4df328b913720a6c1cb570990ce0806bf26))
* **pos:** print money with the currency's own decimals, and make the printed figures add up ([#712](https://github.com/Kamra-PMS/kamra-pms/issues/712)) ([dd555d6](https://github.com/Kamra-PMS/kamra-pms/commit/dd555d6f814738e2d9a16dbe2f4a869a75a99979)), thanks @kentrick22
* **pos:** the outlet dialog explains a refused logo beside the field, and the barcode switch sits above the samples ([#718](https://github.com/Kamra-PMS/kamra-pms/issues/718)) ([1bb6cd4](https://github.com/Kamra-PMS/kamra-pms/commit/1bb6cd49cde18b173743c94dcad10a477f95c942)), thanks @kentrick22
* **ui:** print money with the currency's own decimals on 31 more screens ([#706](https://github.com/Kamra-PMS/kamra-pms/issues/706)) ([24b9590](https://github.com/Kamra-PMS/kamra-pms/commit/24b9590133252c845ec4ec0758618bb7b9f77638)), thanks @kentrick22
* **ui:** trip confirmation and the CRS stay screens use each stay's own currency decimals (follow-up to [#706](https://github.com/Kamra-PMS/kamra-pms/issues/706)) ([#715](https://github.com/Kamra-PMS/kamra-pms/issues/715)) ([9dea964](https://github.com/Kamra-PMS/kamra-pms/commit/9dea96488e9e730e18dd74bde91d73d5ef674b8e)), thanks @kentrick22

## [2.8.2](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.1...v2.8.2) (2026-11-24)


### Features

* **rbac:** access control on Frappe's own permission system ([#421](https://github.com/Kamra-PMS/kamra-pms/issues/421)) ([ac334a3](https://github.com/Kamra-PMS/kamra-pms/commit/ac334a31f139f37b459ddcccae9b116afd2db6f3))
* record the card network on card payments and split card collections by network ([#694](https://github.com/Kamra-PMS/kamra-pms/issues/694)) ([1193cda](https://github.com/Kamra-PMS/kamra-pms/commit/1193cdaf08210225663764f69bd2d4ef0668a192))


### Bug Fixes

* clear three GitHub Code Quality findings ([#689](https://github.com/Kamra-PMS/kamra-pms/issues/689)) ([7a9fc83](https://github.com/Kamra-PMS/kamra-pms/commit/7a9fc8337ffa079395ee5c83a3d6ed6ba2655f62))
* **rooms:** expose max_total_occupants in room type config and format booking engine capacity ([#692](https://github.com/Kamra-PMS/kamra-pms/issues/692)) ([ac9765f](https://github.com/Kamra-PMS/kamra-pms/commit/ac9765fd24feb1f4b7ab9c333beab04bfb509c3b))

## [2.8.1](https://github.com/Kamra-PMS/kamra-pms/compare/v2.8.0...v2.8.1) (2026-11-23)


### Features

* add Swahili (sw) locale ([#656](https://github.com/Kamra-PMS/kamra-pms/issues/656)) ([1459074](https://github.com/Kamra-PMS/kamra-pms/commit/14590744203aa3e8b8d473686eb9b77174d5fa10))
* **mcp:** AI guest booking through a guest.booking scope ([#674](https://github.com/Kamra-PMS/kamra-pms/issues/674)) ([c34ebc8](https://github.com/Kamra-PMS/kamra-pms/commit/c34ebc8a63d018c056fff57f795d4d84ba233dcd))
* **pos:** QRIS for Indonesia, and Bank Transfer at the restaurant till ([#660](https://github.com/Kamra-PMS/kamra-pms/issues/660)) ([999a2f6](https://github.com/Kamra-PMS/kamra-pms/commit/999a2f61f045faea04276be05f3a9e01eafb8388))
* **pricing:** Displayed rates include the levy, and exact room rates when prices include tax ([#664](https://github.com/Kamra-PMS/kamra-pms/issues/664)) ([f1f7200](https://github.com/Kamra-PMS/kamra-pms/commit/f1f72004c9cb09bb0a1e9f42d6ef8ef6a1290fb5))
* **webhooks:** ar.payment_reversed when a company payment is reversed ([#528](https://github.com/Kamra-PMS/kamra-pms/issues/528)) ([#662](https://github.com/Kamra-PMS/kamra-pms/issues/662)) ([829abb5](https://github.com/Kamra-PMS/kamra-pms/commit/829abb59c1746e7da7d251b6c6deb5fd07a4c21e))


### Bug Fixes

* **api:** insert Season without DocPerm on set_room_rate ([#685](https://github.com/Kamra-PMS/kamra-pms/issues/685)) ([5e903fe](https://github.com/Kamra-PMS/kamra-pms/commit/5e903fe6ad1691f43eef485c9dee5b165679fee9))
* **channels:** never lose an OTA booking over a phone or email Frappe refuses ([#686](https://github.com/Kamra-PMS/kamra-pms/issues/686)) ([aa50294](https://github.com/Kamra-PMS/kamra-pms/commit/aa50294d76781bd17e54339cbf368b67df171095))
* **front-desk:** an early arrival moves the stay to today and bills it ([#649](https://github.com/Kamra-PMS/kamra-pms/issues/649)) ([578a19b](https://github.com/Kamra-PMS/kamra-pms/commit/578a19bcb62b2b884fadc24a363155321063deae))
* **today:** show out-of-service rooms on the Today room board ([#616](https://github.com/Kamra-PMS/kamra-pms/issues/616)) ([8242f52](https://github.com/Kamra-PMS/kamra-pms/commit/8242f523ab9bb4b5b77dee086e8c5d5db247e912))

## [2.8.0](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.10...v2.8.0) (2026-11-21)


### Features

* add Filipino (fil) front-desk locale ([#629](https://github.com/Kamra-PMS/kamra-pms/issues/629)) ([bf76425](https://github.com/Kamra-PMS/kamra-pms/commit/bf7642561e8529d265388cfaf27971140ae197d8))
* add Philippines localization pack ([#628](https://github.com/Kamra-PMS/kamra-pms/issues/628)) ([33460e0](https://github.com/Kamra-PMS/kamra-pms/commit/33460e078d5cc6cd5e83781ee51957d4d5927525))
* **booking:** let the desk set each night's price on New booking ([a6c63a6](https://github.com/Kamra-PMS/kamra-pms/commit/a6c63a67ea347518019fbdeabaa3d5b718a5a655))
* **booking:** set each night's price on New booking ([b4cfd14](https://github.com/Kamra-PMS/kamra-pms/commit/b4cfd14342c73fbd6cd75f6900c6f6cd7db990f7))
* **channels:** send Channex only what changed, in ranges, under its rate limit (ARI outbox) ([#650](https://github.com/Kamra-PMS/kamra-pms/issues/650)) ([a5c299b](https://github.com/Kamra-PMS/kamra-pms/commit/a5c299bc6315a0f5be3732765d43458b12a9e2da))
* **fx:** let a country pack supply the official exchange-rate source ([#644](https://github.com/Kamra-PMS/kamra-pms/issues/644)) ([2e470d5](https://github.com/Kamra-PMS/kamra-pms/commit/2e470d5db8b40893f715c06f9bbd48499b9c349a))
* **i18n:** add Bahasa Indonesia (id) locale ([792aa12](https://github.com/Kamra-PMS/kamra-pms/commit/792aa12a96f93f3fa2d03c00abee4711f51c07f6))
* **i18n:** add German (de) locale for Today, reservation and folio ([2975e47](https://github.com/Kamra-PMS/kamra-pms/commit/2975e47429bcc6c441269b1ac8972a2c6a4e01f3)), closes [#624](https://github.com/Kamra-PMS/kamra-pms/issues/624)
* **i18n:** address review: drop English seeds and plural-suffix keys, add id to booking languages ([f5ce6db](https://github.com/Kamra-PMS/kamra-pms/commit/f5ce6db5ee8cd95839f6727a65e282164b28c7e8))
* **i18n:** first-pass Indonesian for Today, reservation drawer and folio ([34cd62d](https://github.com/Kamra-PMS/kamra-pms/commit/34cd62d9671b9bda62f4b27e1f415fbfe1acc9c0)), closes [#253](https://github.com/Kamra-PMS/kamra-pms/issues/253)
* **i18n:** German locale + Germany country pack (MwSt, EUR) ([fddee65](https://github.com/Kamra-PMS/kamra-pms/commit/fddee65217bf02e887272d40c4bd82b578c984d5))
* **i18n:** refine Indonesian wording after native review ([f3c70bf](https://github.com/Kamra-PMS/kamra-pms/commit/f3c70bfc4aac3956ba9a043b1ef752948d085d2c))
* **i18n:** register Bahasa Indonesia locale (id) ([57d8975](https://github.com/Kamra-PMS/kamra-pms/commit/57d8975e475164f1e7f7c04891e4d7024c4d01e9)), closes [#253](https://github.com/Kamra-PMS/kamra-pms/issues/253)
* let admins switch UI languages on or off ([#630](https://github.com/Kamra-PMS/kamra-pms/issues/630)) ([086eaa1](https://github.com/Kamra-PMS/kamra-pms/commit/086eaa1ad225edb055fc5ad52857598b36202a35))
* **localization:** add Germany country pack (MwSt, EUR) ([88549e3](https://github.com/Kamra-PMS/kamra-pms/commit/88549e3062f782bb43c26c987104e1b73c6c8953))


### Bug Fixes

* **folio:** don't close an in-house guest's bill from the desk ([#648](https://github.com/Kamra-PMS/kamra-pms/issues/648)) ([2001054](https://github.com/Kamra-PMS/kamra-pms/commit/20010544bcac566797d2d43b7650d3574b7849d7))
* **i18n:** fill the missing Spanish translations, front desk and server ([#651](https://github.com/Kamra-PMS/kamra-pms/issues/651)) ([e037ac2](https://github.com/Kamra-PMS/kamra-pms/commit/e037ac20868e2edf0a1cad14056a5dec7431f9eb))
* **i18n:** refine Simplified Chinese PMS translations ([#647](https://github.com/Kamra-PMS/kamra-pms/issues/647)) ([4a144de](https://github.com/Kamra-PMS/kamra-pms/commit/4a144de893dcfcc2d2ac847f0b317787e036b1d9))
* **localization:** Germany pack always shows € ([71760ff](https://github.com/Kamra-PMS/kamra-pms/commit/71760ff47e83a25f01f7f0d72d4368c5b47e7fa8))
* **localization:** Germany pack uses € symbol like other flat packs ([e7f9998](https://github.com/Kamra-PMS/kamra-pms/commit/e7f99984de9ea216ff845fa70740983ae927f47e))
* Night Audit agent property, Thai dates on English screens, marketplace audit note ([#627](https://github.com/Kamra-PMS/kamra-pms/issues/627)) ([1bfea45](https://github.com/Kamra-PMS/kamra-pms/commit/1bfea4565d944e9ce97ea0f44dbedef64edc6249))


### Miscellaneous Chores

* relicense Kamra core to Apache-2.0 ([#591](https://github.com/Kamra-PMS/kamra-pms/issues/591)) ([#631](https://github.com/Kamra-PMS/kamra-pms/issues/631)) ([ce8dec8](https://github.com/Kamra-PMS/kamra-pms/commit/ce8dec82bdd136a6995c55b1558e7394860a85b7))

## [2.7.10](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.9...v2.7.10) (2026-11-14)


### Upgrade notes

* Run `bench migrate` (every update does): City Ledger Entry gains an
  idempotency key, so a company payment posts once even if sent twice.
* The night audit screen is now one page and the Ledgers screen is called
  Books check (same address, `/kamra/ledgers`). Nothing to set up.

### Features

* **apps:** a manifest can keep its app out of the switcher ([4e07d68](https://github.com/Kamra-PMS/kamra-pms/commit/4e07d6827e0fcec35d45b64fc2d506e29efd6e2e))
* **auth:** password reset and change password in the SPA ([093cef4](https://github.com/Kamra-PMS/kamra-pms/commit/093cef4c8c71d94b4c6b0bd812582fa7a2893930))
* **auth:** password reset from login and change password in the account menu ([3ebd38a](https://github.com/Kamra-PMS/kamra-pms/commit/3ebd38a52bd3386523d20468740567254dd15a80))
* booking dialog shows a check-out date and the check-in / check-out times ([f626ea3](https://github.com/Kamra-PMS/kamra-pms/commit/f626ea38071f7c1591693aeb95e3c9b10706330b)), closes [#599](https://github.com/Kamra-PMS/kamra-pms/issues/599)
* **deploy:** default cache/queue to Valkey ([#392](https://github.com/Kamra-PMS/kamra-pms/issues/392)) ([c7fe983](https://github.com/Kamra-PMS/kamra-pms/commit/c7fe983ae0a6e4d5d8e2c0aabee921e99464d72a))
* **front-desk:** reverse a same-day check-in with nothing on the bill ([3ed138c](https://github.com/Kamra-PMS/kamra-pms/commit/3ed138c793672c812c6df30f092c123012c3436c))
* **ledgers:** explain each ledger and drill into it; discounts get their own report column ([6e2a665](https://github.com/Kamra-PMS/kamra-pms/commit/6e2a6655e89f8b09286ef1ce755bed63c63b7a0b))
* **mcp:** refund_payment, correct_folio_charge and transfer_folio_charge ([8c6b7ea](https://github.com/Kamra-PMS/kamra-pms/commit/8c6b7ea32b9d326b809dbc51ee48b9fa01733543))
* Night Audit on one page, Receivables work queues, Books check, CSV everywhere ([#615](https://github.com/Kamra-PMS/kamra-pms/issues/615)) ([83c0122](https://github.com/Kamra-PMS/kamra-pms/commit/83c0122a71b8063162e6c984575c3ac66aa9affe))
* **platform:** connect an app in one step with a signed manifest and a pairing code ([a9f7be8](https://github.com/Kamra-PMS/kamra-pms/commit/a9f7be81e7919dd7129a328dac8cd8a431e3e6a4))
* **platform:** public contract file and a breaking-change check in CI ([a69e3a9](https://github.com/Kamra-PMS/kamra-pms/commit/a69e3a94f4c8b6a57bc20f4cd5b18df74604fd86))
* **platform:** public contract file and a breaking-change check in CI ([e429fdf](https://github.com/Kamra-PMS/kamra-pms/commit/e429fdfeda46dddcc88561cbb36e3982af9258ed)), closes [#580](https://github.com/Kamra-PMS/kamra-pms/issues/580)
* **receivables:** Debit, Credit and Total Balance on company AR ([06737f0](https://github.com/Kamra-PMS/kamra-pms/commit/06737f0c9722fe75dc1a8979470d0953dc3bb93c))
* setting to choose whether a room is assigned when a reservation is made ([a597806](https://github.com/Kamra-PMS/kamra-pms/commit/a597806edae6244f9f19504e7c0579281d44983c)), closes [#593](https://github.com/Kamra-PMS/kamra-pms/issues/593)
* settle a bill with several payment modes in one step at check-out ([9ded71b](https://github.com/Kamra-PMS/kamra-pms/commit/9ded71b78bde53c8f833c7baf3e6bb2b68dbb629)), closes [#597](https://github.com/Kamra-PMS/kamra-pms/issues/597)
* **tables:** a shared table with centred headers, sort, column choice, CSV export and pages ([8f76cf1](https://github.com/Kamra-PMS/kamra-pms/commit/8f76cf144d421c468aee66a9db368353dd3ed187))


### Bug Fixes

* **dashboards:** the dashboard reports allowances apart from gross revenue ([48755b3](https://github.com/Kamra-PMS/kamra-pms/commit/48755b341b5dc5e82f4ba7d4e8dcb5a9d3f8a75c))
* **folio:** a void keeps the line and posts a signed reversal line with reason and user ([22321a9](https://github.com/Kamra-PMS/kamra-pms/commit/22321a9c34783b12c3440d9be04783e3b2eb7d19))
* **folio:** repair folio_charge.json mangled by the release stack merge ([1869840](https://github.com/Kamra-PMS/kamra-pms/commit/18698408ead0f3b105d0e34d18a85f47ff5b070f))
* **front-desk:** reversing a check-in cancels keys for every room it releases; a lock lookup failure is shown, not raised ([786738d](https://github.com/Kamra-PMS/kamra-pms/commit/786738d3d47a5b5645269e008eaa2d2de48d7c33))
* **front-desk:** reversing a check-in cancels lock keys and clears arrival times ([296cce0](https://github.com/Kamra-PMS/kamra-pms/commit/296cce07120ed429400952e032aa6674ff6f0928))
* **front-desk:** show the lock system's message after undoing a check-in ([fd48fb3](https://github.com/Kamra-PMS/kamra-pms/commit/fd48fb3c0f8c3b84b21159ea7335aab94d27ed25))
* **guests:** walk-in and booking keep the typed guest name when the phone is already on another guest ([226ad00](https://github.com/Kamra-PMS/kamra-pms/commit/226ad0043504cb92a59a451fb8022ac0a851bf34))
* **ledgers:** use frappe._ (the module loops over _) ([b50def7](https://github.com/Kamra-PMS/kamra-pms/commit/b50def7ee230ded6f6f00da3f7e38249f50c87d8))
* **mcp:** add folio_statement tool required by [#569](https://github.com/Kamra-PMS/kamra-pms/issues/569) eval ([e595bf0](https://github.com/Kamra-PMS/kamra-pms/commit/e595bf05acb299cd637ee9da8f26aa1c6afaa222))
* **mcp:** map WRITE_KEY_PARAM to IDEMPOTENCY_KEY_PARAM after [#569](https://github.com/Kamra-PMS/kamra-pms/issues/569) graft ([f6979c2](https://github.com/Kamra-PMS/kamra-pms/commit/f6979c25b7093d1df3130ee82d2a08c49086e491))
* **platform:** make SCOPES literal so the public contract can parse it ([c974e5f](https://github.com/Kamra-PMS/kamra-pms/commit/c974e5f35017ddffb2d7f057265d8311a8c5a8f8))
* **pos:** book outlet bills in the till with tax, as printed ([b9705fe](https://github.com/Kamra-PMS/kamra-pms/commit/b9705fe2ac8f81e9b7239c007b41198088332b7d))
* **release:** repair stack merge damage in ledger, void, and eval ([3da0c5a](https://github.com/Kamra-PMS/kamra-pms/commit/3da0c5a5719abd8b7f2e8350c07c4ad2fb0fd9b8))
* **release:** restore [#569](https://github.com/Kamra-PMS/kamra-pms/issues/569) MCP billing/cashier tools and t344 tax amount ([c406e91](https://github.com/Kamra-PMS/kamra-pms/commit/c406e91da875835aaedc6dcc8d255323566a9145))
* **reports:** a void after the night audit is an adjustment on the void date ([2e349b1](https://github.com/Kamra-PMS/kamra-pms/commit/2e349b1e80956ed7eed1c15dab840d9f025ced68))
* **reports:** flash occupancy counts rooms in house over rooms not out of order ([4b7cb36](https://github.com/Kamra-PMS/kamra-pms/commit/4b7cb3636cadb0e42d48dfcb561dac31c3835baa))
* **reports:** manager flash reports allowances as their own figure, not other revenue ([79de6e8](https://github.com/Kamra-PMS/kamra-pms/commit/79de6e832c62cb9375ccbfe90ce8b215d383ea41))
* **reservation:** keep out of order and blocked rooms out of capacity ([5d27528](https://github.com/Kamra-PMS/kamra-pms/commit/5d275286d6ca5e119cb0b98b3382944f7b4a66bb))
* **rooms:** movable_rooms keeps a room taken while its guest is still checked in ([151e4ad](https://github.com/Kamra-PMS/kamra-pms/commit/151e4adb137e4a70a6d65e6c953221f7e2da775a))
* three CodeQL code quality findings, and unblock docs publishing ([#620](https://github.com/Kamra-PMS/kamra-pms/issues/620)) ([cd3e563](https://github.com/Kamra-PMS/kamra-pms/commit/cd3e5632043bbc091575abbac57800f3208e3bc3))

## [2.7.9](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.8...v2.7.9) (2026-11-12)


### Bug Fixes

* agent books by the hour, takes advances, reads outlets and expenses; monthly department revenue ([#554](https://github.com/Kamra-PMS/kamra-pms/issues/554)) ([108171a](https://github.com/Kamra-PMS/kamra-pms/commit/108171acf298ba663c35b4b4b7dfd801cb90f142))
* **receivables:** finance overview (to bill, billed and pending, overdue, received this month, guests left owing, advances held), each company's account history, and the bills each payment paid; a no-show or cancellation fee takes the advance out of the deposit ledger; a room charge voided on the folio is no longer food revenue; an outlet set to 0% tax no longer charges 5%; open laundry or restaurant bills stop the check-out ([#561](https://github.com/Kamra-PMS/kamra-pms/issues/561)) ([660fbb3](https://github.com/Kamra-PMS/kamra-pms/commit/660fbb36e59cfa334c7a748053815e5155237573))
* **checkout:** a stay is checked out only through Check out; a tax-free property offers only 0% ([#562](https://github.com/Kamra-PMS/kamra-pms/issues/562)) ([6b6dc4b](https://github.com/Kamra-PMS/kamra-pms/commit/6b6dc4bcd2b6d654eeaf41f00a79bce64d7c00c5))

## [2.7.8](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.7...v2.7.8) (2026-11-10)


### Bug Fixes

* **agent:** give the agent room floors and formatted amounts ([#511](https://github.com/Kamra-PMS/kamra-pms/issues/511)) ([15858b3](https://github.com/Kamra-PMS/kamra-pms/commit/15858b3319893399bc6ba4f813d5bfa851a31f04))
* **docs:** bump vite to 6.4.5 for server.fs.deny bypass ([#507](https://github.com/Kamra-PMS/kamra-pms/issues/507)) ([08eb746](https://github.com/Kamra-PMS/kamra-pms/commit/08eb746c439e40227f4c4388682f5c4db8b44bee))
* **security:** match AI provider URLs by host, not substring ([#508](https://github.com/Kamra-PMS/kamra-pms/issues/508)) ([e46dd0c](https://github.com/Kamra-PMS/kamra-pms/commit/e46dd0c2516bc811a7c078812d014655f75d847e))

### Documentation

* register v2.7.7 in the docs version switcher ([#505](https://github.com/Kamra-PMS/kamra-pms/issues/505))
* add the world's first claim and star prompt to the README ([#506](https://github.com/Kamra-PMS/kamra-pms/issues/506))

## [2.7.7](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.6...v2.7.7) (2026-11-07)


### Features

* **revenue:** add holiday packages with tiered occupancy pricing and OTA strategies ([032f778](https://github.com/Kamra-PMS/kamra-pms/commit/032f7782d31fc5ebfaa88eecf111076b445879ff))
* **revenue:** apply holiday package pricing to any stay intersecting peak dates with extra night extension ([5318511](https://github.com/Kamra-PMS/kamra-pms/commit/5318511634dbe6c74a530e01241ab933d276374f))
* **revenue:** support extra night percentage scaling by party size ([059afb9](https://github.com/Kamra-PMS/kamra-pms/commit/059afb922a7541177bce664c54adbbc2ea80c944))
* **revenue:** support fixed package nights and extra night pricing ([de14ad6](https://github.com/Kamra-PMS/kamra-pms/commit/de14ad66138ea4e7e4be0de043720651abd13ba7))
* **revenue:** support promotional flyer image upload on holiday packages ([8006c4b](https://github.com/Kamra-PMS/kamra-pms/commit/8006c4bbc8525b9617ab8fcc1f7ff52f870ec3c6))


### Bug Fixes

* **agent:** correct weekdays, audit blockers and balances in answers ([0e167a0](https://github.com/Kamra-PMS/kamra-pms/commit/0e167a0d6a4eb4822a77f64101eb7b64502bf040))
* **docs:** add the Ask Kamra drawer to the docs site ([596254f](https://github.com/Kamra-PMS/kamra-pms/commit/596254fcc82720a8ffe44fffb0838f499f01b908))
* **docs:** language menu no longer leads to 404 pages ([210d2ec](https://github.com/Kamra-PMS/kamra-pms/commit/210d2ec75a6648193abd40ac7d262d50f1c6b019))
* **ui:** Agent composer stays light when the theme is light ([38f7642](https://github.com/Kamra-PMS/kamra-pms/commit/38f7642e548810586288d144356ff30ebf1bb178))
* **ui:** fold account controls into one navbar menu ([5a8f2fa](https://github.com/Kamra-PMS/kamra-pms/commit/5a8f2fa2459393859290ad1312c29375efb9b58e))
* **ui:** phone menu for in-app nav; quiet reload on stale chunks ([8c035a6](https://github.com/Kamra-PMS/kamra-pms/commit/8c035a6f40590122a9192cbb3de58bd50438b85e))
* **ui:** rebuild SPA after Agent light-theme composer fix ([eb81058](https://github.com/Kamra-PMS/kamra-pms/commit/eb810581628cc0a91437cc3d28742e06547e9881))

## [2.7.6](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.5...v2.7.6) (2026-11-06)


### Features

* **agent:** guided desk tasks, food orders and voice input ([6735d7c](https://github.com/Kamra-PMS/kamra-pms/commit/6735d7cf5035f394f8355b438d596583ad9b0181))
* **agent:** reply in the picked language; voice waits for Send ([c73c208](https://github.com/Kamra-PMS/kamra-pms/commit/c73c2082899ad69bf942472ab29f70a73069cbce))
* **invoice:** property invoice footer for CIN and bank details ([38ee9ba](https://github.com/Kamra-PMS/kamra-pms/commit/38ee9ba729187feb36183703ccb58b707c883168))
* notification bell for each department ([#487](https://github.com/Kamra-PMS/kamra-pms/issues/487)) ([bbb9568](https://github.com/Kamra-PMS/kamra-pms/commit/bbb9568451cdb9e49b44ff0ee1cbb62ccc903119))
* **rooms:** floors master, room type and floor filters, Unit kind label ([#461](https://github.com/Kamra-PMS/kamra-pms/issues/461)) ([e8e3205](https://github.com/Kamra-PMS/kamra-pms/commit/e8e320591338afd05558311caaf771a467a05ac5))
* **ui:** language picker in the top bar; settings menu scrolls on its own ([46ca20d](https://github.com/Kamra-PMS/kamra-pms/commit/46ca20d2717a9597caa777d04d0be5e540f1de84))


### Bug Fixes

* close check-then-write races on bookings, credit, tills and stock ([#486](https://github.com/Kamra-PMS/kamra-pms/issues/486)) ([6c9f58e](https://github.com/Kamra-PMS/kamra-pms/commit/6c9f58edae52c879f7b93d02ce3a2e79b227b11a))
* open tabs recover from a stale CSRF token after a sign-in elsewhere ([#480](https://github.com/Kamra-PMS/kamra-pms/issues/480)) ([d80b533](https://github.com/Kamra-PMS/kamra-pms/commit/d80b5331345c022745a7da933926a8ecd2898907)), closes [#467](https://github.com/Kamra-PMS/kamra-pms/issues/467)
* read inbound phones with the property's country, never lose a booking over one ([#481](https://github.com/Kamra-PMS/kamra-pms/issues/481)) ([2de66c8](https://github.com/Kamra-PMS/kamra-pms/commit/2de66c8cf49cac3c09668e22050afb721994fa81))
* room menu on Today closes on outside click, colour-coded statuses ([#479](https://github.com/Kamra-PMS/kamra-pms/issues/479)) ([8b31ab3](https://github.com/Kamra-PMS/kamra-pms/commit/8b31ab3ca3b87c4d93264fb4d06cab381fc91bef))
* serialise bank deposits so one safe cannot be overdrawn ([#485](https://github.com/Kamra-PMS/kamra-pms/issues/485)) ([eaa0779](https://github.com/Kamra-PMS/kamra-pms/commit/eaa0779f3bd04baa069a149b0ba949eaa041f80f))

## [2.7.5](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.4...v2.7.5) (2026-11-02)


### Features

* folio discounts, promo codes on folios, room import and night audit options ([#469](https://github.com/Kamra-PMS/kamra-pms/issues/469)) ([feb51fb](https://github.com/Kamra-PMS/kamra-pms/commit/feb51fb77418260fbb75e681ec3f652e846f67aa))
  * **Give a discount** on the folio: a percent, an amount for the whole stay or per night, or a promo code. It comes off the room nights on the bill and goes through the allowance approval, so who may give one follows Settings, Finance, Cashier controls. Also on the check-out payment step.
  * A refund goes out only when the guest is in credit, up to what is due back.
  * **Import rooms** from a spreadsheet on Admin, Rooms. A room type's ID now follows its code.
  * **Sells alcohol** (Settings, Property): off hides every alcohol field and label.
  * Night audit can extend unchecked-out departures one night and post it; custom reports can be emailed **After night audit**.
  * Clicking a room on the Today board opens a menu instead of changing its status straight away.


### Bug Fixes

* charge type sent in English, plain Invoice title, named floors as entered ([#472](https://github.com/Kamra-PMS/kamra-pms/issues/472)) ([d8be66b](https://github.com/Kamra-PMS/kamra-pms/commit/d8be66b085fcd889733faa7e428997f55595be62))
  * Posting a charge, a ticket or a cancellation in another language sent the translated label and was refused; it now sends the English value. A settled bill says "Invoice" unless the country requires "Tax Invoice" (India, UAE, Thailand; Saudi Arabia keeps the ZATCA title).
* **i18n:** standardize Brazilian Portuguese (pt-BR) hotel terminology and missing strings ([#454](https://github.com/Kamra-PMS/kamra-pms/issues/454)) ([65a8dd0](https://github.com/Kamra-PMS/kamra-pms/commit/65a8dd0bcb551700232c3ac27a6fbc1487df5b59))
* untaxed bills print no tax columns; allowances read as Discount on the bill ([#475](https://github.com/Kamra-PMS/kamra-pms/issues/475)) ([01b3574](https://github.com/Kamra-PMS/kamra-pms/commit/01b357475a5d08cfca54606663d980c357b090e0))

### Upgrade notes

* One new option on Kamra Custom Report (schedule "After night audit"). It applies on the next `bench migrate`, which every update runs.

## [2.7.4](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.3...v2.7.4) (2026-11-01)


### Bug Fixes

* **security:** keep Frappe's setup wizard shut on Kamra sites ([#462](https://github.com/Kamra-PMS/kamra-pms/issues/462)) ([900f0a4](https://github.com/Kamra-PMS/kamra-pms/commit/900f0a4cdadec29739227bbc5b44a0c10ee8f244))
  * Frappe's own setup wizard is marked done on install and on every migrate, and its write endpoints need a System Manager. Kamra sites are set up in `/kamra`, so the wizard was never needed but could stay open on a new site. Upgrading is recommended for every site.

### Documentation

* Links to the re-released video course episodes 1 to 10 ([#460](https://github.com/Kamra-PMS/kamra-pms/pull/460))

### Upgrade notes

* No schema change. The fix applies itself on the next `bench migrate`, which every update runs.

## [2.7.3](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.2...v2.7.3) (2026-11-01)


### Bug Fixes

* booking date crash, demo folios, group counts, money decimals ([#455](https://github.com/Kamra-PMS/kamra-pms/issues/455)) ([c25505f](https://github.com/Kamra-PMS/kamra-pms/commit/c25505f551876003422b7be216faa9b4dfa0510c))
  * **booking:** the New booking dialog no longer crashes while a date is being typed; Tape Chart, Central Reservations and In House guard typed dates the same way
  * **money:** every money figure shows the currency's own decimals (₹2,27,255.40, not ₹2,27,255.4), on finance screens, bills, check-out, deposits, allowances and POS
  * **groups:** a group with no room blocks counts its booked rooms ("2 named of 3", not "of 0")
  * **demo:** demo history puts past restaurant and laundry charges on the past stay, not on today's in-house guests

### Documentation

* Screenshots and pages re-shot for 2.7.2: receivables, payables, cash outlook, P&L, owner view, groups, tickets, night audit ([#453](https://github.com/Kamra-PMS/kamra-pms/pull/453))
* A clearer README ([#452](https://github.com/Kamra-PMS/kamra-pms/pull/452))

### Upgrade notes

* No `bench migrate` needed.

## [2.7.2](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.1...v2.7.2) (2026-10-31)


### Bug Fixes

* SI call list leftovers, room screen names, room pricing, es/ar help ([#447](https://github.com/Kamra-PMS/kamra-pms/issues/447)) ([e9aa8aa](https://github.com/Kamra-PMS/kamra-pms/commit/e9aa8aa27539ca9e730b62811f6c197e657644ab))
  * **front-desk:** the morning briefing and the Hotel Manager report pack no longer show occupancy or revenue to the front desk ([#445](https://github.com/Kamra-PMS/kamra-pms/pull/445))
  * **assistant:** says plainly when the AI key is out of credit, with a link to its settings ([#445](https://github.com/Kamra-PMS/kamra-pms/pull/445))
  * **billing:** company and group bills on a stay are named with their company; the Share button has its own wording ([#445](https://github.com/Kamra-PMS/kamra-pms/pull/445))
  * **ui:** Room Board, Housekeeping Board and Admin Rooms, named by what they do ([#443](https://github.com/Kamra-PMS/kamra-pms/pull/443))
  * **room-types:** pricing fields grouped, children on quote cards, Tax % instead of GST % ([#444](https://github.com/Kamra-PMS/kamra-pms/pull/444), @SandroG1977)
  * **i18n:** Portuguese fixes (Mapa de quartos, crianças); Spanish and Arabic help pages match the current screens ([#446](https://github.com/Kamra-PMS/kamra-pms/pull/446))
  * **quality:** the CodeQL code quality findings cleared ([#442](https://github.com/Kamra-PMS/kamra-pms/pull/442))

### Upgrade notes

* No `bench migrate` needed.

### Thanks

@SandroG1977 for this release.

## [2.7.1](https://github.com/Kamra-PMS/kamra-pms/compare/v2.7.0...v2.7.1) (2026-10-31)


### Features

* groups, booking engine language and previews, co-branding ([#437](https://github.com/Kamra-PMS/kamra-pms/issues/437)) ([6110409](https://github.com/Kamra-PMS/kamra-pms/commit/611040964a012fee1157bf6b8f9e5c5fcffcdffd))
  * **groups:** rooming-list booking with group rate, deposit and quotation; group rates price through the stay's agreed rate; changing a group's rate needs Revenue Manager or Hotel Admin; a guest's self check-in link never changes the price ([#422](https://github.com/Kamra-PMS/kamra-pms/pull/422), @Kruthikagowda12)
  * **booking-engine:** link previews and search show the hotel's title, description and image; a booking engine language in Booking engine settings; a language dropdown; the booking page and the desk keep separate languages ([#435](https://github.com/Kamra-PMS/kamra-pms/pull/435))
  * **assistant:** quotes with the exact guests and dates and gives the total payable; booking from a quote keeps its guests and nights ([#432](https://github.com/Kamra-PMS/kamra-pms/pull/432), @SandroG1977)
  * **branding:** the hotel's own name and logo next to Kamra's ([#436](https://github.com/Kamra-PMS/kamra-pms/pull/436), building on [#431](https://github.com/Kamra-PMS/kamra-pms/pull/431) by @pmwanje2); TRADEMARK.md ([#434](https://github.com/Kamra-PMS/kamra-pms/pull/434))
  * **i18n:** Portuguese city ledger labels and "Reservar" ([#433](https://github.com/Kamra-PMS/kamra-pms/pull/433))

### Upgrade notes

* Run `bench migrate`: new Property field `booking_language`, new Stay Occupant field `guest_stated_age`, Group Booking and Group Room Block changes

### Thanks

@Kruthikagowda12, @SandroG1977 and @pmwanje2 for this release.

## [2.7.0](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.23...v2.7.0) (2026-10-30)


### Features

* **groups:** main room pays for the group, staggered check-in, group booking flow ([#397](https://github.com/Kamra-PMS/kamra-pms/issues/397)) ([a4e2c31](https://github.com/Kamra-PMS/kamra-pms/commit/a4e2c31e469a2cf29e6ebd021aeb55706d184146))
* **localization:** add Nicaragua country pack ([#398](https://github.com/Kamra-PMS/kamra-pms/issues/398)) ([d3a68bf](https://github.com/Kamra-PMS/kamra-pms/commit/d3a68bfac78106509790611455ae5744b00d6692))
* SI call list release ([#411](https://github.com/Kamra-PMS/kamra-pms/issues/411)) ([#425](https://github.com/Kamra-PMS/kamra-pms/issues/425)) ([cfa3b89](https://github.com/Kamra-PMS/kamra-pms/commit/cfa3b8901114919c1a92793cd7885fa1411d9d5a))
  * **front-desk:** ID scanning with a card per guest and group check-in; undo a checkout the same business day; extra guest arrival times and early checkout; quick fixes from the call list
  * **finance:** accounts receivable with company accounts, direct invoices and transfers; month-end bill per company; accounts payable, a five-day cash view, P&L and balance sheet
  * **billing:** pay and show bills in another currency; allowance approval; a bill per guest sharing a room; change company
  * **pos:** move a restaurant bill to the right room the same day; waiter and cashier on the bill; kitchen start and pickup times; F&B Manager role
  * **night-audit:** report with year to date, food and beverage, outlets, banquets, brought and carried forward; owner view for phones
  * **crs:** itineraries, one trip across several properties
  * **security:** ledger entries are read-only outside Kamra's money code; the dashboard hides money and occupancy from the front desk
  * **localization:** core is country-neutral: ID rules, financial year, UPI and invoice tax notes live in the country packs
  * **i18n:** Portuguese hotel wording across the pack (review by @SandroG1977)


### Bug Fixes

* **booking-engine:** stop /book crashing on bad URLs, redesign the page, dress the demo ([#400](https://github.com/Kamra-PMS/kamra-pms/issues/400)) ([15aa82a](https://github.com/Kamra-PMS/kamra-pms/commit/15aa82ac743ff3c254f9608e8418c5b5dfee68d2))
* **ui:** friendly crash, offline and session-ended handling ([#399](https://github.com/Kamra-PMS/kamra-pms/issues/399)) ([082323f](https://github.com/Kamra-PMS/kamra-pms/commit/082323f3849fbf23dc08e4a03c4a0f2b377c136f))

### Upgrade notes

* Run `bench migrate`: new fields and doctypes, and the patches `kamra.patches.v46.ledger_custom_perms_readonly`, `kamra.patches.v46.backfill_pos_order_business_date` and `kamra.patches.v46.backfill_property_short_code`
* New role F&B Manager. Folio Ledger Entry, City Ledger Entry, Credit Note, Vendor and Itinerary are read-only for business roles in Desk
* ChatGPT users connected over MCP before this release reconnect once

## [2.6.23](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.22...v2.6.23) (2026-10-28)


### Features

* **booking:** Booked via for multi-room and walk-ins, OTA commission ([#386](https://github.com/Kamra-PMS/kamra-pms/issues/386)) ([95c3b26](https://github.com/Kamra-PMS/kamra-pms/commit/95c3b26248d607aecfd9ddd32293e3ce362cec63))
* **finance:** company statements, due-date reminders and DSO ([#238](https://github.com/Kamra-PMS/kamra-pms/issues/238) phase 2) ([#388](https://github.com/Kamra-PMS/kamra-pms/issues/388)) ([e83c26a](https://github.com/Kamra-PMS/kamra-pms/commit/e83c26ab9183958cd999f094e2344d523006460a))
* **i18n:** Portuguese (pt-BR), and Today screen null-safety. Contributed by @SandroG1977 ([#377](https://github.com/Kamra-PMS/kamra-pms/issues/377), [#383](https://github.com/Kamra-PMS/kamra-pms/issues/383)) ([5f5cdc5](https://github.com/Kamra-PMS/kamra-pms/commit/5f5cdc5b958fbaeb1b7f6e6a9b1adaf760d9ded6))
* **localization:** Brazil country pack: ISS, BRL, CNPJ/CPF, NFS-e. Contributed by @SandroG1977 ([#378](https://github.com/Kamra-PMS/kamra-pms/issues/378)) ([2061e81](https://github.com/Kamra-PMS/kamra-pms/commit/2061e81510c5177dda513c10de1f717ce7007cb7))
* **night-audit:** per-property schedule and run log ([#203](https://github.com/Kamra-PMS/kamra-pms/issues/203)) ([#389](https://github.com/Kamra-PMS/kamra-pms/issues/389)) ([083e2c5](https://github.com/Kamra-PMS/kamra-pms/commit/083e2c59641300eea8d9371660d0918fda883e2e))
* **privacy:** WhatsApp marketing consent and opt-out ([#89](https://github.com/Kamra-PMS/kamra-pms/issues/89)) ([#385](https://github.com/Kamra-PMS/kamra-pms/issues/385)) ([dc0c708](https://github.com/Kamra-PMS/kamra-pms/commit/dc0c708999fa186d48a2d8ac659f568585d09712))

## [2.6.22](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.21...v2.6.22) (2026-10-27)


### Features

* **booking:** Booked via an OTA, with its reference and sold price ([#365](https://github.com/Kamra-PMS/kamra-pms/issues/365)) ([01b894a](https://github.com/Kamra-PMS/kamra-pms/commit/01b894a6f6dab64c874845de9f86bb23749adfb6))
* **mcp:** city_ledger_aging read-only tool for AR aging ([#259](https://github.com/Kamra-PMS/kamra-pms/issues/259)) ([53ff963](https://github.com/Kamra-PMS/kamra-pms/commit/53ff963d3c5c683e372d59edb5d88e95898c73bf))
* **reports:** department packs, new datasets, week-over-week ([#346](https://github.com/Kamra-PMS/kamra-pms/issues/346)) ([077d3ae](https://github.com/Kamra-PMS/kamra-pms/commit/077d3ae248183dd1ab0e5243e4075fccae7c1344))


### Bug Fixes

* **assistant:** respect the property's currency in chat. Contributed by @ernestoruiz89 ([#368](https://github.com/Kamra-PMS/kamra-pms/issues/368)) ([8a6b783](https://github.com/Kamra-PMS/kamra-pms/commit/8a6b783059fe553814ac5ec0816e75207d3f46ca))
* **laundry:** keep it in Housekeeping only, tidy house order cards ([#364](https://github.com/Kamra-PMS/kamra-pms/issues/364)) ([5a1119f](https://github.com/Kamra-PMS/kamra-pms/commit/5a1119fdd1f172c96446fe82a14ad7179ca91094))

## [2.6.21](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.20...v2.6.21) (2026-10-25)


### Features

* **i18n:** Spanish, complete. Contributed by @ernestoruiz89 ([#324](https://github.com/Kamra-PMS/kamra-pms/issues/324)), finished and aligned to its glossary ([#352](https://github.com/Kamra-PMS/kamra-pms/issues/352))
* **i18n:** Arabic, complete: about 3,100 missing strings added ([#352](https://github.com/Kamra-PMS/kamra-pms/issues/352))
* **docs:** staff guides in Spanish (`/docs/es/`) and Arabic (`/docs/ar/`, right to left) ([#352](https://github.com/Kamra-PMS/kamra-pms/issues/352))
* **reports:** custom report builder with save and email ([#335](https://github.com/Kamra-PMS/kamra-pms/issues/335)); group by and drill down; Front Office, Housekeeping, F&B and Hotel Manager packs, opened, emailed or sent every Monday; report pages and emails in the reader's language ([#352](https://github.com/Kamra-PMS/kamra-pms/issues/352))
* **reports:** From/To ranges on manager flash, F&B dashboard, shift report, folio history, room insights and the banquet pipeline ([#352](https://github.com/Kamra-PMS/kamra-pms/issues/352))
* **housekeeping:** room status, lost and found and clean-minutes reports; Reports in the Housekeeping menu ([#352](https://github.com/Kamra-PMS/kamra-pms/issues/352))
* **front-desk:** book from an empty tape chart cell; on a room move keep the price, take the new room's rate or enter an agreed rate; guest list columns and CSV export ([#352](https://github.com/Kamra-PMS/kamra-pms/issues/352))
* **front-desk:** Today room tiles show the balance due and an Extend stay action ([#347](https://github.com/Kamra-PMS/kamra-pms/issues/347)); In House, one Reports hub, agent action cards ([8c9e639](https://github.com/Kamra-PMS/kamra-pms/commit/8c9e63922c81011623b56014cc8e6505539ae100))
* **booking:** international guest phone prefixes; the property's country is the default. Contributed by @ernestoruiz89 ([#345](https://github.com/Kamra-PMS/kamra-pms/issues/345), [#360](https://github.com/Kamra-PMS/kamra-pms/issues/360))
* **finance:** past transaction dates need Finance or Hotel Admin ([#348](https://github.com/Kamra-PMS/kamra-pms/issues/348))
* **mcp:** MCP Read and MCP Manage roles, AI access admin page, bulk room assignment ([59219c0](https://github.com/Kamra-PMS/kamra-pms/commit/59219c015478a11e1e9a3afe406994f762576cbe)); Kamra Agent and MCP offer exactly the reports each role may open ([#352](https://github.com/Kamra-PMS/kamra-pms/issues/352))
* **demo:** 75 days of history rebuilt by every reset ([e5e8c4a](https://github.com/Kamra-PMS/kamra-pms/commit/e5e8c4a726a6395e6d2c833d449d2899029aa3c8)); the reset keeps Kamra Agent's settings and key ([#352](https://github.com/Kamra-PMS/kamra-pms/issues/352))


### Bug Fixes

* **billing:** payments carry the property's currency, not INR; a migrate patch restamps non-FX rows ([#341](https://github.com/Kamra-PMS/kamra-pms/issues/341), [#349](https://github.com/Kamra-PMS/kamra-pms/issues/349))
* **booking:** a room type's total occupancy caps adults and children together ([#342](https://github.com/Kamra-PMS/kamra-pms/issues/342), [#349](https://github.com/Kamra-PMS/kamra-pms/issues/349))
* **billing:** refunding a pre-arrival advance releases the Deposit ledger and lowers the advance held ([#343](https://github.com/Kamra-PMS/kamra-pms/issues/343), [#349](https://github.com/Kamra-PMS/kamra-pms/issues/349))
* **booking:** simultaneous bookings no longer fail with HTTP 500 on the reservation number ([#344](https://github.com/Kamra-PMS/kamra-pms/issues/344), [#349](https://github.com/Kamra-PMS/kamra-pms/issues/349)). [#341](https://github.com/Kamra-PMS/kamra-pms/issues/341) to [#344](https://github.com/Kamra-PMS/kamra-pms/issues/344) were reported by @lhertig
* **night-audit:** the 03:00 run recovers a stuck business date and catches up ([7f20de1](https://github.com/Kamra-PMS/kamra-pms/commit/7f20de1b5d8d4e5b18b602b953294a9adef74f05))
* **security:** outlet dashboard checks the outlet's property; report module switches apply ([#352](https://github.com/Kamra-PMS/kamra-pms/issues/352))
* **deps:** vite 6.4.5, closing all 10 Dependabot alerts (dev server only) ([#358](https://github.com/Kamra-PMS/kamra-pms/issues/358)); no open code quality findings ([#359](https://github.com/Kamra-PMS/kamra-pms/issues/359))
* **docs:** each release freezes its docs snapshot again ([#353](https://github.com/Kamra-PMS/kamra-pms/issues/353))

## [2.6.20](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.19...v2.6.20) (2026-10-24)


### Features

* **check-in:** soft-gate — room only hard-blocks; finish the rest later ([1cef5ac](https://github.com/Kamra-PMS/kamra-pms/commit/1cef5ace544e4ae5379d8ab497f7b173187396ad))
* **check-in:** soft-gate check-in — room only hard-blocks ([be65444](https://github.com/Kamra-PMS/kamra-pms/commit/be654443b3d0f1ae893323691bd1a901861fca36))
* **guests:** webcam photo and ID/address images on the guest profile ([f279bfa](https://github.com/Kamra-PMS/kamra-pms/commit/f279bfa32e6e91f8eae11e3ba29657fa3b14e620))


### Bug Fixes

* **check-in:** waived security deposit no longer blocks check-in ([fad593a](https://github.com/Kamra-PMS/kamra-pms/commit/fad593affcc1ce351e4cbbaea012c87cb57a7edc))
* **docs:** replace em dashes in night-audit.md for docs CI ([b1c7ec9](https://github.com/Kamra-PMS/kamra-pms/commit/b1c7ec925aea45fcc4a2d46d0edaf8468ac62d84))
* **night-audit:** recover stuck date + rebuild printable pack from the desk ([f3237e0](https://github.com/Kamra-PMS/kamra-pms/commit/f3237e0132edbd9d1551dae96ace1d6b9b3156a5))

## [2.6.19](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.18...v2.6.19) (2026-10-21)


### Features

* **pos:** till redesign: menu-first with a category rail, cart pinned above the bill footer, open-bills popup, and a settle sheet with pick-then-confirm and charge to room on any bill ([#311](https://github.com/Kamra-PMS/kamra-pms/pull/311))
* **pos:** Order history screen: up to a year of bills, search, order type and payment filters, paging with totals across every matching bill, CSV export; Orders and Order history are labelled buttons on the till ([#311](https://github.com/Kamra-PMS/kamra-pms/pull/311))
* **guests:** Documents card on the guest profile (ID type, number, place and dates of issue and expiry, scan, address proof, earlier stays that used it); check-in shows expired, expiring and already-used badges, as warnings only ([#311](https://github.com/Kamra-PMS/kamra-pms/pull/311))
* **notifications:** new notification sound and on-screen alerts for new bookings, service tickets and laundry orders made by someone else, with separate switches for alerts, their sound, and the POS and kitchen sound ([#311](https://github.com/Kamra-PMS/kamra-pms/pull/311))
* **checkout:** keypad shortcuts for the guest checklist, invoices issued on check-out, and a note on who pays and why Folio View differs from the check-out total ([#311](https://github.com/Kamra-PMS/kamra-pms/pull/311))
* **cashier:** many tills per property, cash office, bill vs KOT printing per station ([#281](https://github.com/Kamra-PMS/kamra-pms/pull/281))
* **setup:** quick and guided property setup, modules, outlets and tills, and a finish-setup checklist ([#287](https://github.com/Kamra-PMS/kamra-pms/pull/287))
* **rates:** rate calendar and a rates panel on bookings with BAR visible ([#291](https://github.com/Kamra-PMS/kamra-pms/pull/291))
* **tickets:** assignee, who solved it, timeline, filters, old tickets, and deeper SLA ([#283](https://github.com/Kamra-PMS/kamra-pms/pull/283))
* **eod:** fix paths for End of Day blockers, Night Audit naming, and wider search ([#284](https://github.com/Kamra-PMS/kamra-pms/pull/284))
* **finance:** Reason Codes and Transaction Codes config screens ([#290](https://github.com/Kamra-PMS/kamra-pms/pull/290))
* **fnb:** menu master lists for allergens, stations and courses ([#300](https://github.com/Kamra-PMS/kamra-pms/pull/300))
* **app:** build version shown in the navigation menu and on the login screen ([#281](https://github.com/Kamra-PMS/kamra-pms/pull/281))


### Bug Fixes

* **today:** KPI sparkline no longer overlaps the figure on narrow cards ([#297](https://github.com/Kamra-PMS/kamra-pms/pull/297))
* **tickets:** build the ticket list with frappe.qb instead of an f-string query ([c509c4e](https://github.com/Kamra-PMS/kamra-pms/commit/c509c4e2013fbfa9e3756a5de8ae5b32c184f68e))
* **quality:** CodeQL findings, unused imports and a dead helper removed ([#298](https://github.com/Kamra-PMS/kamra-pms/pull/298), [#311](https://github.com/Kamra-PMS/kamra-pms/pull/311))
* **docs:** Unicode dashes removed so the docs build passes; docs no longer advertise unreleased Kamra Verify and connected services; Hostinger referral and partner badges ([#294](https://github.com/Kamra-PMS/kamra-pms/pull/294), [#311](https://github.com/Kamra-PMS/kamra-pms/pull/311))

## [2.6.18](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.17...v2.6.18) (2026-10-20)


### Features

* **booking:** villa party rules - extra guests, child ages, group si… ([1368271](https://github.com/Kamra-PMS/kamra-pms/commit/1368271fbbe046c320b3b81174b0ff7e60eb134d))
* **booking:** villa party rules - extra guests, child ages, group size, holiday seasons ([4727c89](https://github.com/Kamra-PMS/kamra-pms/commit/4727c8934acb512788101e130e2597cca6bf0a19))
* **demo:** seasons, guardrails and voucher sample data ([0bf4fbc](https://github.com/Kamra-PMS/kamra-pms/commit/0bf4fbc2eb052e4d5dd362d00a7ff340811fb26e))
* **demo:** seed seasons, guardrails and vouchers with active/paused samples ([3c06699](https://github.com/Kamra-PMS/kamra-pms/commit/3c0669977d3a8bccca88b5d225da0290ff9e6a1e))
* **fnb:** Ingredients config screen ([dae2d12](https://github.com/Kamra-PMS/kamra-pms/commit/dae2d127ddaf3bc61b71c805fc8c6f96fa5b252e))
* **fnb:** Ingredients config screen for the store cupboard ([a21e074](https://github.com/Kamra-PMS/kamra-pms/commit/a21e074cb53bf6a2c96cc324cbcf2cb44f4d3f5a))
* **front-desk:** check in from the tape chart stay panel ([1b4a77b](https://github.com/Kamra-PMS/kamra-pms/commit/1b4a77bacafdba41502c190c75da305c6d587188))
* **front-desk:** guided check-in screen from every Check in button ([32590ef](https://github.com/Kamra-PMS/kamra-pms/commit/32590ef5a50d0a1cdc908a6392dd174a76e5f708))
* **front-desk:** guided check-in steps, enforced by check_in ([10b7357](https://github.com/Kamra-PMS/kamra-pms/commit/10b7357845b41fb5ac7c9c49183b686ba42a5e92))
* **front-desk:** guided check-in, required steps enforced, check-in audit (stacked on [#275](https://github.com/Kamra-PMS/kamra-pms/issues/275)) ([5058c86](https://github.com/Kamra-PMS/kamra-pms/commit/5058c8623841ed098a9f207cf8c298ff234e8450))
* **mcp:** accept a Frappe API key on /mcp for unattended agents ([044fd49](https://github.com/Kamra-PMS/kamra-pms/commit/044fd49d0ad72cc98f9f5d5a15564f7108a2c3fb))
* **mcp:** accept a Frappe API key on /mcp for unattended agents ([16baa0e](https://github.com/Kamra-PMS/kamra-pms/commit/16baa0eb7b8fdf3dd80b53219ed1990e4e0dd413))
* **pos:** cancel/void by kitchen state, orders list and guest panel in the POS ([#288](https://github.com/Kamra-PMS/kamra-pms/issues/288)) ([84c26e7](https://github.com/Kamra-PMS/kamra-pms/commit/84c26e779bd5d4d6a37ff9a7da26bf62f0d2e7cd))
* **rooms:** Rooms screen, room panel with stay work, insights, and a configurable Today ([#289](https://github.com/Kamra-PMS/kamra-pms/issues/289)) ([fd15f76](https://github.com/Kamra-PMS/kamra-pms/commit/fd15f76514118a6448dee522f77fa63e3db01271))


### Bug Fixes

* **cashier:** clarify till flow and fill empty shift screens ([be777a2](https://github.com/Kamra-PMS/kamra-pms/commit/be777a208fa83c7998d7db9a87130333751be251))
* **cashier:** clearer till UX — no empty JSON dump ([bbba651](https://github.com/Kamra-PMS/kamra-pms/commit/bbba6513a87d759d0660447f58dccd9009f69359))
* **cashier:** keep petty cash imprest and vouchers per property ([1c3ae5d](https://github.com/Kamra-PMS/kamra-pms/commit/1c3ae5dc641cc2c44429ff18d1c071f6e90defcb))
* **cashier:** petty cash is property-scoped ([27e10a9](https://github.com/Kamra-PMS/kamra-pms/commit/27e10a9fd81c1e99bb7ddeb3b8170d2489c46c41))
* **docs:** drop go-live QR menu checklist item ([1e6ac13](https://github.com/Kamra-PMS/kamra-pms/commit/1e6ac13ffb54b4628d8dc052030be37eb9cd0cf5))
* **docs:** finish guest QR ordering removal ([2837f0b](https://github.com/Kamra-PMS/kamra-pms/commit/2837f0be3704404f9b1c974a67ebbac2f59279ce))
* **docs:** finish guest QR ordering removal ([b87fb13](https://github.com/Kamra-PMS/kamra-pms/commit/b87fb1320b77b3a04548c9e79405861baef4e374))
* **docs:** remove em dashes blocking docs publish ([514c66a](https://github.com/Kamra-PMS/kamra-pms/commit/514c66a03d2e60689ec953cf9dbc45cf14b2e0d5))
* **docs:** strip em dashes from MCP tool reference at the source ([4befc5f](https://github.com/Kamra-PMS/kamra-pms/commit/4befc5faf148ca277a89bde1f326bd1b779131cc))
* **fnb:** seed kitchen printers and show their status ([09f8842](https://github.com/Kamra-PMS/kamra-pms/commit/09f88429e55a9fbf29a350736ab8d29ed2c7ab4b))
* **fnb:** seed kitchen printers and show their status ([4a35262](https://github.com/Kamra-PMS/kamra-pms/commit/4a352621ed2cd701c8cd02b9b39ce234600c9175))
* **front-desk:** check-out opens settle flow per guest ([aa0dcfc](https://github.com/Kamra-PMS/kamra-pms/commit/aa0dcfc527fe613d5aec6b1ed7029cc5279abb99))
* **front-desk:** close StatCard to= prop on Open tasks ([8584114](https://github.com/Kamra-PMS/kamra-pms/commit/8584114dbcba65e94ec198361e0d3d5dc70d6c72))
* **front-desk:** drop checkout call to missing rephrase_sop_tip ([dcd0244](https://github.com/Kamra-PMS/kamra-pms/commit/dcd0244e507ee89f28e7ca2c3cd30635e124b4af))
* **front-desk:** guided check-in and check-out finish for the desk ([#296](https://github.com/Kamra-PMS/kamra-pms/issues/296)) ([84c3c6b](https://github.com/Kamra-PMS/kamra-pms/commit/84c3c6b5ca6fd0ed74df0b09579f65274826b645))
* **front-desk:** guided check-out settles, invoices and never dead-ends ([37d2875](https://github.com/Kamra-PMS/kamra-pms/commit/37d28758ba58ec3046e6071d3c80570d7333c0e6))
* **front-desk:** guided check-out that settles, refunds and invoices (follows [#271](https://github.com/Kamra-PMS/kamra-pms/issues/271)) ([3fcaaf0](https://github.com/Kamra-PMS/kamra-pms/commit/3fcaaf069a36a6e36d19dafe7b7de454da22d3c3))
* **front-desk:** mark passed check-out steps done; translate the SOP tip ([9e5f535](https://github.com/Kamra-PMS/kamra-pms/commit/9e5f5357bacce006d8151ecdc0a3b69356e742c2))
* **front-desk:** open a settle flow on check-out instead of a top error ([1a9b573](https://github.com/Kamra-PMS/kamra-pms/commit/1a9b573baf95571171071577dea3421c9bcb9e1a))
* **front-desk:** repair mangled useNavigate in Today ([21a3dcb](https://github.com/Kamra-PMS/kamra-pms/commit/21a3dcb0f55d5c19f5b352cd1f65f26c5e69c9db))
* **front-desk:** RevPAR today + where Open tasks live ([1805896](https://github.com/Kamra-PMS/kamra-pms/commit/18058967f62fdafc0a14e2e6e90fb7d0e9413e5a))
* **front-desk:** show today's RevPAR and link Open tasks to Housekeeping ([5b46aa7](https://github.com/Kamra-PMS/kamra-pms/commit/5b46aa701de44303792710809a5bfaffdff94c5b))
* **front-desk:** tape chart bars open a stay panel that does what the hint says ([#285](https://github.com/Kamra-PMS/kamra-pms/issues/285)) ([d1f6f05](https://github.com/Kamra-PMS/kamra-pms/commit/d1f6f053248455797ccb6a53b36d2fbd31591962))
* **front-desk:** Today compiles again (useNavigate typo from [#271](https://github.com/Kamra-PMS/kamra-pms/issues/271)) ([a614870](https://github.com/Kamra-PMS/kamra-pms/commit/a614870edd8e3673e86cb4c0c5ab2631c51b778e))
* **front-desk:** type companions on CheckoutContext ([cdaf1aa](https://github.com/Kamra-PMS/kamra-pms/commit/cdaf1aae784971c80ce8d8d331db3dd46aff4e67))
* **front-desk:** use to={...} for Open tasks StatCard link ([974915a](https://github.com/Kamra-PMS/kamra-pms/commit/974915a9698401f7c37931d272761ab751795130))
* **marketplace:** remove symlinks and annotate the flagged queries so the Frappe Cloud audit passes ([07765ec](https://github.com/Kamra-PMS/kamra-pms/commit/07765ec160df2a720319d796a79f32dfa6a29f17))
* **marketplace:** remove symlinks, annotate flagged queries, keep the Frappe Cloud audit green ([d91e2a0](https://github.com/Kamra-PMS/kamra-pms/commit/d91e2a032196d95e9872cf6468280deacea43702))
* **settings:** remove read-only Roles & permissions page ([f03be4c](https://github.com/Kamra-PMS/kamra-pms/commit/f03be4c4cd3b8cbd61a4bf0666121dc52340c0f4))
* **settings:** remove read-only Roles & permissions page ([0883bf9](https://github.com/Kamra-PMS/kamra-pms/commit/0883bf9be407ea91f0c1178cae74f08aa93bb30f))
* **today:** no sideways scroll on phones, tablets and in Arabic ([46e8ab3](https://github.com/Kamra-PMS/kamra-pms/commit/46e8ab3f09ace449a9456c03deb9719cc40d6dcf))
* **ui:** day-use Adults double text box ([92e8f8e](https://github.com/Kamra-PMS/kamra-pms/commit/92e8f8e30d7bc3b1e6fc57ff3c0686b8e9946b73))
* **ui:** full-width desk lists and tables ([11b42c2](https://github.com/Kamra-PMS/kamra-pms/commit/11b42c2e1562816928a6a78c5e4d9dac0840df9e))
* **ui:** let desk lists and tables use the full content width ([0528975](https://github.com/Kamra-PMS/kamra-pms/commit/0528975982f7914ba0989afcd409e0d3993bad42))
* **ui:** stop day-use time slot overflowing into Adults ([5fdc165](https://github.com/Kamra-PMS/kamra-pms/commit/5fdc1650138eaa1fc1d8f6f0d3023a8f9f28c892))

## [2.6.17](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.16...v2.6.17) (2026-10-20)

**Upgrading:** run `bench migrate`. It adds the kitchen printer doctypes and
new fields, and runs three data patches (outlet KOT mode, company credit
days, city ledger due dates).

### Features

* **F&B:** auto-accept and print KOTs is now an F&B setting, and each outlet
  can follow it, always auto-accept, or wait for the kitchen to press Start
  ([#226](https://github.com/Kamra-PMS/kamra-pms/pull/226))
* **F&B:** kitchen printers on the local network. Route KOTs by outlet and
  station to a print station (a kitchen display that prints) or straight to
  a thermal printer's IP. Several restaurants can feed one kitchen; void
  slips, reprint and a fallback printer are included
  ([#229](https://github.com/Kamra-PMS/kamra-pms/pull/229))
* **credit:** payment terms, due-date aging and credit limits for companies
  ([#240](https://github.com/Kamra-PMS/kamra-pms/pull/240))
* **go-live:** load companies and opening balances, then reconcile them
  before the first night ([#231](https://github.com/Kamra-PMS/kamra-pms/pull/231))
* **integrations:** outbound webhooks, a room-charge API for outside POS
  systems, and a door-lock adapter interface
  ([#230](https://github.com/Kamra-PMS/kamra-pms/pull/230))
* **deploy:** `install.sh` can pull a prebuilt image and pin `:stable` to the
  release; `install.sh update` always backs up first; a quickstart compose
  file runs Kamra locally for evaluation ([#241](https://github.com/Kamra-PMS/kamra-pms/pull/241))
* **docs:** a guide for every module, with screenshots and short GIFs
  ([#233](https://github.com/Kamra-PMS/kamra-pms/pull/233))

### Performance

* **F&B:** sending an order is one request instead of four, tickets reach the
  kitchen display at once instead of after up to 15 seconds, and Settings →
  F&B has a speed check that tells you whether the server is the slow part
  ([#227](https://github.com/Kamra-PMS/kamra-pms/pull/227))

### Bug Fixes

* **security:** Property Settings are limited to the user's own properties
  ([#232](https://github.com/Kamra-PMS/kamra-pms/pull/232))
* **front desk:** no check-in into an occupied room; quotes show the
  cancellation terms; departure balances and labels are correct
  ([#234](https://github.com/Kamra-PMS/kamra-pms/pull/234))
* **housekeeping:** inspections, assigning rooms, the Ready state, stay
  instructions and SLA counts all work as documented
  ([#235](https://github.com/Kamra-PMS/kamra-pms/pull/235))
* **billing:** End of Day and cashier screens no longer race each other; the
  ledger check compares ledgers with folios; new Voids & Allowances report
  ([#236](https://github.com/Kamra-PMS/kamra-pms/pull/236))
* **revenue and booking engine:** `/book` lets guests choose a property;
  negotiated rate plans, reopening a closed function, and budget vs actual
  work; unposted nights are counted stay by stay
  ([#237](https://github.com/Kamra-PMS/kamra-pms/pull/237))
* **POS:** the till reopens on the outlet it used last, and a duplicate
  printer name gives a clear message


## [2.6.16](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.15...v2.6.16) (2026-10-19)


### Features

* **booking:** pet charge — a property can allow pets and charge per pet,
  per stay or per night (Settings → Finance → Fees & levies). Guests and the
  desk enter a pets count; the quote shows the charge as its own line, and
  it posts to the guest folio once at check-in. Bookings with pets are
  refused at a property that doesn't allow them ([#222](https://github.com/Kamra-PMS/kamra-pms/pull/222))

### Bug Fixes

* **pricing:** guests above a room's capacity are billed as their own
  "Extra Guests" line on the quote and folio, instead of being folded into
  the room rate ([#221](https://github.com/Kamra-PMS/kamra-pms/pull/221))


## [2.6.15](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.14...v2.6.15) (2026-10-16)


### Features

* **night audit:** End of Day — an Opera-style step-by-step screen in the
  Finance menu (also linked from Front Desk; search "night audit", "end of
  day" or "EOD"). It checks open tills, unsettled restaurant bills, pending
  departures and arrivals, rate variances, outlet bills posted to rooms, high
  balances, credit limits and room status before the date rolls; blockers need
  a fix or a reason; every audit saves a printable report pack (manager's
  flash, journal by cashier and transaction code, trial balance, cashier
  summary, guest and city ledgers, occupancy and revenue, rate variance)
  ([#217](https://github.com/Kamra-PMS/kamra-pms/pull/217))
* **roles:** a Night Auditor role for the overnight shift ([#217](https://github.com/Kamra-PMS/kamra-pms/pull/217))
* **finance:** a per-property default for what a credit company pays when it
  has no billing rules — room and F&B by default, liquor and personal extras
  to the guest ([#216](https://github.com/Kamra-PMS/kamra-pms/pull/216))

### Bug Fixes

* **check-out:** a corporate guest's own charges (liquor, extras) are no
  longer moved to the company's account; only the company or group folio goes
  to the city ledger ([#215](https://github.com/Kamra-PMS/kamra-pms/pull/215))
* **POS:** a bill can only close when it is paid, posted to a checked-in
  guest's room, or approved as complimentary; the room picker lists only
  occupied rooms with guest names; dine-in bills can be charged to a room
  ([#215](https://github.com/Kamra-PMS/kamra-pms/pull/215), [#216](https://github.com/Kamra-PMS/kamra-pms/pull/216))
* **folio:** a folio can't be closed while money is owed ([#215](https://github.com/Kamra-PMS/kamra-pms/pull/215))
* **ledger:** advance deposits move to the guest ledger at check-in, so each
  stay balances to zero; a patch fixes existing stays ([#215](https://github.com/Kamra-PMS/kamra-pms/pull/215))


## [2.6.14](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.13...v2.6.14) (2026-10-15)


### Features

* **front desk:** Request to Book inbox on Today, with Accept (assigns a room,
  re-checks availability) and Decline (reason required, guest notified where
  messaging is set up) ([#207](https://github.com/Kamra-PMS/kamra-pms/pull/207))
* **front desk:** per-property no-show policy under Settings → Front desk →
  Night audit & no-shows: when to mark no-shows, protect late arrivals, waive
  the fee for OTA bookings, and an optional release time for non-guaranteed
  arrivals ([#210](https://github.com/Kamra-PMS/kamra-pms/pull/210))
* **revenue:** rate lock — each night's confirmed rate is saved at booking
  and billed exactly; date or room-type changes show the new price and need
  confirmation before saving ([#210](https://github.com/Kamra-PMS/kamra-pms/pull/210))
* **rentals:** security deposits — collect, waive, withhold part for damage,
  and refund the rest, all through the cashier till and ledger ([#206](https://github.com/Kamra-PMS/kamra-pms/pull/206))
* **booking:** day-use (hourly) bookings from the booking screen ([#206](https://github.com/Kamra-PMS/kamra-pms/pull/206))
* **f&b:** printable QR codes for restaurant tables and rooms ([#206](https://github.com/Kamra-PMS/kamra-pms/pull/206))
* **finance:** record a company's payment against its city-ledger balance,
  oldest bills first or picked by folio ([#209](https://github.com/Kamra-PMS/kamra-pms/pull/209))
* **inventory:** booking a whole villa takes its rooms off sale and vice
  versa; unused group-block rooms are held until the cutoff, then released
  automatically ([#207](https://github.com/Kamra-PMS/kamra-pms/pull/207))

### Bug Fixes

* **ledger:** room nights, meal plans, levies, fees, add-ons and POS room
  charges now reach the ledger, and company payments clear AR; patches
  backfill past entries ([#209](https://github.com/Kamra-PMS/kamra-pms/pull/209))
* **night audit:** room nights bill the rate-plan price; no-show fees are
  dated to the day being closed; expired holds release their rooms ([#202](https://github.com/Kamra-PMS/kamra-pms/pull/202))
* **front desk:** the booking page shows the advance due now; blacklisted
  guests are flagged, with a logged Hotel Admin override and a blacklist
  control on the guest profile; the reservation panel refreshes after a
  gateway payment; meal plan names, the GRC link, AI provider settings and
  the app list are fixed ([#205](https://github.com/Kamra-PMS/kamra-pms/pull/205))
* **demo & setup:** seeded records get their defaults, wizard rooms get a
  floor, rentals are seeded as rentals, and past-dated seed bookings no longer
  crash the reset ([#204](https://github.com/Kamra-PMS/kamra-pms/pull/204))
* **performance:** the first page load downloads about a third less
  JavaScript; React and the router are cached across releases ([#208](https://github.com/Kamra-PMS/kamra-pms/pull/208))


## [2.6.13](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.12...v2.6.13) (2026-10-15)


### Features

* **settings:** a settings hub with per-module pages and a Staff & access
  page ([#175](https://github.com/Kamra-PMS/kamra-pms/pull/175))
* **pricing:** tiered cancellation bands, peak-date rules (minimum stay,
  non-refundable) and whole-place occupancy ([930e1cd](https://github.com/Kamra-PMS/kamra-pms/commit/930e1cd5c086221da26254008c5e1ca9a5b75137))
* **pos:** sending an order auto-accepts and prints the KOT ([3565805](https://github.com/Kamra-PMS/kamra-pms/commit/3565805d7af3ffc8c28393e5666485040e7b8ca3))
* **ui:** every dropdown gets a padded chevron instead of the flush native
  arrow ([9297665](https://github.com/Kamra-PMS/kamra-pms/commit/929766581dc03856157e142195aec50cf91d6fa9))


### Bug Fixes

* **night audit:** the audit only closes the property's current business
  date and refuses a date ahead of the calendar, and the 03:00 scheduled run
  no longer closes a day that has only just started. Repeated clicks had
  pushed a property's business date days ahead and posted a no-show charge
  for a day that hadn't happened ([#184](https://github.com/Kamra-PMS/kamra-pms/pull/184), [#197](https://github.com/Kamra-PMS/kamra-pms/pull/197))
* **front desk:** a no-show or cancelled booking shows what its folio says is
  owed (the policy fee), not the original booking total. Today and the
  reservation panel agree on the amount due, and a refund owed on a cancelled
  advance is shown ([#184](https://github.com/Kamra-PMS/kamra-pms/pull/184), [#197](https://github.com/Kamra-PMS/kamra-pms/pull/197))
* **housekeeping:** staff stay signed in on the `/hk` phone app after posting
  a charge or delivering laundry, and guest links (ID upload, laundry, `/book`,
  QR order) no longer disturb a signed-in staff session ([#189](https://github.com/Kamra-PMS/kamra-pms/pull/189), [#197](https://github.com/Kamra-PMS/kamra-pms/pull/197))
* **ledger:** a city-ledger transfer credits the guest ledger as well as
  debiting AR, so the trial balance stays even. A patch backfills earlier
  transfers ([#190](https://github.com/Kamra-PMS/kamra-pms/pull/190), [#197](https://github.com/Kamra-PMS/kamra-pms/pull/197))
* **rentals:** a whole-villa booking checks in as one unit. A villa type with
  its own units checks in to one unit, and Out of Order rooms keep their status
  at check-out ([#191](https://github.com/Kamra-PMS/kamra-pms/pull/191), [#197](https://github.com/Kamra-PMS/kamra-pms/pull/197))
* **kamra agent:** booking tools accept room type, meal plan and rate plan
  names or codes and refuse unknown ones with the valid options. A retried
  booking returns the first one instead of booking twice, while a changed
  meal plan or party size, or a second room from a group block, books
  normally. A reused idempotency key for a different booking is refused, and
  Chat and MCP actions reach the AI activity log ([#193](https://github.com/Kamra-PMS/kamra-pms/pull/193), [#196](https://github.com/Kamra-PMS/kamra-pms/pull/196))
* **mcp:** an unauthenticated MCP client is pointed at the protected-resource
  metadata path the server actually serves ([#198](https://github.com/Kamra-PMS/kamra-pms/pull/198))
* **demo:** a demo reset keeps the agent service user, so website bookings
  keep working afterwards ([#188](https://github.com/Kamra-PMS/kamra-pms/pull/188))
* **channel manager:** unassigned stays count against OTA inventory, and a
  refused OTA sale is kept as a requested booking, then cancelled cleanly ([#181](https://github.com/Kamra-PMS/kamra-pms/pull/181), [e9c1fbe](https://github.com/Kamra-PMS/kamra-pms/commit/e9c1fbe8a1a70331b998260409338845eb7db63d))
* **booking:** the party is capped at what the room can sleep, with the room
  type locked before the capacity check ([#180](https://github.com/Kamra-PMS/kamra-pms/pull/180))
* **security:** strict property scope applies to Frappe reads and fails
  closed ([bbadf36](https://github.com/Kamra-PMS/kamra-pms/commit/bbadf36f0cdb3fe24ce5a6ccaf52ee037ea4fbfd), [c13c60b](https://github.com/Kamra-PMS/kamra-pms/commit/c13c60b428373816e16095c03b1b6559a5306789))
* **cashier:** the supervisor role is honoured when the property PIN is
  off ([#182](https://github.com/Kamra-PMS/kamra-pms/pull/182))
* **verify:** Kamra Verify stays hidden until its hub service is live ([21b9be2](https://github.com/Kamra-PMS/kamra-pms/commit/21b9be2976e11ab1a1777277b939f104e922b9b2))

## [2.6.12](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.11...v2.6.12) (2026-10-12)


### Features

* **pricing:** per-head small-group rates and day-scoped guardrails ([#162](https://github.com/Kamra-PMS/kamra-pms/pull/162)) ([a9b5676](https://github.com/Kamra-PMS/kamra-pms/commit/a9b5676)). A whole-place let can charge a small midweek party per head instead of the full house rate, and a rate guardrail can hold a firmer floor at the weekend than midweek.
* in-app update banner when a newer GitHub release is out ([#157](https://github.com/Kamra-PMS/kamra-pms/pull/157)) ([4f7c1b0](https://github.com/Kamra-PMS/kamra-pms/commit/4f7c1b0)). Admins only, with "Remind me later" and dismiss; it never upgrades anything by itself.


### Bug Fixes

* **billing:** ask for a reason when voiding a charge ([#161](https://github.com/Kamra-PMS/kamra-pms/issues/161)) ([edb80eb](https://github.com/Kamra-PMS/kamra-pms/commit/edb80eb9b2281bdbaad238e7e79ad98f130b19f5)). The bill screen's Void button failed every time because the API requires a reason the screen never sent.


### Documentation

* **readme:** countries, how it's built and contributing ([#158](https://github.com/Kamra-PMS/kamra-pms/pull/158))


### Credits

* [@Kruthikagowda12](https://github.com/Kruthikagowda12): small-group pricing and day-scoped guardrails ([#162](https://github.com/Kamra-PMS/kamra-pms/pull/162))
* [@ShaikhAmerPasha](https://github.com/ShaikhAmerPasha): reported and fixed the Void button ([#160](https://github.com/Kamra-PMS/kamra-pms/issues/160), [#161](https://github.com/Kamra-PMS/kamra-pms/pull/161))

## [2.6.11](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.10...v2.6.11) (2026-10-12)


### Bug Fixes

* **marketplace:** pass the frappe/marketplace registry checks ([3175600](https://github.com/Kamra-PMS/kamra-pms/commit/3175600c1fc83444cf01c5c793742b82798806f9))
* **marketplace:** pass the frappe/marketplace registry checks ([5bd422c](https://github.com/Kamra-PMS/kamra-pms/commit/5bd422c475624c6bd808aa33eb78d73ed9f2bddc))

## [2.6.10](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.9...v2.6.10) (2026-10-11)


### Documentation

* **readme:** bring What's new, features and credits up to 2.6.9 ([#153](https://github.com/Kamra-PMS/kamra-pms/issues/153)) ([27aa6fe](https://github.com/Kamra-PMS/kamra-pms/commit/27aa6fef7776867644f370dd81d50fd1ad2b023d))

### Credits

* README contributors list now credits [@ShaikhAmerPasha](https://github.com/ShaikhAmerPasha) for the voucher redemption fix ([#143](https://github.com/Kamra-PMS/kamra-pms/pull/143)) and charge validation ([#147](https://github.com/Kamra-PMS/kamra-pms/pull/147)), both shipped in 2.6.9.

## [2.6.9](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.8...v2.6.9) (2026-10-11)


### Features

* **localization:** move India-only integrations behind the India pack ([#144](https://github.com/Kamra-PMS/kamra-pms/pull/144)), closes [#126](https://github.com/Kamra-PMS/kamra-pms/issues/126) ([0b289e7](https://github.com/Kamra-PMS/kamra-pms/commit/0b289e7bc0042a9834fba11119e4eab9f89660fa))
* **privacy:** message retention, children on the register, notice in Indian languages ([#145](https://github.com/Kamra-PMS/kamra-pms/pull/145)), closes [#90](https://github.com/Kamra-PMS/kamra-pms/issues/90) [#91](https://github.com/Kamra-PMS/kamra-pms/issues/91) [#92](https://github.com/Kamra-PMS/kamra-pms/issues/92) ([ed2afb7](https://github.com/Kamra-PMS/kamra-pms/commit/ed2afb7b092fff2942e74a9e2c6e475846134a88))
* **privacy:** redact guest contact in AI tool results ([#141](https://github.com/Kamra-PMS/kamra-pms/pull/141)), closes [#88](https://github.com/Kamra-PMS/kamra-pms/issues/88) ([e38a96f](https://github.com/Kamra-PMS/kamra-pms/commit/e38a96fb221f56b6be416dd978f6308f32e06ea0))


### Bug Fixes

* **pricing:** keep voucher on saved bookings when it expires or hits its limit ([#143](https://github.com/Kamra-PMS/kamra-pms/pull/143)) ([18e23ca](https://github.com/Kamra-PMS/kamra-pms/commit/18e23caa1c86b90a534f0a1f726a183f219d58f8)), closes [#142](https://github.com/Kamra-PMS/kamra-pms/issues/142) — thanks [@ShaikhAmerPasha](https://github.com/ShaikhAmerPasha)
* **folio:** reject zero or minus charge amounts and tax rates outside the country's list ([#147](https://github.com/Kamra-PMS/kamra-pms/pull/147)) ([7b0e8c6](https://github.com/Kamra-PMS/kamra-pms/commit/7b0e8c6c9c573f5dee4e385f449533bb67141abc)), closes [#146](https://github.com/Kamra-PMS/kamra-pms/issues/146) — thanks [@ShaikhAmerPasha](https://github.com/ShaikhAmerPasha)

## [2.6.8](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.7...v2.6.8) (2026-10-05)


### Bug Fixes

* **security:** scope Guest on Frappe REST/Desk and close upsert takeover ([GHSA-hw2r-w68w-6qp5](https://github.com/Kamra-PMS/kamra-pms/security/advisories/GHSA-hw2r-w68w-6qp5)) ([416f794](https://github.com/Kamra-PMS/kamra-pms/commit/416f79494c9ae0a09e657388cd932a05a724d28f))

## [2.6.7](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.6...v2.6.7) (2026-10-02)


### Bug Fixes

* checkout guard reads credit from Corporate Account ([6480334](https://github.com/Kamra-PMS/kamra-pms/commit/64803349202f57ce77de9bb8c479118e629776eb))
* **patch:** don't grant ERPNext/HR roles on Corporate Account when moving perms ([ccc0671](https://github.com/Kamra-PMS/kamra-pms/commit/ccc0671e55afc1150bfc258238f6ef02e63a7f7b))
* refuse checkout until every folio is settled ([#132](https://github.com/Kamra-PMS/kamra-pms/issues/132)) ([052197d](https://github.com/Kamra-PMS/kamra-pms/commit/052197d0cb5939f07330d37387d275e2237fd7a6))
* refuse checkout until every folio is settled ([#132](https://github.com/Kamra-PMS/kamra-pms/issues/132)) ([de77f9a](https://github.com/Kamra-PMS/kamra-pms/commit/de77f9a711f7174af46220eecda0f1e973a0d2b0))
* rename Kamra Company DocType to Corporate Account so ERPNext Company works ([c7c1ab5](https://github.com/Kamra-PMS/kamra-pms/commit/c7c1ab56d990c8971d6e091ab39dcbfef3d2041e))
* rename Kamra Company DocType to Corporate Account so ERPNext Company works ([2f56f8c](https://github.com/Kamra-PMS/kamra-pms/commit/2f56f8c4300a26fefd2b4cb5d3c99dba4fc7a1fa)), closes [#131](https://github.com/Kamra-PMS/kamra-pms/issues/131)
* rename kitchen ledger to Ingredient Ledger Entry so ERPNext stock works ([#131](https://github.com/Kamra-PMS/kamra-pms/issues/131)) ([2f14897](https://github.com/Kamra-PMS/kamra-pms/commit/2f1489722c93f1e9afb7e1ce3cb2704c29e1c3c9))
* rename kitchen ledger to Ingredient Ledger Entry so ERPNext stock works ([#131](https://github.com/Kamra-PMS/kamra-pms/issues/131)) ([ff166c6](https://github.com/Kamra-PMS/kamra-pms/commit/ff166c6f66e4ac09b29765b99586bd44e740c49e))

## [2.6.6](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.5...v2.6.6) (2026-09-29)


### Features

* **deposits:** take a deposit on a booking before arrival ([427879a](https://github.com/Kamra-PMS/kamra-pms/commit/427879a9a6fe81b3be57fbe7e823db6724aa84b0))
* **deposits:** take a deposit on a booking before arrival ([feecc49](https://github.com/Kamra-PMS/kamra-pms/commit/feecc498dc719045c6f3cfa751d3a61808701fb4))
* **front-desk:** change room from the reservation and the GRC; GRC redesign ([261b96c](https://github.com/Kamra-PMS/kamra-pms/commit/261b96cc5eae0bf131a9d820cf68c5b503361bc3))
* **front-desk:** change room from the reservation and the GRC; GRC redesign ([944df2b](https://github.com/Kamra-PMS/kamra-pms/commit/944df2bdf79c4a0007ae7ca8e899a446f5715dbe))


### Bug Fixes

* **grc:** drop duplicated status key (semgrep same-key-assigned-twice) ([9195f02](https://github.com/Kamra-PMS/kamra-pms/commit/9195f02ab7a9d8f34b45801ee1c9b5dd8382526d))
* **security:** resolve all CodeQL security and code-quality findings ([bc99fd3](https://github.com/Kamra-PMS/kamra-pms/commit/bc99fd36f1a533019387a7adc83e381e64879b87))
* **security:** resolve all CodeQL security and code-quality findings (30 → 0) ([5b163ce](https://github.com/Kamra-PMS/kamra-pms/commit/5b163cee05154f64c5ae817122f3529906874df9))
* **ui:** hide Walk-in / New booking for roles that can't book ([#122](https://github.com/Kamra-PMS/kamra-pms/issues/122)) ([6d47fa9](https://github.com/Kamra-PMS/kamra-pms/commit/6d47fa9e7949e060b432d4cbd9bb2f1a5535d86b)), closes [#120](https://github.com/Kamra-PMS/kamra-pms/issues/120)

## [2.6.5](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.4...v2.6.5) (2026-09-28)


### Security

* **authz:** property-restricted staff can no longer read or change another
  property's reservations, guest registration cards, folios or other records.
  `require_roles` now enforces property scope on every record argument,
  calls that omit `property` are limited to the user's own properties, and
  chain-wide guest profiles show a restricted user only the guests and stays
  of their properties
  ([GHSA-6cr2-jm8f-6jrx](https://github.com/Kamra-PMS/kamra-pms/security/advisories/GHSA-6cr2-jm8f-6jrx)).
  Reported by **@archnexus707**, and independently by **kta1kri**.
* **webhooks:** inbound payment, channel-manager, AioSell, voice/messaging and
  WhatsApp webhooks now refuse calls when no secret or credential is
  configured (they used to skip verification), compare secrets in constant
  time, verify Razorpay signatures in test mode too, and check Meta's
  `X-Hub-Signature-256` (new **Meta App Secret** field on WhatsApp
  connections)
  ([GHSA-5hcx-h257-qr5j](https://github.com/Kamra-PMS/kamra-pms/security/advisories/GHSA-5hcx-h257-qr5j)).
  Reported by **kta1kri**.


### Features

* **front-desk:** one-screen walk-in — book, ID, room, payment, check-in ([d450af3](https://github.com/Kamra-PMS/kamra-pms/commit/d450af3083b5eb949ddfd2465e59d94719c79857)), closes [#97](https://github.com/Kamra-PMS/kamra-pms/issues/97)
* **localization:** country packs set ID types, payment modes and setup defaults ([5375447](https://github.com/Kamra-PMS/kamra-pms/commit/5375447f88559b54c7da9af84c292ebc9867dfa4)), closes [#97](https://github.com/Kamra-PMS/kamra-pms/issues/97)
* one-screen walk-in + country-aware front desk (IDs, payments, setup) ([3dfffa7](https://github.com/Kamra-PMS/kamra-pms/commit/3dfffa74190e35724720ca960f157a29dce6e616))
* **saudi:** ZATCA e-invoicing (Phase 1), room levy, Arabic guest check-in ([550290c](https://github.com/Kamra-PMS/kamra-pms/commit/550290c73a82132008641d9ac02e31ee3b145e29))
* **saudi:** ZATCA e-invoicing, room levy, Arabic guest check-in ([80693b7](https://github.com/Kamra-PMS/kamra-pms/commit/80693b72dd9e67f29fbd977f8daa71422d604363))


### Bug Fixes

* **deploy:** build Kamra image locally instead of pulling GHCR ([0449b56](https://github.com/Kamra-PMS/kamra-pms/commit/0449b56c6fa4749ebe721c3d43f3262d785d5eab))
* **deploy:** detect existing site by site_config.json, not any entry in sites/ ([4ed89ae](https://github.com/Kamra-PMS/kamra-pms/commit/4ed89aec31d634e1708190f80c78bfd76124633a))
* **deploy:** make GHCR kamra image anonymously pullable ([1862c63](https://github.com/Kamra-PMS/kamra-pms/commit/1862c63b829a5db9c5cb2c957512f709984c41ef))
* **deploy:** resolve installer path before cd so update keeps the same script ([77790cf](https://github.com/Kamra-PMS/kamra-pms/commit/77790cf8985e1fad99b5b6bbfc31416010ca5ac9))
* **deploy:** self-host builds locally; keep GHCR private ([d6e9acc](https://github.com/Kamra-PMS/kamra-pms/commit/d6e9acc124188246fd60ad4222293b80aaa44cf7))
* **deploy:** self-host local build — working updates, safe re-runs, install-method docs ([fd0c4f9](https://github.com/Kamra-PMS/kamra-pms/commit/fd0c4f91f81d6027f2c440a829fbfc324ee61bdf))
* **deploy:** working updates, safe re-runs and install-method docs for local-build self-host ([5c1008e](https://github.com/Kamra-PMS/kamra-pms/commit/5c1008ecfe5ebbfc295f41aafe60e38ec2d30995))
* **housekeeping:** role-checked room status + supervisor Room Board ([6b489f2](https://github.com/Kamra-PMS/kamra-pms/commit/6b489f2caf88bab192bdcb623bdf2a859cd358e5))
* **housekeeping:** role-checked room status + supervisor Room Board ([5335cf2](https://github.com/Kamra-PMS/kamra-pms/commit/5335cf2e2d21db78dc5e7fc8a30ba48e83cd1896)), closes [#99](https://github.com/Kamra-PMS/kamra-pms/issues/99)
* **invoice:** pack-worded footer, Arabic title spacing, no India defaults ([4056584](https://github.com/Kamra-PMS/kamra-pms/commit/4056584adb7d37028a26ea9b02aeac2b9f9786f3))
* **phone:** default dial code for Yemen + Arab world; keep foreign guests' codes ([a90ebff](https://github.com/Kamra-PMS/kamra-pms/commit/a90ebff6bc840dd0ce10beb60231405011ed7d57))
* **phone:** default guest dial code for Yemen and the rest of the Arab world; keep foreign guests' codes ([21e3508](https://github.com/Kamra-PMS/kamra-pms/commit/21e3508c2821661dae5de6614116a47e6815c05f)), closes [#98](https://github.com/Kamra-PMS/kamra-pms/issues/98)
* **phone:** neutral placeholder outside India ([5a124bb](https://github.com/Kamra-PMS/kamra-pms/commit/5a124bb11c40e6802d0671ba9135b16493ee8a2f))
* **security:** enforce property scope and fail closed on webhooks ([371aadd](https://github.com/Kamra-PMS/kamra-pms/commit/371aaddf5049bd4b6abc11ccbf81d3df1e654181))
* **security:** enforce property scope and fail closed on webhooks ([d987fc7](https://github.com/Kamra-PMS/kamra-pms/commit/d987fc74ab2713a0434fbd74d6efae86e0bfa10c))

## [2.6.4](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.3...v2.6.4) (2026-09-26)


### Features

* **booking:** show guest, room, and stay summary on the confirmation screen after book or waitlist ([#83](https://github.com/Kamra-PMS/kamra-pms/pull/83)) — thanks [@faresalslahi-collab](https://github.com/faresalslahi-collab)
* **privacy:** DPDP by design - complete erasure, access export, retention, notices ([#86](https://github.com/Kamra-PMS/kamra-pms/issues/86)) ([48ec068](https://github.com/Kamra-PMS/kamra-pms/commit/48ec0685d65bc5a0dafd714ab5c11451dc67b6df))
* **privacy:** Hosting Enquiry retention and System Manager-only access ([#94](https://github.com/Kamra-PMS/kamra-pms/pull/94))

## [2.6.3](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.2...v2.6.3) (2026-09-17)


### Bug Fixes

* **pricing:** scope seasons to the room type they name season_adjust … ([418ed1a](https://github.com/Kamra-PMS/kamra-pms/commit/418ed1a70eef4d4625cf48eec8539925b4f01e3b))
* **pricing:** scope seasons to the room type they name season_adjust ignored the Season's room_type, so one weekend season priced every room type. Filter on room_type with most-specific-wins, thread it through the callers, and save room_type in set_room_rate. Adds an eval that fails without the fix ([eb1e532](https://github.com/Kamra-PMS/kamra-pms/commit/eb1e532ae1e0efb7fbdfcadae94b2f6a1a208d4f))

## [2.6.2](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.2...v2.6.2) (2026-09-14)


### Features

* activity log rows expand to the full story on click ([c91fb09](https://github.com/Kamra-PMS/kamra-pms/commit/c91fb0977be9153a6f78a6088b6bc12f82f7dfa3))
* **admin:** System Health screen and Property time zone setting ([5e17a5e](https://github.com/Kamra-PMS/kamra-pms/commit/5e17a5ed229e39bf5ad2ce63e689383b8c26505f))
* Arabic RTL / LTR direction setting ([cb4f923](https://github.com/Kamra-PMS/kamra-pms/commit/cb4f923c2606dea50f38bcd8884d9dfaaf04c37e))
* **banquet:** floor plans, hall deals, pre-costing and a stepped flow ([94b2a11](https://github.com/Kamra-PMS/kamra-pms/commit/94b2a1122d46f9b359d8756c7d31a4e08dfa6e35))
* **banquet:** function management from enquiry to close-out ([21a8642](https://github.com/Kamra-PMS/kamra-pms/commit/21a8642aeccadbe212d1745c084a790ac09246ac))
* **banquet:** Phase 1 enterprise ops — send quote, guest response, dept checklists ([7e966d8](https://github.com/Kamra-PMS/kamra-pms/commit/7e966d8ead027cbb7081f9bfa0c2fa753b13c1c5))
* **banquet:** proper document templates - logo, numbers, GST compliance ([385e8c8](https://github.com/Kamra-PMS/kamra-pms/commit/385e8c866fe4d22edf31788de883cbe44acad429))
* Booking Engine app - hotel profile, photos, policies, FAQ, SEO ([74cdb00](https://github.com/Kamra-PMS/kamra-pms/commit/74cdb00e2c4bb93cd80397837c4dd325034ace83))
* booking-engine payment config (advance/deposit) + promo codes on /book ([1b90e12](https://github.com/Kamra-PMS/kamra-pms/commit/1b90e12746bb9b4bebb3eb4ce6d0941156f3624f))
* booking-page accent is now a hex colour picker, not fixed palettes ([e056791](https://github.com/Kamra-PMS/kamra-pms/commit/e05679121dd331c4e848920d06bdba2c62bc6109))
* **booking:** Airbnb-style property catalog, villa page, and listing detail ([2f79a2b](https://github.com/Kamra-PMS/kamra-pms/commit/2f79a2bc17f7ce559241daa1120024973e3c4b08))
* **booking:** Instant path with holds, locks, and idempotency ([0c55aa2](https://github.com/Kamra-PMS/kamra-pms/commit/0c55aa28d7638a0ddc067b44e5ec22201a2a7fd7))
* **booking:** per-villa location on Room Type for multi-site portfolios ([18f57fa](https://github.com/Kamra-PMS/kamra-pms/commit/18f57fa75179abfe4fe94df40138397b57b6c046))
* **booking:** public /stay listing and site slugs for STR catalogs ([f99c5b8](https://github.com/Kamra-PMS/kamra-pms/commit/f99c5b8d8abe0af9085b29bd443da1b262ea860c))
* capture arrival, transport and routed instructions at booking ([fc6849e](https://github.com/Kamra-PMS/kamra-pms/commit/fc6849e67a23a38bb2a4dd395033e6e17ce1c509))
* central reservation system - search & book across the chain, with access guard ([153830a](https://github.com/Kamra-PMS/kamra-pms/commit/153830ab8a8680e356146cb03ab0e4d49a9ea50b))
* channel manager seam - Channex live, STAAH and AioSell adapters ready ([a768e3c](https://github.com/Kamra-PMS/kamra-pms/commit/a768e3c40c094d3c3abe324ff51c45c49e8373be))
* **channel-manager:** Implement AioSell adapter with updated API int… ([c6d259b](https://github.com/Kamra-PMS/kamra-pms/commit/c6d259bfcc1412b86e2273759c344f14e8f6f362))
* **channel-manager:** Implement AioSell adapter with updated API integration ([8b0dbee](https://github.com/Kamra-PMS/kamra-pms/commit/8b0dbeebc6846e26806676ab62e44380d5468fc1))
* check-in becomes a flow - registration readiness, then a room ([b1a9608](https://github.com/Kamra-PMS/kamra-pms/commit/b1a960861abed795504dd57d1b6fa73d7072239b))
* **cloud:** per-property modules and one-command tenant provisioning ([ce6f8a2](https://github.com/Kamra-PMS/kamra-pms/commit/ce6f8a225257c57746285270d2b91cf8148ca6a2))
* command palette reaches every allowed page, searches invoices, keyboard-driven ([538488c](https://github.com/Kamra-PMS/kamra-pms/commit/538488cc929dedc11a47d5a7d35ea028e91836c5))
* connect Claude to the hotel over hosted MCP ([235a0b4](https://github.com/Kamra-PMS/kamra-pms/commit/235a0b4cc4ea621841cc0acfbc61d650ddbd0832))
* currency and number locale follow the property's country pack ([72cb83c](https://github.com/Kamra-PMS/kamra-pms/commit/72cb83c4c65baef06b454bb33730fbf796a258e9))
* **demo:** add guarded nightly reset for public playground ([47acca7](https://github.com/Kamra-PMS/kamra-pms/commit/47acca7156b7193574526995a3d766a24cc741e0))
* enhance phone input handling and validation in BookingDialog; a… ([57bd074](https://github.com/Kamra-PMS/kamra-pms/commit/57bd0743b40b0f0eb51b2037440d1ffdf8f57028))
* enhance phone input handling and validation in BookingDialog; add country support for phone numbers ([90e6bb4](https://github.com/Kamra-PMS/kamra-pms/commit/90e6bb49f8ee91497765fa633e934c2fd8cbc972))
* enhance property management and booking flow ([6f877e7](https://github.com/Kamra-PMS/kamra-pms/commit/6f877e780fad3bdf16a7dfbd70712c7a53350c40))
* Enhance property management and booking flow ([7138cb3](https://github.com/Kamra-PMS/kamra-pms/commit/7138cb37783f5061ca073595707c6c4fc44d2f18))
* **eval_harness:** add missing demo users for role-gate checks in setup ([25d7fca](https://github.com/Kamra-PMS/kamra-pms/commit/25d7fca9eca70384491843e119643db00aedb715))
* expand MCP tools with module gates and WordPress-easy self-host ([d586740](https://github.com/Kamra-PMS/kamra-pms/commit/d586740240ceca1cd1e476bf2271e3aff258c6b2))
* **finance:** add Opera-style cashier till and guest ledger ([da4bf6c](https://github.com/Kamra-PMS/kamra-pms/commit/da4bf6ce945660c54b6b57c3b4b62ad81ac34a84))
* folio audit integrity - mandatory void reason, allowance logging, report ([4e8477d](https://github.com/Kamra-PMS/kamra-pms/commit/4e8477d83dd7a66cb139a9ab81793b0c52905fea))
* front-desk persona journey suite; fix untaxed F&B posting it caught ([bfedb23](https://github.com/Kamra-PMS/kamra-pms/commit/bfedb2353ae4454ec94289b49e6113d9c812d7e4))
* **front-desk:** editable guest nationality on folio, GRC, and profile ([#60](https://github.com/Kamra-PMS/kamra-pms/issues/60)) ([4013778](https://github.com/Kamra-PMS/kamra-pms/commit/401377811554572cb6a5edd72db1273bee2908f6)), closes [#59](https://github.com/Kamra-PMS/kamra-pms/issues/59)
* generated REST API reference + Postman collection; website moves to its own repo ([26790e2](https://github.com/Kamra-PMS/kamra-pms/commit/26790e24796d3b2aa5d28e3f8784246c985afeb6))
* generic pack resolves the currency symbol from the Currency master ([abad702](https://github.com/Kamra-PMS/kamra-pms/commit/abad702871c604b7dc830c180d8240e1529a1cdc))
* **grc:** document uploads, actual stay times, and a real stay ledger ([8f6483b](https://github.com/Kamra-PMS/kamra-pms/commit/8f6483b02325df0131418a2f5275ae124342f5de))
* guests add experiences (safari, spa, dinner) as booking add-ons; seed showcase data ([d4da0ee](https://github.com/Kamra-PMS/kamra-pms/commit/d4da0ee2549eea2481a94d8e11b57673b98e3e5e))
* HK proof media, room swap/upgrade, video upload, POS/Kitchen me… ([6d4d319](https://github.com/Kamra-PMS/kamra-pms/commit/6d4d31975f9c5e73835df6169d7ca02a3e3f9d77))
* HK proof media, room swap/upgrade, video upload, POS/Kitchen menu, agent actions ([ff6df42](https://github.com/Kamra-PMS/kamra-pms/commit/ff6df42bcda706949d1aa71367d4a155d86d7f8c))
* **hk:** housekeeping posts minibar/laundry from the floor ([c0dbd50](https://github.com/Kamra-PMS/kamra-pms/commit/c0dbd50da18a532285ac89ac165f67a8dfa6a907))
* **hk:** Lost & Found gets Found/Missing/Damaged kinds + floor-staff logging ([9a8ca02](https://github.com/Kamra-PMS/kamra-pms/commit/9a8ca02f01858ac0c6efb7c9a6e34aaab2e2df44))
* **hk:** task assignment + self-claim + accept/reject; guest context on floor app ([0f520bc](https://github.com/Kamra-PMS/kamra-pms/commit/0f520bcd28b84bcc751670b982e6a01926aa64dd))
* **hk:** task SLA, multi-level escalation and completion alerts ([0d37ca9](https://github.com/Kamra-PMS/kamra-pms/commit/0d37ca976f845bcd2ea89f06a6cbec68814f2b76))
* **i18n:** finish staff Arabic coverage for POS, laundry, kitchen and folios ([a15f11a](https://github.com/Kamra-PMS/kamra-pms/commit/a15f11a4007277dd5b283e724445e4a4945e1b4b))
* **i18n:** translate Banquet and Tape Chart chrome ([3f98c2d](https://github.com/Kamra-PMS/kamra-pms/commit/3f98c2d3176e29a018f52ff59f26ff6960dff150))
* **i18n:** translate ResourceScreen and add extract/import scripts ([5d9c2b2](https://github.com/Kamra-PMS/kamra-pms/commit/5d9c2b29a3f671d5a1f8f687c1ebb96657e02a16))
* **i18n:** wire staff chrome and key screens through language switcher ([4c156ee](https://github.com/Kamra-PMS/kamra-pms/commit/4c156eeacb824ab332cfc9a71cd191250fae0ee3))
* image uploads with size guidance; booking-page accent themes ([b3cfc7c](https://github.com/Kamra-PMS/kamra-pms/commit/b3cfc7c42f45dc95d2a82037c4d2b11ed9235838))
* inventory & recipes, menu bulk import, KDS v2, hardened ID documents ([#6](https://github.com/Kamra-PMS/kamra-pms/issues/6)) ([20affc0](https://github.com/Kamra-PMS/kamra-pms/commit/20affc061698b0204c771bb0a9bf2b62bebe3bff))
* **inventory:** kitchen stock — optional recipes deduct from the outlet when a KOT fires ([2171b5b](https://github.com/Kamra-PMS/kamra-pms/commit/2171b5b806bd056dc6c2e34d115692fc146b98d0))
* kamrapms.com website, hosting enquiries, and full docs site ([24a735a](https://github.com/Kamra-PMS/kamra-pms/commit/24a735adfc08cff3a1c79054d92023a26ed624e3))
* laundry pickup ([10fcb48](https://github.com/Kamra-PMS/kamra-pms/commit/10fcb486c4982b54289304a35580c17e8d312d42))
* **laundry:** export the rate card as CSV, bulk import/update it back ([c82ebdd](https://github.com/Kamra-PMS/kamra-pms/commit/c82ebdda148c7db02fc05d06b00f7f2ded0dfeba))
* **laundry:** guest laundry end to end — rate card, pickup to return, folio billing ([1d9f61b](https://github.com/Kamra-PMS/kamra-pms/commit/1d9f61bc963c2d31091a1327568cf0f1a35e43fb))
* **laundry:** guest self-service pickup, desk console, house & complimentary orders ([#3](https://github.com/Kamra-PMS/kamra-pms/issues/3)) ([b275383](https://github.com/Kamra-PMS/kamra-pms/commit/b2753831be13910c437daee4328627d8edb03658))
* **localization:** Indonesia country pack — PBJT hotel tax, NPWP, Rupiah ([#4](https://github.com/Kamra-PMS/kamra-pms/issues/4)) ([b753579](https://github.com/Kamra-PMS/kamra-pms/commit/b7535793acf77eab8bca090d3bc5bf6188b860ba))
* **migrate:** vendor-aware CSV importers with dry-run preview (eZee / Cloudbeds / generic) ([dbfc459](https://github.com/Kamra-PMS/kamra-pms/commit/dbfc459099f2df8ce0a09dec3b770afbf609feb7))
* occupant ID capture on the GRC; WhatsApp conversations inbox; setup guide ([4db3387](https://github.com/Kamra-PMS/kamra-pms/commit/4db3387ee1cd05381cfe80c2cb35fd0765e45f60))
* one Move panel for folio routing/splitting; party auto-split into rooms ([6317f40](https://github.com/Kamra-PMS/kamra-pms/commit/6317f4090ef44090a4492b2258c524c21ecfd4de))
* Operations SLA report - breach rate, resolve time, overdue queue ([ea87cc1](https://github.com/Kamra-PMS/kamra-pms/commit/ea87cc1ef964c1d7faa48524e385a30a75a80b9f))
* playground reset and hosted Claude MCP ([4be5b92](https://github.com/Kamra-PMS/kamra-pms/commit/4be5b929d930217f45fc2bdf43dfedeb88bf7c40))
* **pos:** area-wise table map, live temp tables, NC (complimentary) bills ([594129a](https://github.com/Kamra-PMS/kamra-pms/commit/594129a75bc7d7212a6b0b43ae113329b60f2703))
* **pos:** concurrent orders (running tabs), menu search, full-screen, per-outlet kitchen ([1a06086](https://github.com/Kamra-PMS/kamra-pms/commit/1a060866828051c72752e8a6b34439342271b3bd))
* **pos:** kitchen display + guest QR ordering ([5501f49](https://github.com/Kamra-PMS/kamra-pms/commit/5501f49b44eb4ff42b530391b00a398c348aab5d))
* **pos:** menu item photos upload directly (or paste a URL) ([07700ce](https://github.com/Kamra-PMS/kamra-pms/commit/07700cecf2868d53de742ab129914ae604d7b97a))
* **pos:** move POS into its own F&B app; add Menu & Outlets management screens ([2f47a5e](https://github.com/Kamra-PMS/kamra-pms/commit/2f47a5ed222ad55737682d2d130944a5509bb225))
* **pos:** restaurant POS - digital menu, captain ordering, KOT, room posting ([a17ad83](https://github.com/Kamra-PMS/kamra-pms/commit/a17ad83da17fc5db36c24dd36e4967f73f0fad82))
* **pos:** shared tables, split bills, temp tables, clearer new-order flow ([211e69e](https://github.com/Kamra-PMS/kamra-pms/commit/211e69e7461d4520dc155138fa46c1089771bc19))
* **pos:** table map, thermal KOT & bill printing, outlet settle, order types, voids ([435855a](https://github.com/Kamra-PMS/kamra-pms/commit/435855a19f46b75eeca68f40de2cb14ebf4ae3ec))
* **pos:** table reservations, cleaning state, self-healing deploys ([b55b33d](https://github.com/Kamra-PMS/kamra-pms/commit/b55b33d78c881c6dac334bafdb7c22438c4749c5))
* **pos:** three-column POS — delivery orders, table seats, recent bills, F-key shortcuts ([15c9dda](https://github.com/Kamra-PMS/kamra-pms/commit/15c9dda0db27ef218847cf5e41f79f6aabc935c1))
* **pos:** traverse running orders - prev/next arrows + scrollable tab strip ([bbb6bfc](https://github.com/Kamra-PMS/kamra-pms/commit/bbb6bfc415eca498163bebc56d4ef7513893869b))
* property + central (portfolio) dashboards by department ([f524d62](https://github.com/Kamra-PMS/kamra-pms/commit/f524d62bafa4a5b322bc001a6854e7b1bd97f946))
* **realtime:** live async updates on tickets, dashboard, activity, groups ([03e1dda](https://github.com/Kamra-PMS/kamra-pms/commit/03e1ddac54ff41e3b6eb06bf7cb7a9e3d5c31311))
* **realtime:** live kitchen display, POS tabs and housekeeping over the socket ([5761336](https://github.com/Kamra-PMS/kamra-pms/commit/576133691bd5dfebe38af9fe98e810ded38d56f2))
* **revenue:** tape-chart position with ETA/ETD, overbooking allowance, hurdle rates, GM briefing ([e81a928](https://github.com/Kamra-PMS/kamra-pms/commit/e81a9280fada5297533392fb9ebc4491a4b94691))
* room blocks - hold rooms out of sale for house use, VIP, maintenance ([e952940](https://github.com/Kamra-PMS/kamra-pms/commit/e952940b693322ef53652415b7e91f7d6bfe39f3))
* **seed:** operations demo data — tickets, shift handovers, live laundry ([7ccc730](https://github.com/Kamra-PMS/kamra-pms/commit/7ccc730e3d604604ad5df1a9cf3919f8b61754a6))
* **seed:** sample content across the demo - profile, today story, revenue tiers ([51059fd](https://github.com/Kamra-PMS/kamra-pms/commit/51059fd8f3319a4918e009312f8870e38ee063ea))
* **setup:** property_kind preset and STR wizard branch ([132e34c](https://github.com/Kamra-PMS/kamra-pms/commit/132e34cbf8e796a402f9b01c4096872f16c7657f))
* shadcn-green console redesign + booking details + folio audit + code-split ([3c8a55a](https://github.com/Kamra-PMS/kamra-pms/commit/3c8a55aa2f29a32ff7b6e266882913e63d05a1b6))
* **siu:** sellable units and availability SSOT for STR ([31e9403](https://github.com/Kamra-PMS/kamra-pms/commit/31e940323104a5cbfb16d63f412e01d3247f7dfd))
* sortable columns on manager flash trend table ([103a422](https://github.com/Kamra-PMS/kamra-pms/commit/103a42280e86ce40ef261883145c31fb7008cda8))
* **str:** quote ledger, deposits, turnover, and access gates ([265e2ae](https://github.com/Kamra-PMS/kamra-pms/commit/265e2ae73acc2bd4cbd8aa1913018a203948eeb0))
* Thailand, Malaysia and UAE country packs; enquiry routing fields ([7a5ce2b](https://github.com/Kamra-PMS/kamra-pms/commit/7a5ce2b3288cbca34ed07429802160463750febb))
* **ui:** capture requests & arrival in the booking dialog ([3084757](https://github.com/Kamra-PMS/kamra-pms/commit/308475776a3645ac8cb0dccf3a4563bb0096a753))
* **ui:** Dashboard on the shared shadcn-green StatCard ([0df81f5](https://github.com/Kamra-PMS/kamra-pms/commit/0df81f513760c3572e2287aead53ba49d4df20ac))
* **ui:** in-house guests as a data table with avatar chips ([e2c6577](https://github.com/Kamra-PMS/kamra-pms/commit/e2c6577b7a32886f36dc9b6b172902df5c21119d))
* **ui:** room board floor tabs, HK/insights panels, centered search ([a5d6ffe](https://github.com/Kamra-PMS/kamra-pms/commit/a5d6ffe13172e136cc0dfad16e31b147795e67a2))
* **ui:** shadcn-green front-desk overview - KPI strip with sparklines ([b79f1f1](https://github.com/Kamra-PMS/kamra-pms/commit/b79f1f1090ae01cadcb0c455d29d20fdcf4c16fd))
* venue calendar is now interactive - add, edit and search from the grid ([5281bbd](https://github.com/Kamra-PMS/kamra-pms/commit/5281bbd9db56c96b65fd09725f377ed500feecaa))
* WhatsApp on your own number - Meta Cloud API, open source ([eaabab2](https://github.com/Kamra-PMS/kamra-pms/commit/eaabab23542ef645482e89222efd0eb0fe97a812))


### Bug Fixes

* **assistant:** GPT-5.6 luna/terra/sol tool calling on chat completions ([84c8bf9](https://github.com/Kamra-PMS/kamra-pms/commit/84c8bf972be3d9128b6789319a925693a0bf7fae)), closes [#23](https://github.com/Kamra-PMS/kamra-pms/issues/23)
* **banquet:** one door to create a function, and a real dish editor ([e3ca25b](https://github.com/Kamra-PMS/kamra-pms/commit/e3ca25b9d6744709f75643e3bf3fc6425e3b2502))
* **booking:** always show country code on public phone numbers ([0016525](https://github.com/Kamra-PMS/kamra-pms/commit/001652536d2ee4c1054d788e4294f9f11ee504d0))
* **booking:** fill /book hero with showcase photo or brand accent ([abb7e3d](https://github.com/Kamra-PMS/kamra-pms/commit/abb7e3d4c7367500b4d35b414951c55ebdfb662b))
* **booking:** null-safe cancellation/no-show fee labels ([781d638](https://github.com/Kamra-PMS/kamra-pms/commit/781d6386d8ef687a9f0845c0fd4856459a70679c))
* **booking:** null-safe cancellation/no-show fee labels ([03c0963](https://github.com/Kamra-PMS/kamra-pms/commit/03c0963dde4455990fe76bfb67673e5324dfb38e))
* **booking:** null-safe fee labels ([9b30810](https://github.com/Kamra-PMS/kamra-pms/commit/9b30810f67cf87fa859cdb50ef2f9e6b067edc62))
* **booking:** null-safe fee labels and widen booking sheet ([e815491](https://github.com/Kamra-PMS/kamra-pms/commit/e81549197f7be15c141996b5bf503623f07be5a7))
* **booking:** persist uploaded images automatically ([737b4c5](https://github.com/Kamra-PMS/kamra-pms/commit/737b4c5d9ea8da6d0a50c5db7b01cdb9187148b9))
* **booking:** real check-in/out date range + explicit search CTA ([ea7e6e0](https://github.com/Kamra-PMS/kamra-pms/commit/ea7e6e0e12e5497f93f1066594bdbf609907054b))
* **booking:** resolve tenant property for public booking engine ([2acc59c](https://github.com/Kamra-PMS/kamra-pms/commit/2acc59c491b72452d4126aaae82a40568a84e70f))
* **channel-manager:** add _do_cancel helper for OTA cancels ([cd9f332](https://github.com/Kamra-PMS/kamra-pms/commit/cd9f3321d2211892c15164fa5dc947d70a2abc9d))
* **channel-manager:** exact nosemgrep:frappe-setuser marker for marketplace check ([baa94c2](https://github.com/Kamra-PMS/kamra-pms/commit/baa94c225cb9e7b075c9d9aaeaac85bedc0601c4))
* **channel-manager:** OTA cancel under Guest + agent_name logging ([0b50fdf](https://github.com/Kamra-PMS/kamra-pms/commit/0b50fdf80f629601e0270478714a494de6f7aef3))
* **channel-manager:** OTA cancel under Guest + agent_name logging ([0c771be](https://github.com/Kamra-PMS/kamra-pms/commit/0c771bec8429ad2730d5ca53063f71490b13b4cb))
* **channel-manager:** preserve AioSell Basic-auth so Frappe doesn't r… ([d671b7a](https://github.com/Kamra-PMS/kamra-pms/commit/d671b7a2fab24dd9d449799a0f5990bd8cec4ad3))
* **channel-manager:** preserve AioSell Basic-auth so Frappe doesn't reject the webhook ([b0937bd](https://github.com/Kamra-PMS/kamra-pms/commit/b0937bd6409023200bd431d9dc25d3c800e149a9))
* clear AUD-00003 Semgrep Security warning ([fedbd98](https://github.com/Kamra-PMS/kamra-pms/commit/fedbd98726f770d806a4228c44a6881c235e6e9a))
* clear Frappe Cloud audit frappe-manual-commit ([e6be2bf](https://github.com/Kamra-PMS/kamra-pms/commit/e6be2bf8dbb2defc9ea517310d40ed68f02e8776))
* clear leftover agent-era copy from the UI ([ebaf62a](https://github.com/Kamra-PMS/kamra-pms/commit/ebaf62a0c97893940edc66317d763da6b3bc9367))
* close Dependabot CVEs and Code Quality findings ([7d51e08](https://github.com/Kamra-PMS/kamra-pms/commit/7d51e08b640808f9c92e92ce7a387d541d4ee243))
* close Dependabot CVEs and GitHub Code Quality findings ([c0d6cdc](https://github.com/Kamra-PMS/kamra-pms/commit/c0d6cdcf512255fe81abb47eed18a4dfe3fc82d8))
* **cloud:** admin cannot be switched off, and module-gate tests ([41734be](https://github.com/Kamra-PMS/kamra-pms/commit/41734be30e5ff2b2b3ce84227d3973fa1399ab03))
* de-duplicate Booking Engine section nav; link journey events to the reservation ([8d31eaf](https://github.com/Kamra-PMS/kamra-pms/commit/8d31eaf255fb4de57d053bdb6ee44d15c877fb76))
* declare Frappe v16 for the marketplace + listing copy ([#14](https://github.com/Kamra-PMS/kamra-pms/issues/14)) ([9e128ea](https://github.com/Kamra-PMS/kamra-pms/commit/9e128eae0beb2f54d55edf95aad0c9740e6b3a5b))
* drop scheduler manual commit that failed FC Submission Gate ([339971f](https://github.com/Kamra-PMS/kamra-pms/commit/339971f3d0311a86c0b85d3a493bea2ce57c5c0f))
* drop superseded local id-image state after pipeline unification ([9c4b9ff](https://github.com/Kamra-PMS/kamra-pms/commit/9c4b9ff4e349084b71b4b15d3fd88daa5e2c2ebc))
* **eval:** guest merge + SIU room pick for booking harness ([9101ce5](https://github.com/Kamra-PMS/kamra-pms/commit/9101ce509628ddd5f95a96b6b9ffd7308dcc6df5))
* **eval:** Venue Booking merge uses customer field ([bbd310d](https://github.com/Kamra-PMS/kamra-pms/commit/bbd310d9a17631d25567f20161f96c4cda6136ef))
* **eval:** Venue Booking merge uses customer field ([5028d10](https://github.com/Kamra-PMS/kamra-pms/commit/5028d10e68a5c1edd2c890f9c6578a8c549f1fc5))
* **folio:** return guest_id from folio_invoice for nationality edit ([#63](https://github.com/Kamra-PMS/kamra-pms/issues/63)) ([d3ea808](https://github.com/Kamra-PMS/kamra-pms/commit/d3ea808ead19c615f63986296874428dc9bb912b))
* GRC, self check-in submit and public booking were silently un-whitelisted ([0616b1f](https://github.com/Kamra-PMS/kamra-pms/commit/0616b1fb5d8ad219231ab800f94f5e98fe3b14ae))
* **grc:** make actual check-in/out datetime edit reliable ([b029b26](https://github.com/Kamra-PMS/kamra-pms/commit/b029b263b363ee951c86184b0798e9a22400d5c7))
* **harness:** create the agent user without seed_rbac_v2's custom perm grants ([467c816](https://github.com/Kamra-PMS/kamra-pms/commit/467c8166ea9f5ee4bd29e0ab049b409f7db82413))
* **install:** don't seed partial agent perms at install - custom DocPerms replace standard ones ([77faf87](https://github.com/Kamra-PMS/kamra-pms/commit/77faf8761c4f9758935d1cdf1ad3662aad4950f8))
* issue-template config.yml was invalid YAML ([b83a391](https://github.com/Kamra-PMS/kamra-pms/commit/b83a391c5a1c83800c0ba0f08cdd8e3de5dd7280))
* Kamra favicon on Frappe-served pages; Revenue icon is no longer a pig ([21b0bd2](https://github.com/Kamra-PMS/kamra-pms/commit/21b0bd2611bd200a7e213d3a447d2a2cb0349249))
* **marketplace:** annotate MCP and HK set_user for FC gate ([04f4b7b](https://github.com/Kamra-PMS/kamra-pms/commit/04f4b7bfabf44c87ea35c71822d4a2311ce8bf61))
* move language (English/Arabic) into Settings &gt; Appearance, off the header ([6b6791a](https://github.com/Kamra-PMS/kamra-pms/commit/6b6791a4f9d9555eb05ec1d86b62c2ccb3dc750c))
* **nav:** GRC & cancellation links 404'd in production; feat: ID photo capture at pre-check-in ([d3064ea](https://github.com/Kamra-PMS/kamra-pms/commit/d3064ea31a08fef7fd75b12bf19cb059fafdecae))
* pin release-please to main - default branch is develop now ([764be73](https://github.com/Kamra-PMS/kamra-pms/commit/764be73d73f72eb61bfc98fa1f03a542bbba3975))
* **pos:** clear stale kitchen drawer and keep Esc layered ([f59bc93](https://github.com/Kamra-PMS/kamra-pms/commit/f59bc93aa1c31b6c8fc75055f0f0f9c86d6c7367))
* **pos:** KOT daily sequence uses site-local today ([8e58c3b](https://github.com/Kamra-PMS/kamra-pms/commit/8e58c3b299b38db4778abef36e0f907fc2580f9b))
* **pos:** restore Esc and Maximize on floor fullscreen ([125d00b](https://github.com/Kamra-PMS/kamra-pms/commit/125d00beca471543101b436328273ed8de35259c))
* **pos:** restore Esc and Maximize on floor fullscreen ([cdcee0e](https://github.com/Kamra-PMS/kamra-pms/commit/cdcee0ecf7696ee4350c6d0c205c758dbcd91c8c))
* **pos:** table tile layout — elapsed time no longer overlaps the name ([16567ab](https://github.com/Kamra-PMS/kamra-pms/commit/16567ab12da36a805545f45410230ef2991ac714))
* **provision:** support implicit SSL for SMTP on port 465 ([d8bfaa8](https://github.com/Kamra-PMS/kamra-pms/commit/d8bfaa8b284932a3b53faa46d33ead51fd108a11))
* public booking search was 403ing for every real guest ([cbd964b](https://github.com/Kamra-PMS/kamra-pms/commit/cbd964b42d97db5c7d5fc014bb86c86a922c4a65))
* **reservation:** block backdated check-in on create and amend ([#72](https://github.com/Kamra-PMS/kamra-pms/issues/72)) ([3dbedef](https://github.com/Kamra-PMS/kamra-pms/commit/3dbedefb93451bc8fb414c5ded90403ab627d39f)), closes [#71](https://github.com/Kamra-PMS/kamra-pms/issues/71)
* resolve Frappe Cloud marketplace Semgrep findings ([#16](https://github.com/Kamra-PMS/kamra-pms/issues/16)) ([378c44d](https://github.com/Kamra-PMS/kamra-pms/commit/378c44d063223bc1a150825c450c924e5a812ef9))
* rooms can no longer sleep more guests than the room type allows ([b65bffc](https://github.com/Kamra-PMS/kamra-pms/commit/b65bffc8b70501891aee72e3d321cde1098acc16))
* Settings booking-page logo and hero become upload fields ([4edc370](https://github.com/Kamra-PMS/kamra-pms/commit/4edc37075d4c57e21141f3542f7c6908a426437c))
* silence FC Semgrep Security set_user warnings ([67d26b1](https://github.com/Kamra-PMS/kamra-pms/commit/67d26b18c72153f29fef862ae33163ef53abb7b2))
* **ui:** tighten Service Tickets header layout ([f999a1e](https://github.com/Kamra-PMS/kamra-pms/commit/f999a1e3d729e32ba97b91dca9d4652ae0a89466))
* **ux:** human error messages, offline resilience, graceful session handling ([3e867b2](https://github.com/Kamra-PMS/kamra-pms/commit/3e867b2cab22b3e2272cd59eb5ad81b496be2e76))


### Performance Improvements

* **ui:** code-split routes with React.lazy ([3f5e28f](https://github.com/Kamra-PMS/kamra-pms/commit/3f5e28f60aa207cc4a48d622df85ed9d7da3405e))


### Miscellaneous Chores

* pin next release version ([19fbe5f](https://github.com/Kamra-PMS/kamra-pms/commit/19fbe5f88397452e8c381ea08a6979c7da9c4520))

## [2.6.2](https://github.com/Kamra-PMS/kamra-pms/compare/v2.6.0...v2.6.2) (2026-09-07)

### Features

* **finance:** Opera-style cashier module — till open/close with float and variance, unified FO+POS cash, petty cash, shift report, and currency desk under Finance → Cashier
* **finance:** append-only folio ledger (Guest / Deposit / AR / Package), transaction codes, reason codes, city ledger aging, advance bill, proforma folio, and credit notes
* **finance:** cashier PIN pad with admin reset, lockout, and a 15-minute unlock window on folio and POS money actions
* **ops:** property business date advanced by night audit; postings and cash summary use business date
* **pos:** full-screen till and kitchen pass, F&B dashboard, clearer settle sheet and complimentary actions

### Bug Fixes

* MCP stdio sidecar now registers group and banquet tools (`mcp.run()` had been sitting mid-file). Duplicate `banquet_receipt` split into `banquet_record_receipt` and `banquet_receipt_document`. Tool list is a shared registry of 52 tools.

## [2.6.0](https://github.com/Kamra-PMS/kamra-pms/compare/v2.5.0...v2.6.0) (2026-08-27)


### Features

* **channel-manager:** Implement AioSell adapter with updated API int… ([c6d259b](https://github.com/Kamra-PMS/kamra-pms/commit/c6d259bfcc1412b86e2273759c344f14e8f6f362))
* **channel-manager:** Implement AioSell adapter with updated API integration ([8b0dbee](https://github.com/Kamra-PMS/kamra-pms/commit/8b0dbeebc6846e26806676ab62e44380d5468fc1))
* connect Claude to the hotel over hosted MCP ([235a0b4](https://github.com/Kamra-PMS/kamra-pms/commit/235a0b4cc4ea621841cc0acfbc61d650ddbd0832))
* **demo:** add guarded nightly reset for public playground ([47acca7](https://github.com/Kamra-PMS/kamra-pms/commit/47acca7156b7193574526995a3d766a24cc741e0))
* playground reset and hosted Claude MCP ([4be5b92](https://github.com/Kamra-PMS/kamra-pms/commit/4be5b929d930217f45fc2bdf43dfedeb88bf7c40))


### Bug Fixes

* **booking:** null-safe cancellation/no-show fee labels ([781d638](https://github.com/Kamra-PMS/kamra-pms/commit/781d6386d8ef687a9f0845c0fd4856459a70679c))
* **booking:** null-safe cancellation/no-show fee labels ([03c0963](https://github.com/Kamra-PMS/kamra-pms/commit/03c0963dde4455990fe76bfb67673e5324dfb38e))
* **booking:** null-safe fee labels ([9b30810](https://github.com/Kamra-PMS/kamra-pms/commit/9b30810f67cf87fa859cdb50ef2f9e6b067edc62))
* **booking:** null-safe fee labels and widen booking sheet ([e815491](https://github.com/Kamra-PMS/kamra-pms/commit/e81549197f7be15c141996b5bf503623f07be5a7))
* **channel-manager:** add _do_cancel helper for OTA cancels ([cd9f332](https://github.com/Kamra-PMS/kamra-pms/commit/cd9f3321d2211892c15164fa5dc947d70a2abc9d))
* **channel-manager:** exact nosemgrep:frappe-setuser marker for marketplace check ([baa94c2](https://github.com/Kamra-PMS/kamra-pms/commit/baa94c225cb9e7b075c9d9aaeaac85bedc0601c4))
* **channel-manager:** preserve AioSell Basic-auth so Frappe doesn't r… ([d671b7a](https://github.com/Kamra-PMS/kamra-pms/commit/d671b7a2fab24dd9d449799a0f5990bd8cec4ad3))
* **channel-manager:** preserve AioSell Basic-auth so Frappe doesn't reject the webhook ([b0937bd](https://github.com/Kamra-PMS/kamra-pms/commit/b0937bd6409023200bd431d9dc25d3c800e149a9))
* clear AUD-00003 Semgrep Security warning ([fedbd98](https://github.com/Kamra-PMS/kamra-pms/commit/fedbd98726f770d806a4228c44a6881c235e6e9a))
* clear Frappe Cloud audit frappe-manual-commit ([e6be2bf](https://github.com/Kamra-PMS/kamra-pms/commit/e6be2bf8dbb2defc9ea517310d40ed68f02e8776))
* drop scheduler manual commit that failed FC Submission Gate ([339971f](https://github.com/Kamra-PMS/kamra-pms/commit/339971f3d0311a86c0b85d3a493bea2ce57c5c0f))
* **marketplace:** annotate MCP and HK set_user for FC gate ([04f4b7b](https://github.com/Kamra-PMS/kamra-pms/commit/04f4b7bfabf44c87ea35c71822d4a2311ce8bf61))
* silence FC Semgrep Security set_user warnings ([67d26b1](https://github.com/Kamra-PMS/kamra-pms/commit/67d26b18c72153f29fef862ae33163ef53abb7b2))

## [2.5.0](https://github.com/Kamra-PMS/kamra-pms/compare/v2.4.0...v2.5.0) (2026-08-13)

**Short-term rentals.** Kamra is no longer hotel-only. A property can be a
hotel *or* a short-term rental portfolio: several villas at different
addresses, sold room-wise or as the whole house, with deposits, cleaning fees,
and a guest catalog that looks like a listing site.

Hotel installs are unchanged. Set **Property kind** to Short Term Rental (on
create, or later in Settings) to get the STR catalog, per-villa maps, and
sellable-unit inventory.

### Features

* **STR property kind** — setup wizard and Settings branch for villas vs hotels (`property_kind`)
* **Sellable inventory units** — room, whole-place, or package, with competition groups so booking the villa blocks its rooms
* **Multi-villa booking engine** — `/book` catalog of sites, `/stay/:slug` villa and listing pages, per-room-type location (name, address, map, lat/long)
* **Guest search that looks like a booking site** — check-in and check-out dates (not a nights spinner), adults/children, and a **Check availability** button on both the catalog and the villa page
* Instant book with holds/locks, or request-to-book; cleaning fee and refundable security deposit on the quote
* **Banquet** — enquiry-to-close-out functions, floor plans, hall deals, GST-ready documents
* **Cloud** — per-property modules and one-command tenant provisioning

### Bug Fixes

* Copilot works with current OpenAI models (`gpt-5.6-luna`, `gpt-5.6-terra`, `gpt-5.6-sol`) — Chat Completions + tools no longer 400 ([#23](https://github.com/Kamra-PMS/kamra-pms/issues/23))
* Public phone numbers: a 10-digit Indian mobile starting with `91` is no longer stripped to eight digits
* Public booking engine resolves the tenant's property instead of a hardcoded demo name
* POS KOT daily sequence uses site-local today (no UTC reset after 18:30)
* Guest merge repoints Venue Booking via `customer`; eval harness isolates failed checks
* Provision SMTP supports implicit SSL on port 465
* Dependabot CVEs and Code Quality findings closed

## [2.4.0](https://github.com/Kamra-PMS/kamra-pms/compare/v2.3.0...v2.4.0) (2026-07-28)


### Features

* capture arrival, transport and routed instructions at booking ([fc6849e](https://github.com/Kamra-PMS/kamra-pms/commit/fc6849e67a23a38bb2a4dd395033e6e17ce1c509))
* folio audit integrity - mandatory void reason, allowance logging, report ([4e8477d](https://github.com/Kamra-PMS/kamra-pms/commit/4e8477d83dd7a66cb139a9ab81793b0c52905fea))
* shadcn-green console redesign + booking details + folio audit + code-split ([3c8a55a](https://github.com/Kamra-PMS/kamra-pms/commit/3c8a55aa2f29a32ff7b6e266882913e63d05a1b6))
* **ui:** capture requests & arrival in the booking dialog ([3084757](https://github.com/Kamra-PMS/kamra-pms/commit/308475776a3645ac8cb0dccf3a4563bb0096a753))
* **ui:** Dashboard on the shared shadcn-green StatCard ([0df81f5](https://github.com/Kamra-PMS/kamra-pms/commit/0df81f513760c3572e2287aead53ba49d4df20ac))
* **ui:** in-house guests as a data table with avatar chips ([e2c6577](https://github.com/Kamra-PMS/kamra-pms/commit/e2c6577b7a32886f36dc9b6b172902df5c21119d))
* **ui:** room board floor tabs, HK/insights panels, centered search ([a5d6ffe](https://github.com/Kamra-PMS/kamra-pms/commit/a5d6ffe13172e136cc0dfad16e31b147795e67a2))
* **ui:** shadcn-green front-desk overview - KPI strip with sparklines ([b79f1f1](https://github.com/Kamra-PMS/kamra-pms/commit/b79f1f1090ae01cadcb0c455d29d20fdcf4c16fd))


### Performance Improvements

* **ui:** code-split routes with React.lazy ([3f5e28f](https://github.com/Kamra-PMS/kamra-pms/commit/3f5e28f60aa207cc4a48d622df85ed9d7da3405e))

## [2.3.0](https://github.com/Kamra-PMS/kamra-pms/compare/v2.2.1...v2.3.0) (2026-07-27)


### Features

* channel manager seam - Channex live, STAAH and AioSell adapters ready ([a768e3c](https://github.com/Kamra-PMS/kamra-pms/commit/a768e3c40c094d3c3abe324ff51c45c49e8373be))
* check-in becomes a flow - registration readiness, then a room ([b1a9608](https://github.com/Kamra-PMS/kamra-pms/commit/b1a960861abed795504dd57d1b6fa73d7072239b))
* currency and number locale follow the property's country pack ([72cb83c](https://github.com/Kamra-PMS/kamra-pms/commit/72cb83c4c65baef06b454bb33730fbf796a258e9))
* generic pack resolves the currency symbol from the Currency master ([abad702](https://github.com/Kamra-PMS/kamra-pms/commit/abad702871c604b7dc830c180d8240e1529a1cdc))
* **localization:** Indonesia country pack — PBJT hotel tax, NPWP, Rupiah ([#4](https://github.com/Kamra-PMS/kamra-pms/issues/4)) ([b753579](https://github.com/Kamra-PMS/kamra-pms/commit/b7535793acf77eab8bca090d3bc5bf6188b860ba))
* occupant ID capture on the GRC; WhatsApp conversations inbox; setup guide ([4db3387](https://github.com/Kamra-PMS/kamra-pms/commit/4db3387ee1cd05381cfe80c2cb35fd0765e45f60))
* Thailand, Malaysia and UAE country packs; enquiry routing fields ([7a5ce2b](https://github.com/Kamra-PMS/kamra-pms/commit/7a5ce2b3288cbca34ed07429802160463750febb))
* WhatsApp on your own number - Meta Cloud API, open source ([eaabab2](https://github.com/Kamra-PMS/kamra-pms/commit/eaabab23542ef645482e89222efd0eb0fe97a812))


### Bug Fixes

* declare Frappe v16 for the marketplace + listing copy ([#14](https://github.com/Kamra-PMS/kamra-pms/issues/14)) ([9e128ea](https://github.com/Kamra-PMS/kamra-pms/commit/9e128eae0beb2f54d55edf95aad0c9740e6b3a5b))
* GRC, self check-in submit and public booking were silently un-whitelisted ([0616b1f](https://github.com/Kamra-PMS/kamra-pms/commit/0616b1fb5d8ad219231ab800f94f5e98fe3b14ae))
* resolve Frappe Cloud marketplace Semgrep findings ([#16](https://github.com/Kamra-PMS/kamra-pms/issues/16)) ([378c44d](https://github.com/Kamra-PMS/kamra-pms/commit/378c44d063223bc1a150825c450c924e5a812ef9))
* Settings booking-page logo and hero become upload fields ([4edc370](https://github.com/Kamra-PMS/kamra-pms/commit/4edc37075d4c57e21141f3542f7c6908a426437c))

## [2.2.1](https://github.com/Kamra-PMS/kamra-pms/compare/v2.2.0...v2.2.1) (2026-07-22)


### Features

* **grc:** document uploads, actual stay times, and a real stay ledger ([8f6483b](https://github.com/Kamra-PMS/kamra-pms/commit/8f6483b02325df0131418a2f5275ae124342f5de))
* inventory & recipes, menu bulk import, KDS v2, hardened ID documents ([#6](https://github.com/Kamra-PMS/kamra-pms/issues/6)) ([20affc0](https://github.com/Kamra-PMS/kamra-pms/commit/20affc061698b0204c771bb0a9bf2b62bebe3bff))
* **laundry:** export the rate card as CSV, bulk import/update it back ([c82ebdd](https://github.com/Kamra-PMS/kamra-pms/commit/c82ebdda148c7db02fc05d06b00f7f2ded0dfeba))


### Bug Fixes

* drop superseded local id-image state after pipeline unification ([9c4b9ff](https://github.com/Kamra-PMS/kamra-pms/commit/9c4b9ff4e349084b71b4b15d3fd88daa5e2c2ebc))


### Miscellaneous Chores

* pin next release version ([19fbe5f](https://github.com/Kamra-PMS/kamra-pms/commit/19fbe5f88397452e8c381ea08a6979c7da9c4520))

## [2.2.0](https://github.com/Kamra-PMS/kamra-pms/compare/v2.1.0...v2.2.0) (2026-07-22)


### Features

* **laundry:** guest self-service pickup, desk console, house & complimentary orders ([#3](https://github.com/Kamra-PMS/kamra-pms/issues/3)) ([b275383](https://github.com/Kamra-PMS/kamra-pms/commit/b2753831be13910c437daee4328627d8edb03658))


### Bug Fixes

* **nav:** GRC & cancellation links 404'd in production; feat: ID photo capture at pre-check-in ([d3064ea](https://github.com/Kamra-PMS/kamra-pms/commit/d3064ea31a08fef7fd75b12bf19cb059fafdecae))

## [2.1.0](https://github.com/Kamra-PMS/kamra-pms/compare/v2.0.0...v2.1.0) (2026-07-14)


### Features

* activity log rows expand to the full story on click ([c91fb09](https://github.com/Kamra-PMS/kamra-pms/commit/c91fb0977be9153a6f78a6088b6bc12f82f7dfa3))
* Arabic RTL / LTR direction setting ([cb4f923](https://github.com/Kamra-PMS/kamra-pms/commit/cb4f923c2606dea50f38bcd8884d9dfaaf04c37e))
* booking-engine payment config (advance/deposit) + promo codes on /book ([1b90e12](https://github.com/Kamra-PMS/kamra-pms/commit/1b90e12746bb9b4bebb3eb4ce6d0941156f3624f))
* booking-page accent is now a hex colour picker, not fixed palettes ([e056791](https://github.com/Kamra-PMS/kamra-pms/commit/e05679121dd331c4e848920d06bdba2c62bc6109))
* central reservation system - search & book across the chain, with access guard ([153830a](https://github.com/Kamra-PMS/kamra-pms/commit/153830ab8a8680e356146cb03ab0e4d49a9ea50b))
* command palette reaches every allowed page, searches invoices, keyboard-driven ([538488c](https://github.com/Kamra-PMS/kamra-pms/commit/538488cc929dedc11a47d5a7d35ea028e91836c5))
* front-desk persona journey suite; fix untaxed F&B posting it caught ([bfedb23](https://github.com/Kamra-PMS/kamra-pms/commit/bfedb2353ae4454ec94289b49e6113d9c812d7e4))
* generated REST API reference + Postman collection; website moves to its own repo ([26790e2](https://github.com/Kamra-PMS/kamra-pms/commit/26790e24796d3b2aa5d28e3f8784246c985afeb6))
* guests add experiences (safari, spa, dinner) as booking add-ons; seed showcase data ([d4da0ee](https://github.com/Kamra-PMS/kamra-pms/commit/d4da0ee2549eea2481a94d8e11b57673b98e3e5e))
* **hk:** housekeeping posts minibar/laundry from the floor ([c0dbd50](https://github.com/Kamra-PMS/kamra-pms/commit/c0dbd50da18a532285ac89ac165f67a8dfa6a907))
* **hk:** Lost & Found gets Found/Missing/Damaged kinds + floor-staff logging ([9a8ca02](https://github.com/Kamra-PMS/kamra-pms/commit/9a8ca02f01858ac0c6efb7c9a6e34aaab2e2df44))
* **hk:** task assignment + self-claim + accept/reject; guest context on floor app ([0f520bc](https://github.com/Kamra-PMS/kamra-pms/commit/0f520bcd28b84bcc751670b982e6a01926aa64dd))
* **hk:** task SLA, multi-level escalation and completion alerts ([0d37ca9](https://github.com/Kamra-PMS/kamra-pms/commit/0d37ca976f845bcd2ea89f06a6cbec68814f2b76))
* image uploads with size guidance; booking-page accent themes ([b3cfc7c](https://github.com/Kamra-PMS/kamra-pms/commit/b3cfc7c42f45dc95d2a82037c4d2b11ed9235838))
* kamrapms.com website, hosting enquiries, and full docs site ([24a735a](https://github.com/Kamra-PMS/kamra-pms/commit/24a735adfc08cff3a1c79054d92023a26ed624e3))
* **laundry:** guest laundry end to end — rate card, pickup to return, folio billing ([1d9f61b](https://github.com/Kamra-PMS/kamra-pms/commit/1d9f61bc963c2d31091a1327568cf0f1a35e43fb))
* **migrate:** vendor-aware CSV importers with dry-run preview (eZee / Cloudbeds / generic) ([dbfc459](https://github.com/Kamra-PMS/kamra-pms/commit/dbfc459099f2df8ce0a09dec3b770afbf609feb7))
* one Move panel for folio routing/splitting; party auto-split into rooms ([6317f40](https://github.com/Kamra-PMS/kamra-pms/commit/6317f4090ef44090a4492b2258c524c21ecfd4de))
* Operations SLA report - breach rate, resolve time, overdue queue ([ea87cc1](https://github.com/Kamra-PMS/kamra-pms/commit/ea87cc1ef964c1d7faa48524e385a30a75a80b9f))
* **pos:** area-wise table map, live temp tables, NC (complimentary) bills ([594129a](https://github.com/Kamra-PMS/kamra-pms/commit/594129a75bc7d7212a6b0b43ae113329b60f2703))
* **pos:** concurrent orders (running tabs), menu search, full-screen, per-outlet kitchen ([1a06086](https://github.com/Kamra-PMS/kamra-pms/commit/1a060866828051c72752e8a6b34439342271b3bd))
* **pos:** kitchen display + guest QR ordering ([5501f49](https://github.com/Kamra-PMS/kamra-pms/commit/5501f49b44eb4ff42b530391b00a398c348aab5d))
* **pos:** menu item photos upload directly (or paste a URL) ([07700ce](https://github.com/Kamra-PMS/kamra-pms/commit/07700cecf2868d53de742ab129914ae604d7b97a))
* **pos:** move POS into its own F&B app; add Menu & Outlets management screens ([2f47a5e](https://github.com/Kamra-PMS/kamra-pms/commit/2f47a5ed222ad55737682d2d130944a5509bb225))
* **pos:** restaurant POS - digital menu, captain ordering, KOT, room posting ([a17ad83](https://github.com/Kamra-PMS/kamra-pms/commit/a17ad83da17fc5db36c24dd36e4967f73f0fad82))
* **pos:** shared tables, split bills, temp tables, clearer new-order flow ([211e69e](https://github.com/Kamra-PMS/kamra-pms/commit/211e69e7461d4520dc155138fa46c1089771bc19))
* **pos:** table map, thermal KOT & bill printing, outlet settle, order types, voids ([435855a](https://github.com/Kamra-PMS/kamra-pms/commit/435855a19f46b75eeca68f40de2cb14ebf4ae3ec))
* **pos:** table reservations, cleaning state, self-healing deploys ([b55b33d](https://github.com/Kamra-PMS/kamra-pms/commit/b55b33d78c881c6dac334bafdb7c22438c4749c5))
* **pos:** three-column POS — delivery orders, table seats, recent bills, F-key shortcuts ([15c9dda](https://github.com/Kamra-PMS/kamra-pms/commit/15c9dda0db27ef218847cf5e41f79f6aabc935c1))
* **pos:** traverse running orders - prev/next arrows + scrollable tab strip ([bbb6bfc](https://github.com/Kamra-PMS/kamra-pms/commit/bbb6bfc415eca498163bebc56d4ef7513893869b))
* property + central (portfolio) dashboards by department ([f524d62](https://github.com/Kamra-PMS/kamra-pms/commit/f524d62bafa4a5b322bc001a6854e7b1bd97f946))
* **realtime:** live async updates on tickets, dashboard, activity, groups ([03e1dda](https://github.com/Kamra-PMS/kamra-pms/commit/03e1ddac54ff41e3b6eb06bf7cb7a9e3d5c31311))
* **realtime:** live kitchen display, POS tabs and housekeeping over the socket ([5761336](https://github.com/Kamra-PMS/kamra-pms/commit/576133691bd5dfebe38af9fe98e810ded38d56f2))
* **revenue:** tape-chart position with ETA/ETD, overbooking allowance, hurdle rates, GM briefing ([e81a928](https://github.com/Kamra-PMS/kamra-pms/commit/e81a9280fada5297533392fb9ebc4491a4b94691))
* room blocks - hold rooms out of sale for house use, VIP, maintenance ([e952940](https://github.com/Kamra-PMS/kamra-pms/commit/e952940b693322ef53652415b7e91f7d6bfe39f3))
* **seed:** operations demo data — tickets, shift handovers, live laundry ([7ccc730](https://github.com/Kamra-PMS/kamra-pms/commit/7ccc730e3d604604ad5df1a9cf3919f8b61754a6))
* **seed:** sample content across the demo - profile, today story, revenue tiers ([51059fd](https://github.com/Kamra-PMS/kamra-pms/commit/51059fd8f3319a4918e009312f8870e38ee063ea))
* venue calendar is now interactive - add, edit and search from the grid ([5281bbd](https://github.com/Kamra-PMS/kamra-pms/commit/5281bbd9db56c96b65fd09725f377ed500feecaa))


### Bug Fixes

* clear leftover agent-era copy from the UI ([ebaf62a](https://github.com/Kamra-PMS/kamra-pms/commit/ebaf62a0c97893940edc66317d763da6b3bc9367))
* de-duplicate Booking Engine section nav; link journey events to the reservation ([8d31eaf](https://github.com/Kamra-PMS/kamra-pms/commit/8d31eaf255fb4de57d053bdb6ee44d15c877fb76))
* **harness:** create the agent user without seed_rbac_v2's custom perm grants ([467c816](https://github.com/Kamra-PMS/kamra-pms/commit/467c8166ea9f5ee4bd29e0ab049b409f7db82413))
* **install:** don't seed partial agent perms at install - custom DocPerms replace standard ones ([77faf87](https://github.com/Kamra-PMS/kamra-pms/commit/77faf8761c4f9758935d1cdf1ad3662aad4950f8))
* issue-template config.yml was invalid YAML ([b83a391](https://github.com/Kamra-PMS/kamra-pms/commit/b83a391c5a1c83800c0ba0f08cdd8e3de5dd7280))
* Kamra favicon on Frappe-served pages; Revenue icon is no longer a pig ([21b0bd2](https://github.com/Kamra-PMS/kamra-pms/commit/21b0bd2611bd200a7e213d3a447d2a2cb0349249))
* move language (English/Arabic) into Settings &gt; Appearance, off the header ([6b6791a](https://github.com/Kamra-PMS/kamra-pms/commit/6b6791a4f9d9555eb05ec1d86b62c2ccb3dc750c))
* pin release-please to main - default branch is develop now ([764be73](https://github.com/Kamra-PMS/kamra-pms/commit/764be73d73f72eb61bfc98fa1f03a542bbba3975))
* **pos:** table tile layout — elapsed time no longer overlaps the name ([16567ab](https://github.com/Kamra-PMS/kamra-pms/commit/16567ab12da36a805545f45410230ef2991ac714))
* rooms can no longer sleep more guests than the room type allows ([b65bffc](https://github.com/Kamra-PMS/kamra-pms/commit/b65bffc8b70501891aee72e3d321cde1098acc16))
* **ux:** human error messages, offline resilience, graceful session handling ([3e867b2](https://github.com/Kamra-PMS/kamra-pms/commit/3e867b2cab22b3e2272cd59eb5ad81b496be2e76))

## [2.0.0] - 2026-07-08

### Added
- Booking Engine: a management app for the direct-booking page — hotel
  profile with driving directions and an embedded map, a photo gallery,
  house/pets/children/extra-bed policies, an FAQ list, and SEO fields (meta
  title/description, OG image, page slug). The public booking page now
  renders a gallery, a Policies & Rules card, a Location & Directions card,
  and an FAQ accordion, and its `<title>`/meta description/OG image come from
  the SEO fields when set.
- Revenue Reports: budget vs. actual with attainment %, and a contribution
  analysis by source / company / travel agent.
- Accounting export: download closed invoices as Tally, Zoho Books or ERPNext
  import files, with tax columns driven by the property's localization pack.
- Tape chart: room-type grouping and filter, guest-type badges (VIP,
  Corporate, Group, OTA), and an Hourly view for day-use bookings with
  planned check-in/out times.
- Preference-aware room allocation suggestions ("Auto-assign arrivals") on
  the tape chart, matching guest requests to room attributes.
- Self check-in now captures consent and an e-signature, producing a signed,
  paperless Guest Registration Card.
- A Void action on open folio charges — correct a mis-posted bill without
  split/transfer/allowance gymnastics.
- Localization seam: country packs decide tax rates and invoice fields;
  India ships as the reference pack.
- Kamra as an app suite (Front Desk, Housekeeping, Operations, Events &
  Groups, Revenue, Finance, Admin) with an app switcher and launcher.
- Marketplace: connect HeyKoala (voice/WhatsApp), bring your own AI
  (Claude over MCP, or an OpenAI key for the in-app Copilot chat).
- Realtime updates: Tape Chart, Today and the room board update live.
- Centralized cross-navigation: every reservation, company and group links
  to its billing, folios and guests.
- List screens: search, filter, pagination, date range, CSV export and a
  column picker across every resource list.
- Cashier PIN on money actions (per-user, property-togglable).
- Folio finance: allowances, part-settlement for long stays, and an invoice
  cancellation register.
- MICE: room blocks, pickup-aware inventory holds, Group Rooms Control.
- Copilot: streaming responses, markdown rendering, and a Connect tab for
  bringing your own Claude via MCP.
- Centralized auth (`/login` route, consistent 401/403 handling).

### Changed
- **Kamra is fully open** — removed all "Premium" tier labeling from the
  app switcher, launcher and marketplace. Every app ships included.
- The Copilot is a plain chat over governed tools, not a bundle of named
  personas.
- Marketplace AI section reframed as "Bring your own AI" (Claude/MCP, OpenAI
  key) and "AI on your phone lines" (HeyKoala).
- Food & beverage tax on posted charges is now computed server-side from the
  localization pack, rather than trusting the caller's supplied rate.

### Removed (⚠️ breaking)
- **Native seeded agents** (NOVA, IRA, TARA, ORION, MAYA) and the underlying
  `Agent`, `Agent Autonomy Rule`, `Agent Tool` and `Pending Agent Action`
  doctypes, the autonomy/approval gate, and the Approvals inbox.
  Kamra ships the governed tools, MCP access, RBAC and an audit log; the AI
  itself is brought in — your own Claude over MCP, or HeyKoala for
  voice/WhatsApp.
  **If you installed `v1.0.0` and configured agents, upgrading deletes that
  configuration and any pending-approval history on `bench migrate` — export
  anything you need first.**

### Fixed
- The public booking page's live availability/price search was silently
  failing for every real guest (403) because it depended on a staff-only,
  role-gated internal function. It now computes availability the same way
  without the role check, so `/book` shows real per-date quotes again.
- Copilot could mis-tax a food & beverage charge, double-post a charge, and
  claim it had notified housekeeping when no such tool existed. Tax now comes
  from the tax engine, the system prompt forbids claiming un-actioned work,
  and a real ticket-raising tool reaches housekeeping/maintenance.
- Assorted Copilot UX: page jumped on click, markdown headings didn't render,
  "who checked out / arrived" lookups failed to resolve reservations.

## [1.0.0] - 2026-07-05
Initial public release.
