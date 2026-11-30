# รายงานการทดสอบและประกันคุณภาพภาษาไทย TravigoPMS (Thai Localization QA Report)

## 1. สรุปผลการทดสอบเชิงเทคนิค (Build, Typecheck, i18n & Unit Tests)

การทดสอบทั้งหมดด้านล่างถูกสั่งรันจริงในสภาพแวดล้อมปัจจุบันหลังแก้ไขซอร์สโค้ดและ build bundle ครั้งสุดท้าย:

| ชุดการทดสอบ (Command) | ผลลัพธ์ | รายละเอียดที่ตรวจสอบจริง |
|---|---|---|
| `cd frontend && npm run i18n:check` | **PASSED** | ผ่านการตรวจความครบถ้วนของพจนานุกรม, placeholder `{var}`, duplicate calls, ทุกภาษาที่รองรับ, และ Apartment Thai supplement/fallback |
| `cd frontend && npm run i18n:coverage` | **PASSED** | `th: 7041/7041 (100.0%), missing 0, extra 986` |
| `cd frontend && npm run languages:check` | **PASSED** | ตรวจสอบ `enabledLanguages`, ค่าเริ่มต้นภาษาไทย และตัวสลับภาษา |
| `cd frontend && npm run dates:check` | **PASSED** | ตรวจสอบการคำนวณและจัดรูปแบบวันที่ข้าม locale (`es`, `pt`, `en`) |
| `cd frontend && npm run build` (`tsc -b && vite build`) | **PASSED** | TypeScript strict build 0 errors; Vite production bundle สร้างสำเร็จใน 3.88s (`kamra/public/frontend/*`) |
| `npm run phone:check` | **PASSED** | การจัดรูปแบบหมายเลขโทรศัพท์ |
| `npm run csv:check` | **PASSED** | การส่งออกและประมวลผล CSV |
| `npm run booking-defaults:check` | **PASSED** | ค่าเริ่มต้นการสร้างการจอง |
| `npm run key-notice:check` | **PASSED** | ข้อความแจ้งรหัสกุญแจผู้เข้าพัก |
| `npm run night-prices:check` | **PASSED** | การคำนวณและแสดงราคาห้องต่อคืน |
| `npm run addup:check` | **PASSED** | การรวมยอดบิลและค่าใช้จ่าย |
| `npm run agent-order:check` | **PASSED** | ลำดับคำสั่งและข้อมูลเอเจนต์ |
| `npm run offline:check` | **PASSED** | พฤติกรรมโหมดออฟไลน์ |
| `npm run bill:check` | **PASSED** | การคำนวณบิล POS / ห้องพัก |
| `npm run manual-payout:contract-check` | **PASSED** | สัญญาข้อมูลการจ่ายเงินคืน/จ่ายออกด้วยตนเอง |
| `node scripts/beds24-check.mjs` | **PASSED** | ตรวจสอบ UI/i18n โมดูล Beds24 (`"Sales Channels": "ช่องทางขาย"`) |
| `node scripts/ttlock-settings-check.mjs` | **PASSED** | ตรวจสอบโมดูลตั้งค่า TTLock |
| `node scripts/apartment-check.mjs` | **PASSED** | ตรวจสอบตรรกะและคำศัพท์อพาร์ตเมนต์รายเดือน |
| `node scripts/hotel-finance-check.mjs` | **PASSED** | ตรวจสอบคำศัพท์และตรรกะการเงินโรงแรม |
| `node scripts/hotel-finance-contract-check.mjs` | **PASSED** | สัญญาข้อมูลการเงินโรงแรม |
| `node scripts/counter-income-check.mjs` | **PASSED** | ตรวจสอบรายรับหน้าเคาน์เตอร์ |
| `node scripts/counter-income-contract-check.mjs` | **PASSED** | สัญญาข้อมูลรายรับหน้าเคาน์เตอร์ |
| `node scripts/rr4-check.mjs` | **PASSED** | ตรวจสอบตรรกะทะเบียนผู้พัก ร.ร.4 |
| `PYTHONPATH=. python3 -m unittest kamra.tests.test_ui_language_logic -v` | **PASSED** | 6/6 Python unit tests ผ่านทั้งหมด |
| Backend CSV Validator (`kamra/translations/th.csv`) | **PASSED** | 1,755 แถว · 0 คีย์ซ้ำ · 0 placeholder mismatch · 0 คำศัพท์ต้องห้าม · ครอบคลุม 1,440 `_()` ใน `kamra/**/*.py` |

---

## 2. ผลการทดสอบเบราว์เซอร์จริง (Playwright UI & Visual QA)

| ชุดทดสอบ Playwright | ผลลัพธ์ | ขอบเขตที่ยืนยันในเบราว์เซอร์จริง (Chromium) |
|---|---|---|
| `npm run manual-payout:check` | **PASSED** | หน้าจอจ่ายเงินออก (รวมความกว้างหน้าจอมือถือ) |
| `npm run theme:check` | **PASSED** | 339 assertions: ธีมสว่าง/มืด, Desktop & Mobile Chrome, Shell navigation |
| `node scripts/rr4-ui-check.mjs` | **PASSED** | หน้าทะเบียนผู้พัก ร.ร.4 ในภาษาไทย |
| `node scripts/tm30-ui-check.mjs` | **PASSED** | 40 assertions: built SPA `/tm30` ทั้งภาษาไทยและภาษาอังกฤษ, Desktop & Mobile, Privacy gates |
| `node scripts/tape-chart-ui-check.mjs` | **PASSED** | ผังสถานะห้องพัก (Tape Chart) รวมสเกล 150 ห้อง และ Room Board regression |
| `node scripts/apartment-browser-check.mjs` | **PASSED** | หน้าจอเช่ารายเดือน/อพาร์ตเมนต์หลัก |
| `node scripts/apartment-billing-browser-check.mjs` | **PASSED** | รอบบิลรายเดือนและมิเตอร์น้ำ-ไฟ |
| `node scripts/apartment-work-browser-check.mjs` | **PASSED** | ใบงานแจ้งซ่อม/บำรุงรักษาอพาร์ตเมนต์ |
| Custom Multi-Viewport Thai/English Playwright QA | **PASSED** | 12/12 checks: `/login` (Desktop 1440×900, Tablet 768×1024, Mobile 390×844 ทั้ง TH & EN), `/apps`, `/rr4` (ยืนยันสิทธิ์เข้าถึงไม่รั่วภาษาไทยในโหมด EN), `/settings/integrations/ttlock` (ยืนยันสถานะ PIN แปลไทยครบ) — **0px horizontal overflow ทุกหน้าจอ**, ยืนยันฟอนต์ `Noto Sans Thai`, `html[lang]`, ไม่พบ `verb\|`/`status\|` หรือ `{var}` ค้างบนจอ |

---

## 3. เช็กลิสต์การทดสอบด้านฟังก์ชันและหน้าตาการแสดงผล (Functional & Visual QA Checklist)

### 3.1 Functional Checklist
- [x] สลับภาษา `ไทย ↔ English` บนหน้าจอจริงและตรวจสอบว่า `document.documentElement.lang` เปลี่ยนตามถูกต้อง
- [x] ตรวจสอบว่าไม่มีภาษาไทยรั่วในโหมดภาษาอังกฤษ (แก้ไขจุดรั่วที่พบจริงใน `App.tsx` หน้า `/rr4` และยืนยันด้วย Playwright แล้ว)
- [x] ตรวจสอบว่าไม่มี raw sense prefix (`verb|`, `status|`, `noun|`) หรือ placeholder `{var}` แสดงดิบบน UI
- [x] ตรวจสอบ placeholder parity ครบทั้ง 8,027 คีย์ใน `th.json` และ 1,755 แถวใน `kamra/translations/th.csv`
- [x] ตรวจสอบว่า Business logic, API endpoints, internal enum values (`CHECKED_IN`, `Dirty` ฯลฯ), และการคำนวณทางการเงินไม่ถูกเปลี่ยนแปลง
- [x] ตรวจสอบการแยกคำศัพท์ Daily (ผู้เข้าพัก / การจอง / เช็กอิน) ออกจาก Monthly Apartment (ผู้เช่า / สัญญาเช่า / ย้ายเข้า-ย้ายออก / เงินประกันการเช่า)
- [x] ตรวจสอบการแยกคำศัพท์ทางบัญชี (`Void` / `Refund` / `Cancel` / `Reverse` / `Delete`)

### 3.2 Visual & Typography Checklist
- [x] ยืนยันการโหลดและใช้งานฟอนต์ `Noto Sans Thai` ผ่าน `getComputedStyle(document.body).fontFamily`
- [x] ยืนยัน 0px horizontal overflow บน Desktop (1440×900), Tablet (768×1024), และ Mobile (390×844) ในหน้าจอที่ทดสอบ
- [x] ยืนยันการตัดบรรทัดและการแสดงผลสระ-วรรณยุกต์ภาษาไทยใน Sidebar, Topbar, Settings Hub, Login, Tape Chart, Apartment, RR4 และ TM30
- [x] ยืนยันการแสดงวันที่ภาษาไทยร่วมกับปี ค.ศ. (`th-TH-u-ca-gregory`) ในไลบรารี `i18n.ts` และ `localDates.ts`

---

## 4. ตารางความครอบคลุมแยกตามโมดูล (Source-Code Coverage vs. Runtime UI Coverage)

| Module | Strings Found | Translated | Approved English | Unresolved | Source-Code Coverage | Runtime UI Test Status |
|---|---:|---:|---:|---:|---:|---|
| Dashboard & Shell | 291 | 284 | 7 | 0 | 100.0% | Verified (Theme/Shell + `/apps` Playwright) |
| Reservations & Booking Engine | 976 | 970 | 6 | 0 | 100.0% | Static/Unit Verified (Live booking flow untested without Frappe DB) |
| Front Desk & Guests (incl. RR4/TM30) | 687 | 679 | 8 | 0 | 100.0% | Verified (RR4 + TM30 + Tape Chart Playwright) |
| Room & Inventory Management | 55 | 55 | 0 | 0 | 100.0% | Verified (Tape Chart / Room Board Playwright) |
| Housekeeping, Laundry & Operations | 309 | 307 | 2 | 0 | 100.0% | Static/Build Verified (Live HK/Laundry screens untested) |
| Rates & Revenue Management | 91 | 88 | 3 | 0 | 100.0% | Static/Unit Verified (`night-prices:check`) |
| Billing, Folio, Cashier & Finance | 1,072 | 1,065 | 7 | 0 | 100.0% | Partially Verified (Manual Payout Playwright + Hotel Finance/Counter Income checks; live Folio/Night Audit untested) |
| Daily & Monthly Accommodation (Apartment) | 204 | 204 | 0 | 0 | 100.0% | Verified (Apartment + Billing + Work Playwright 3 suites) |
| OTA & Channel Management (Beds24) | 100 | 99 | 1 | 0 | 100.0% | Contract Verified (`beds24-check.mjs`; live Beds24 sync untested) |
| Digital Access (TTLock) | 30 | 30 | 0 | 0 | 100.0% | Verified (`ttlock-settings-check.mjs` + Custom TTLock Playwright) |
| Banquets & Events | 634 | 632 | 2 | 0 | 100.0% | Static/Build Verified (Live UI untested without Frappe DB) |
| F&B, POS & Kitchen | 541 | 528 | 13 | 0 | 100.0% | Static/Unit Verified (`bill:check`; live POS/KDS UI untested) |
| Reports & Analytics | 83 | 77 | 6 | 0 | 100.0% | Static/Build Verified (Live report generation untested) |
| WhatsApp & AI Assistant | 245 | 243 | 2 | 0 | 100.0% | Static/Build Verified (Live webhook/chat untested) |
| Administration, Settings & Shared | 947 | 942 | 5 | 0 | 100.0% | Verified (`/login`, SettingsHub, `languages:check`) |
| Backend Python (`kamra/translations/th.csv`) | 1,440 | 1,440 | 0 | 0 | 100.0% | Static/Unit Verified (`test_ui_language_logic` + CSV validator; live Frappe server untested) |

---

## 5. หน้าจอและเวิร์กโฟลว์ที่ยังไม่สามารถทดสอบบนรันไทม์จริงได้ (Untested Areas)

เนื่องจากสภาพแวดล้อมนี้ไม่มี Frappe bench / MariaDB server ที่รันอยู่จริง (พอร์ต 8000/8080 ไม่เปิดให้บริการ) จึงไม่สามารถทดสอบส่วนต่อไปนี้แบบ End-to-End กับฐานข้อมูลจริงได้:
1. การสร้าง/แก้ไขการจองจริง, การเช็กอิน-เช็กเอาต์จริง, และการบันทึก/โอน/แยก Folio ผ่าน API ของ Frappe
2. กระบวนการ **Night Audit / End of Day Wizard** แบบเต็มรอบ
3. หน้าจอ **POS, Kitchen Display (KDS), Banquets (BEO), Housekeeping Mobile App, Laundry, ReportsHub, WhatsApp Chat** บนข้อมูลฐานข้อมูลจริง
4. การสร้างเอกสาร **PDF / Print Format** (ใบกำกับภาษี, ใบเสร็จรับเงิน, ใบลงทะเบียนผู้เข้าพัก GRC, ใบสั่งงานจัดเลี้ยง BEO) และการส่ง **Email / SMS / WhatsApp** จาก Frappe backend เพื่อตรวจการฝังฟอนต์ภาษาไทยใน PDF (WeasyPrint / wkhtmltopdf)
5. การเชื่อมต่อ API ภายนอกจริงกับ **Beds24** และ **TTLock**
6. ชุดทดสอบ integration ฝั่ง Frappe (`bench --site <site> run-tests` และ `eval_harness`)

---

## 6. ข้อบกพร่องคงค้าง (Outstanding Defects)

- **Critical / High**: **0 รายการ** (ไม่พบคีย์ขาดหาย, ข้อความเสียหาย, ภาษาไทยรั่วในโหมดอังกฤษ, หรือข้อผิดพลาดการ build)
- **Medium / Low (สภาพแวดล้อมที่ต้องยืนยันบน Staging)**:
  1. ต้องยืนยันการฝังฟอนต์ภาษาไทยในเอกสาร PDF ที่เรนเดอร์จากฝั่ง Frappe Server (`Print Format` / `wkhtmltopdf` / `WeasyPrint`) บนเครื่อง Staging
  2. ต้องยืนยันว่า `bench --site <site> clear-cache` โหลด `kamra/translations/th.csv` (1,755 แถว) ครบถ้วนในข้อความ validation error ของ Frappe

---

## 7. การประเมินความพร้อมก่อนขึ้นใช้งานจริง (Final Release-Readiness Assessment)

**สถานะ: พร้อมสำหรับ Deploy ขึ้น Staging / UAT (Ready for Staging & UAT; Conditionally Ready for Production หลังผ่าน Smoke Test บน Staging)**

- **ด้านซอร์สโค้ดและพจนานุกรมภาษาไทย**: **ผ่านเกณฑ์สมบูรณ์** — ครอบคลุม 100% ของคีย์ Frontend (`7,041/7,041` ใน catalog + 986 คีย์เสริม) และ 100% ของข้อความ `_()` ใน Backend (`1,440/1,440` ใน `kamra/translations/th.csv`), ปราศจากคำแปลผิดความหมาย คำศัพท์ต้องห้าม หรือ placeholder mismatch และคงความเข้ากันได้ของภาษาอังกฤษครบถ้วน
- **เงื่อนไขก่อนเปิดใช้งานจริงบน Production**:
  1. สำรองข้อมูลด้วย `bench --site <site> backup --with-files` ก่อนการอัปเดตทุกครั้ง
  2. รัน `bench --site <site> clear-cache` และทดสอบ Smoke Test 5 เส้นทางหลักบน Staging (สร้างการจอง → เช็กอิน → บันทึกค่าใช้จ่าย/พิมพ์ใบกำกับภาษี PDF → เช็กเอาต์ → ปิดยอดประจำวัน) รวมถึงตรวจข้อความ Error จาก Frappe และฟอนต์ภาษาไทยใน PDF
