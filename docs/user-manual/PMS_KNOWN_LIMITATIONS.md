# ข้อจำกัดของระบบและฟีเจอร์ที่ยังไม่สมบูรณ์ (Known Limitations & Verification Notes)

เอกสารฉบับนี้รวบรวม **ข้อจำกัดที่ตรวจพบจริงในซอร์สโค้ด** ฟีเจอร์ที่อยู่ในสถานะจำลอง (Mock), ปิดล็อกรอตรวจสอบ (Fail-Closed / Preparation-Only), ไม่รองรับในบางประเทศ หรือยังไม่ได้ทดสอบบนเซิร์ฟเวอร์จริง เพื่อให้ผู้จัดการโรงแรม ฝ่ายติดตั้งระบบ และนักพัฒนาตัดสินใจและวางแผนการใช้งานได้อย่างโปร่งใส

---

## 1. ฟีเจอร์ที่ปิดใช้งานหรือยังไม่สมบูรณ์ (Partially Implemented / Closed-Stage)

### 1.1 ระบบโควต้าการขายรายคืน (`Nightly Sales Policy` — Preparation-Only)
- **แหล่งที่มา:** `kamra/nightly_quota.py`, `kamra/hooks.py` (บรรทัด 684–695)
- **สถานะ:** **Partially Implemented (Source-Closed / ไม่สามารถเปิดใช้งานได้)**
- **รายละเอียด:** มี DocType `Nightly Sales Policy`, `Nightly Sales Type Quota`, `Nightly Sales Override` และอัลกอริทึมคำนวณเตรียมไว้ แต่ซอร์สโค้ดล็อกปิดไม่ให้เปิดใช้งานโดยเด็ดขาด (`quota_implementation_closed` ใน `before_validate`) และไม่ได้เชื่อมต่อกับระบบจองหรือ Channel Manager
- **สิ่งที่ใช้ได้จริงแทน:** ใช้ **โควต้าห้องรายเดือน (`Monthly Room Quota`)** บนหน้า **Tape Chart** ซึ่งเชื่อมต่อและทำงานจริงเพื่อกันห้องไว้สำหรับผู้เช่ารายเดือนไม่ให้การจองรายวันหรือ OTA มาจองทับ

### 1.2 หน้าขอเชื่อมต่อช่องทางขาย (`Sales Channels` — โหมด MOCK)
- **แหล่งที่มา:** `frontend/src/screens/SalesChannels.tsx` (บรรทัด 48)
- **สถานะ:** **Partially Implemented (MOCK UI)**
- **รายละเอียด:** หน้าจอ `/sales-channels` แสดงแบนเนอร์ชัดเจนว่า `"MOCK only: requests are not sent or saved. No OTA connection is created."` ใช้สำหรับดูสถานะการเชื่อมต่อ Beds24 ที่บันทึกไว้แล้วและจำลองขั้นตอนคำขอเท่านั้น ไม่มีการส่งหรือบันทึกคำขอเชื่อมต่อ OTA จริง
- **สิ่งที่ใช้ได้จริงแทน:** การตั้งค่า ซิงค์ห้องพัก-Webhook ตรวจสอบ Preflight และเปิดรับยอดจอง Beds24 จริง ทำผ่าน **Settings → Integrations → Beds24** (`/settings/integrations/beds24`) โดย **System Manager (IT)** และการจับคู่ OTA (Agoda, Booking.com ฯลฯ) ต้องทำบนฝั่ง **Beds24 / OTA Extranet**

### 1.3 การส่งออกไฟล์ทางการ ตม.30 (`/tm30`)
- **แหล่งที่มา:** `kamra/tm30.py`, `kamra/tm30_policy.py`, `docs/tm30-review.md`
- **สถานะ:** **Partially Implemented (Review-Only / Official Export Closed)**
- **รายละเอียด:**
  - หน้า **ตรวจทาน ตม.30** ใช้ตรวจสอบรายชื่อแขกต่างชาติที่เช็กอินจริงและส่งออกไฟล์ **Excel สำหรับตรวจทานภายในเท่านั้น (`export_excel`)**
  - คำสั่ง `export_official` ถูกปิดล็อกแบบ Fail-Closed (`allowed: false`, `code: official_format_unverified`) เนื่องจากยังไม่สามารถยืนยันโครงสร้างไฟล์ Excel อัปโหลดและรหัสมาตรฐานฉบับปัจจุบันของสำนักงานตรวจคนเข้าเมืองได้
  - ไม่มีการส่งข้อมูลผ่านอินเทอร์เน็ตไปยังระบบ ตม.30 ไม่คำนวณกำหนดเวลา 24 ชั่วโมงตามกฎหมาย และจำกัดการดึงข้อมูลสูงสุดช่วงละ 31 วัน (ไม่เกิน 500 รายการจอง / 1,000 คน)

### 1.4 การส่งออกไฟล์ทางการ ทะเบียนผู้พัก ร.ร.4 (`/rr4`)
- **แหล่งที่มา:** `kamra/rr4.py`, `kamra/rr4_policy.py`, `docs/rr4-manual-upload.md`
- **สถานะ:** **Partially Implemented (Draft Preparation Only / Official Export Closed)**
- **รายละเอียด:**
  - พนักงานสามารถดึงรายชื่อผู้เข้าพักจริงมาเตรียมข้อมูลร่าง (Draft), ตรวจสอบช่องข้อมูลที่ขาด, เตรียมชุดรายการ (Prepare Batch) และบันทึกวันนัดส่งทะเบียนให้ผู้จัดการได้
  - ปุ่ม **ส่งออก Excel ทางการสำหรับอัปโหลดกรมการปกครอง (DOPA)** ถูกปิดใช้งานทั้งฝั่งหน้าจอและเซิร์ฟเวอร์จนกว่าจะยืนยันเทมเพลตและรหัสประเทศ/สัญชาติ/อาชีพฉบับปัจจุบันได้ ไม่มีการเชื่อมต่อระบบ DOPA โดยตรง

### 1.5 ระบบกระทบยอดการเงิน OTA (`Hotel Finance` — `/hotel-finance`)
- **แหล่งที่มา:** `frontend/src/screens/HotelFinance.tsx` (บรรทัด 193, 220), `kamra/ota_finance.py`
- **สถานะ:** **Verified from Source Code (มีข้อจำกัดเรื่องรูปแบบไฟล์)**
- **รายละเอียด:**
  - รองรับเฉพาะไฟล์ CSV ที่จัดทำตาม **Manual CSV Template ของระบบ** (`Agoda manual template` และ `Bank manual template`, UTF-8, สูงสุด 1 MB / 2,000 แถว) เท่านั้น
  - รูปแบบไฟล์ Statement อย่างเป็นทางการของ Agoda หรือธนาคารโดยตรงยังไม่ได้รับการยืนยันความเข้ากันได้ (`Official Agoda statement compatibility is unverified`)
  - การสร้าง Claim, นำเข้า Statement และจับคู่ Allocation **เป็นการบันทึกรายการทางบัญชีและการตรวจสอบเท่านั้น ไม่มีการโอนเงินจริงหรือส่งข้อมูลออกไปธนาคาร/ระบบบัญชีภายนอกโดยอัตโนมัติ**

### 1.6 ระบบกลอนประตูดิจิทัล TTLock (`/settings/integrations/ttlock`)
- **แหล่งที่มา:** `frontend/src/screens/settings/TTLockPage.tsx`, `kamra/ttlock.py`, `kamra/ttlock_settings.py`, `kamra/guest_pin_bridge.py`
- **สถานะ:** **Partially Implemented / ขึ้นอยู่กับการเปิดใช้งานฝั่งเซิร์ฟเวอร์**
- **รายละเอียด:**
  - รองรับเฉพาะ **Timed Guest PIN (รหัส PIN ตามช่วงเวลาเข้าพัก)** เท่านั้น — **ไม่รองรับ Mobile eKey**
  - รองรับเฉพาะบัญชี TTLock โซน **EU Region** ตามข้อความในหน้าจอตั้งค่า และต้องมีเกตเวย์ออนไลน์หรือ Wi-Fi ที่กลอนประตูทุกบาน
  - ต้องเปิดค่า `site_enabled` บนเซิร์ฟเวอร์ และติดตั้ง/ตั้งค่า `guest_pin_bridge` + Service Account (`guest.pin_delivery`) ก่อนจึงจะสร้างและส่งรหัส PIN ให้แขกจริงได้ มิฉะนั้นจะทำได้เพียงบันทึกค่าเตรียมไว้ (Stage settings)
  - สถานะ `Queued`, `IssueUnknown`, `RevokeUnknown` ไม่ได้หมายความว่าให้สิทธิ์หรือเพิกถอนสำเร็จแล้ว ต้องตรวจสอบและแก้ไขก่อนลองซ้ำ

---

## 2. ข้อจำกัดเฉพาะประเทศ (Thailand Localization Pack)

อ้างอิงจาก `kamra/localization/thailand.py` และ `frontend/src/screens/settings/cards.tsx`:

1. **เกตเวย์ชำระเงินออนไลน์ (Online Payment Links):** แพ็กประเทศไทย (`thailand.py`) ยังไม่ได้กำหนดรายการ `payment_gateways` (ปัจจุบัน Payment Gateway ที่มีในโค้ดคือ Razorpay และ Cashfree สำหรับอินเดีย) ดังนั้นโรงแรมในประเทศไทยจะเห็นข้อความ `"Online payment links are not available for this country yet. Take payments at the desk."` และรับชำระผ่านช่องทางมาตรฐานที่เคาน์เตอร์ (`Cash`, `Card`, `Bank Transfer`)
2. **e-Tax Invoice (ETDA):** ระบบสร้างใบกำกับภาษี (`ใบกำกับภาษี / Tax Invoice`) พร้อม VAT 7% (ปรับได้ตามประเภทห้อง) และเลขผู้เสียภาษี 13 หลัก แต่ **ยังไม่รวมการส่งข้อมูล e-Tax Invoice ไปยัง ETDA โดยตรง**
3. **Service Charge 10%:** แพ็กประเทศไทยกำหนดให้ Service Charge ไม่ใช่ VAT แต่เป็นรายการที่มีฐานคำนวณ VAT จึงต้องเพิ่มเป็นรายการค่าใช้จ่ายปกติบนโฟลิโอ (สำหรับ POS ร้านอาหารสามารถตั้ง `levy_percent` และ `levy_taxable` บนแต่ละ Outlet ได้)
4. **Travigo Verify & ZATCA:** ฟีเจอร์ `Travigo Verify` ใช้ตรวจสอบ GSTIN/Aadhaar (อินเดีย) และ `ZATCA e-invoicing` ใช้เฉพาะประเทศซาอุดีอาระเบีย ไม่แสดงเมื่อตั้งประเทศเป็นประเทศไทย

---

## 3. ข้อจำกัดด้านภาษาไทย (UI Localization Gaps)

จากการตรวจสอบไฟล์แปล `frontend/src/i18n/locales/th.json` (มีคำแปลทั้งหมด 6,912 รายการ) พบว่าชื่อเมนูหลักจำนวน 5 รายการยังไม่มีคำแปลภาษาไทยและจะแสดงเป็นภาษาอังกฤษบนแถบเมนูแม้เลือกภาษาไทย:
- `Apartment`
- `Apartment work queue`
- `Utility meters`
- `Hotel Finance`
- `Sales Channels`

นอกจากนี้ ชื่อแอป `F&B`, `Banquets & Groups`, `Booking Engine`, `Travigo Agent`, `WhatsApp`, `SEO`, `Frappe Desk` ใช้ทับศัพท์ภาษาอังกฤษตามการออกแบบ

---

## 4. ข้อจำกัดด้านระบบอพาร์ตเมนต์รายเดือน (Apartment Module)

อ้างอิงจาก `frontend/src/screens/Apartment.tsx`, `ApartmentBilling.tsx`, `ApartmentLeaseFacts.tsx`:
1. **ตารางงวดการเรียกเก็บเงิน (`Estimated billing schedule`)** บนสัญญาเป็นเพียงแผนประมาณการก่อนภาษี ไม่สร้างใบแจ้งหนี้หรือลงบัญชีโดยอัตโนมัติ ผู้ใช้งานต้องกดออกบิลทีละงวด (`Post rent invoice`) หรือออกบิลค่าใช้จ่ายอื่น (`Post charge invoice`) ในส่วน **Apartment Billing**
2. **บันทึกเงินประกัน (`Deposit facts`)** เป็นการบันทึกข้อเท็จจริง (`nonposting: true`) เพื่อติดตามยอดรับ/หัก/ใช้ชำระ/คืนเงินประกัน **ไม่ลงบัญชีอัตโนมัติและไม่โอนเงินผ่านธนาคาร**
3. **การจดมิเตอร์น้ำ-ไฟ (`Utility meters`)** คำนวณส่วนต่างหน่วย (`water_delta`, `electricity_delta`) ให้ดู แต่ **ไม่ได้คูณอัตราค่าน้ำ-ไฟเพื่อสร้างใบแจ้งหนี้อัตโนมัติ** พนักงานต้องนำยอดที่คำนวณได้ไปลงเป็น `Post another lease charge` ในส่วน Apartment Billing
4. **การผูกบัญชีผู้จ่าย (`Bind payer account`)** ต้องมี `City Ledger Account` อยู่แล้วในระบบก่อน และต้องให้ `Finance` หรือ `Hotel Admin` ยืนยันการผูกบัญชี

---

## 5. ข้อจำกัดด้านการตรวจสอบในรอบการจัดทำเอกสารนี้

1. **ยังไม่ได้ทดสอบแบบ Runtime Verification:** ในสภาพแวดล้อมเครื่องปัจจุบันไม่มี Frappe Bench, ฐานข้อมูล MariaDB หรือ Docker Container ที่รันอยู่ จึงไม่สามารถทดสอบการคลิกใช้งานจริงหรือจับภาพหน้าจอจริงได้ ฟีเจอร์ทั้งหมดจึงระบุสถานะเป็น **Verified from Source Code** หรือ **Partially Implemented** ตามหลักฐานในโค้ด
2. **ความไม่สอดคล้องของสิทธิ์เล็กน้อย (RBAC Discrepancies):** บันทึกรายละเอียดไว้ครบถ้วนใน [PMS_ROLE_PERMISSION_MATRIX.md หัวข้อ 6](./PMS_ROLE_PERMISSION_MATRIX.md#6-ข้อสังเกตและความไม่สอดคล้องระหว่าง-frontend-และ-backend-ที่พบจากซอร์สโค้ด) (เช่น เมนู `Sales Channels` แสดงในแอป Revenue แต่จำกัดเฉพาะ Hotel Admin/IT, หรือ `TM30` ที่ต้องมี Property User Permission แม้เป็น System Manager)
3. **Sparkline กราฟย่อยบนหน้า Today:** ใน `frontend/src/screens/Today.tsx` (บรรทัด 228–235) ตัวเลขหลัก (Headline KPI) เป็นข้อมูลจริงจากระบบ แต่เส้นกราฟขนาดเล็ก (Sparkline) สร้างด้วยฟังก์ชัน `mkTrend` เป็นภาพประกอบชั่วคราวจนกว่าจะมี Endpoint ข้อมูลย้อนหลัง
