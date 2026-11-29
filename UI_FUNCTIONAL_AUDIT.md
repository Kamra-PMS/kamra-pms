# รายงานการตรวจสอบ UI/UX และความสมบูรณ์ของฟังก์ชันระบบ Kamra PMS (TravigoPMS)

---

## 1. Executive Summary

### ระบบที่ตรวจและเป้าหมายหลักของผู้ใช้
ระบบที่ตรวจสอบคือ **Kamra PMS (`travigo-pms`)** ซึ่งเป็นระบบบริหารจัดการโรงแรม รีสอร์ต วิลลา และอพาร์ตเมนต์รายเดือน (Property Management System) ที่พัฒนาบน **Frappe v16 (Python + MariaDB)** ร่วมกับ **React 19 + TypeScript + Vite SPA** (mount ที่ `/kamra`) เป้าหมายหลักคือรองรับการทำงานครบวงจรของบุคลากรโรงแรมและผู้เข้าพัก ได้แก่ Front Desk (การจอง, Tape Chart, Check-in/Check-out, RR4, TM30), Billing & Accounting (Folio, Cashier, Night Audit, Hotel Finance Reconciliation, Payables/Receivables, Petty Cash, Ledger), Housekeeping, F&B POS & Kitchen Display, Banquets, Recreation & Spa, Apartment Long-Stay & Utility Meters, Revenue & Channel Manager (Beds24/Agoda), Unit Owners Portal, AI Assistant/MCP และ Public Guest Portals (Self Check-in, Booking Engine, Guest Directory)

### ขอบเขตที่ตรวจได้จริง
- **Static & Cross-Codebase Audit (ทั้งระบบ):** ตรวจสอบโครงสร้าง frontend (128 routes ใน `frontend/src/App.tsx`, 92 หน้าจอพนักงาน/สาธารณะ, 10 apps ใน `frontend/src/lib/apps.ts`), backend (140 โมดูล Python ใน `kamra/`, 746 `@frappe.whitelist` endpoints, 27 guest endpoints, 178 MCP tools), ความสอดคล้องของ API contract (479 การเรียก `kamra.*` จาก frontend เทียบกับ backend), ระบบสิทธิ์ RBAC (`kamra/authz.py`, `kamra/tests/rbac_baseline.json`, `kamra/tests/test_rbac.py`), รูปแบบจัดการ error/state/a11y/i18n และการส่งออกไฟล์
- **Build, Contract & Unit Verification (Local):** ทดสอบ `tsc -b --noEmit`, Vite production bundle build (ส่งออกไปยัง temporary directory), สคริปต์ตรวจสอบ static/contract ของ frontend จำนวน 19 ชุด และ Python standalone mock unit tests จำนวน 44 โมดูล (969 test cases)
- **Runtime UI Verification (Synthetic HTTP Fixtures):** ทดสอบผ่าน Playwright Chromium บน SPA ที่ build จริงใน 7 ชุดทดสอบหลัก ได้แก่ Theme/Contrast/Focus (339 assertions), Tape Chart & 150-Room Scale, Daily Room Allocation, Counter Income, Hotel Finance Reconciliation, Apartment Core Lifecycle และ Apartment Billing

### ปัญหาที่มีผลต่อธุรกิจหรือการใช้งานสูงสุด
1. **`AUD-001` (Critical — Permission):** Endpoint การคืนเงินชำระใน Folio (`kamra.api.refund_folio_payment`) ไม่มี decorator ตรวจสิทธิ์ (`@require_perm` / `@require_roles`) และไม่มีการตรวจ property scope ทำให้ผู้ใช้ที่ล็อกอินใดๆ (รวมถึงบทบาทที่ไม่เกี่ยวกับการเงินหรือผู้ใช้จาก property อื่น) สามารถเข้าถึงและเรียกการทำงานบน Folio ข้าม property ได้
2. **`AUD-002` (High — Functional):** แอปแม่บ้านมือถือ `HkApp` (`/hk`) แยกอยู่นอก `AppShell` จึงไม่เรียก `myProperties()` ทำให้ fallback ไปใช้ค่าคงที่ `"Kamra Demo Palace"`, ไม่มี `.catch()` เมื่อเรียก API (ค้างหน้าโหลดถาวร), ไม่โหลด locale และไม่จัดการ session expired
3. **`AUD-003` (High — Permission):** Backend endpoints จำนวน 87 รายการ (รวม `edit_folio_charge` ที่เพิ่มล่าสุดใน PR #22) ยังใช้ `@require_roles` แบบ hardcode ขัดกับสถาปัตยกรรม Role Permission Manager และ `test_rbac.py`
4. **`AUD-006` (High — Data/Accounting):** ฟีเจอร์แก้ไขรายการใน Folio (`edit_folio_charge`) แก้ไขแถว `Folio Charge` แบบ in-place ขัดกับหลัก append-only ledger ของระบบ, บันทึกส่วนต่างลงวันบัญชีปัจจุบันแม้รายการเดิมอยู่คนละวัน และไม่ปรับบัญชีเมื่อ `delta == 0` แม้ฐานภาษีเปลี่ยน พร้อมเงื่อนไข UI (`canEditLine`) ที่อนุญาตให้กดแก้ไขแถวที่ถูก correct ไปแล้ว
5. **`AUD-007` (High — Security/Data):** ช่องโหว่ Spreadsheet Formula Injection ในการส่งออก TM30 Excel (PR #22) และหน้าจอส่งออก CSV/XLS อีก 5 หน้าจอที่ไม่ผ่าน helper `lib/csv.ts` รวมถึง `AUD-004` (`slot_minutes` ถูกทิ้งใน `save_facility`), `AUD-005` (`Owner` ถูกซ่อนแอปเมื่อเปิด `enabled_modules`) และ `AUD-008` (`UtilityMeters` เปิดแก้ไขห้องว่าง/แถว immutable และมี N+1 query)

### สรุปจำนวน Findings
| ประเภทสถานะ | Critical | High | Medium | Low | รวม |
|---|---:|---:|---:|---:|---:|
| **Confirmed Findings** | 1 | 7 | 6 | 1 | **15** |
| **Suspected Findings** | 0 | 1 | 1 | 0 | **2** |
| **Enhancements (แยกต่างหาก ไม่นับรวมใน defect)** | — | — | — | — | **4** |

### ข้อจำกัดสำคัญในการประเมิน
- เครื่องที่ใช้ตรวจไม่มี Docker daemon ทำงานอยู่ (`Cannot connect to the Docker daemon`) และไม่ได้ติดตั้ง Frappe `bench` / MariaDB / Redis / `pytest` / `Pillow` ในเครื่อง local จึง **ไม่สามารถรันเซิร์ฟเวอร์ Frappe จริง, SQL/DB transactions, Night Audit live run, `test_rbac.py`, `test_edit_folio_charge`, `eval_harness` หรือ live integration กับ Beds24 / TTLock / WhatsApp / Payment Gateway ได้**
- การทดสอบ Playwright ในรอบนี้ใช้ **synthetic HTTP fixtures** จำลอง API response แทน backend จริง จึงไม่สามารถยืนยัน DB locking, SQL constraints หรือพฤติกรรม session cookie จริงของ Frappe ได้ทั้งหมด

### ข้อสรุปความพร้อมใช้งานภายในขอบเขตที่ตรวจ
**ยังไม่พร้อมสำหรับเปิดใช้งาน Production โดยไม่แก้ไข (`Not Ready for Production Release`)**
ภายในขอบเขตที่ตรวจพบข้อบกพร่องระดับ **Critical 1 ข้อ (`AUD-001`)** ด้านการควบคุมสิทธิ์บน endpoint การเงิน และระดับ **High 7 ข้อ (`AUD-002`–`AUD-008`)** ที่กระทบการทำงานจริงของแม่บ้าน (property จริงเปิด `/hk` ไม่ได้), ระบบบัญชี Folio/Ledger, ความปลอดภัยของไฟล์ส่งออก, สิทธิ์ของบทบาท `Owner`, การตั้งค่าเวลาบริการ Recreation และการใช้งานหน้ามิเตอร์อพาร์ตเมนต์ แนะนำให้แก้ไขกลุ่ม **P0/P1** และทดสอบร่วมกับ Frappe + MariaDB จริง (รวมถึงรัน `test_rbac.py` และ `test_edit_folio_charge`) ก่อนการปล่อยเวอร์ชัน

---

## 2. Environment and Audit Scope

### ข้อมูล Repository และสภาพแวดล้อมที่ตรวจ
| รายการ | รายละเอียดที่ตรวจพบจริง |
|---|---|
| **Repository Path** | `/Users/champ6803/Workspace/Code/travigo/travigo-pms` |
| **Branch / Tracking** | `develop` (tracking `origin/develop`) |
| **Commit Hash** | `fb9f1c15e7f2f9510c068e08c50450d65fcf0819` (`feat: edit manual folio charges and TM30 Excel export (#22)`) |
| **Working Tree ก่อนตรวจ** | Clean (ไม่มีไฟล์ที่ถูกแก้ไขก่อนเริ่มตรวจ) |
| **วันที่ตรวจ** | 29 พฤศจิกายน 2026 |
| **OS / Local Runtime** | macOS (`darwin 23.3.0`), Node.js `v23.9.0`, npm, Playwright (Chromium), Python `3.12.9` (`/opt/homebrew/bin/python3.12`) |
| **Services ที่ไม่พร้อมในเครื่องตรวจ** | Docker daemon หยุดทำงาน, ไม่มี Frappe `bench`, MariaDB, Redis, `pytest`, `PIL` (Pillow) |

### สถาปัตยกรรมและส่วนประกอบหลัก
- **Backend:** Frappe Framework v16 (Python 3.12+, MariaDB, Redis, RQ background jobs, Socket.IO realtime) — โครงสร้างหลักใน `kamra/` (140 ไฟล์ Python, 746 `@frappe.whitelist` endpoints, 27 `allow_guest=True` endpoints), `kamra/authz.py` (ระบบสิทธิ์แบบ DocType action + property scope), `kamra/localization/` (country packs เช่น TH, IN, AE, KE, VN ฯลฯ), `kamra/mcp_server.py` (178 MCP tools)
- **Frontend:** React 19 + TypeScript 5.8 + Vite 6 + Tailwind CSS 4 + React Router 7 (basename `/kamra`) — 128 routes ใน `frontend/src/App.tsx`, 92 ไฟล์หน้าจอใน `frontend/src/screens/`, state จัดการผ่าน React state/context (`AuthProvider` ใน `frontend/src/lib/auth.tsx`, property/theme ใน `localStorage`, i18n cache ใน `frontend/src/lib/i18n.ts`), API layer ใน `frontend/src/lib/api.ts` (รองรับ CSRF token, single-retry สำหรับ 400/403 stale CSRF, `kamra:auth-error` event และ `callGuest()` สำหรับหน้าสาธารณะ)
- **Authentication & Authorization:**
  - Session-based cookie authentication ของ Frappe (`/api/method/login`, `/api/method/logout`, `kamra.api.me`)
  - Backend permission enforcement ที่กำหนดเป็นมาตรฐาน: `@require_perm(doctype, action)` ใน `kamra/authz.py` ร่วมกับ `_enforce_property_scope()` และ `assert_property_access()`
  - Frontend gating: `useAuth().allowed(doctype, action, fallbackRoles)` และ `visibleApps(roles, modules, can)` ใน `frontend/src/lib/apps.ts`

### Roles, Modules และ Integrations ในขอบเขต
- **บทบาทหลักที่ตรวจพบใน `frontend/src/lib/apps.ts` และ `kamra/authz.py`:** `Administrator`, `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Finance`, `F&B`, `Revenue Manager`, `Banquet`, `Recreation`, `Owner`, `Kamra Agent` และผู้ใช้สาธารณะ (`Guest` / ไม่ล็อกอิน)
- **10 Apps ใน Sidebar (`frontend/src/lib/apps.ts`):**
  1. `front-desk` (Today, Reservations, Tape Chart, Guests, Billing, Cashiers, EOD, RR4 Register, TM30 Review, Waitlist, Lost & Found, Packages, Guest Directory)
  2. `apartment` (Apartments, Utility Meters `/apartment-meters`, Maintenance/Work Orders)
  3. `housekeeping` (Housekeeping Board, Mobile HK `/hk`, Laundry, Maintenance)
  4. `pos` (POS, Kitchen KDS, Floor Plan, Outlets, Menu, Bar/Cellar, Order History)
  5. `banquets` (Banquets, Banquet Function, Banquet Registers, Halls, Catering)
  6. `recreation` (Spa & Recreation, Facilities, Packages)
  7. `finance` (Billing, Folio, Hotel Finance Reconciliation, Payables, Receivables, Petty Cash, Ledger, Reports, Manual Payout)
  8. `revenue` (Rates, Rate Plans, Rules, Channel Manager, Sales Channels, Beds24 Onboarding, Agoda Nightly Quota, Reports)
  9. `unit-owners` (My Units Portal สำหรับบทบาท `Owner`)
  10. `settings` / `ai` (Settings Hub, Property/Rooms/Staff/Modules/Localization/TTLock/Email/Payments/WhatsApp, AI Assistant, Agents, Developers)
- **Public / Guest Routes (นอก `AppShell`):** `/login`, `/book/:slug`, `/book/:slug/lookup`, `/book/:slug/pay/:booking`, `/checkin/:token`, `/stay/:token`, `/directory/:slug`, `/hk` (พนักงานแม่บ้านแต่ mount นอก `AppShell`), `/kds`, `/display/*`
- **External Integrations ที่ตรวจจากโค้ด:** Beds24 Channel Manager, Agoda Nightly Quota, TTLock Smart Locks, WhatsApp/Messaging, Payment Links/Gateways (`payments` app), Email/SMTP, LLM/MCP Providers

### เอกสารอ้างอิงและฐานที่ใช้ตัดสิน
- `.cursor/skills/kamra-dev/SKILL.md` และ `.cursor/skills/kamra-dev/architecture.md` (นิยามสถาปัตยกรรม, append-only folio/ledger, RBAC และแนวทางการพัฒนา)
- `README.md`, `docs/tm30-review.md`, `docs/rr4-manual-upload.md`
- `kamra/tests/test_rbac.py` และ `kamra/tests/rbac_baseline.json` (ข้อกำหนดสิทธิ์และกฎห้ามใช้ `@require_roles`)
- หมายเหตุ: ไม่พบไฟล์ `AGENTS.md` หรือเอกสาร PRD/Figma design reference ใน repository นี้

### Assumptions และส่วนที่อยู่นอกขอบเขต
- **Assumption A1:** เนื่องจากไม่พบ Figma/Design System document ภายนอก จึงใช้ความสม่ำเสมอของ component ภายในระบบ (`frontend/src/components/ui/*`, Hybrid/Light/Dark theme tokens และแนวทาง WCAG 2.1 ระดับพื้นฐานสำหรับ dialog/keyboard/label) เป็นเกณฑ์อ้างอิงด้าน UI/UX
- **Assumption A2:** ถือว่า `kamra/tests/test_rbac.py` และ `kamra/tests/rbac_baseline.json` เป็นข้อกำหนดอย่างเป็นทางการของระบบสิทธิ์ (Authorization Contract)
- **Assumption A3:** ถือว่า `architecture.md` ("append-only folio/ledger") เป็นข้อกำหนดหลักด้านความถูกต้องของข้อมูลทางบัญชี
- **ส่วนที่อยู่นอกขอบเขต / ไม่สามารถตรวจจริงได้ในสภาพแวดล้อมนี้:** การทดสอบ load/stress บน MariaDB จริง, การทดสอบเชื่อมต่อ production/sandbox ของ OTA (Beds24/Agoda), TTLock hardware, Payment Gateway จริง, Email/WhatsApp delivery จริง และ Frappe Desk UI (`/app`) นอกเหนือจาก theme hook

---

## 3. Coverage Matrix

| หน้า / Route / Flow | Role | สิ่งที่ตรวจ | ประเภทหลักฐาน | สถานะ | Finding ID |
|---|---|---|---|---|---|
| **Login & Session** (`/login`, `AppShell` auth/session) | All / Guest | ฟอร์มล็อกอิน, การจัดการ error (เครือข่าย/500 vs รหัสผ่านผิด), `role="alert"`, การโหลด property เริ่มต้น (`myProperties`), session-expired event | Static evidence | Failed | `AUD-012` |
| **Navigation, App Switcher & Home** (`/`, `AppShell.tsx`, `lib/apps.ts`) | All Staff Roles & `Owner` | การกรองแอปด้วย `visibleApps`, flag `always: true`, `enabled_modules`, route guarding, AccountMenu Settings link, Theme Light/Dark/Hybrid/System (Playwright 339 assertions: contrast, focus, desktop/mobile) | Both | Failed | `AUD-005`, `AUD-009`, `AUD-013` |
| **Tape Chart & Room Board** (`/tape-chart`, `/rooms`) | Front Desk, Hotel Admin | Playwright `tape-chart-ui-check.mjs` (monthly quota, unassigned rows, range booking, 150-room scale, Room Board regression) + ตรวจโค้ด error handling ใน `TapeChart.tsx` | Both | Failed | `AUD-012` |
| **Booking Creation Dialog** (`BookingDialog.tsx`) | Front Desk, Hotel Admin | ตรวจโค้ด flow สร้างการจอง, การโหลด `getBookingOptions`, validation, error handling | Static evidence | Failed | `AUD-012` |
| **Billing & Counter Income** (`/billing`, `Billing.tsx`) | Front Desk, Finance | Playwright `counter-income-check.mjs` (routes, freeform safety, property reset, charge-only unpaid creation, replay key, manual receipt, bill-role boundaries) + `counter-income-contract-check.mjs` | Both | Verified *(เฉพาะกรณีทดสอบใน synthetic browser & contract checks; ยังไม่ได้ตรวจ DB จริง)* | — |
| **Folio View, Refund, Edit Charge & Credit Note** (`/folio/:id`, `FolioView.tsx`, `kamra/api.py`) | Front Desk, Finance, Hotel Admin | ตรวจโค้ด end-to-end: `refund_folio_payment` RBAC/scope, `edit_folio_charge` (PR #22) ledger/UI contract, Credit Note `window.prompt()`, a11y ปุ่มปิด modal | Static evidence | Failed | `AUD-001`, `AUD-003`, `AUD-006`, `AUD-014` |
| **Housekeeping Mobile App** (`/hk`, `HkApp.tsx`) | Housekeeping | ตรวจโค้ดการ mount นอก `AppShell`, property selection (`DEMO_PROPERTY`), `.catch()`, `loadLocale()`, 20s polling, `kamra:auth-error`, `alert()` | Static evidence | Failed | `AUD-002` |
| **TM30 Arrival Review & Excel Export** (`/tm30`, `TM30Review.tsx`, `kamra/tm30.py`, `lib/tm30.ts`) | Front Desk, Hotel Admin | Unit tests `test_tm30` (Python 3.12 mock) + ตรวจโค้ด Excel formula sanitization, filename, raw `fetch` CSRF/auth handling, race condition, nested `<main>`, doc drift (`docs/tm30-review.md`) | Both | Failed | `AUD-007`, `AUD-014` |
| **RR4 Register & Manual Upload** (`/rr4`, `RR4Register.tsx`, `kamra/rr4.py`) | Front Desk, Hotel Admin | Unit tests `test_rr4_policy`, `test_rr4_api_mock` + `rr4-check.mjs` + ตรวจโค้ด role guard และ title | Both | Verified *(เฉพาะ policy/mock unit tests และ frontend contract check; ยังไม่ได้ตรวจ live DB upload/export)* | — |
| **Hotel Finance Reconciliation** (`/hotel-finance`, `HotelFinance.tsx`) | Finance, Hotel Admin | Playwright `hotel-finance-check.mjs` (routes, decimals, replay keys, upload/import/review, batch visibility, audit download, stale-date guard, property isolation, Thai copy) + `hotel-finance-contract-check.mjs` + Python `test_hotel_finance_*` & `test_ota_finance_*` + `i18n-english-scan` | Both | Failed *(flow หลักผ่าน synthetic check แต่พบ English leak 16 จุดใน `i18n-english-scan`)* | `AUD-015` |
| **Payables** (`/payables`, `Payables.tsx`) | Finance, Hotel Admin | ตรวจโค้ดการดึงข้อมูลก่อนตรวจ `canEnter`, ปุ่ม Approve ไม่มี `busy` lock, `i18n-english-scan` (16 จุด) | Static evidence | Failed | `AUD-012`, `AUD-013`, `AUD-015` |
| **Apartment Lifecycle & Billing** (`/apartments`, `Apartment.tsx`) | Front Desk, Finance, Hotel Admin | Playwright `apartment-browser-check.mjs` & `apartment-billing-browser-check.mjs` + `apartment-check.mjs` + Python `test_apartment*` (9 โมดูลผ่าน) + ตรวจโค้ด date semantics (PR #21) | Both | Failed *(synthetic lifecycle/billing ผ่าน แต่พบวันสิ้นสุดสัญญา inclusive/exclusive ปนกันใน UI)* | `AUD-010` |
| **Apartment Work Orders Browser Flow** (`apartment-work-browser-check.mjs`, `test_apartment_work_orders`) | Front Desk, Maintenance | รัน Playwright `apartment-work-browser-check.mjs` (ค้างเกิน 75s) และ Python `test_apartment_work_orders` (ขาด `PIL` ในเครื่อง local) | Runtime evidence | Blocked | `AUD-S01` |
| **Utility Meters** (`/apartment-meters`, `UtilityMeters.tsx`, `kamra/apartment_meters.py`) | Front Desk, Finance, Hotel Admin | Python `test_apartment_meters` ผ่าน + ตรวจโค้ด UI editable states (ห้องว่าง/ห้องที่บันทึกแล้ว), race condition, unsaved changes, N+1 full-history load | Both | Failed | `AUD-008` |
| **Recreation & Facilities** (`/recreation`, `Recreation.tsx`, `kamra/recreation.py`) | Recreation, Hotel Admin | ตรวจ API contract (`save_facility` vs `slot_minutes`) และ RBAC (`@require_roles`) | Static evidence | Failed | `AUD-003`, `AUD-004` |
| **Channel Manager, Sales Channels & Beds24** (`/channel-manager`, `/sales-channels`, `Beds24*.tsx`, `DailyRoomAllocationEditor`) | Revenue Manager, Hotel Admin | Playwright `daily-room-allocation-ui-check.mjs` (12/12 assertions) + Python `test_beds24_*` (8 โมดูล) & `test_nightly_quota_*` (9 โมดูล) + `beds24-check.mjs` (Failed) + ตรวจโค้ดสิทธิ์ `Revenue Manager` และข้อความ MOCK-only | Both | Failed | `AUD-009`, `AUD-015` |
| **Guests & CSV Exports** (`/guests`, `BanquetRegisters`, `UnitOwners`, `PosSidePanel`, `RoomsSetup`, `settings/cards`) | Front Desk, F&B, Banquet, Owner, Admin | ตรวจโค้ดการโหลดข้อมูล (`Guests.tsx` ไม่มี `.catch()`/loading/cancel) และความสอดคล้องของการส่งออก CSV/XLS กับ `lib/csv.ts` | Static evidence | Failed | `AUD-007`, `AUD-012` |
| **Public Self Check-in & Guest Laundry** (`/checkin/:token`, `PublicCheckin.tsx`, `GuestLaundryCard.tsx`) | Guest (Unauthenticated) | ตรวจโค้ดการใช้ `call()` vs `callGuest()`, file upload error handling, error swallowing, pluralization | Static evidence | Failed | `AUD-011` |
| **POS & Order History** (`/pos`, `OrderHistory.tsx`, `PosSidePanel.tsx`) | F&B, Hotel Admin | ตรวจโค้ด keyboard accessibility (`<tr onClick>`), CSV/XLS export sanitization, `i18n-english-scan` | Static evidence | Failed | `AUD-007`, `AUD-014`, `AUD-015` |
| **Reports** (`/reports`, `Reports.tsx`) | Finance, Hotel Admin, Revenue | ตรวจโค้ด interaction (`window.prompt()` / `window.alert()`) | Static evidence | Failed | `AUD-014` |
| **Shared UI Primitives (`Sheet`)** (`frontend/src/components/ui/sheet.tsx`) | All Staff Roles | ตรวจโค้ด dialog ARIA (`aria-labelledby`), focus move/trap/restore, stale `Escape` closure | Static evidence | Failed | `AUD-014` |
| **Developers & AI Links** (`/developers`, `Developers.tsx`) | Hotel Admin, IT Admin | ตรวจโค้ด external link GitHub URL และ internal `<a href="/assistant">` | Static evidence | Failed | `AUD-015` |
| **TTLock Settings** (`/settings/locks`, `ttlock-settings-check.mjs`, `test_ttlock_mock`) | Hotel Admin | `ttlock-settings-check.mjs` + Python `test_ttlock_mock` | Both | Verified *(เฉพาะ UI contract + Python mock tests; ยังไม่ได้ตรวจ live TTLock API)* | — |
| **Backend RBAC Policy Enforcement** (`kamra/authz.py`, `kamra/*.py`, `rbac_baseline.json`) | All Roles | Static AST scan ทุก `@frappe.whitelist` (746 endpoints) เทียบกับ `rbac_baseline.json` และกฎใน `test_rbac.py` | Static evidence | Failed | `AUD-001`, `AUD-003` |
| **Night Audit (EOD), Cashier Live Settlement, Kitchen KDS Realtime, Banquet Ops, WhatsApp/Email Live** | Front Desk, Finance, F&B, Banquet | อ่านโค้ดโครงสร้างบางส่วน (`Billing.tsx`, `Kitchen.tsx`, `Agents.tsx`); ไม่สามารถรัน Frappe/MariaDB/Socket.IO จริง | Static evidence | Blocked | `AUD-S02` |
| **Booking Engine Live Payment & Guest Directory Runtime** (`/book/:slug`, `/directory/:slug`, `/stay/:token`) | Guest | ตรวจโค้ด branding string (`BookingEngine.tsx`); ยังไม่ได้ทดสอบ runtime end-to-end | Code reviewed only | Code reviewed only | `AUD-015` |

---

## 4. Functional Completeness

| Module / Flow | Expected Behavior และแหล่งอ้างอิง | ส่วนที่ทำแล้ว | ส่วนที่ขาดหรือเชื่อมไม่ครบ | สถานะ / หลักฐาน |
|---|---|---|---|---|
| **Authentication & Property Context** (`/login`, `AppShell`, `HkApp`) | ล็อกอินแยก error เครือข่ายกับรหัสผ่านผิด, โหลด property ของผู้ใช้, รองรับ session expired และเปลี่ยน property อย่างปลอดภัย (`api.ts`, `auth.tsx`) | `AppShell` โหลด `myProperties()`, จัดการ CSRF retry และฟัง `kamra:auth-error` | `HkApp` (`/hk`) อยู่นอก `AppShell` ไม่เรียก `myProperties()` (fallback เป็น `DEMO_PROPERTY`), ไม่โหลด locale และไม่ฟัง `kamra:auth-error`; `Login` เหมา error ทุกแบบเป็นรหัสผ่านผิด; `AppShell` `myProperties().then()` ขาด `.catch()` | Incomplete / `Static evidence` (`AUD-002`, `AUD-012`) |
| **Authorization & RBAC** (`kamra/authz.py`, `test_rbac.py`, `apps.ts`) | ทุก endpoint ต้องใช้ `@require_perm` + property scope ตาม `test_rbac.py` และ `rbac_baseline.json`; UI ซ่อนเมนู/กันเข้าถึงให้สอดคล้องกับสิทธิ์ | 658+ endpoints ใช้ `@require_perm` หรือ guest/self-gated อย่างถูกต้อง; `authz.py` มี `_enforce_property_scope` | `refund_folio_payment` ไม่มี decorator ตรวจสิทธิ์/property scope; 87 endpoints ยังใช้ `@require_roles`; `visibleApps` ละเลย `always: true` (`Owner`); `Revenue Manager` เห็นเมนูที่เข้าไม่ได้; 56/92 หน้าจอไม่มี client guard | Incomplete / `Static evidence` (`AUD-001`, `AUD-003`, `AUD-005`, `AUD-009`, `AUD-013`) |
| **Folio & Billing Operations** (`Billing.tsx`, `FolioView.tsx`, `kamra/api.py`) | สร้าง Counter Bill, ชำระเงิน, คืนเงิน, แก้ไข/ปรับปรุงรายการแบบรักษาความถูกต้องทางบัญชี (append-only ตาม `architecture.md`), ออก Credit Note | Counter income flow ผ่าน Playwright synthetic check; มี `edit_folio_charge` และ `correct_folio_charge` | `refund_folio_payment` ขาด authz (`AUD-001`); `edit_folio_charge` แก้แถวเดิม in-place + ledger delta ข้ามวัน/ข้ามกรณี `delta==0` + `canEditLine` ไม่ตรง backend (`AUD-006`); Credit Note ใช้ `window.prompt()` ไม่มี validation (`AUD-014`) | Incomplete / `Both` (`AUD-001`, `AUD-006`, `AUD-014`) |
| **Front Desk Tape Chart & Booking** (`TapeChart.tsx`, `BookingDialog.tsx`) | แสดงตารางห้อง 150+ ห้อง, จัดสรร monthly quota, ลากสร้างการจอง และแจ้ง error เมื่อโหลดไม่สำเร็จ | Playwright `tape-chart-ui-check.mjs` ผ่านครบทั้ง 150-room scale และ Room Board regression | `TapeChart.tsx` และ `BookingDialog.tsx` ไม่มี `.catch()` เมื่อโหลดข้อมูลหลักล้มเหลว | Partially Complete / `Both` (`AUD-012`) |
| **Thailand Compliance: TM30 & RR4** (`TM30Review.tsx`, `RR4Register.tsx`, `kamra/tm30.py`, `kamra/rr4.py`) | ตรวจรายชื่อผู้เข้าพักต่างชาติ (TM30), ส่งออกไฟล์อย่างปลอดภัยตามนโยบาย, อัปโหลด/ตรวจ RR4 (`docs/tm30-review.md`, `docs/rr4-manual-upload.md`) | RR4 policy/mock tests และ `rr4-check.mjs` ผ่าน; `test_tm30` ผ่าน; TM30 รองรับดูข้อมูลและปุ่ม export Excel | `kamra/tm30.py` ไม่ escape formula injection และ filename; `lib/tm30.ts` ใช้ raw `fetch` ไม่ผ่าน CSRF retry/`kamra:auth-error`; `TM30Review` มี nested `<main>` และขาด race guard; เอกสาร `docs/tm30-review.md` ยังระบุว่าปิดการ export อยู่ | Partially Complete / `Both` (`AUD-007`, `AUD-014`) |
| **Apartment Long-Stay & Utility Meters** (`Apartment.tsx`, `UtilityMeters.tsx`, `kamra/apartment*.py`) | สร้าง/ต่อสัญญา/ย้ายห้อง/ปิดสัญญา/ออกบิลอพาร์ตเมนต์, บันทึกมิเตอร์ทั้งอาคารโดยกันข้อมูลผิดและ immutable | Playwright `apartment-browser-check` & `apartment-billing-browser-check` + Python unit tests 9 โมดูลผ่าน | `Apartment.tsx` ปน inclusive/exclusive end date (`AUD-010`); `UtilityMeters.tsx` เปิดแก้ไขห้องว่างและห้องที่บันทึกแล้ว + ไม่มี race/unsaved guard + backend N+1 (`AUD-008`); `apartment-work-browser-check` ค้าง (`AUD-S01`) | Incomplete / `Both` (`AUD-008`, `AUD-010`, `AUD-S01`) |
| **Hotel Finance & Payables** (`HotelFinance.tsx`, `Payables.tsx`) | กระทบยอด OTA/ธนาคาร, บันทึกและอนุมัติใบแจ้งหนี้เจ้าหนี้ตามสิทธิ์ | Playwright `hotel-finance-check.mjs` + contract checks + Python mock tests ผ่าน | `Payables.tsx` ดึง API ก่อนเช็ก `canEnter` และปุ่ม Approve ไม่มี submit lock กันกดซ้ำ; พบข้อความภาษาอังกฤษตกค้างในทั้งสองหน้า | Partially Complete / `Both` (`AUD-012`, `AUD-013`, `AUD-015`) |
| **Recreation & Spa** (`Recreation.tsx`, `kamra/recreation.py`) | ตั้งค่าสถานที่และรอบเวลา (`slot_minutes`) สำหรับสระว่ายน้ำ/สนามกีฬา และเปิดจองรอบเวลาได้ | UI มี input `slot_minutes`, DocType และ logic จองรอบเวลาฝั่ง backend รองรับ `slot_minutes` แล้ว | `save_facility` ไม่รับและไม่บันทึก `slot_minutes` ทำให้ตั้งค่าผ่าน UI ไม่ได้จริง; endpoints ยังใช้ `@require_roles` | Broken / `Static evidence` (`AUD-003`, `AUD-004`) |
| **Channel Manager & Beds24 / Agoda Quota** (`SalesChannels.tsx`, `Beds24*.tsx`, `DailyRoomAllocationEditor`) | เชื่อมต่อช่องทางขาย, จัดสรรโควตารายวัน (Beds24/Agoda), ควบคุมสิทธิ์ `Revenue Manager` | Playwright `daily-room-allocation-ui-check.mjs` (12/12) + Python mock tests 17 โมดูลผ่าน | `SalesChannels` เป็น MOCK-only ในเมนู production และบล็อก `Revenue Manager` แม้เมนูเปิดให้เข้า (`AUD-009`); สคริปต์ `beds24-check.mjs` พังหลัง PR #15 (`AUD-015`) | Incomplete / `Both` (`AUD-009`, `AUD-015`) |
| **Public Guest Portals** (`PublicCheckin.tsx`, `GuestLaundryCard.tsx`, `BookingEngine.tsx`) | แขกทำ Self Check-in, ส่งคำขอซักรีด และจองห้องได้โดยไม่ต้องล็อกอิน และเห็นข้อความ error ที่เข้าใจได้ | มี guest endpoints (`allow_guest=True`) และหน้าจอครบ | `PublicCheckin` และ `GuestLaundryCard` ใช้ `call()` แทน `callGuest()`, กลืน error / ไม่จับ rejection จากการอ่านไฟล์, ใช้ `t()` แทน `tn()` สำหรับ plural; `BookingEngine` มีคำว่า `"Kamra"` คงค้างใน placeholder | Incomplete / `Static evidence` (`AUD-011`, `AUD-015`) |
| **Data Export (CSV / XLS / XLSX)** (`lib/csv.ts`, 6 screens) | ส่งออกข้อมูลอย่างปลอดภัยต่อ Excel Formula Injection (CSV/Excel injection prevention) | มี `lib/csv.ts` (`csvCell`) ที่ escape formula แล้ว | 5 หน้าจอ (`Guests`, `BanquetRegisters`, `UnitOwners`, `PosSidePanel`, `RoomsSetup`/`settings/cards`) เขียน CSV/XLS เองข้าม `lib/csv.ts`, และ `kamra/tm30.py` ไม่ sanitize ค่าใน `openpyxl` | Incomplete / `Static evidence` (`AUD-007`) |
| **External Live Integrations & Frappe DB/Jobs** (Night Audit live, Beds24 live, TTLock live, WhatsApp, Payments) | ทำงานร่วมกับ MariaDB/Redis/RQ และบริการภายนอกได้ถูกต้อง | มีโค้ด, unit mock tests (`test_ttlock_mock`, `test_beds24_*`) และ docs | ไม่สามารถยืนยันการทำงานจริงกับ DB/External APIs ได้ในสภาพแวดล้อมนี้ (`N/A` สำหรับ live payment/messaging ตามขอบเขตความปลอดภัย) | Blocked / `Static evidence` (`AUD-S02`) |

---

## 5. Findings Summary

### Confirmed Findings (15 รายการ)

| ID | ปัญหา | ประเภท | Severity | Priority | Confidence | หน้าที่เกี่ยวข้อง |
|---|---|---|---|---|---|---|
| `AUD-001` | `kamra.api.refund_folio_payment` ไม่มี `@require_perm` / `@require_roles` และไม่ตรวจ property scope | Permission | Critical | P0 | High | Folio (`/folio/:id`), `kamra/api.py` |
| `AUD-002` | `HkApp` (`/hk`) fallback เป็น `DEMO_PROPERTY`, ไม่มี `.catch()`, ไม่โหลด locale และไม่จัดการ session expired | Functional | High | P0 | High | Housekeeping Mobile (`/hk`), `App.tsx`, `HkApp.tsx` |
| `AUD-003` | 87 backend endpoints (รวม `edit_folio_charge` ใน PR #22) ยังใช้ `@require_roles` ขัดกับ `test_rbac.py` | Permission | High | P1 | High | `kamra/api.py`, `ledger.py`, `receivables.py`, `recreation.py`, `owners.py`, `housekeeping.py`, `banquet_ops.py` ฯลฯ |
| `AUD-004` | `Recreation.tsx` ส่ง `slot_minutes` ไป `kamra.recreation.save_facility` แต่ backend ทิ้งค่าโดยไม่แจ้งเตือน | Functional | High | P1 | High | Recreation (`/recreation`), `kamra/recreation.py` |
| `AUD-005` | `visibleApps()` ละเลย `always: true` ทำให้ `Owner` ถูกซ่อนเมนู "My units" เมื่อตั้งค่า `enabled_modules` และ `Home()` ไม่ส่ง `modules`/`can` | Permission | High | P1 | High | AppShell, Home (`/`), `lib/apps.ts`, `App.tsx` |
| `AUD-006` | `edit_folio_charge` (PR #22) แก้แถว Folio แบบ in-place ขัดหลัก append-only, ลง ledger ผิดวัน/ข้ามกรณี `delta == 0` และ UI ไม่ตรง backend | Data | High | P1 | High | Folio (`/folio/:id`), `FolioView.tsx`, `kamra/api.py` |
| `AUD-007` | ช่องโหว่ Formula Injection ใน TM30 Excel Export (PR #22) และ CSV/XLS Export 5 หน้าจอ + ปัญหา transport/doc drift ของ TM30 | Data | High | P1 | High | TM30 (`/tm30`), `Guests`, `BanquetRegisters`, `UnitOwners`, `PosSidePanel`, `RoomsSetup`, `settings/cards` |
| `AUD-008` | `UtilityMeters` (`/apartment-meters`, PR #20) เปิดแก้ไขห้องว่างและแถว immutable, ขาด race/unsaved guard และ backend มี N+1 query | Functional | High | P1 | High | Utility Meters (`/apartment-meters`), `kamra/apartment_meters.py` |
| `AUD-009` | `Revenue Manager` เห็นเมนู `Channel Manager` / `Sales Channels` แต่ถูกบล็อกสิทธิ์เข้าหน้า และ `Sales Channels` เป็น MOCK-only ในเมนูจริง | Permission | Medium | P2 | High | Channel Manager (`/channel-manager`), Sales Channels (`/sales-channels`), `lib/apps.ts` |
| `AUD-010` | `Apartment.tsx` ผสมวันสิ้นสุดสัญญาแบบ inclusive กับ exclusive ในหน้าเดียวกัน และข้อความแบนเนอร์ขัดแย้ง | UX | Medium | P2 | High | Apartments (`/apartments`), `Apartment.tsx` |
| `AUD-011` | Public Self Check-in (`/checkin/:token`) และ `GuestLaundryCard` ใช้ `call()` แทน `callGuest()` พร้อม error handling ที่กลืนข้อผิดพลาด | Integration | Medium | P2 | High | Public Check-in (`/checkin/:token`), Guest Laundry |
| `AUD-012` | ขาด `.catch()` / error state ในหน้าหลัก (`Guests`, `TapeChart`, `BookingDialog`, `AppShell`), ปุ่ม Approve ใน `Payables` ขาด submit lock และ `Login` เหมา error ทุกแบบเป็นรหัสผ่านผิด | UX | Medium | P2 | High | `Login`, `Guests`, `TapeChart`, `BookingDialog`, `AppShell`, `Payables` |
| `AUD-013` | 56 จาก 92 หน้าของพนักงานไม่มี client-side route/role guard, `AccountMenu` แสดง Settings ให้ทุกบทบาท และ `Payables` ดึง API ก่อนเช็ก `canEnter` | Permission | Medium | P2 | High | `App.tsx`, `AppShell.tsx`, `Payables.tsx`, 56 staff screens |
| `AUD-014` | การใช้ `window.prompt()`/`window.alert()` ใน Credit Note และ Reports พร้อมปัญหา a11y ใน `Sheet`, nested `<main>` ใน `TM30Review` และ `<tr>` ใน `OrderHistory` | UI / UX | Medium | P2 | High | `FolioView`, `Reports`, `Sheet`, `TM30Review`, `OrderHistory` |
| `AUD-015` | ลิงก์เสียและ `<a href="/assistant">` ใน `Developers.tsx`, สคริปต์ `beds24-check.mjs` พังหลัง PR #15 และช่องว่าง i18n / English leaks / branding เก่า | UI | Low | P3 | High | `Developers`, `beds24-check.mjs`, `HotelFinance`, `Payables`, `BookingEngine`, `Beds24Onboarding` |

### Suspected Findings (2 รายการ — แยกต่างหาก)

| ID | ปัญหาที่สงสัย | ประเภท | Severity | Priority | Confidence | หน้าที่เกี่ยวข้อง |
|---|---|---|---|---|---|---|
| `AUD-S01` | `apartment-work-browser-check.mjs` ค้างเกิน 75 วินาทีระหว่างรัน Playwright ในเครื่อง local | Functional | Medium | P2 | Medium | Apartment Work Orders (`frontend/scripts/apartment-work-browser-check.mjs`) |
| `AUD-S02` | ความถูกต้องของ live Frappe/MariaDB transactions, realtime sockets และ external integrations ยังไม่ได้รับการยืนยันใน runtime จริง | Integration | High | P1 | Low | EOD/Night Audit, POS KDS, Folio SQL, Beds24, TTLock, WhatsApp |

---

## 6. Detailed Findings

### Confirmed Findings

#### [AUD-001] `kamra.api.refund_folio_payment` ไม่มี `@require_perm` / `@require_roles` และไม่มีการตรวจ property scope

- **ประเภท:** Permission
- **สถานะ:** Confirmed
- **Severity:** Critical
- **Priority:** P0
- **Confidence:** High
- **หน้า / Route / Module:** Folio (`/folio/:id`), `kamra/api.py`
- **Role ที่ได้รับผลกระทบ:** ผู้ใช้ที่ล็อกอินทุกบทบาท (รวมถึง `Housekeeping`, `Owner`, `Revenue Manager`, `F&B`, `Banquet` และผู้ใช้ที่ถูกจำกัดสิทธิ์เฉพาะบาง Property)
- **เงื่อนไขก่อนเกิดปัญหา:** มีผู้ใช้ที่ล็อกอินเข้าสู่ระบบและทราบหรือเดาชื่อเอกสาร `Folio` (เช่น `FOL-...`)
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. เรียก `POST /api/method/kamra.api.refund_folio_payment` ด้วยพารามิเตอร์ `folio`, `amount`, `mode`, `reason`
  2. `kamra/api.py:1852-1903` ประกาศเฉพาะ `@frappe.whitelist(methods=["POST"])` โดยไม่มี `@require_perm("Folio", "bill")` หรือ decorator ตรวจสิทธิ์ใดๆ
  3. ฟังก์ชันส่งต่อไปยัง `_refund_folio_payment()` (`kamra/api.py:1905-2039`) ซึ่งล็อกแถว Folio ด้วย `SELECT ... FOR UPDATE`, ตรวจสอบ `idempotency_key` (และคืนค่า `balance` ทันทีหากซ้ำ), โหลดเอกสารผ่าน `frappe.get_doc("Folio", folio)` และคำนวณยอดชำระ/ยอดค้างโดยไม่มีการตรวจบทบาทหรือ `assert_property_access(folio_doc.property)`
- **Expected Behavior:** อ้างอิง `kamra/tests/rbac_baseline.json:814-821` และ `kamra/tests/test_rbac.py` — endpoint `kamra.api.refund_folio_payment` ต้องจำกัดสิทธิ์ผ่าน `@require_perm("Folio", "bill")` (อนุญาตเฉพาะ `Finance`, `Front Desk`, `Hotel Admin`, `Kamra Agent`, `System Manager`, `Administrator` ตามค่าเริ่มต้นและปรับแต่งได้ผ่าน Role Permission Manager) และบังคับตรวจ property scope ของผู้ใช้ก่อนอ่านหรือแก้ไขเอกสาร
- **Actual Behavior:** ผู้ใช้ที่ล็อกอินใดๆ สามารถเรียก endpoint ได้โดยตรง เกิดการ lock แถว Folio, อ่านสถานะ/ยอดชำระ/ยอดค้างผ่าน response หรือข้อความ error, bypass การเพิกถอนสิทธิ์ `Folio.bill` และ bypass การแยกสิทธิ์ระหว่าง Property (`_enforce_property_scope`)
- **Evidence:** (`Static evidence`)
  - `kamra/api.py:1852-1903` (`refund_folio_payment` ขาด decorator สิทธิ์)
  - `kamra/api.py:1905-2039` (`_refund_folio_payment` ไม่มี role/property check)
  - `kamra/tests/rbac_baseline.json:814-821` (กำหนดสิทธิ์ที่คาดหวังสำหรับ `api.refund_folio_payment`)
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** ความเสี่ยงสูงด้านการรั่วไหลข้อมูลการเงินข้าม Property, การทำรายการคืนเงินโดยผู้ไม่มีสิทธิ์ หรือการโจมตี lock แถว Folio จากบัญชีระดับล่าง (เช่น พนักงานแม่บ้านหรือเจ้าของห้องชุด) และทำให้ชุดทดสอบ `test_rbac.py:test_defaults_match_the_old_role_lists` ล้มเหลว
- **สาเหตุ:** ยืนยันจากโค้ดว่าลืมใส่ `@require_perm("Folio", "bill")` (และไม่ได้เรียก `assert_property_access` ด้านใน `_refund_folio_payment`) เมื่อเทียบกับ endpoint การเงินข้างเคียง
- **แนวทางแก้ไข:**
  1. เพิ่ม `@require_perm("Folio", "bill")` บน `kamra.api.refund_folio_payment` ใน `kamra/api.py`
  2. เรียก `assert_property_access(doc.property)` ภายใน `_refund_folio_payment` ก่อนคืนข้อมูลหรือแก้ไขเอกสาร เพื่อป้องกัน cross-property access ในกรณีที่ไม่ได้ส่งพารามิเตอร์ `property` มาใน request
  3. ตรวจสอบให้แน่ใจว่าทั้งเส้นทาง replay `idempotency_key` และ error path ไม่เปิดเผยยอดเงินก่อนผ่านการตรวจสิทธิ์และ property scope
- **Acceptance Criteria:**
  - บัญชี `Housekeeping`, `Owner`, `F&B`, `Revenue Manager` เรียก `kamra.api.refund_folio_payment` แล้วได้รับ HTTP 403 (`PermissionError`) โดยไม่มีข้อมูลยอดเงินหรือชื่อ Folio รั่วใน response
  - บัญชีที่มีสิทธิ์ `Folio.bill` ใน Property A เรียกคืนเงินบน Folio ของ Property B แล้วถูกปฏิเสธด้วย `PermissionError`
  - `bench run-tests --module kamra.tests.test_rbac` ผ่านครบทุกกรณี
- **Regression Checks:** การคืนเงินผ่าน `FolioView.tsx` โดย `Front Desk` และ `Finance`, การ replay ด้วย `idempotency_key` ของผู้ใช้ที่มีสิทธิ์, การปรับสิทธิ์ใน Role Permission Manager

---

#### [AUD-002] `HkApp` (`/hk`) ล้มเหลวบน property ที่ไม่ใช่ demo, ไม่มี `.catch()`, ไม่โหลด locale และไม่จัดการ session expired

- **ประเภท:** Functional / Integration
- **สถานะ:** Confirmed
- **Severity:** High
- **Priority:** P0
- **Confidence:** High
- **หน้า / Route / Module:** Housekeeping Mobile App (`/hk`), `frontend/src/App.tsx`, `frontend/src/screens/HkApp.tsx`, `frontend/src/lib/api.ts`
- **Role ที่ได้รับผลกระทบ:** `Housekeeping` (และผู้ดูแลที่เปิด `/hk` บนมือถือ)
- **เงื่อนไขก่อนเกิดปัญหา:** พนักงานแม่บ้านล็อกอินเข้าโรงแรมจริงที่ไม่ได้ชื่อ `"Kamra Demo Palace"` และเปิดหน้า `/hk` โดยตรง (หรือผ่าน bookmark/home screen shortcut บนมือถือ โดยยังไม่เคยเข้า `AppShell`)
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. `frontend/src/App.tsx:220` mount `<Route path="/hk" element={<HkApp />} />` ไว้นอก `<AppShell />`
  2. `frontend/src/screens/HkApp.tsx:110-114` เรียก `call("kamra.api.hk_queue", { property: getCurrentProperty() }).then(setData)` โดยไม่เคยเรียก `myProperties()` เพื่อเซ็ต property จริงของบัญชี
  3. `frontend/src/lib/api.ts:550, 560` กำหนด `DEMO_PROPERTY = "Kamra Demo Palace"` เป็นค่า default ของ `getCurrentProperty()` เมื่อยังไม่มีค่าใน `localStorage`
  4. คำสั่ง `.then(setData)` ที่ `HkApp.tsx:110-114` ไม่มี `.catch(...)` ทำให้เมื่อ backend ปฏิเสธ property `"Kamra Demo Palace"` (403/404) หรือเครือข่ายหลุด จะเกิด unhandled promise rejection และหน้าจอค้างอยู่บนสถานะโหลด (`!data`) ตลอดไป
  5. `HkApp` ไม่เรียก `loadLocale()` (`cur()` จะว่างหรือใช้ค่าเก่า), ไม่ฟัง event `kamra:auth-error` ระหว่าง polling ทุก 20 วินาที และใช้ `alert()` ที่ `HkApp.tsx:151`
- **Expected Behavior:** พนักงานแม่บ้านสามารถเปิด `/hk` บนโรงแรมจริงได้ทันที แสดงคิวทำความสะอาดของ property ที่ตนมีสิทธิ์ แสดงสกุลเงิน/ภาษาที่ถูกต้อง แจ้ง error พร้อมปุ่มลองใหม่เมื่อโหลดล้มเหลว และนำกลับไปหน้า `/login` เมื่อ session หมดอายุ (Assumption A1 + มาตรฐาน `AppShell`)
- **Actual Behavior:** ส่งคำขอไปยัง `"Kamra Demo Palace"` บนเครื่อง/เบราว์เซอร์ใหม่ ทำให้ล้มเหลวและค้างหน้าโหลดถาวร ไม่มีข้อความแจ้งเตือน ไม่มีระบบ redirect เมื่อ session หมดอายุ
- **Evidence:** (`Static evidence`)
  - `frontend/src/App.tsx:220`
  - `frontend/src/screens/HkApp.tsx:110-114, 151`
  - `frontend/src/lib/api.ts:550, 560`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** พนักงานแม่บ้านในโรงแรมจริงไม่สามารถเปิดแอปมือถือ `/hk` เพื่อดูและอัปเดตสถานะห้องได้ หากเปิดจากลิงก์ `/hk` โดยตรงบนมือถือเครื่องใหม่
- **สาเหตุ:** ยืนยันจากโค้ดว่า `HkApp` ถูกแยกออกนอก `AppShell` เพื่อให้หน้าจอเต็มจอมือถือ แต่ไม่ได้ยก bootstrap logic (`myProperties()`, `loadLocale()`, `kamra:auth-error` listener) และ error boundary/state ตามมาด้วย
- **แนวทางแก้ไข:**
  1. สร้าง bootstrap hook ร่วม (เช่น `useStandaloneStaffBootstrap`) หรือเรียก `myProperties()` และ `loadLocale()` ก่อนเรียก `kamra.api.hk_queue` ใน `HkApp.tsx` (หากผู้ใช้มีหลาย property ให้แสดงตัวเลือกสลับ property บน header)
  2. เพิ่ม `.catch((e) => setError(serverError(e)))` พร้อม UI แสดงข้อผิดพลาดและปุ่ม "ลองใหม่" แทนการค้างหน้าโหลด
  3. ฟัง event `kamra:auth-error` เพื่อ redirect ไป `/login` เมื่อ session หมดอายุ และหยุด interval polling
  4. เปลี่ยน `alert()` ที่ `HkApp.tsx:151` เป็น inline error banner หรือ toast ในหน้าจอ
- **Acceptance Criteria:**
  - เปิด `/hk` ในเบราว์เซอร์ใหม่ (clear `localStorage`) ด้วยบัญชี `Housekeeping` ของโรงแรมที่ไม่ใช่ `"Kamra Demo Palace"` → โหลดคิวห้องของโรงแรมนั้นได้สำเร็จ
  - จำลอง API error 500/offline → แสดงข้อความผิดพลาดและปุ่ม Retry ไม่ค้าง spinner
  - จำลอง HTTP 401/403 session expired ระหว่าง polling → redirect ไป `/login`
- **Regression Checks:** การอัปเดตสถานะห้องใน `/hk`, การสลับ property ใน `AppShell` แล้วเข้า `/hk`, การแสดงผลบนจอมือถือ

---

#### [AUD-003] 87 backend endpoints (รวม `edit_folio_charge` ใน PR #22) ยังใช้ `@require_roles` แบบเก่าขัดกับ `test_rbac.py` และ Role Permission Manager

- **ประเภท:** Permission
- **สถานะ:** Confirmed
- **Severity:** High
- **Priority:** P1
- **Confidence:** High
- **หน้า / Route / Module:** Backend APIs (`kamra/api.py`, `kamra/ledger.py`, `kamra/receivables.py`, `kamra/recreation.py`, `kamra/owners.py`, `kamra/housekeeping.py`, `kamra/banquet_ops.py` และโมดูลอื่นรวม 87 endpoints)
- **Role ที่ได้รับผลกระทบ:** `Hotel Admin` / `System Manager` ที่ปรับสิทธิ์ผ่าน Role Permission Manager และ Custom Roles ทุกบทบาท
- **เงื่อนไขก่อนเกิดปัญหา:** ผู้ดูแลระบบเพิ่มหรือถอนสิทธิ์บน DocType ผ่าน Role Permission Manager (เช่น ให้ custom role "Night Cashier" มีสิทธิ์ `Folio.bill` หรือถอนสิทธิ์แก้ไขจาก `Front Desk`)
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. `kamra/authz.py:430-432` และ `kamra/tests/test_rbac.py:154-169` (`test_no_endpoint_uses_a_fixed_role_list`) ระบุชัดเจนว่าห้ามใช้ `@require_roles` กับ endpoint ใดๆ
  2. จากการสแกน AST ทั้งโฟลเดอร์ `kamra/` พบ **87 endpoints** ที่ยังคงใช้ `@require_roles(...)` รวมถึง endpoint การเงินและบัญชีที่สำคัญ เช่น:
     - `kamra/api.py:2156` (`correct_folio_charge`)
     - `kamra/api.py:2263` (`edit_folio_charge` — เพิ่งเพิ่มใน commit `fb9f1c15e` / PR #22)
     - `kamra/api.py:3287` (`post_discount`)
     - `kamra/ledger.py:1310, 1368, 1445`
     - `kamra/receivables.py:496`
     - และกลุ่ม endpoints ใน `owners.py`, `recreation.py`, `housekeeping.py`, `banquet_ops.py`
- **Expected Behavior:** อ้างอิง `kamra/tests/test_rbac.py:154-169` — ทุก authenticated endpoint ต้องใช้ `@require_perm(doctype, action)` เพื่อให้สิทธิ์ควบคุมได้จาก Role Permission Manager ที่จุดเดียวและสอดคล้องกับ `allowed()` ฝั่ง frontend
- **Actual Behavior:** การแก้ไขสิทธิ์ใน Role Permission Manager ไม่มีผลกับ 87 endpoints เหล่านี้ (custom roles ถูกปฏิเสธแม้ได้รับสิทธิ์แล้ว และ role เดิมที่ถูกถอนสิทธิ์ยังเรียก endpoint ได้อยู่) และทำให้ test suite `test_rbac.py` ล้มเหลว
- **Evidence:** (`Static evidence`)
  - `kamra/authz.py:430-432`
  - `kamra/tests/test_rbac.py:154-169`
  - ตัวอย่างจุดที่พบ: `kamra/api.py:2156, 2263, 3287`, `kamra/ledger.py:1310, 1368, 1445`, `kamra/receivables.py:496` (รวมทั้งสิ้น 87 endpoints จาก AST scan)
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** ระบบจัดการสิทธิ์แบบปรับแต่งเอง (Role Permission Manager) ใช้งานได้ไม่จริงในส่วนการเงิน/Folio/Ledger/Recreation/Owners และเสี่ยงให้สิทธิ์คลาดเคลื่อนระหว่างปุ่มบน UI (`allowed()`) กับการตรวจจริงที่ backend
- **สาเหตุ:** มีการย้ายไป `@require_perm` ยังไม่ครบทั้ง codebase และฟีเจอร์ใหม่ (`edit_folio_charge`) คัดลอกรูปแบบ `@require_roles` มาจาก `correct_folio_charge`
- **แนวทางแก้ไข:**
  1. ย้ายกลุ่ม endpoint การเงินและบัญชี (`edit_folio_charge`, `correct_folio_charge`, `post_discount`, `ledger.py`, `receivables.py`) เป็น `@require_perm(...)` ก่อนเป็นลำดับแรก
  2. ทยอยย้าย endpoint ที่เหลือทั้งหมดให้ครบ 87 รายการ และอัปเดต `rbac_baseline.json` หากมี endpoint ใหม่
  3. บังคับรัน `kamra.tests.test_rbac` ใน CI pipeline เพื่อป้องกันการเพิ่ม `@require_roles` ใหม่ในอนาคต
- **Acceptance Criteria:**
  - AST scan พบจำนวน `@require_roles` เท่ากับ 0
  - `bench run-tests --module kamra.tests.test_rbac` ผ่านทั้งหมด (รวม `test_no_endpoint_uses_a_fixed_role_list`)
- **Regression Checks:** ทดสอบสิทธิ์ทั้ง built-in roles และ custom role บน Folio, Ledger, Receivables, Recreation, Housekeeping, Banquet และ Unit Owners

---

#### [AUD-004] `Recreation.tsx` ส่ง `slot_minutes` ไปยัง `kamra.recreation.save_facility` แต่ backend ไม่รับและทิ้งค่าโดยไม่แจ้งเตือน

- **ประเภท:** Functional
- **สถานะ:** Confirmed
- **Severity:** High
- **Priority:** P1
- **Confidence:** High
- **หน้า / Route / Module:** Recreation (`/recreation`), `frontend/src/screens/Recreation.tsx`, `kamra/recreation.py`
- **Role ที่ได้รับผลกระทบ:** `Hotel Admin`, `Recreation`
- **เงื่อนไขก่อนเกิดปัญหา:** ผู้ดูแลระบบสร้างหรือแก้ไขสิ่งอำนวยความสะดวกประเภทสระว่ายน้ำหรือสนามกีฬาในหน้า Recreation และกรอกระยะเวลารอบ (`Session minutes`, เช่น `60`)
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. `frontend/src/screens/Recreation.tsx:254-263` รับค่า `facSlot` (`"Session minutes (pool or court slots, 0 for none)"`) และส่ง `slot_minutes: Number(facSlot) || 0` เข้า `call("kamra.recreation.save_facility", ...)`
  2. `kamra/recreation.py:162-186` ประกาศ signature ของ `save_facility(...)` โดยไม่มีพารามิเตอร์ `slot_minutes` และไม่ได้ใส่ `slot_minutes` ลงใน `payload` ที่บันทึกเข้าเอกสาร `Recreation Facility`
  3. ขณะที่ DocType `kamra/kamra/doctype/recreation_facility/recreation_facility.json:16, 84` มีฟิลด์ `slot_minutes` และ `kamra/recreation.py:135, 487, 541` อ่านค่า `slot_minutes` ไปคำนวณรอบเวลาการจองจริง
- **Expected Behavior:** เมื่อผู้ใช้กรอกค่า `slot_minutes` ในฟอร์มสร้าง/แก้ไข Facility แล้วกดบันทึก ค่าต้องถูกบันทึกลง `Recreation Facility.slot_minutes` และแสดงผลกลับมาถูกต้องเมื่อโหลดหน้าใหม่
- **Actual Behavior:** คำขอสำเร็จโดยไม่มี error แต่ค่า `slot_minutes` ถูกทิ้งเงียบๆ และกลายเป็น 0 เสมอ (ไม่สามารถเปิดใช้ระบบจองตามรอบเวลาผ่านหน้า UI ได้)
- **Evidence:** (`Static evidence`)
  - `frontend/src/screens/Recreation.tsx:254-263`
  - `kamra/recreation.py:135, 162-186, 487, 541`
  - `kamra/kamra/doctype/recreation_facility/recreation_facility.json:16, 84`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** โรงแรมไม่สามารถตั้งค่ารอบเวลาของสระว่ายน้ำ/สนามกีฬา/สปาผ่าน UI ได้ ผู้ใช้เข้าใจว่าบันทึกแล้วแต่ระบบจองตามรอบเวลาไม่ทำงาน
- **สาเหตุ:** ยืนยันจากโค้ดว่าพารามิเตอร์ `slot_minutes` ตกหล่นในฟังก์ชัน `save_facility` และ Frappe ignore extra kwargs ที่ไม่ตรงกับ signature (หรือไม่ได้ map เข้า `payload`)
- **แนวทางแก้ไข:**
  1. เพิ่มพารามิเตอร์ `slot_minutes: int | None = None` ใน `kamra/recreation.py:save_facility`
  2. Validate ค่า (`>= 0`, เป็นจำนวนเต็มที่สมเหตุสมผล เช่น `0` หรือ `5..480`) และบันทึก `payload["slot_minutes"] = int(slot_minutes or 0)`
  3. ส่งคืน `slot_minutes` ใน response ของรายการ Facility เพื่อให้ฟอร์มแก้ไขโหลดค่าเดิมกลับมาแสดงได้ถูกต้อง
- **Acceptance Criteria:**
  - สร้าง Facility ใหม่พร้อม `slot_minutes = 60` → reload หน้า → ค่าแสดงเป็น `60` และหน้าจองรอบเวลาแบ่งช่องทุก 60 นาที
  - แก้ไขเป็น `0` หรือ `45` → บันทึกและอัปเดตถูกต้อง; ค่าติดลบถูกปฏิเสธด้วย validation error
- **Regression Checks:** การสร้าง/แก้ไข Facility ใน `Recreation.tsx`, การจองรอบเวลา (`book_slot`) และการคำนวณช่องว่างเวลาใน `kamra/recreation.py`

---

#### [AUD-005] `visibleApps()` ละเลย `always: true` ทำให้บทบาท `Owner` ถูกซ่อนแอป "My units" เมื่อเปิดใช้ `enabled_modules` และ `Home()` ไม่ส่ง `modules`/`can`

- **ประเภท:** Permission / UX
- **สถานะ:** Confirmed
- **Severity:** High
- **Priority:** P1
- **Confidence:** High
- **หน้า / Route / Module:** AppShell Navigation, Home (`/`), `frontend/src/lib/apps.ts`, `frontend/src/App.tsx`, `frontend/src/AppShell.tsx`
- **Role ที่ได้รับผลกระทบ:** `Owner` (เจ้าของห้องชุด/วิลลา) และพนักงานทุกบทบาทที่เปิดหน้า `/` บน property ที่ตั้งค่า `enabled_modules`
- **เงื่อนไขก่อนเกิดปัญหา:** โรงแรมเปิดใช้งานการเลือกโมดูล (`enabled_modules` มีค่าไม่ว่าง เช่น ผ่าน Setup Wizard หรือ Settings → Modules)
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. `frontend/src/lib/apps.ts:121-123, 466-477` กำหนด `always: true` บนแอป `unit-owners` พร้อมคอมเมนต์ระบุว่า *"Unit owners are not a module a hotel turns off"*
  2. แต่ฟังก์ชัน `visibleApps(roles, modules, can)` ที่ `frontend/src/lib/apps.ts:519-525` กรองโมดูลด้วยเงื่อนไข `(!modules?.length || modules.includes(a.id))` โดยไม่ได้เช็ก `a.always ||`
  3. เมื่อ `enabled_modules` ไม่รวม `"unit-owners"` (ซึ่งไม่มีให้เลือกเปิดใน module toggles) แอป `unit-owners` จะถูกกรองทิ้งทั้งหมด ทำให้ `AppShell.tsx:490, 713` ได้ `currentApp = undefined` และบทบาท `Owner` ไม่เห็นเมนูนำทางใดๆ
  4. นอกจากนี้ `Home()` ใน `frontend/src/App.tsx:139-145` เรียก `visibleApps(roles)` โดยไม่ส่ง `modules` และ `can` และไม่ได้ตรวจ `item.perm` ทำให้ redirect แรกหลังล็อกอินอาจพาผู้ใช้ไปยังหน้าที่ถูกปิดโมดูลหรือไม่มีสิทธิ์
- **Expected Behavior:** แอปที่มี `always: true` (เช่น `unit-owners`) ต้องแสดงเสมอเมื่อผู้ใช้มีบทบาทที่ตรงกันไม่ว่า `enabled_modules` จะตั้งค่าไว้อย่างไร และหน้า `Home()` ต้องเลือกหน้าเริ่มต้นจากแอปและรายการเมนูที่ผู้ใช้มีสิทธิ์และเปิดใช้งานจริง
- **Actual Behavior:** บทบาท `Owner` สูญเสียเมนู "My units" เมื่อโรงแรมตั้งค่า `enabled_modules` และ `Home()` อาจ redirect ไปยังหน้า/โมดูลที่ปิดอยู่
- **Evidence:** (`Static evidence`)
  - `frontend/src/lib/apps.ts:121-123, 466-477, 519-525`
  - `frontend/src/App.tsx:139-145`
  - `frontend/src/AppShell.tsx:490, 713`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** เจ้าของห้องชุด/วิลลา (`Owner`) ที่ล็อกอินเข้าพอร์ทัลไม่เห็นแถบเมนูและไม่สามารถนำทางใช้งานพอร์ทัลได้บน property ที่เปิดใช้ `enabled_modules`
- **สาเหตุ:** ยืนยันจากโค้ดว่าเพิ่ม property `always: true` บนนิยามแอปแต่ลืมนำไปใช้ในเงื่อนไข filter ของ `visibleApps()` และ `Home()` ไม่ได้อ่าน `modules`/`can` จาก `useAuth()`
- **แนวทางแก้ไข:**
  1. แก้ไขเงื่อนไขใน `visibleApps()` (`frontend/src/lib/apps.ts:519-525`) ให้เป็น `(a.always || !modules?.length || modules.includes(a.id))`
  2. อัปเดต `Home()` ใน `frontend/src/App.tsx:139-145` ให้ส่ง `modules` และ `can` (หรือ `allowed`) เข้า `visibleApps()` และเลือกรายการแรกที่ผู้ใช้มีสิทธิ์เข้าถึงจริง
- **Acceptance Criteria:**
  - บัญชี `Owner` ล็อกอินบน property ที่ตั้ง `enabled_modules = ["front-desk", "finance"]` → เห็นแอป "My units" และถูกพาไปยังหน้า Owner portal อย่างถูกต้อง
  - บัญชีที่มีสิทธิ์จำกัดเปิด `/` → ถูกพาไปยังหน้าที่เข้าถึงได้โดยไม่เจอหน้า Permission Denied
- **Regression Checks:** การเปลี่ยนแอปใน `AppShell` ของทุกบทบาท, การเปิด/ปิดโมดูลใน Settings → Modules, การเปิด `/` หลังล็อกอิน

---

#### [AUD-006] `edit_folio_charge` (PR #22) แก้ไขแถว `Folio Charge` แบบ in-place ขัดหลัก append-only, ลง ledger ผิดวัน/ข้ามกรณี `delta == 0` และ UI ไม่ตรง backend

- **ประเภท:** Data / Functional
- **สถานะ:** Confirmed
- **Severity:** High
- **Priority:** P1
- **Confidence:** High
- **หน้า / Route / Module:** Folio (`/folio/:id`), `frontend/src/screens/FolioView.tsx`, `kamra/api.py`
- **Role ที่ได้รับผลกระทบ:** `Front Desk`, `Finance`, `Hotel Admin`
- **เงื่อนไขก่อนเกิดปัญหา:** ผู้ใช้แก้ไขรายการ manual charge ใน Folio ที่เปิดอยู่ (โดยเฉพาะรายการที่ถูกบันทึกไว้ก่อนหน้านี้คนละ business date, รายการที่มีการเปลี่ยนแปลงอัตราภาษีโดยยอดรวมเท่าเดิม หรือรายการที่เคยถูกปรับปรุงผ่าน `correct_folio_charge` มาก่อน)
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. **ขัดหลัก Append-Only & วันที่บัญชีไม่ตรง:** `kamra/api.py:2261-2380` (`edit_folio_charge`) แก้ไขค่า `orig.qty`, `orig.rate`, `orig.amount`, `orig.gst_rate`, `orig.gst_amount` ทับแถว `Folio Charge` เดิมโดยตรง (ขัดกับ `architecture.md:61` ที่กำหนดให้ Folio เป็น append-only) และลงรายการ ledger delta เดียวที่ `business_date = today` แม้ว่ารายการเดิมจะอยู่คนละ business date (ทำให้ยอดรายวันของวันเดิมใน Folio ไม่ตรงกับ Ledger)
  2. **ช่องว่างเมื่อ `delta == 0`:** หากผู้ใช้เปลี่ยน `rate` และ `gst_rate` สวนทางกันจนยอดรวม (`amount + gst_amount`) เท่าเดิม (`delta == 0`) โค้ดจะไม่ลงรายการปรับปรุงใน Ledger เลย ทั้งที่สัดส่วนรายได้ก่อนภาษีกับภาษีขายเปลี่ยนไป
  3. **UI/Backend mismatch บนแถวที่เคย correct:** `frontend/src/screens/FolioView.tsx:1143-1150` (`canEditLine`) ตรวจเฉพาะ `!c.corrects_row` แต่ไม่ได้ตรวจ `!folio.charges.some((r) => r.corrects_row === c.name)` ขณะที่ backend (`kamra/api.py:2292`) ปฏิเสธแถวต้นทางที่ถูก correct ไปแล้ว ทำให้ UI แสดงปุ่มแก้ไขที่กดแล้วล้มเหลวเสมอ
  4. **ปัญหา UI ใน modal แก้ไข (`FolioView.tsx`):**
     - บรรทัด `1349-1353`: hardcode ข้อความ `t("No VAT (0%)")` แทน `taxLabel()` (เช่น อินเดียใช้ GST ไม่ใช่ VAT) และหากรายการเดิมมี `gst_rate` ที่ไม่อยู่ใน `taxRates()` ตัวเลือกเดิมจะหลุดออกจาก `<select>`
     - บรรทัด `1369-1372`: แสดงยอด preview โดยไม่ใส่สัญลักษณ์สกุลเงิน `{cur()}`
     - บรรทัด `1312`: ปุ่มปิด `X` ไม่มี `aria-label`
- **Expected Behavior:** การแก้ไขรายการต้องรักษาความสอดคล้องของบัญชีและภาษีระหว่าง Folio กับ General/Guest Ledger (ตาม `architecture.md:61`), ปุ่มแก้ไขต้องซ่อนหรือปิดสำหรับแถวที่ backend ไม่อนุญาต, และ modal ต้องใช้ `taxLabel()`, รองรับ `gst_rate` เดิม, แสดงสกุลเงิน และมี `aria-label`
- **Actual Behavior:** แก้ไขแถวเดิมทับโดยตรง กระทบ audit trail/การกระทบยอดรายวัน/การแยกภาษี และ UI เปิดปุ่มแก้ไขบนแถวที่ backend ปฏิเสธ
- **Evidence:** (`Static evidence`)
  - `kamra/api.py:2261-2380` (โดยเฉพาะ line `2292` และส่วนอัปเดต `orig.*` / ledger `delta`)
  - `frontend/src/screens/FolioView.tsx:1143-1150, 1312, 1349-1353, 1369-1372`
  - `.cursor/skills/kamra-dev/architecture.md:61`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** รายงานภาษีขาย (VAT/GST) และรายงานรายได้รายวันใน Folio อาจไม่ตรงกับ General Ledger หลัง Night Audit ส่งผลต่อความถูกต้องทางบัญชีและการตรวจสอบย้อนหลัง
- **สาเหตุ:** ยืนยันจากโค้ดว่า PR #22 ใช้วิธีแก้แถวเดิมแบบ in-place แทนการสร้าง reversal + replacement row และลงเฉพาะ net delta ใน Guest Ledger
- **แนวทางแก้ไข:**
  1. **ด้านบัญชี/Backend (ตัดสินใจเชิงนโยบายกับ PO/Finance):**
     - แนวทางที่แนะนำ: เปลี่ยน `edit_folio_charge` ให้ใช้รูปแบบ append-only (สร้างรายการปรับกลับ + รายการใหม่ที่เชื่อม `corrects_row`) หรือหากยังต้องแก้ in-place สำหรับรายการในวันบัญชีปัจจุบันเท่านั้น ให้ **ห้ามแก้รายการที่อยู่ก่อน business date ปัจจุบัน (หลัง Night Audit)** และลง ledger adjustment แยกฐานรายได้กับภาษีเมื่อ `amount` หรือ `gst_amount` เปลี่ยน (แม้ net `delta == 0`)
  2. **ด้าน UI (`FolioView.tsx`):**
     - เพิ่มเงื่อนไข `!folio.charges.some((r) => r.corrects_row === c.name)` ใน `canEditLine`
     - แทนที่ `"No VAT (0%)"` ด้วย `taxLabel()` และเพิ่ม option สำหรับ `gst_rate` ปัจจุบันหากไม่อยู่ใน `taxRates()`
     - แสดง `{cur()}` ในยอด preview และเพิ่ม `aria-label={t("Close")}` ให้ปุ่ม `X`
- **Acceptance Criteria:**
  - รายการที่เคยถูก correct แล้วไม่แสดงปุ่ม Edit ใน `FolioView`
  - การเปลี่ยน `rate`/`gst_rate` ที่ทำให้ยอดรวมเท่าเดิมแต่ภาษีเปลี่ยน ยังคงอัปเดตบัญชีรายได้และภาษีใน Ledger ตรงกัน
  - ทดสอบบน property ที่ใช้ GST (IN) และ VAT (TH) แสดงป้ายภาษีและสัญลักษณ์สกุลเงินถูกต้อง และ `test_edit_folio_charge` ผ่านครบ
- **Regression Checks:** `FolioView.tsx` (Add charge, Edit charge, Correct charge, Payment, Refund, Print Invoice), Night Audit, รายงานภาษีและ Ledger

---

#### [AUD-007] ช่องโหว่ Spreadsheet Formula Injection ใน TM30 Excel Export (PR #22) และ CSV/XLS Export 5 หน้าจอ พร้อมปัญหา transport และ doc drift ของ TM30

- **ประเภท:** Data / Integration
- **สถานะ:** Confirmed
- **Severity:** High
- **Priority:** P1
- **Confidence:** High
- **หน้า / Route / Module:** TM30 Review (`/tm30`), `Guests`, `BanquetRegisters`, `UnitOwners`, `PosSidePanel`, `RoomsSetup`, `settings/cards`
- **Role ที่ได้รับผลกระทบ:** `Front Desk`, `Hotel Admin`, `Finance`, `Banquet`, `F&B`, `Owner` (ผู้ดาวน์โหลดไฟล์ไปเปิดใน Microsoft Excel / LibreOffice Calc)
- **เงื่อนไขก่อนเกิดปัญหา:** ข้อมูลที่กรอกโดยผู้เข้าพักหรือพนักงาน (เช่น ชื่อแขก, เลขพาสปอร์ต, หมายเหตุ, ชื่อรายการ) ขึ้นต้นด้วยอักขระสูตร `=`, `+`, `-`, `@`, `\t`, หรือ `\r` (เช่น กรอกผ่าน Public Self Check-in หรือ Booking Engine)
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. **TM30 Excel Export:** `kamra/tm30.py:289-299` เขียนค่า `name`, `passport`, `room`, `nationality` ลงในเซลล์ `openpyxl` โดยตรงโดยไม่ neutralize อักขระนำหน้าสูตร และ `kamra/tm30.py:306` / `frontend/src/lib/tm30.ts:67` นำชื่อ `property` มาประกอบเป็นชื่อไฟล์โดยไม่ sanitize อักขระพิเศษ/path separator
  2. **5 หน้าจอที่ข้าม `lib/csv.ts`:** แม้โปรเจกต์มี `frontend/src/lib/csv.ts` (`csvCell`) ที่ป้องกัน Formula Injection แล้ว แต่พบ 5 จุดที่สร้าง CSV/XLS เองโดยไม่ใช้ `csvCell`:
     - `frontend/src/screens/Guests.tsx:91-102`
     - `frontend/src/screens/BanquetRegisters.tsx:71-90`
     - `frontend/src/screens/UnitOwners.tsx:362-386`
     - `frontend/src/screens/pos/PosSidePanel.tsx:342-363` (ทั้ง CSV และ XML `.xls`)
     - `frontend/src/screens/RoomsSetup.tsx:91` และ `frontend/src/screens/settings/cards.tsx:950`
  3. **TM30 Transport, Race & Doc Drift:**
     - `frontend/src/lib/tm30.ts:39-50` ใช้ `fetch()` โดยตรง ไม่ผ่าน `postRaw()` จึงไม่มี stale-CSRF retry และไม่ dispatch `kamra:auth-error` เมื่อ session หมดอายุ
     - `frontend/src/screens/TM30Review.tsx:89-96` ฟังก์ชัน `exportExcel()` ไม่ได้ตรวจ `sequence.current` หรือ property/date ปัจจุบันหลัง async เสร็จ
     - `docs/tm30-review.md:31-36` ยังระบุว่าปิดการส่งออกไฟล์ (ไม่มีไฟล์/XLS fallback) ซึ่งขัดกับ `kamra/tm30.py:232` ที่เปิด `export_excel` แล้ว
- **Expected Behavior:** ทุกไฟล์ Excel/CSV ที่ส่งออกต้อง neutralize ค่า string ที่ขึ้นต้นด้วย `=`, `+`, `-`, `@`, `\t`, `\r` (รวมถึงใช้ `lib/csv.ts` เป็นมาตรฐานเดียวฝั่ง frontend), sanitize ชื่อไฟล์ดาวน์โหลด, ใช้ transport ที่จัดการ CSRF/session-expired ได้ และเอกสารนโยบายต้องตรงกับพฤติกรรมจริง
- **Actual Behavior:** ข้อมูลจากแขกภายนอกสามารถฝัง Excel formula ลงไฟล์ที่พนักงานดาวน์โหลดไปเปิดได้ และ TM30 export อาจล้มเหลวเมื่อ CSRF token เปลี่ยนโดยไม่ retry
- **Evidence:** (`Static evidence`)
  - `kamra/tm30.py:232, 289-299, 306`
  - `frontend/src/lib/tm30.ts:39-50, 67`
  - `frontend/src/screens/TM30Review.tsx:89-96`
  - `docs/tm30-review.md:31-36`
  - `frontend/src/lib/csv.ts` เทียบกับ `Guests.tsx:91-102`, `BanquetRegisters.tsx:71-90`, `UnitOwners.tsx:362-386`, `PosSidePanel.tsx:342-363`, `RoomsSetup.tsx:91`, `settings/cards.tsx:950`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** ช่องโหว่ Formula Injection (CSV/Excel Injection) บนเครื่องคอมพิวเตอร์ของพนักงาน Front Desk/บัญชี โดยเฉพาะข้อมูล TM30 และ Guests ที่มักมาจากแบบฟอร์มสาธารณะของแขก
- **สาเหตุ:** ยืนยันจากโค้ดว่าแต่ละหน้าจอสร้างตัวแปลง CSV แยกเองโดยไม่เรียก `lib/csv.ts`, ฝั่ง Python `tm30.py` ไม่ได้ sanitize cell string และ `lib/tm30.ts` เขียน `fetch` แยกจาก `api.ts`
- **แนวทางแก้ไข:**
  1. เพิ่ม helper sanitize cell string (เติม `'` นำหน้าหากขึ้นต้นด้วย `=`, `+`, `-`, `@`, `\t`, `\r`) และ sanitize filename ใน `kamra/tm30.py`
  2. เปลี่ยนหน้าจอทั้ง 5 แห่งให้ใช้ `csvCell` / `toCsv` จาก `frontend/src/lib/csv.ts` (และ escape XML/formula ใน `PosSidePanel.tsx`)
  3. ปรับ `frontend/src/lib/tm30.ts` ให้รองรับ CSRF retry และ dispatch `kamra:auth-error` เมื่อได้ 401/403 แบบเดียวกับ `api.ts` และเพิ่ม guard ใน `TM30Review.tsx:exportExcel()`
  4. อัปเดต `docs/tm30-review.md` ให้สอดคล้องกับการเปิด `export_excel`
- **Acceptance Criteria:**
  - แขกชื่อ `=HYPERLINK("http://example.com","click")` ส่งออกเป็น TM30 `.xlsx` และ CSV ในทุกหน้าจอ → เปิดใน Excel แล้วแสดงเป็นข้อความธรรมดา ไม่ประมวลผลเป็นสูตร
  - ชื่อ property ที่มีอักขระพิเศษ (เช่น `/`, `..`, `:`) ถูก sanitize ใน `Content-Disposition` filename
  - เพิ่ม unit test ตรวจ formula injection ใน `test_tm30.py` และ `csv-check.mjs`
- **Regression Checks:** การดาวน์โหลด TM30 `.xlsx`, การส่งออก CSV ใน `Guests`, `BanquetRegisters`, `UnitOwners`, `POS`, `RoomsSetup` และการจัดการชื่อภาษาไทย (UTF-8 BOM)

---

#### [AUD-008] `UtilityMeters` (`/apartment-meters`, PR #20) เปิดช่องแก้ไขให้ห้องว่างและห้องที่บันทึกแล้ว (immutable), ขาด race/unsaved guard และ backend มี N+1 query

- **ประเภท:** Functional / Performance / UX
- **สถานะ:** Confirmed
- **Severity:** High
- **Priority:** P1
- **Confidence:** High
- **หน้า / Route / Module:** Utility Meters (`/apartment-meters`), `frontend/src/screens/UtilityMeters.tsx`, `kamra/apartment_meters.py`
- **Role ที่ได้รับผลกระทบ:** `Front Desk`, `Finance`, `Hotel Admin`
- **เงื่อนไขก่อนเกิดปัญหา:** พนักงานเปิดหน้าบันทึกมิเตอร์น้ำ/ไฟทั้งอาคารที่มีทั้งห้องว่าง (ไม่มีสัญญาเช่า), ห้องที่เคยบันทึกเลขมิเตอร์ของวันนั้นไปแล้ว หรือสลับอาคาร/วันที่ระหว่างที่เครือข่ายช้า
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. **UI เปิดให้กรอกค่าในแถวที่ backend ห้ามบันทึก:** `frontend/src/screens/UtilityMeters.tsx:385-433` render ช่อง input ที่แก้ไขได้แม้ `room.lease === null` (ห้องว่าง ไม่มีสัญญา active เดี่ยว) และแม้ `room.reading_name !== null` (บันทึกไปแล้วสำหรับวันที่นั้น ซึ่ง backend `kamra/apartment_meters.py:100` ปฏิเสธการบันทึกซ้ำเพราะมิเตอร์เป็น immutable) ทำให้พนักงานกรอกข้อมูลทั้งแถวแล้วเพิ่งรู้ว่าบันทึกไม่ได้ตอนกด Save
  2. **Race Condition & Unsaved Changes:** `UtilityMeters.tsx:108-140` ไม่มีการใช้ request sequence counter หรือ `AbortController` เมื่อเปลี่ยน `property` หรือ `readingDate` (คำตอบที่ช้ากว่าของอาคาร A สามารถเขียนทับตารางของอาคาร B ได้), ไม่มีคำเตือนเมื่อมีข้อมูลที่ยังไม่บันทึกก่อนสลับวันที่/อาคาร และเมื่อผู้ใช้กรอกวันที่ไม่ถูกต้องตารางยังคงแสดงแถวเก่าโดยไม่เคลียร์
  3. **Backend N+1 & Full-History Load:** `kamra/apartment_meters.py:320-333, 392-398` โหลดเอกสาร `Apartment Lease` ย้อนหลังทั้งหมดทีละใบด้วย `frappe.get_doc()` ในลูป (N+1) และโหลด `Apartment Meter Reading` ย้อนหลังทั้งหมดของทั้ง property ทุกครั้งที่เปิดดูและบันทึก
- **Expected Behavior:** ห้องที่ไม่มี active lease หรือบันทึกเลขมิเตอร์ในวันที่เลือกแล้วต้องแสดงเป็น read-only พร้อมเหตุผลชัดเจน; การเปลี่ยนอาคาร/วันที่ต้องยกเลิกผลลัพธ์จาก request เก่าและเตือนเมื่อมีข้อมูลค้างบันทึก; backend ต้องดึงเฉพาะสัญญาที่ครอบคลุมวันที่ที่ขอและอ่านเลขมิเตอร์ล่าสุดแบบ query เดียว (Assumption A1)
- **Actual Behavior:** พนักงานพิมพ์เลขมิเตอร์ลงห้องว่างหรือห้องที่บันทึกแล้วได้แล้วค่อยเจอ error ตอนกด Save; เสี่ยงตารางสลับอาคารเมื่อ response มาไม่เรียงลำดับ; และประสิทธิภาพจะเสื่อมลงเมื่อจำนวนสัญญาและประวัติมิเตอร์สะสมมากขึ้น
- **Evidence:** (`Static evidence`)
  - `frontend/src/screens/UtilityMeters.tsx:108-140, 385-433`
  - `kamra/apartment_meters.py:100, 320-333, 392-398`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** พนักงานเสียเวลาคีย์เลขมิเตอร์ลงแถวที่บันทึกไม่ได้จริง เสี่ยงสับสนข้อมูลข้ามอาคาร และหน้าจอจะช้าลงอย่างมากเมื่ออพาร์ตเมนต์เปิดใช้งานต่อเนื่องหลายเดือน/หลายปี
- **สาเหตุ:** ยืนยันจากโค้ดว่าฝั่ง UI ไม่ได้ผูกสถานะ `disabled`/`readOnly` กับ `room.lease` และ `room.reading_name`, ขาด sequence guard แบบที่ใช้ใน `TM30Review.tsx` และ backend โหลดประวัติทั้งหมดมา filter ใน Python
- **แนวทางแก้ไข:**
  1. ปิดการแก้ไข (`disabled` / read-only display) สำหรับแถวที่ `room.lease === null` หรือ `room.reading_name !== null` พร้อม badge อธิบายสถานะ ("ว่าง" / "บันทึกแล้ว")
  2. เพิ่ม `seqRef` ใน `UtilityMeters.tsx` เพื่อละทิ้ง response ที่ล้าสมัย เคลียร์ตารางเมื่อวันที่ไม่ถูกต้อง และแจ้งเตือนเมื่อมี dirty rows ก่อนเปลี่ยนวัน/อาคาร
  3. ปรับ `kamra/apartment_meters.py` ให้ filter `Apartment Lease` ด้วยช่วงวันที่ใน SQL (`from_date <= reading_date`) และใช้ SQL/grouped query ดึงเลขมิเตอร์ล่าสุดต่อห้องแทนการโหลดเอกสารย้อนหลังทั้งหมดแบบ N+1
- **Acceptance Criteria:**
  - ห้องว่างและห้องที่บันทึกมิเตอร์ของวันนั้นแล้วไม่สามารถพิมพ์แก้ไขได้ และแสดงสถานะชัดเจน
  - เปลี่ยน property หรือวันที่เร็วๆ ติดกัน → แสดงข้อมูลของตัวเลือกล่าสุดเสมอ
  - `test_apartment_meters.py` ผ่านทั้งหมดพร้อมเพิ่ม test สำหรับจำนวนสัญญา/ประวัติจำนวนมาก
- **Regression Checks:** การบันทึกมิเตอร์รายห้องใน `Apartment.tsx`, การบันทึกมิเตอร์ทั้งอาคารใน `UtilityMeters.tsx`, การคำนวณค่าน้ำ/ไฟในบิลอพาร์ตเมนต์

---

#### [AUD-009] บทบาท `Revenue Manager` เห็นเมนู `Channel Manager` และ `Sales Channels` แต่ถูกบล็อกสิทธิ์เข้าหน้าทั้งคู่ และหน้า `Sales Channels` แสดงข้อความ MOCK-only ในเมนู production

- **ประเภท:** Permission / UX
- **สถานะ:** Confirmed
- **Severity:** Medium
- **Priority:** P2
- **Confidence:** High
- **หน้า / Route / Module:** Channel Manager (`/channel-manager`), Sales Channels (`/sales-channels`), `frontend/src/lib/apps.ts`, `frontend/src/screens/ConfiguredScreen.tsx`, `frontend/src/screens/SalesChannels.tsx`
- **Role ที่ได้รับผลกระทบ:** `Revenue Manager` (และ `Hotel Admin` ที่เห็นหน้า MOCK-only)
- **เงื่อนไขก่อนเกิดปัญหา:** ผู้ใช้บทบาท `Revenue Manager` เข้าสู่แอป Revenue ใน sidebar
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. `frontend/src/lib/apps.ts:285, 296-298` แสดงเมนู `/channel-manager` และ `/sales-channels` ให้กับ `Revenue Manager`
  2. เมื่อเปิด `/channel-manager` ไฟล์ `frontend/src/screens/ConfiguredScreen.tsx:14` ส่งผู้ใช้ที่ไม่ใช่ IT Admin ไปยัง `<SalesChannels overview />`
  3. ภายใน `frontend/src/screens/SalesChannels.tsx:17-18, 43` จำกัดสิทธิ์เฉพาะ `(itAdmin || roles.includes("Hotel Admin"))` ทำให้ `Revenue Manager` เจอแบนเนอร์ปฏิเสธสิทธิ์ทั้งสองหน้า
  4. นอกจากนี้ `frontend/src/screens/SalesChannels.tsx:48` แสดงข้อความ `"MOCK only: requests are not sent or saved. No OTA connection is created."` ทั้งที่เปิดแสดงอยู่ในเมนู production ของแอป Revenue
- **Expected Behavior:** เมนูที่แสดงให้ `Revenue Manager` ต้องเข้าใช้งานได้จริงตามสิทธิ์ และฟีเจอร์ที่เป็น MOCK-only ไม่ควรอยู่ในเมนู production โดยไม่มี feature flag หรือควรเชื่อมไปยังหน้า Channel Manager ที่ใช้งานจริง (Beds24)
- **Actual Behavior:** `Revenue Manager` เห็นเมนูแต่คลิกเข้าแล้วถูกบล็อกทั้งสองหน้า และผู้ดูแลเห็นหน้าจอ mockup ที่ไม่บันทึกข้อมูลจริง
- **Evidence:** (`Static evidence`)
  - `frontend/src/lib/apps.ts:285, 296-298`
  - `frontend/src/screens/ConfiguredScreen.tsx:14`
  - `frontend/src/screens/SalesChannels.tsx:17-18, 43, 48`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** สร้างความสับสนให้ทีม Revenue และผู้ดูแลระบบ ทำให้เข้าใจว่าฟีเจอร์ Channel Manager เสียหรือยังไม่เสร็จ
- **สาเหตุ:** ยืนยันจากโค้ดว่ารายการสิทธิ์ใน `apps.ts` ไม่ตรงกับเงื่อนไขใน `SalesChannels.tsx` และหน้า prototype `SalesChannels` ยังไม่ถูกซ่อนด้วย feature flag
- **แนวทางแก้ไข:**
  1. ซ่อนเมนู `/sales-channels` ไว้หลัง feature flag หรือเอาออกจากเมนู production จนกว่าจะเชื่อมต่อ backend จริง
  2. ปรับสิทธิ์การเข้าถึง `/channel-manager` ให้สอดคล้องกันระหว่าง `apps.ts`, `ConfiguredScreen.tsx` และ `SalesChannels.tsx` (หาก `Revenue Manager` ควรดู/จัดการได้ ให้เพิ่มสิทธิ์ที่หน้าจอและ backend; หากไม่ควร ให้เอาออกจากเมนูของ `Revenue Manager`)
- **Acceptance Criteria:**
  - บัญชี `Revenue Manager` ไม่มีเมนูลิงก์ใดในแอป Revenue ที่คลิกแล้วถูกบล็อกสิทธิ์
  - ไม่มีข้อความ `"MOCK only"` ปรากฏในเมนูหลักของ production build เมื่อไม่ได้เปิด dev/mock flag
- **Regression Checks:** เมนูแอป Revenue สำหรับ `Revenue Manager`, `Hotel Admin`, `System Manager`; การเข้าหน้า Beds24 Onboarding และ Daily Room Allocation

---

#### [AUD-010] หน้า `Apartment.tsx` ผสมวันสิ้นสุดสัญญาแบบ inclusive กับ exclusive ในหน้าเดียวกัน และแบนเนอร์ยังแสดงข้อความขัดแย้ง (PR #21)

- **ประเภท:** UX / Data
- **สถานะ:** Confirmed
- **Severity:** Medium
- **Priority:** P2
- **Confidence:** High
- **หน้า / Route / Module:** Apartments (`/apartments`), `frontend/src/screens/Apartment.tsx`
- **Role ที่ได้รับผลกระทบ:** `Front Desk`, `Finance`, `Hotel Admin`
- **เงื่อนไขก่อนเกิดปัญหา:** พนักงานสร้างสัญญา ต่อสัญญา ปิดสัญญา หรือส่งมอบห้องอพาร์ตเมนต์ในหน้า `/apartments`
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. PR #21 (`278d04fc1`) ปรับส่วนสร้าง/แสดงสัญญาใน `frontend/src/screens/Apartment.tsx:214, 226, 230, 271` ให้ใช้ **วันสิ้นสุดแบบ inclusive** (นับรวมวันสุดท้าย ผ่าน `apartmentInclusiveEnd`/`apartmentExclusiveEnd`)
  2. แต่แบนเนอร์อธิบายใน `Apartment.tsx:201` ยังระบุว่า `"Contract end dates are exclusive."`
  3. และแบบฟอร์มต่อสัญญา/ปิดสัญญา/ส่งมอบห้องที่ `Apartment.tsx:23, 147, 156, 243, 255` (`renew`, `close`, `handover`, `unitHandover`) ยังใช้ label และค่า **exclusive** (`"New contract end (exclusive)"`) ปะปนอยู่ในหน้าจอเดียวกัน
- **Expected Behavior:** ทั้งหน้าจอ `Apartment.tsx` ต้องใช้มาตรฐานวันสิ้นสุดสัญญาแบบเดียวกันทั้งหมด (inclusive ตามเจตนาของ PR #21) และข้อความแบนเนอร์ต้องตรงกับพฤติกรรมของช่องกรอกวันที่ทุกช่อง
- **Actual Behavior:** ส่วนบนใช้ inclusive แต่แบนเนอร์บอกว่า exclusive และส่วน renew/close/handover ยังใช้ exclusive ทำให้เกิดความสับสนและเสี่ยงกรอกวันผิดไป 1 วัน
- **Evidence:** (`Static evidence`)
  - `frontend/src/screens/Apartment.tsx:23, 147, 156, 201, 214, 226, 230, 243, 255, 271`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** พนักงานมีโอกาสกรอกวันต่อสัญญาหรือวันปิดสัญญาคลาดเคลื่อน 1 วัน (off-by-one) กระทบการคำนวณค่าเช่า คืนมัดจำ และการเปิดขายห้องต่อ
- **สาเหตุ:** ยืนยันจากโค้ดว่า PR #21 อัปเดตเฉพาะส่วนสร้างและแสดงผลหลัก แต่ยังไม่ได้แปลง form sub-flows (`renew`, `close`, `handover`) และข้อความแบนเนอร์
- **แนวทางแก้ไข:**
  1. แปลงช่องวันที่ใน `renew`, `close`, `handover`, `unitHandover` ให้รับและแสดงวันแบบ inclusive บน UI แล้วแปลงด้วย `apartmentExclusiveEnd()` ก่อนส่งให้ API (หรือให้สอดคล้องกับ contract ของ backend)
  2. อัปเดตข้อความแบนเนอร์ที่บรรทัด `201` และป้ายกำกับทุกช่องให้ระบุแบบ inclusive ตรงกันทั้งหมด
- **Acceptance Criteria:**
  - ทุกฟอร์มและป้ายข้อความใน `Apartment.tsx` ใช้มาตรฐาน inclusive end date ตรงกัน ไม่มีข้อความ `"exclusive"` ขัดแย้งกัน
  - เพิ่ม assertion ใน `apartment-browser-check.mjs` ตรวจวันที่ของ `renew` และ `close`
- **Regression Checks:** `apartment-check.mjs`, `apartment-browser-check.mjs`, `apartment-billing-browser-check.mjs` และ `test_apartment_occupancy.py`

---

#### [AUD-011] หน้า Public Self Check-in (`/checkin/:token`) และ `GuestLaundryCard` ใช้ `call()` แทน `callGuest()` พร้อม error handling ที่กลืนข้อผิดพลาด

- **ประเภท:** Integration / Functional
- **สถานะ:** Confirmed
- **Severity:** Medium
- **Priority:** P2
- **Confidence:** High
- **หน้า / Route / Module:** Public Self Check-in (`/checkin/:token`), Guest Laundry (`frontend/src/screens/PublicCheckin.tsx`, `frontend/src/screens/laundry/GuestLaundryCard.tsx`)
- **Role ที่ได้รับผลกระทบ:** แขกผู้เข้าพัก (`Guest` ที่ไม่ได้ล็อกอิน)
- **เงื่อนไขก่อนเกิดปัญหา:** แขกเปิดลิงก์ Self Check-in หรือสั่งซักรีดจากหน้าพอร์ทัลแขก (หรืออัปโหลดไฟล์ภาพที่เสีย/ส่งฟอร์มไม่ผ่าน validation ของเซิร์ฟเวอร์)
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. `frontend/src/screens/PublicCheckin.tsx:5, 172, 201` และ `frontend/src/screens/laundry/GuestLaundryCard.tsx:3, 32, 44` เรียกใช้ `call()` แทน `callGuest()` (`frontend/src/lib/api.ts:341-348`) ส่งผลให้มีการแนบ session cookie/CSRF header ของพนักงานหากเปิดบนเบราว์เซอร์เดียวกัน และ trigger `kamra:auth-error` เมื่อได้ 401/403
  2. `PublicCheckin.tsx:71, 79` ไม่หุ้ม `onFile(f)` ด้วย `try/catch` ทำให้หากไฟล์ภาพอ่านไม่ได้จะเกิด unhandled rejection
  3. `PublicCheckin.tsx:212-214` กลืนข้อความ error ที่มาจากเซิร์ฟเวอร์ แสดงข้อความทั่วไปแทน และบรรทัด `259` ใช้ `t("{n} child")` แทน `tn(...)` (ผิดหลัก pluralization)
  4. `GuestLaundryCard.tsx:51-53` จับ error ใน `catch` แล้วไม่แสดงข้อความผิดพลาดใดๆ บน UI ทำให้แขกกดส่งแล้วเงียบเมื่อคำขอล้มเหลว
- **Expected Behavior:** หน้าสาธารณะของแขกต้องใช้ `callGuest()` เพื่อไม่ผูกกับ session ของพนักงาน, จับข้อผิดพลาดการอัปโหลดไฟล์และการส่งฟอร์มพร้อมแสดงข้อความที่เข้าใจง่ายให้แขกแก้ไขได้ และใช้ `tn()` สำหรับจำนวนนับ
- **Actual Behavior:** การส่งคำขอซักรีดที่ล้มเหลวเงียบหายไปโดยไม่แจ้งแขก, Self Check-in ซ่อนเหตุผลที่เซิร์ฟเวอร์ปฏิเสธ และอาจชนกับ session/CSRF ของพนักงาน
- **Evidence:** (`Static evidence`)
  - `frontend/src/screens/PublicCheckin.tsx:5, 71, 79, 172, 201, 212-214, 259`
  - `frontend/src/screens/laundry/GuestLaundryCard.tsx:3, 32, 44, 51-53`
  - `frontend/src/lib/api.ts:341-348`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** แขกไม่สามารถรู้สาเหตุเมื่อลงทะเบียนล่วงหน้าหรือสั่งซักรีดไม่สำเร็จ ส่งผลเสียต่อประสบการณ์แขกและเพิ่มภาระให้เคาน์เตอร์ Front Desk
- **สาเหตุ:** ยืนยันจากโค้ดว่า import `call` แทน `callGuest` และละเว้นการแสดง `serverError(e)` ในบล็อก `catch`
- **แนวทางแก้ไข:**
  1. เปลี่ยน `call` เป็น `callGuest` ในทั้ง `PublicCheckin.tsx` และ `GuestLaundryCard.tsx`
  2. เพิ่ม `try/catch` รอบ `onFile(f)` ใน `PublicCheckin.tsx`, แสดง `serverError(e)` ที่แปลภาษาแล้ว และเปลี่ยนบรรทัด `259` เป็น `tn(...)`
  3. เพิ่ม error state และข้อความแจ้งเตือนใน `GuestLaundryCard.tsx:51-53`
- **Acceptance Criteria:**
  - แขกเปิด `/checkin/:token` ในเบราว์เซอร์ที่มี session หมดอายุของพนักงาน → ใช้งานได้โดยไม่เกิด CSRF/auth-error
  - จำลอง API error 400/500 ในทั้ง Self Check-in และ Guest Laundry → แสดงข้อความผิดพลาดชัดเจนบนหน้าจอ
- **Regression Checks:** Self Check-in flow (อัปโหลดบัตร/พาสปอร์ต + ยืนยัน), Guest Stay portal และ Guest Laundry request

---

#### [AUD-012] ขาด `.catch()` / error state ในหน้าจอหลัก (`Guests`, `TapeChart`, `BookingDialog`, `AppShell`), ปุ่ม Approve ใน `Payables` ขาด submit lock และหน้า `Login` แสดง error เหมาเป็นรหัสผ่านผิดทุกกรณี

- **ประเภท:** UX / Functional
- **สถานะ:** Confirmed
- **Severity:** Medium
- **Priority:** P2
- **Confidence:** High
- **หน้า / Route / Module:** `Login.tsx`, `Guests.tsx`, `TapeChart.tsx`, `BookingDialog.tsx`, `AppShell.tsx`, `Payables.tsx`
- **Role ที่ได้รับผลกระทบ:** พนักงานทุกบทบาท (โดยเฉพาะ `Front Desk`, `Finance`, `Hotel Admin`)
- **เงื่อนไขก่อนเกิดปัญหา:** เกิดความขัดข้องของเครือข่าย, เซิร์ฟเวอร์ตอบ 500/429/timeout หรือผู้ใช้กดปุ่ม Approve ซ้ำเร็วๆ
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. `frontend/src/screens/Login.tsx:59-61, 174`: `catch` จับทุกข้อผิดพลาด (รวมถึง offline, 500, 429 rate-limit) แล้วแสดงข้อความเดียวคือ `"Wrong email, username, or password."` และกล่องข้อความผิดพลาดไม่มี `role="alert"`
  2. `frontend/src/screens/Guests.tsx:78-86`: ไม่มี `.catch()`, ไม่มี loading state และไม่ยกเลิก stale search request เมื่อพิมพ์ค้นหาต่อเนื่อง (ผลคำค้นเก่าอาจทับผลใหม่)
  3. `frontend/src/screens/TapeChart.tsx:442-453`: `tape_chart` และ `tape_chart_hourly` `.then(...)` ไม่มี `.catch()` หรือ UI แจ้ง error
  4. `frontend/src/components/BookingDialog.tsx:381-388`: `getBookingOptions().then(...)` ไม่มี `.catch()` (หากโหลดล้มเหลว dialog จะว่างเปล่าไม่แจ้งสาเหตุ)
  5. `frontend/src/AppShell.tsx:420-436`: `myProperties().then(...)` ไม่มี `.catch()`
  6. `frontend/src/screens/Payables.tsx:103-110`: ฟังก์ชัน `approve(b)` ไม่มีสถานะ `busy`/`approving` เพื่อ disable ปุ่มระหว่างส่งคำขอ ทำให้ดับเบิลคลิกส่ง `approve_vendor_bill` ซ้ำได้
- **Expected Behavior:** ทุกการเรียก API หลักต้องมี error handling และแสดงสถานะ loading/error ที่บอกผู้ใช้ได้ว่าจะทำอะไรต่อ; หน้า Login ต้องแยกข้อผิดพลาดเครือข่าย/เซิร์ฟเวอร์ออกจากรหัสผ่านผิด; ปุ่มอนุมัติเอกสารการเงินต้องป้องกันการกดซ้ำขณะกำลังส่ง
- **Actual Behavior:** เกิด unhandled promise rejection ในหลายหน้าหลัก, หน้าจอว่างเปล่าหรือค้างโดยไม่แจ้งสาเหตุ, Login บอกผู้ใช้ว่าใส่รหัสผิดทั้งที่เซิร์ฟเวอร์ล่ม และปุ่ม Approve ใน Payables กดซ้ำได้
- **Evidence:** (`Static evidence`)
  - `frontend/src/screens/Login.tsx:59-61, 174`
  - `frontend/src/screens/Guests.tsx:78-86`
  - `frontend/src/screens/TapeChart.tsx:442-453`
  - `frontend/src/components/BookingDialog.tsx:381-388`
  - `frontend/src/AppShell.tsx:420-436`
  - `frontend/src/screens/Payables.tsx:103-110`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** พนักงานเข้าใจผิดเมื่อเครือข่ายหรือเซิร์ฟเวอร์มีปัญหา (เช่น พยายามรีเซ็ตรหัสผ่านทั้งที่เน็ตหลุด), ตารางแขกแสดงผลค้นหาไม่ตรงคำค้นล่าสุด และเสี่ยงส่งคำขออนุมัติใบแจ้งหนี้ซ้ำ
- **สาเหตุ:** ยืนยันจากโค้ดว่าละเว้น `.catch()`, request sequence guard และ state `busy` ใน handler ดังกล่าว
- **แนวทางแก้ไข:**
  1. `Login.tsx`: ตรวจ HTTP status / `ApiError` เพื่อแยก 401/invalid credentials ออกจาก network/5xx/429 พร้อมเพิ่ม `role="alert"` ให้กล่อง error
  2. เพิ่ม `.catch((e) => setError(serverError(e)))`, loading state และ retry button ใน `Guests.tsx`, `TapeChart.tsx`, `BookingDialog.tsx` และ `AppShell.tsx` (รวมถึง sequence guard ใน `Guests.tsx`)
  3. เพิ่ม `approvingId` state ใน `Payables.tsx` เพื่อ disable ปุ่ม Approve ของบิลนั้นระหว่างกำลังประมวลผล
- **Acceptance Criteria:**
  - จำลอง offline/500 ที่หน้า Login → แสดงข้อความปัญหาการเชื่อมต่อ/เซิร์ฟเวอร์ ไม่ใช่ `"Wrong email, username, or password."`
  - จำลอง API failure บน `Guests`, `TapeChart`, `BookingDialog` → แสดงข้อความ error ชัดเจน ไม่มี unhandled rejection ใน console
  - กดปุ่ม Approve ใน `Payables` รัวๆ → ส่ง `kamra.payables.approve_vendor_bill` เพียง 1 ครั้ง
- **Regression Checks:** การล็อกอิน, ค้นหาแขก, โหลด Tape Chart, เปิด Booking Dialog และการอนุมัติบิลใน Payables

---

#### [AUD-013] 56 จาก 92 หน้าของพนักงานไม่มี client-side route/role guard, `AccountMenu` แสดงลิงก์ Settings ให้ทุกบทบาท และ `Payables` ดึง API ก่อนตรวจสิทธิ์ `canEnter`

- **ประเภท:** Permission / UX
- **สถานะ:** Confirmed
- **Severity:** Medium
- **Priority:** P2
- **Confidence:** High
- **หน้า / Route / Module:** `frontend/src/App.tsx`, `frontend/src/AppShell.tsx`, `frontend/src/screens/Payables.tsx` และหน้าจอพนักงานอีก 56 หน้า
- **Role ที่ได้รับผลกระทบ:** บทบาทพนักงานที่มีสิทธิ์จำกัด (เช่น `Housekeeping`, `F&B`, `Front Desk`, `Owner`)
- **เงื่อนไขก่อนเกิดปัญหา:** ผู้ใช้เข้าถึง URL ภายในแอปโดยตรง (deep link / bookmark / เปลี่ยนบทบาท) หรือคลิกลิงก์ `Settings` ในเมนูบัญชีมุมขวาบน
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. `frontend/src/App.tsx:226-439` mount route ส่วนใหญ่ของพนักงานโดยไม่มี `<RouteGuard>` ตรวจ role/module (มีเพียงบางหน้าเช่น `/rr4` ที่เช็กสิทธิ์เอง ทำให้ 56 จาก 92 หน้าไม่มี client guard)
  2. `frontend/src/AppShell.tsx:203-220` แสดงรายการ `Settings` (`/settings/general`) ใน `AccountMenu` ให้ผู้ใช้ทุกบทบาท เมื่อพนักงานทั่วไปกดเข้าไปจึงค่อยถูกบล็อก/เด้งภายใน `SettingsHub.tsx`
  3. `frontend/src/screens/Payables.tsx:77-94` เรียก `Promise.all` ดึง 3 APIs (`vendor_bills`, `vendors`, `payables_aging`) ทันทีเมื่อ mount โดยไม่เช็กสิทธิ์เข้าหน้า (`canEnter` ใช้ซ่อนเฉพาะปุ่มสร้างด้านบน) ทำให้ผู้ใช้ที่ไม่มีสิทธิ์ได้ 403 error banner แทนหน้า Permission Denied ที่เรียบร้อย
- **Expected Behavior:** ลิงก์ Settings ใน AccountMenu ควรแสดงเฉพาะผู้ที่มีสิทธิ์เข้า Settings; route ที่มีข้อจำกัดสิทธิ์/โมดูลควรมี guard ระดับ route เพื่อไม่ให้ยิง API ที่รู้อยู่แล้วว่าจะถูก 403 และแสดงหน้าแจ้งสิทธิ์ไม่เพียงพอพร้อมปุ่มกลับหน้าหลักอย่างสม่ำเสมอ
- **Actual Behavior:** แสดงลิงก์ Settings ให้ทุกบทบาท และเมื่อเข้าถึง route โดยตรงจะเกิดการยิง API ที่ล้มเหลว 403 พร้อม UI กึ่งว่างเปล่า
- **Evidence:** (`Static evidence`)
  - `frontend/src/App.tsx:226-439`
  - `frontend/src/AppShell.tsx:203-220`
  - `frontend/src/screens/Payables.tsx:77-94`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** ประสบการณ์ใช้งานที่ไม่สม่ำเสมอเมื่อคลิกลิงก์หรือเข้า URL โดยตรง และเกิด request 403 โดยไม่จำเป็นใน log ของเซิร์ฟเวอร์ (หมายเหตุ: ด้านความปลอดภัยหลักยังคงขึ้นกับ backend `@require_perm` ซึ่งต้องแก้ร่วมกับ `AUD-001` และ `AUD-003`)
- **สาเหตุ:** ยืนยันจากโค้ดว่าแอปใช้การซ่อนเมนูใน `apps.ts` เป็นหลัก แต่ไม่ได้ใช้ guard wrapper บน `<Route>` ใน `App.tsx`
- **แนวทางแก้ไข:**
  1. ซ่อนเมนู `Settings` ใน `AccountMenu` (`AppShell.tsx:203-220`) ตามสิทธิ์การเข้า `settings` app
  2. สร้าง `<RequireAppAccess>` wrapper ใน `App.tsx` ที่อ้างอิงสิทธิ์/โมดูลจากนิยามใน `lib/apps.ts` เพื่อกันหน้าจอที่ไม่ควรเข้าและแสดงหน้า Unauthorized ที่สม่ำเสมอ
  3. ตรวจสอบสิทธิ์อ่านก่อนเรียก `Promise.all` ใน `Payables.tsx`
- **Acceptance Criteria:**
  - บัญชี `Housekeeping` / `F&B` ไม่เห็นเมนู `Settings` ใน `AccountMenu`
  - เข้า `/payables` หรือ `/settings/general` โดยตรงด้วยบัญชีที่ไม่มีสิทธิ์ → แสดงหน้า Unauthorized ทันทีโดยไม่ยิง API 403
- **Regression Checks:** การเข้าถึง deep link ของบทบาทที่มีสิทธิ์จริง, การสลับบทบาท/บัญชี

---

#### [AUD-014] การใช้ `window.prompt()`/`window.alert()` ใน Credit Note และ Reports พร้อมปัญหา Accessibility ใน `Sheet`, nested `<main>` ใน `TM30Review` และ `<tr>` ใน `OrderHistory`

- **ประเภท:** UI / UX
- **สถานะ:** Confirmed
- **Severity:** Medium
- **Priority:** P2
- **Confidence:** High
- **หน้า / Route / Module:** `FolioView.tsx`, `Reports.tsx`, `components/ui/sheet.tsx`, `TM30Review.tsx`, `pos/OrderHistory.tsx`
- **Role ที่ได้รับผลกระทบ:** `Finance`, `Front Desk`, `F&B`, `Hotel Admin` และผู้ใช้คีย์บอร์ด/screen reader
- **เงื่อนไขก่อนเกิดปัญหา:** ผู้ใช้ออก Credit Note ใน Folio, รันการตั้งค่า/ส่งออกบางรายการใน Reports, เปิด drawer `Sheet` ด้วยคีย์บอร์ด, เปิดหน้า TM30 หรือเลือกบิลใน Order History ด้วยคีย์บอร์ด
- **เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. **Native dialogs ในกระบวนการการเงิน:** `frontend/src/screens/FolioView.tsx:620-629` ใช้ `window.prompt()` 2 ครั้งติดกันในการออก **Credit Note** โดยไม่มี validation ตัวเลข (หากพิมพ์ตัวอักษร `Number("abc")` จะเป็น `NaN`), ไม่มีสรุปยืนยันยอดก่อนออกเอกสารบัญชี และ `frontend/src/screens/Reports.tsx:367, 376, 385, 449, 470` ใช้ `window.prompt()` / `window.alert()`
  2. **`Sheet` Accessibility & Stale Escape Closure:** `frontend/src/components/ui/sheet.tsx:19-69` ประกาศ `role="dialog" aria-modal="true"` แต่:
     - ไม่มี `aria-labelledby` ชี้ไปยัง `<h2 ...>{props.title}</h2>`
     - ไม่ย้าย focus เข้ามาใน dialog ตอนเปิด, ไม่ trap ปุ่ม `Tab` (โฟกัสหลุดไปพื้นหลังใต้ backdrop) และไม่คืน focus กลับปุ่มต้นทางตอนปิด
     - `useEffect(..., [])` ที่บรรทัด `22` จับ closure `props.onClose` ครั้งแรกเท่านั้น หาก `onClose` เปลี่ยนตาม state (เช่น การเช็ก unsaved changes) การกด `Escape` จะเรียก handler เก่า
  3. **Nested `<main>` landmark:** `frontend/src/screens/TM30Review.tsx:100` render `<main>` ซ้อนอยู่ภายใน `<main>` ของ `AppShell.tsx:761`
  4. **Non-keyboard clickable row:** `frontend/src/screens/pos/OrderHistory.tsx:299` ใช้ `<tr onClick={() => open(r)}>` โดยไม่มี `tabIndex`, `onKeyDown` หรือปุ่มข้างใน ทำให้ผู้ใช้คีย์บอร์ดเปิดรายละเอียดออเดอร์ไม่ได้
- **Expected Behavior:** เอกสารการเงินอย่าง Credit Note ต้องใช้ modal form ของระบบที่มี validation ตัวเลขและยืนยันยอด; `Sheet` ต้องจัดการ focus/ARIA/`Escape` ตามมาตรฐาน WAI-ARIA Dialog; หน้าจอใน `AppShell` ต้องไม่ซ้อน `<main>`; และตารางที่คลิกเปิดรายละเอียดได้ต้องเข้าถึงได้ด้วยคีย์บอร์ด (Assumption A1)
- **Actual Behavior:** การออก Credit Note พึ่งพา `window.prompt()` ที่ถูกบล็อกได้ในบาง WebView/embedded browser และขาด validation; `Sheet` ซึ่งเป็น component หลักกว่า 40 หน้าจอไม่มี focus trap/restore และมี stale `Escape` handler
- **Evidence:** (`Static evidence`)
  - `frontend/src/screens/FolioView.tsx:620-629`
  - `frontend/src/screens/Reports.tsx:367, 376, 385, 449, 470`
  - `frontend/src/components/ui/sheet.tsx:19-69`
  - `frontend/src/screens/TM30Review.tsx:100` และ `frontend/src/AppShell.tsx:761`
  - `frontend/src/screens/pos/OrderHistory.tsx:299`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** เสี่ยงเกิดข้อผิดพลาดในการออกใบลดหนี้ (Credit Note), UX แตกต่างจากมาตรฐานทั้งระบบ และผู้ใช้คีย์บอร์ด/screen reader ติดขัดใน dialog และหน้าประวัติ POS
- **สาเหตุ:** ยืนยันจากโค้ดว่ายังค้างการใช้ native browser dialog ในบาง flow และ `Sheet` ถูกเขียนขึ้นแบบเบาโดยยังไม่ใส่ focus management
- **แนวทางแก้ไข:**
  1. แทนที่ `window.prompt()` ใน `FolioView.tsx` (Credit Note) และ `Reports.tsx` ด้วย `Sheet` หรือ Dialog component ของระบบพร้อม validation ตัวเลข (`> 0`, `<= max`) และปุ่มยืนยันที่มีสถานะ `submitting`
  2. ปรับปรุง `frontend/src/components/ui/sheet.tsx`: เพิ่ม `useId()` เชื่อม `aria-labelledby`, เก็บ `onClose` ใน ref เพื่อไม่ให้ `Escape` stale, ย้าย focus เข้า dialog เมื่อเปิด, เพิ่ม Tab focus trap และคืน focus กลับ `document.activeElement` เดิมเมื่อปิด
  3. เปลี่ยน `<main>` ใน `TM30Review.tsx:100` เป็น `<section>` หรือ `<div>`
  4. เพิ่มปุ่ม/ลิงก์หรือ `tabIndex={0}` + `onKeyDown` (`Enter`/`Space`) ให้แถวใน `OrderHistory.tsx:299`
- **Acceptance Criteria:**
  - การออก Credit Note ใช้ modal form พร้อม validation และไม่เรียก `window.prompt()`
  - เปิด `Sheet` → กด `Tab` วนเฉพาะใน dialog, กด `Escape` เรียก `onClose` ล่าสุด, ปิดแล้ว focus กลับไปปุ่มเดิม
  - ตรวจ DOM ใน `/tm30` มี `<main>` เพียง 1 ตัว และเปิดออเดอร์ใน `OrderHistory` ด้วยคีย์บอร์ดได้
- **Regression Checks:** ทุกหน้าจอที่ใช้ `Sheet` (เช่น `Payables`, `ResourceScreen`, `TapeChart`), Credit Note ใน `FolioView`, `TM30Review` และ `POS OrderHistory`

---

#### [AUD-015] ลิงก์เสียและ `<a href="/assistant">` ใน `Developers.tsx`, สคริปต์ทดสอบ `beds24-check.mjs` พังหลัง PR #15 และช่องว่าง i18n / English leaks / branding เก่า

- **ประเภท:** UI / Functional
- **สถานะ:** Confirmed
- **Severity:** Low
- **Priority:** P3
- **Confidence:** High
- **หน้า / Route / Module:** `Developers.tsx`, `frontend/scripts/beds24-check.mjs`, `frontend/src/lib/i18n.ts`, `HotelFinance.tsx`, `Payables.tsx`, `CheckOutDialog.tsx`, `POS.tsx`, `Receivables.tsx`, `BookingEngine.tsx`, `Beds24Onboarding.tsx`
- **Role ที่ได้รับผลกระทบ:** `Hotel Admin`, ผู้ใช้ภาษาไทย/ภาษาอื่น และทีมพัฒนา/QA
- **เงื่อนไขก่อนเกิดปัญหา:** ผู้ดูแลคลิกลิงก์ในหน้า `/developers`, ผู้ใช้เปลี่ยนภาษา UI เป็นภาษาไทยหรือภาษาอื่น หรือทีมพัฒนาสั่งรัน `node frontend/scripts/beds24-check.mjs`
- **ขั้นตอนทำซ้ำ / เส้นทางโค้ดที่พิสูจน์ปัญหา:**
  1. **ลิงก์เสียใน `Developers.tsx`:**
     - `frontend/src/screens/Developers.tsx:186` ชี้ไปยัง URL ที่เสีย (`404`) คือ `https://github.com/TravigoPMS-PMS/kamra-pms/blob/main/docs/ai-and-api.md` (เกิดจากการ find-replace ชื่อองค์กรซ้ำ)
     - `frontend/src/screens/Developers.tsx:256` ใช้ `<a href="/assistant">` แทน `<Link to="/assistant">` ทำให้หลุดจาก Router basename `/kamra` (กลายเป็น `/assistant` 404 บน production) และเกิด full page reload
  2. **สคริปต์ทดสอบพัง (Runtime evidence):** รัน `cd frontend && node scripts/beds24-check.mjs` ล้มเหลวทันทีด้วย `Error: Unexpected import in Beds24 UI test: ./DailyRoomAllocationEditor` ที่ `frontend/scripts/beds24-check.mjs:19` เนื่องจากยังไม่ได้อัปเดต import whitelist หลัง PR #15 เพิ่ม component `DailyRoomAllocationEditor`
  3. **ช่องว่าง i18n และข้อความภาษาอังกฤษตกค้าง (Runtime evidence):**
     - `npm run i18n:coverage`: ภาษาไทย (`th`) ครอบคลุม 6,744 / 7,074 keys (**95.3%**, ขาด **330 keys**, เกิน 167 keys); `zh-CN` 93.6%; `es`/`pt` 92.1%; `fil` 15.2%; `de` 5.2%; `id` 5.0%
     - `node scripts/i18n-english-scan.mjs`: พบผู้ต้องสงสัยข้อความภาษาอังกฤษที่ยังไม่ผ่าน `t()` จำนวน **130 จุด** ใน 259 ไฟล์ (สูงสุดที่ `HotelFinance.tsx` 16 จุด, `Payables.tsx` 16 จุด, `CheckOutDialog.tsx` 7 จุด, `POS.tsx` 5 จุด, `Receivables.tsx` 5 จุด)
     - พบชื่อแบรนด์เก่า `"Kamra"` คงค้างใน placeholder ของ `BookingEngine.tsx:800, 811` และ `Beds24Onboarding.tsx:160`
- **Expected Behavior:** ลิงก์ทั้งหมดใน `Developers.tsx` นำไปยังปลายทางที่ถูกต้องภายใต้ `/kamra`; สคริปต์ตรวจสอบอัตโนมัติใน `frontend/scripts/` รันผ่านทั้งหมด; และข้อความ UI สำหรับผู้ใช้ภาษาไทยควรแปลครบถ้วนสม่ำเสมอ
- **Actual Behavior:** ลิงก์เอกสาร GitHub และปุ่มไปหน้า Assistant ใน `/developers` พาไป 404; `beds24-check.mjs` รันไม่ผ่าน; และบางหน้าจอในโหมดภาษาไทยยังแสดงข้อความภาษาอังกฤษปะปน
- **Evidence:** (`Both`)
  - `Static evidence`: `frontend/src/screens/Developers.tsx:186, 256`, `BookingEngine.tsx:800, 811`, `Beds24Onboarding.tsx:160`
  - `Runtime evidence`: รัน `node frontend/scripts/beds24-check.mjs` (exit non-zero ที่บรรทัด 19), `npm run i18n:coverage`, `node frontend/scripts/i18n-english-scan.mjs`
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** ลิงก์ในหน้า Developers ใช้งานไม่ได้, เสียความเชื่อมั่นในการทดสอบ regression ของ Beds24 และผู้ใช้ภาษาไทยพบข้อความอังกฤษปนในหน้าการเงิน/เช็กเอาต์
- **สาเหตุ:** ยืนยันจากโค้ดและผลรันว่าเกิดจากการ rebrand/refactor ที่ยังเก็บตกไม่ครบ และการเพิ่ม component ใหม่โดยไม่ได้อัปเดต test harness
- **แนวทางแก้ไข:**
  1. แก้ URL ใน `Developers.tsx:186` ให้ตรงกับ repository จริง และเปลี่ยน `<a href="/assistant">` ที่บรรทัด `256` เป็น `<Link to="/assistant">`
  2. อัปเดต `frontend/scripts/beds24-check.mjs` ให้รองรับการ import `./DailyRoomAllocationEditor` และเพิ่มเข้าสคริปต์ CI
  3. ตรวจสอบและครอบ `t()` บนข้อความผู้ใช้จริงจากรายงาน `i18n-english-scan.mjs` (เริ่มจาก `HotelFinance.tsx`, `Payables.tsx`, `CheckOutDialog.tsx`) และเติมคำแปลภาษาไทยที่ขาด 330 keys
- **Acceptance Criteria:**
  - คลิกทั้งสองลิงก์ใน `/developers` นำไปยังเอกสารที่เปิดได้จริงและ `/kamra/assistant` โดยไม่ reload
  - `node frontend/scripts/beds24-check.mjs` รันผ่าน (`exit 0`)
  - `i18n:coverage` ภาษาไทยถึง 100% สำหรับข้อความที่แสดงใน production flow หลัก
- **Regression Checks:** `npm run i18n:check`, `npm run i18n:coverage`, `node scripts/beds24-check.mjs`, การสลับภาษา EN/TH บนหน้าการเงิน

---

### Suspected Findings (ต้องตรวจสอบเพิ่มเติม)

#### [AUD-S01] `apartment-work-browser-check.mjs` ค้างเกิน 75 วินาทีระหว่างรัน Playwright ในสภาพแวดล้อม local

- **ประเภท:** Functional / Integration
- **สถานะ:** Suspected
- **Severity:** Medium
- **Priority:** P2
- **Confidence:** Medium
- **หน้า / Route / Module:** Apartment Work Orders (`frontend/scripts/apartment-work-browser-check.mjs`)
- **Role ที่ได้รับผลกระทบ:** Maintenance / Front Desk / QA
- **เงื่อนไขก่อนเกิดปัญหา:** รัน `node frontend/scripts/apartment-work-browser-check.mjs` ต่อจาก `apartment-browser-check.mjs` และ `apartment-billing-browser-check.mjs` ในเครื่องตรวจ
- **ขั้นตอนทำซ้ำ:** `cd frontend && node scripts/apartment-work-browser-check.mjs`
- **Expected Behavior:** สคริปต์ Playwright synthetic browser ควรรันจบภายใน ~10–25 วินาทีเช่นเดียวกับ `apartment-browser-check.mjs` และ `apartment-billing-browser-check.mjs`
- **Actual Behavior:** กระบวนการค้างอยู่นานเกิน 75 วินาทีโดยไม่มี output ใดๆ จนต้องยุติกระบวนการ (`SIGTERM`/`SIGKILL`)
- **Evidence:** (`Runtime evidence`) บันทึกการรัน shell (`running_for_ms: 75016`, ไม่มี output ต่อหลังจาก `APTBILL_EXIT=0`)
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** หากเกิดจาก selector/UI ที่เปลี่ยนหลัง PR #20/#21 อาจบ่งชี้ถึง regression ในหน้างานซ่อมบำรุงอพาร์ตเมนต์ หรือหากเกิดจาก test script เองจะทำให้ CI ค้างจน timeout
- **สาเหตุ:** สมมติฐาน — อาจเกิดจาก locator/mock route ไม่ตรงกับ UI ปัจจุบันหลัง PR ล่าสุด หรือเกิดจากการรอ network/dialog ที่ไม่มี timeout สั้นในสคริปต์ (ยังไม่ได้ debug step-by-step)
- **แนวทางแก้ไข:** รัน `node scripts/apartment-work-browser-check.mjs` แยกเดี่ยวพร้อม debug log และตั้ง explicit timeout ใน Playwright เพื่อยืนยันว่าเป็น defect ของ UI หรือของ test harness
- **Acceptance Criteria:** `node scripts/apartment-work-browser-check.mjs` รันผ่านอย่างสม่ำเสมอภายใน < 30 วินาที
- **Regression Checks:** หน้าจอ Apartment Work Orders และคำสั่งทำความสะอาด/ซ่อมบำรุงหลังย้ายออก

---

#### [AUD-S02] พฤติกรรมจริงของ Frappe/MariaDB transactions, realtime sockets และ external integrations ยังไม่ได้รับการยืนยันใน runtime จริง

- **ประเภท:** Integration / Data
- **สถานะ:** Suspected
- **Severity:** High
- **Priority:** P1
- **Confidence:** Low
- **หน้า / Route / Module:** Night Audit (EOD), Cashier Settlement, POS Kitchen KDS Realtime, Folio/Ledger SQL locking, Beds24/Agoda/TTLock/WhatsApp live APIs
- **Role ที่ได้รับผลกระทบ:** ทุกบทบาทในสภาพแวดล้อม Production
- **เงื่อนไขก่อนเกิดปัญหา:** สภาพแวดล้อมตรวจไม่มี Docker daemon และไม่มี Frappe `bench` / MariaDB / Redis
- **Expected Behavior:** Transaction ฐานข้อมูล, row locking, background jobs (`RQ`), Socket.IO events และ integration webhooks ทำงานถูกต้องเมื่อใช้งานพร้อมกันหลายคน
- **Actual Behavior:** ยังไม่สามารถยืนยันหรือปฏิเสธข้อบกพร่องระดับ DB/Concurrency/Live Integration ได้จากการตรวจรอบนี้
- **Evidence:** (`Static evidence` + ข้อจำกัดสภาพแวดล้อม Docker/bench ไม่พร้อมทำงาน)
- **ผลกระทบต่อผู้ใช้และธุรกิจ:** มีความเสี่ยงตกค้าง (residual risk) ใน flow สำคัญที่มี concurrency สูง เช่น การเช็กเอาต์พร้อมกัน, Night Audit ข้ามวัน และการ sync OTA inventory
- **สาเหตุ:** ข้อจำกัดด้านสภาพแวดล้อมการตรวจ (ไม่ใช่ข้อบกพร่องที่ยืนยันแล้วในโค้ด)
- **แนวทางแก้ไข:** รัน full backend test suite (`bench run-tests --app kamra`), `kamra/eval_harness`, และทำ UAT บน staging ที่มี Frappe + MariaDB + Redis จริงก่อนขึ้น production
- **Acceptance Criteria:** `bench run-tests --app kamra` (รวม `test_rbac`, `test_edit_folio_charge`, `test_apartment_work_orders`, `test_manual_payout`) ผ่านครบ และทดสอบ E2E flow หลักบน staging สำเร็จ
- **Regression Checks:** EOD Night Audit, Folio concurrent payment/refund, POS KOT realtime ไปยัง `/kds`, OTA webhook import

---

## 7. Recommended Fix Plan

### ระยะที่ 1: ต้องแก้ก่อนเปิดใช้งานหรือก่อน Release (P0 — Release Blockers)
1. **`AUD-001` (Critical):** เพิ่ม `@require_perm("Folio", "bill")` และ `assert_property_access()` ใน `kamra.api.refund_folio_payment` / `_refund_folio_payment` *(ไม่มี dependency, แก้ได้ทันที)*
2. **`AUD-002` (High):** เพิ่ม property/locale/auth-error bootstrap และ `.catch()` error UI ใน `HkApp.tsx` เพื่อให้ `/hk` ทำงานได้บนโรงแรมจริง *(ไม่มี dependency)*

### ระยะที่ 2: แก้เพื่อให้ Flow หลักและข้อมูลบัญชี/ความปลอดภัยสมบูรณ์ (P1)
3. **`AUD-006` (High):** ปรับ `edit_folio_charge` (PR #22) ให้รักษาความถูกต้องทางบัญชี/ภาษีระหว่าง Folio กับ Ledger (append-only หรือจำกัดเฉพาะวันบัญชีปัจจุบันพร้อมลง tax split เมื่อ `delta == 0`) และแก้ `canEditLine` / `taxLabel()` / currency preview / `aria-label` ใน `FolioView.tsx` *(แนะนำให้ทำร่วมกับ `AUD-003` เพื่อเปลี่ยน `edit_folio_charge` เป็น `@require_perm` ในคราวเดียวกัน)*
4. **`AUD-003` (High):** ย้าย 87 endpoints จาก `@require_roles` เป็น `@require_perm` (เริ่มจากกลุ่มการเงินใน `api.py`, `ledger.py`, `receivables.py` ก่อน) และบังคับ `test_rbac.py` ใน CI *(Dependency ของความถูกต้องด้าน Role Permission Manager ทั้งระบบ)*
5. **`AUD-007` (High):** ป้องกัน Formula Injection + sanitize filename ใน `kamra/tm30.py`, เปลี่ยน 5 หน้าจอส่งออก CSV/XLS มาใช้ `lib/csv.ts`, ปรับ `lib/tm30.ts` ให้ใช้ CSRF retry/`kamra:auth-error` และอัปเดต `docs/tm30-review.md`
6. **`AUD-004` (High):** เพิ่มพารามิเตอร์และการบันทึก `slot_minutes` ใน `kamra.recreation.save_facility`
7. **`AUD-005` (High):** แก้ `visibleApps()` ให้รองรับ `always: true` และปรับ `Home()` ให้ส่ง `modules`/`can`
8. **`AUD-008` (High):** ปิดการแก้ไขแถวห้องว่าง/แถวที่บันทึกแล้วใน `UtilityMeters.tsx`, เพิ่ม sequence/unsaved guard และแก้ N+1 query ใน `kamra/apartment_meters.py`
9. **`AUD-S02` (Verification Gate):** รัน `bench run-tests --app kamra` และ UAT บน staging ที่มี Frappe + MariaDB + Redis จริง

### ระยะที่ 3: แก้เพื่อเพิ่มความสะดวก ความสม่ำเสมอ และลดความสับสน (P2–P3)
10. **`AUD-010` (Medium):** ปรับ `Apartment.tsx` ให้ใช้ inclusive end date ครบทุกฟอร์มย่อยและแก้แบนเนอร์ที่ขัดแย้ง
11. **`AUD-009` (Medium):** ซ่อนหน้า MOCK-only `SalesChannels` ออกจากเมนู production และปรับสิทธิ์เมนู Revenue ของ `Revenue Manager` ให้ตรงกัน
12. **`AUD-011` (Medium):** เปลี่ยน `PublicCheckin` และ `GuestLaundryCard` ไปใช้ `callGuest()` พร้อม error UI ที่สมบูรณ์
13. **`AUD-012` (Medium):** แยกข้อความ error หน้า `Login`, เพิ่ม `.catch()`/loading/sequence guard ใน `Guests`, `TapeChart`, `BookingDialog`, `AppShell` และเพิ่ม submit lock ใน `Payables`
14. **`AUD-013` (Medium):** เพิ่ม route guard ใน `App.tsx`, ซ่อน `Settings` ใน `AccountMenu` สำหรับบทบาทที่ไม่มีสิทธิ์ และเช็กสิทธิ์ก่อน fetch ใน `Payables` *(ควรทำหลัง `AUD-005` เพื่อใช้สิทธิ์จาก `lib/apps.ts` ร่วมกัน)*
15. **`AUD-014` (Medium):** แทนที่ `window.prompt()`/`window.alert()` ใน Credit Note และ Reports, ปรับปรุง focus/ARIA/`Escape` ใน `Sheet`, แก้ nested `<main>` ใน `TM30Review` และเพิ่ม keyboard access ใน `OrderHistory`
16. **`AUD-S01` (Medium):** ตรวจสอบและแก้สาเหตุการค้างของ `apartment-work-browser-check.mjs`
17. **`AUD-015` (Low):** แก้ลิงก์เสีย/`<Link>` ใน `Developers.tsx`, ซ่อม `beds24-check.mjs`, เก็บตกคำแปลภาษาไทยและข้อความอังกฤษตกค้าง

### ระยะที่ 4: Enhancements ที่แนะนำเพิ่มเติม (แยกต่างหาก ไม่นับรวมในยอด Defect)
- **ENH-001 (Performance / Bundle Size):** แยก/บีบอัด chunk ไฟล์แปลภาษาที่มีขนาดเกิน 500 kB หลัง minify (`ar` 612 kB, `vi` 564 kB, `sw` 507 kB, `th` 502 kB ตามคำเตือนของ Vite build) หรือแบ่งโหลดตาม namespace/route
- **ENH-002 (i18n Completeness):** เพิ่มความครอบคลุมคำแปลสำหรับภาษาที่เปิดใช้งานแต่ยังแปลน้อย (`fil` 15.2%, `de` 5.2%, `id` 5.0%) หรือแสดงป้าย beta สำหรับภาษาที่ยังแปลไม่ครบ
- **ENH-003 (Accessibility Audit):** ดำเนินการตรวจสอบ WCAG 2.1 AA เต็มรูปแบบ (screen reader testing, color-independent status badges, keyboard shortcuts ครบทุกหน้าจอ) หลังจากแก้ `AUD-014`
- **ENH-004 (Data-Loss Protection):** เพิ่มมาตรฐาน `beforeunload` / unsaved-changes confirmation hook กลางสำหรับฟอร์มที่มีการกรอกข้อมูลยาว (เช่น `UtilityMeters`, `SettingsHub`, `BanquetFunction`, `Apartment`)

---

## 8. Verification Results

| การตรวจ / คำสั่ง | ผลลัพธ์ | หลักฐาน | ข้อจำกัด |
|---|---|---|---|
| `cd frontend && npx tsc -b --noEmit` | **PASS** (`exit 0`) | TypeScript compile ผ่านทุกไฟล์โดยไม่มี type error | ไม่ยืนยัน runtime behavior หรือ backend API contract |
| `cd frontend && npx vite build --outDir /tmp/kamra-audit-dist` | **PASS** (`exit 0`, 11.01s) | Production bundle build สำเร็จ (พบคำเตือน chunk > 500 kB ในไฟล์ locale `ar`, `vi`, `sw`, `th`) | ไม่ได้เขียนทับ `kamra/public/frontend`; ไม่ยืนยัน runtime |
| Frontend npm static/unit checks (13 scripts: `i18n:check`, `languages:check`, `phone:check`, `csv:check`, `booking-defaults:check`, `key-notice:check`, `night-prices:check`, `addup:check`, `agent-order:check`, `dates:check`, `offline:check`, `bill:check`, `manual-payout:contract-check`) | **PASS** (13/13, `exit 0`) | Logic helper และ contract tests ผ่านทั้งหมด | ทดสอบเฉพาะ pure functions และ contract ที่กำหนดไว้ |
| `cd frontend && npm run i18n:coverage` & `node scripts/i18n-english-scan.mjs` | **INFO / FINDINGS** | `th` 6744/7074 (95.3%, ขาด 330); `de` 5.2%, `id` 5.0%, `fil` 15.2%; พบ 130 English-leak candidates ใน 259 ไฟล์ (`AUD-015`) | ตัวสแกนเป็น heuristic ต้องคัดกรองคำเฉพาะ/รหัสทางเทคนิค |
| Standalone frontend contract scripts (`rr4-check`, `apartment-check`, `counter-income-contract-check`, `hotel-finance-contract-check`, `ttlock-settings-check`) | **PASS** (5/5, `exit 0`) | ผ่านครบทุกสคริปต์ (ลบไฟล์ screenshot ชั่วคราวที่ `ttlock-settings-check` สร้างออกแล้วเพื่อรักษา working tree) | ใช้ mocked/static contracts ไม่ได้ต่อ Frappe จริง |
| `cd frontend && node scripts/beds24-check.mjs` | **FAIL** | `Error: Unexpected import in Beds24 UI test: ./DailyRoomAllocationEditor` ที่ `beds24-check.mjs:19` (`AUD-015`) | สคริปต์หยุดก่อนรัน assertions |
| Playwright: `theme-ui-check.mjs` | **PASS** (`exit 0`) | 339 assertions ผ่านทั้ง desktop/mobile, Light/Dark/Hybrid/System, contrast และ focus | Synthetic fixtures |
| Playwright: `daily-room-allocation-ui-check.mjs` | **PASS** (`exit 0`) | 12/12 assertions ผ่าน | Synthetic fixtures |
| Playwright: `tape-chart-ui-check.mjs` | **PASS** (`exit 0`) | ผ่านรวมถึง 150-room scale และ Room Board regression | Synthetic HTTP fixtures (พบ expected mocked network errors ใน console ของ test case) |
| Playwright: `counter-income-check.mjs` & `hotel-finance-check.mjs` | **PASS** (2/2, `exit 0`) | ผ่าน routes, replay keys, decimal strings, property isolation, role boundaries และ Thai copy | Synthetic HTTP fixtures เท่านั้น ไม่ได้ต่อ MariaDB จริง |
| Playwright: `apartment-browser-check.mjs` & `apartment-billing-browser-check.mjs` | **PASS** (2/2, `exit 0`) | ผ่าน lifecycle, deposit, meter baseline, renew/move/close/handover, billing allocation และ role boundaries | Synthetic HTTP fixtures (all APIs mocked) |
| Playwright: `apartment-work-browser-check.mjs` | **BLOCKED / TIMEOUT** | ค้างเกิน 75 วินาทีโดยไม่มี output (`AUD-S01`) | ยุติกระบวนการหลัง 75s เพื่อไม่ให้ค้าง |
| Python standalone mock unit tests (`PYTHONDONTWRITEBYTECODE=1 /opt/homebrew/bin/python3.12 -m unittest ...`) | **PASS 44 โมดูล (969 tests)** / **BLOCKED 8 โมดูล** | ผ่าน 44 โมดูล (รวม `test_tm30`, `test_rr4_*`, `test_ttlock_mock`, `test_apartment*`, `test_beds24_*`, `test_nightly_quota_*`, `test_hotel_finance_*`, `test_ota_finance_*`, `test_tape_chart_monthly_quota`, `test_ui_language_logic`) | 3 โมดูลต้องใช้ `frappe`, 2 โมดูล (`test_apartment_work_orders`, `test_manual_payout`) ขาด `PIL`, 3 โมดูลใช้รูปแบบ `pytest` |
| Static AST Cross-Codebase Audit (Frontend API calls vs Backend `@frappe.whitelist`, Routes, RBAC) | **COMPLETED (Findings Found)** | ตรวจ 479 frontend API calls vs 746 backend endpoints (พบ `AUD-004`), 128 routes (`AUD-013`, `AUD-015`), RBAC 746 endpoints (`AUD-001`, `AUD-003`) | ไม่ครอบคลุม dynamic runtime behavior หรือ SQL execution |
| `kamra.tests.test_rbac` / `kamra.tests.test_edit_folio_charge` / `bench run-tests` | **BLOCKED** | `ModuleNotFoundError: No module named 'frappe'` และ Docker daemon ไม่ทำงาน | ต้องรันใน Frappe bench / Docker container |

---

## 9. Blockers, Unknowns and Open Questions

### ส่วนที่ยังตรวจไม่ได้และสาเหตุ
1. **Live Frappe + MariaDB + Redis Runtime & SQL Transactions:** Docker daemon ปิดอยู่และไม่ได้ติดตั้ง `bench` บนเครื่อง local จึงไม่สามารถรัน backend test suite ที่ต้องพึ่ง Frappe (`test_rbac.py`, `test_edit_folio_charge.py`, `eval_harness`) หรือทดสอบ live E2E ผ่าน API จริงได้
2. **Python Image-Dependent Tests:** `test_apartment_work_orders` และ `test_manual_payout` ล้มเหลวจาก `ModuleNotFoundError: No module named 'PIL'` ใน Homebrew Python 3.12 และ `test_deposit_logic` / `test_llm_compat` / `test_reservation_state` ต้องใช้ `pytest`
3. **Playwright Visual Evidence ใน `tm30-ui-check.mjs` และ `rr4-ui-check.mjs`:** ไม่ได้สั่งรันเนื่องจากสคริปต์ออกแบบให้เขียนไฟล์ภาพลงโฟลเดอร์ `qa-evidence/` ภายใน repository (เพื่อรักษาความสะอาดของ working tree ตามข้อกำหนดการตรวจ)
4. **Live External Integrations:** Beds24 API, Agoda Nightly Quota sync, TTLock cloud/hardware, WhatsApp/Email delivery และ Payment Gateway อยู่นอกขอบเขตที่สามารถทดสอบจริงได้ในเครื่อง local และเพื่อหลีกเลี่ยงการส่งข้อความหรือธุรกรรมจริง
5. **`apartment-work-browser-check.mjs` Hang (`AUD-S01`):** ยังไม่ทราบแน่ชัดว่าสาเหตุมาจากตัวสคริปต์ทดสอบหรือ regression ของหน้าจอ Apartment Work Orders

### สิ่งที่ต้องมีเพื่อดำเนินการตรวจต่อให้สมบูรณ์
- สภาพแวดล้อม staging หรือ Docker dev container ที่รัน Frappe v16 + MariaDB + Redis + Worker + Socket.IO พร้อมบัญชีทดสอบแยกตามบทบาท (`Hotel Admin`, `Front Desk`, `Housekeeping`, `Finance`, `F&B`, `Revenue Manager`, `Banquet`, `Recreation`, `Owner`) บนอย่างน้อย 2 Properties (เพื่อตรวจ multi-property isolation จริง)
- Sandbox credentials ที่ได้รับอนุญาตสำหรับ Beds24 / TTLock / Payment Gateway (หากต้องการรับรอง integration)

### คำถามด้าน Business Rules ที่มีผลต่อการออกแบบแนวทางแก้
1. **นโยบายบัญชีของ `edit_folio_charge` (`AUD-006`):** ฝ่ายบัญชี/PO ต้องการให้การแก้ไขรายการใน Folio เป็นแบบ **append-only (reversal + new row)** ตาม `architecture.md` เสมอ หรืออนุญาตให้แก้ in-place ได้เฉพาะรายการที่ยังไม่ผ่าน Night Audit (วันบัญชีปัจจุบัน) โดยลง journal ปรับฐานภาษีครบถ้วน?
2. **นโยบายการส่งออก TM30 Excel (`AUD-007`):** ต้องการให้เปิดใช้งาน TM30 Excel export อย่างถาวร (และปรับแก้ `docs/tm30-review.md` ให้ตรงกัน) หรือยังต้องการควบคุมด้วย feature flag ตามเอกสารเดิม?
3. **ขอบเขตของ `SalesChannels` และสิทธิ์ `Revenue Manager` (`AUD-009`):** หน้า `SalesChannels` (MOCK-only) จะถูกนำออก/ซ่อนไว้หลัง flag หรือจะเชื่อมกับ Beds24 จริง และ `Revenue Manager` ควรมีสิทธิ์จัดการ Channel Manager หรือดูได้อย่างเดียว?
4. **ขอบเขตภาษาที่รองรับอย่างเป็นทางการ (`AUD-015` / `ENH-002`):** ภาษาที่มีคำแปลต่ำกว่า 20% (`fil`, `de`, `id`) ควรเปิดให้เลือกใน production หรือซ่อนจนกว่าจะแปลครบเกณฑ์ขั้นต่ำ?

### ความเสี่ยงที่ยังยืนยันหรือปฏิเสธไม่ได้
- ความถูกต้องของ concurrency/locking เมื่อพนักงานหลายคนแก้ไข/รับชำระ/คืนเงิน Folio เดียวกัน หรือจองห้องสุดท้ายพร้อมกับ OTA webhook
- ความเสถียรของ Socket.IO realtime updates บน `/kds` (Kitchen Display), POS และ Housekeeping board เมื่อใช้งานต่อเนื่องหลายชั่วโมง
- พฤติกรรม session expiry, multi-tab property switch และ browser back/refresh บน Frappe production server จริงหลัง proxy/CDN
