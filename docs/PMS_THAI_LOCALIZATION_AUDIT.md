# รายงานการตรวจสอบและปรับปรุงระบบภาษาไทย TravigoPMS (Thai Localization Audit Report)

## 1. บทสรุปผู้บริหาร (Executive Summary)

การตรวจสอบและปรับปรุงระบบภาษาไทยของ **TravigoPMS (`kamra`)** ครอบคลุมทั้งฝั่ง Frontend (React 19 + TypeScript + Vite SPA) และฝั่ง Backend (Frappe Python + Country Localization Packs + CSV Translations) โดยดำเนินการแก้ไขในซอร์สโค้ดจริงทั้งหมดและสร้างชุด Production Bundle ใหม่เรียบร้อยแล้ว

ผลลัพธ์สำคัญที่ตรวจสอบได้จากซอร์สโค้ดจริง:
- **Frontend (`frontend/src/i18n/locales/th.json`)**: เพิ่มและแก้ไขคำแปลภาษาไทยจากเดิมที่มีคำแปลไทยเพียง **951 คีย์** (จาก 6,912 คีย์ โดยมีถึง 5,946 คีย์ที่เป็นภาษาอังกฤษค้างไว้และ 15 คีย์ที่มีข้อความเสียหาย/เพี้ยน) เป็น **8,027 คีย์** ครอบคลุม **7,041 / 7,041 คีย์ใน `catalog.csv` (100.0%)** พร้อมคีย์อ้างอิงทางอ้อมอีก 986 คีย์ (รวม 7,936 คีย์ภาษาไทย + 91 คีย์ตัวย่อ/แบรนด์/ตัวเลขที่ได้รับอนุมัติ)
- **Backend (`kamra/translations/th.csv`)**: ขยายจากเดิมเพียง **48 แถว** เป็น **1,755 แถว** ครอบคลุมข้อความ `_("...")` ทั้งหมด **1,440 ข้อความ** ในซอร์สโค้ด Python ของ `kamra/` (ไม่รวมไฟล์ทดสอบ)
- **แก้ไขจุด Hardcode และปัญหา Locale ในซอร์สโค้ด 8 ไฟล์**: แก้ไขข้อความภาษาไทยที่เขียนตายตัวใน `App.tsx` (รั่วในโหมดภาษาอังกฤษ), ข้อความภาษาอังกฤษที่ไม่ได้ผ่าน `t()` ใน `ChannelConnectionActions.tsx`, `ReservationDetail.tsx`, `Recreation.tsx`, `TTLockPage.tsx`, `configs.ts`, และแก้ Locale วันที่ใน `i18n.ts` / `localDates.ts` เป็น `th-TH-u-ca-gregory` เพื่อแสดงเดือนไทยคู่กับปี ค.ศ. อย่างสม่ำเสมอ
- **แก้ไขคำศัพท์ไม่สม่ำเสมอในไฟล์เสริม**: ปรับมาตรฐานคำว่า `ซิงค์` → `ซิงก์`, `แขก` → `ผู้เข้าพัก`, `สถานที่` → `ที่พัก`, และ `Channel Manager` → `ระบบจัดการช่องทางการขายห้องพัก` ใน `frontend/src/i18n/beds24.ts` และ `frontend/src/i18n/apartment.ts`
- **ผ่านการตรวจสอบอัตโนมัติและเบราว์เซอร์จริงทั้งหมด**: `npm run i18n:check`, `npm run i18n:coverage`, `npm run build`, Unit/Contract Checks 16 ชุด, Python unit tests 6/6 กรณี, และ Playwright UI checks 9 ชุด (รวมทั้ง Desktop/Tablet/Mobile ทั้งภาษาไทยและภาษาอังกฤษ)

---

## 2. ขอบเขตการตรวจสอบและโครงสร้างคลังซอร์สโค้ด (Scope & Repository Structure)

### 2.1 จำนวนไฟล์ที่ตรวจสอบทั้งหมด

| ส่วนของระบบ | ประเภทไฟล์ | จำนวนไฟล์ที่ตรวจสอบ |
|---|---|---:|
| Frontend Source (`frontend/src/`) | `.ts`, `.tsx`, `.css`, `.json` | 284 ไฟล์ (255 ไฟล์โค้ด/หน้าจอหลัก + ไฟล์ i18n/สไตล์) |
| Frontend Entry & Config | `frontend/index.html`, `package.json`, `scripts/*` | 30+ ไฟล์ |
| Backend Python (`kamra/**/*.py`) | `.py` (API, DocTypes, Reports, Localization, MCP, Print) | 984 ไฟล์ |
| Backend Translations & Web Templates | `kamra/translations/th.csv`, `kamra/www/kamra.html`, `kamra/public/frontend/index.html` | 3 ไฟล์ |

### 2.2 สถาปัตยกรรมระบบภาษา (i18n Architecture)

- **Frontend (`frontend/src/lib/i18n.ts`, `frontend/src/lib/locales.ts`, `frontend/src/lib/enabledLanguages.ts`)**:
  - ภาษาเริ่มต้นของระบบ: `DEFAULT_UI_LANG = "th"` (เก็บค่าผู้ใช้ใน `localStorage["kamra-lang"]` และอัปเดต `document.documentElement.lang`)
  - ฟังก์ชันหลัก: `t(key, vars)`, `tn(n, one, other, vars)`, `useT()`, `uiDateLocale()`
  - โครงสร้างการผสานพจนานุกรมภาษาไทย (ลำดับความสำคัญจากสูงไปต่ำ):
    1. `frontend/src/i18n/locales/th.json` (ไฟล์หลัก)
    2. `frontend/src/i18n/hotelFinance.ts` (`HOTEL_FINANCE_THAI`)
    3. `frontend/src/i18n/beds24.ts` (`BEDS24_THAI`)
    4. `frontend/src/i18n/apartment.ts` (`APARTMENT_THAI`)
  - รองรับ Sense Prefix (เช่น `verb|Open`, `status|Open`) โดยตัด prefix อัตโนมัติหากไม่พบคีย์ และรองรับการแทนค่าตัวแปร `{var}`
  - ฟอนต์ภาษาไทย: `frontend/index.html` โหลด **Noto Sans Thai** (น้ำหนัก 300–700) และ `frontend/src/index.css` กำหนด `--font-sans: "Noto Sans Thai", ...` ทั้งหน้าจอปกติและ `@media print`
- **Backend (`kamra/translations/th.csv`)**:
  - ใช้ระบบแปลมาตรฐานของ Frappe (`frappe._("...")`) อ่านคำแปลจาก `kamra/translations/th.csv` รูปแบบ 2 คอลัมน์ (`source,target`)

---

## 3. สถิติการตรวจสอบก่อนและหลังการปรับปรุง (Verified Audit Metrics)

| รายการตัวชี้วัด | ก่อนปรับปรุง | หลังปรับปรุง | หมายเหตุ |
|---|---:|---:|---|
| คีย์ทั้งหมดใน `frontend/src/i18n/locales/th.json` | 6,912 | 8,027 | เพิ่มคีย์ที่ขาดจาก `catalog.csv` และคีย์ทางอ้อม |
| คีย์ที่แปลเป็นภาษาไทยจริงใน `th.json` | 951 | 7,936 | อีก 91 คีย์เป็นตัวย่อ/แบรนด์/ตัวเลขที่ได้รับอนุมัติ |
| คีย์ภาษาอังกฤษค้างใน `th.json` (`value === key`) | 5,946 | 0 (ยกเว้น 91 คีย์ที่อนุมัติ) | คงเฉพาะแบรนด์/ตัวย่อ/สัญลักษณ์ |
| คีย์ที่เสียหาย/เพี้ยน (Corrupted XML/ความหมายผิด) | 15 | 0 | แก้ไขครบ 100% |
| คีย์ที่ขาดจาก `catalog.csv` (`i18n:coverage`) | 330 | 0 (7,041 / 7,041 = 100.0%) | ตรวจสอบด้วย `npm run i18n:coverage` |
| ข้อความ Hardcode / ขาด `t()` ในซอร์สโค้ด Frontend | 7 จุด (6 ไฟล์) | 0 จุด | แก้ไขโดยคง business logic เดิมทั้งหมด |
| ปัญหา Locale วันที่ (`th-TH` บังคับปี พ.ศ. / ขาด map `"th"`) | 2 ไฟล์ | 0 | ปรับเป็น `th-TH-u-ca-gregory` ใน `i18n.ts`, `localDates.ts` |
| แถวคำแปล Backend ใน `kamra/translations/th.csv` | 48 | 1,755 | ครอบคลุม 1,440 ข้อความ `_()` ทั้งหมดใน `kamra/**/*.py` |
| คำศัพท์ต้องห้าม (`เช็ค`, `ซิงค์`, `โฟลิโอ`, `ก่อนหักภาษี` ฯลฯ) | 49+ จุด | 0 จุด | ตรวจสอบด้วยสคริปต์ตรวจสอบคำศัพท์ทั่วทั้งชุดคำแปล |

---

## 4. รายงานการตรวจสอบแยกตามโมดูล (Module-by-Module Findings)

| โมดูล (Module) | ไฟล์ Frontend | สตริงที่พบ | แปลเป็นไทยแล้ว | อังกฤษที่อนุมัติ | คงค้าง | ความครอบคลุมซอร์สโค้ด | สถานะการทดสอบ |
|---|---:|---:|---:|---:|---:|---:|---|
| Dashboard & Shell | 11 | 291 | 284 | 7 | 0 | 100.0% | ผ่าน (Build + Theme/Shell Playwright) |
| Reservations & Booking Engine | 17 | 976 | 970 | 6 | 0 | 100.0% | ผ่าน (Build + Unit/Contract Checks) |
| Front Desk & Guests (รวม RR4 / TM30) | 16 | 687 | 679 | 8 | 0 | 100.0% | ผ่าน (RR4 + TM30 + TapeChart Playwright) |
| Room & Inventory Management | 3 | 55 | 55 | 0 | 0 | 100.0% | ผ่าน (TapeChart Playwright + Build) |
| Housekeeping, Laundry & Operations | 8 | 309 | 307 | 2 | 0 | 100.0% | ผ่าน (Build + i18n/Contract Checks) |
| Rates & Revenue Management | 4 | 91 | 88 | 3 | 0 | 100.0% | ผ่าน (Night Prices + Build) |
| Billing, Folio, Cashier & Finance | 35 | 1,072 | 1,065 | 7 | 0 | 100.0% | ผ่าน (Hotel Finance + Counter Income + Manual Payout Playwright) |
| Daily & Monthly Accommodation (Apartment) | 8 | 204 | 204 | 0 | 0 | 100.0% | ผ่าน (Apartment + Billing + Work Playwright 3 ชุด) |
| OTA & Channel Management (Beds24) | 6 | 100 | 99 | 1 | 0 | 100.0% | ผ่าน (`beds24-check.mjs` + Build) |
| Digital Access (TTLock) | 1 | 30 | 30 | 0 | 0 | 100.0% | ผ่าน (`ttlock-settings-check.mjs` + Custom Playwright) |
| Banquets & Events | 11 | 634 | 632 | 2 | 0 | 100.0% | ผ่าน (Build + i18n Check) |
| F&B, POS & Kitchen | 15 | 541 | 528 | 13 | 0 | 100.0% | ผ่าน (Build + `bill:check`) |
| Reports & Analytics | 2 | 83 | 77 | 6 | 0 | 100.0% | ผ่าน (Build + i18n Check) |
| WhatsApp & AI Assistant | 6 | 245 | 243 | 2 | 0 | 100.0% | ผ่าน (Build + i18n Check) |
| Administration, Settings & Shared | 112 | 947 | 942 | 5 | 0 | 100.0% | ผ่าน (`languages:check` + Settings/Login/Apps Playwright) |
| **Backend Python (`kamra/translations/th.csv`)** | **984** | **1,440** | **1,440** | **0** | **0** | **100.0%** | **ผ่าน (CSV/Placeholder Validator + Python Unit Tests 6/6)** |

> **หมายเหตุสำคัญด้านการวัดผล**: ตัวเลขความครอบคลุมในตารางข้างต้นคือ **Source-Code Localization Coverage** ที่คำนวณจากการสแกนสตริงจริงในซอร์สโค้ดเทียบกับพจนานุกรมที่โหลดใช้งาน ส่วนการทดสอบ **Runtime UI Coverage** ในเบราว์เซอร์จริงครอบคลุมหน้าจอหลักที่มี Playwright harness (ดูรายละเอียดแยกชัดเจนใน `docs/PMS_THAI_LOCALIZATION_QA.md`)

---

## 5. ตัวอย่างการแก้ไขคำแปลและข้อความ UX (Before vs. After)

| คีย์ต้นฉบับ (English) | เดิม (Before) | ใหม่ (After) | ประเภทการแก้ไข |
|---|---|---|---|
| `" Check out"` | `"ตรวจสอบ"` | `" เช็กเอาต์"` | แก้คำแปลผิดความหมายอย่างร้ายแรง |
| `" ingredient"` | `"(ช่างไม้) เลื่อยชุด..."` | `" วัตถุดิบ"` | แก้คำแปลพจนานุกรมผิดสาขา |
| `" folio"` | `"กระดาษพับสองยกสี่หน้า"` | `" บัญชีค่าใช้จ่ายผู้เข้าพัก"` | แก้คำแปลผิดความหมายเป็นศัพท์โรงแรมมาตรฐาน |
| `" · Cr "` | `"<g id=\"1\">Cr&#10;</g>"` | `" · เครดิต "` | แก้แท็ก XML เสียหายที่หลุดจากการแปลอัตโนมัติ |
| `" OB"` | `"waters_ world- class. kgm"` | `" ยอดยกมา"` | แก้สตริงขยะที่ไม่เกี่ยวข้อง (Opening Balance) |
| `" · No credit limit"` | `"วงเงินเครดิต"` | `" · ไม่จำกัดวงเงินเครดิต"` | แก้คำแปลที่ตกคำปฏิเสธจนความหมายตรงข้าม |
| `"{n} ad"` | `"{n} โฆษณา"` | `"ผู้ใหญ่ {n} ท่าน"` | แก้ตัวย่อ `ad` (adults) ที่แปลเป็นโฆษณา |
| `"{date} at {time}"` | `"% {date} เวลา% {time}"` | `"{date} เวลา {time}"` | แก้สัญลักษณ์ `%` เสียหาย |
| `" ({n} short)"` | `"({n} ตัวสั้น)"` | `" (ขาด {n})"` | แก้คำแปลตรงตัวผิดบริบทการนับเงิน/สต็อก |
| `" · event order out"` | `"· ลำดับกิจกรรมออก"` | `" · ออกใบสั่งงานจัดเลี้ยงแล้ว"` | ปรับเป็นศัพท์งานจัดเลี้ยง (BEO) มาตรฐาน |
| `" (tied to another function)"` | `"(ผูกกับฟังก์ชันอื่น)"` | `" (ผูกกับงานจัดเลี้ยงอื่น)"` | แยกคำว่า Function ในโมดูล Banquet |
| `"...city-ledger..."` | `"...ค่าบริการของเทศบาล..."` | `"...บัญชีลูกหนี้บริษัทและคู่ค้า..."` | แก้คำแปลบัญชีโรงแรมผิดบริบท |
| `"before tax"` | `"ก่อนหักภาษี"` | `"ก่อนภาษี"` | แก้ความหมายทางภาษีให้ถูกต้อง |
| `App.tsx` (RR4 Gate) | Hardcode `"ไม่มีสิทธิ์ดูทะเบียน ร.ร.4 ของโรงแรมนี้"` | `t("You do not have permission to view this property's R.R.4 guest register.")` → `"คุณไม่มีสิทธิ์ดูทะเบียนผู้พัก ร.ร.4 ของที่พักนี้"` | แก้ภาษาไทยรั่วในโหมดภาษาอังกฤษและมาตรฐานคำศัพท์ |
| `TTLockPage.tsx` | แสดง `row.status` / `row.delivery_status` ดิบเป็นอังกฤษ | ครอบด้วย `t(row.status)` / `t(row.delivery_status)` | แปลสถานะรหัสประตูจาก Backend ให้เป็นไทย |

---

## 6. รายการไฟล์ซอร์สโค้ดและเอกสารที่แก้ไข/สร้างใหม่

### ไฟล์ซอร์สโค้ดที่แก้ไขโดยตรง (12 ไฟล์ + Production Bundle)
1. `frontend/src/App.tsx` — เปลี่ยนข้อความสิทธิ์หน้า ร.ร.4 จากภาษาไทย hardcode มาใช้ `useT()`
2. `frontend/src/components/ChannelConnectionActions.tsx` — ครอบข้อความ `({qty} rooms, max {max})` ด้วย `t()`
3. `frontend/src/screens/ReservationDetail.tsx` — ครอบข้อความ `Finish check-in ({n})` ด้วย `translate()`
4. `frontend/src/screens/Recreation.tsx` — ครอบข้อความ `{n} min` ด้วย `t()`
5. `frontend/src/screens/settings/TTLockPage.tsx` — ครอบสถานะ `row.status` และ `row.delivery_status` ด้วย `t()`
6. `frontend/src/screens/configs.ts` — เปลี่ยนป้ายราคาที่ต่อสตริงไดนามิกเป็นคีย์คงที่ที่ระบบ i18n แปลได้ (`Base price / night`, `Extra adult / night`)
7. `frontend/src/lib/i18n.ts` — ปรับ `uiDateLocale("th")` เป็น `"th-TH-u-ca-gregory"` เพื่อแสดงเดือนไทยร่วมกับปี ค.ศ.
8. `frontend/src/lib/localDates.ts` — เพิ่ม mapping `"th"` → `"th-TH-u-ca-gregory"` ใน `kamraLocale()`
9. `frontend/src/i18n/beds24.ts` — ปรับมาตรฐาน `ซิงก์`, `ผู้เข้าพัก`, `ระบบจัดการช่องทางการขายห้องพัก`
10. `frontend/src/i18n/apartment.ts` — ปรับคำเรียก Property จาก `สถานที่` เป็น `ที่พัก`
11. `frontend/src/i18n/locales/th.json` — สร้างและตรวจทานพจนานุกรมภาษาไทยฉบับสมบูรณ์ 8,027 คีย์
12. `kamra/translations/th.csv` — ขยายคำแปล Backend จาก 48 แถว เป็น 1,755 แถว ครอบคลุม `_()` ทั้งหมดใน Python
13. `kamra/public/frontend/*` — Production SPA bundle ที่ build ใหม่จาก `npm run build`

### ไฟล์เอกสารที่สร้างใหม่ (3 ไฟล์)
1. `docs/PMS_THAI_TERMINOLOGY.md`
2. `docs/PMS_THAI_LOCALIZATION_AUDIT.md`
3. `docs/PMS_THAI_LOCALIZATION_QA.md`

---

## 7. ข้อจำกัดที่พบและข้อเสนอแนะสำหรับขั้นตอนถัดไป (Limitations & Next Steps)

### ข้อจำกัดในสภาพแวดล้อมการตรวจสอบปัจจุบัน
1. **ไม่มี Live Frappe / MariaDB Server ในเครื่องขณะตรวจสอบ**: ไม่สามารถรัน `bench --site <site> run-tests`, `eval_harness`, หรือส่งอีเมล/สร้าง PDF จาก Frappe Print Format จริงได้ การตรวจสอบ Backend จึงอาศัย Python unit tests (`test_ui_language_logic`), การสแกน AST/regex หาข้อความ `_()` ทั้งหมด, และการตรวจสอบโครงสร้าง/placeholder ของ `kamra/translations/th.csv`
2. **ข้อความฝั่ง Backend ที่ไม่ได้ครอบด้วย `_()`**: ข้อความทางเทคนิคบางส่วนในระบบหลังบ้านหรือข้อความแจ้งเตือนจากเซิร์ฟเวอร์ภายนอก (เช่น error response ดิบจาก Beds24/TTLock API) ยังส่งกลับเป็นข้อความเดิมจากผู้ให้บริการภายนอก
3. **เอกสารคู่มือผู้ใช้ที่มีอยู่เดิม**: เอกสาร `docs/user-manual/TravigoPMS-User-Manual-TH.html` และเอกสารภายใน `docs/` อื่นๆ อยู่นอกเหนือขอบเขตการแก้ไขโค้ดรันไทม์ (ยังคงไว้ตามเดิม)

### ข้อเสนอแนะลำดับถัดไป
1. หลัง deploy บนเครื่อง Staging ที่มี Frappe bench รันจริง ให้รัน `bench --site <site> clear-cache` และทดสอบพิมพ์ใบเสร็จ/ใบกำกับภาษี PDF, อีเมลยืนยันการจอง, และข้อความ Error จาก Backend ในโหมดภาษาไทย (อย่าลืมทำ `bench --site <site> backup --with-files` ก่อนอัปเดตทุกครั้งตามนโยบายคลังโค้ด)
2. เพิ่ม CI check สำหรับตรวจสอบคำศัพท์ต้องห้ามและตรวจสอบการซิงก์ระหว่าง `_()` ใน Python กับ `kamra/translations/th.csv` เพื่อป้องกันคีย์ตกหล่นในการพัฒนาฟีเจอร์ใหม่
3. ขยาย Playwright visual regression test ให้ครอบคลุมหน้าจอ Banquets, POS/KDS, ReportsHub, และ End of Day Wizard บนข้อมูลจริงของ Staging
