# รายการตรวจสอบภาพหน้าจอสำหรับคู่มือผู้ใช้ (Screenshot Checklist)

**สถานะภาพรวม:** `0 / 48` ภาพที่บันทึกแล้ว (ไม่สามารถบันทึกภาพหน้าจอจริงได้ในรอบนี้ เนื่องจากไม่มีเซิร์ฟเวอร์พัฒนาหรือสภาพแวดล้อมทดสอบที่กำลังรันอยู่ในเครื่อง และตามข้อกำหนดด้านความถูกต้อง ห้ามสร้างภาพจำลองหรืออ้างอิงไฟล์ภาพที่ไม่มีอยู่จริง)

---

## แนวทางการบันทึกภาพหน้าจอเมื่อพร้อมใช้งานสภาพแวดล้อมทดสอบ

1. ใช้สภาพแวดล้อมทดสอบ (Staging หรือ Demo) ที่ใช้ **ข้อมูลสมมติเท่านั้น** ห้ามใช้ข้อมูลแขกจริง เบอร์โทรจริง เลขบัตรประชาชน/พาสปอร์ตจริง รหัสผ่าน API Key หรือ Token จริง
2. ตั้งค่าภาษาหน้าจอเป็น **ภาษาไทย (`th`)** สำหรับคู่มือภาษาไทย (ยกเว้นหน้าจอที่ยังแสดงคำอังกฤษตามซอร์สโค้ด)
3. ใช้บัญชีทดสอบที่มีบทบาทตรงกับแต่ละหน้าจอ เพื่อยืนยันสิทธิ์การมองเห็นเมนูและปุ่มจริง
4. บันทึกไฟล์ตามพาธที่ระบุในตารางด้านล่าง แล้วนำ HTML comment `<!-- SCREENSHOT_REQUIRED: ... -->` ในเอกสาร `PMS_USER_MANUAL_TH.md`, `PMS_QUICK_START_TH.md` และ `PMS_WORKFLOWS_TH.md` ออกและแทนที่ด้วยลิงก์รูปภาพ Markdown `![คำอธิบาย](assets/screenshots/...)`

---

## รายการภาพหน้าจอแยกตามหมวดหมู่

### หมวด 1: การเริ่มต้นใช้งานและโครงสร้างเมนู (Getting Started)

| ลำดับ | รหัสภาพ | พาธไฟล์เป้าหมาย | Route / หน้าจอ | บทบาททดสอบ | สถานะ |
|---|---|---|---|---|---|
| 1 | SS-01 | `assets/screenshots/getting-started/login.png` | `/login` | ยังไม่ล็อกอิน | Pending |
| 2 | SS-02 | `assets/screenshots/getting-started/topbar-and-navigation.png` | `/` (เปิด App Switcher) | Front Desk | Pending |
| 3 | SS-03 | `assets/screenshots/getting-started/command-palette.png` | `/` (กด `Ctrl+K` / `⌘K`) | Front Desk | Pending |
| 4 | SS-04 | `assets/screenshots/getting-started/setup-wizard.png` | `/setup` | System Manager | Pending |
| 5 | SS-05 | `assets/screenshots/getting-started/finish-setup.png` | `/finish-setup` | Hotel Admin | Pending |
| 6 | SS-06 | `assets/screenshots/getting-started/go-live-import.png` | `/go-live` | Hotel Admin | Pending |

### หมวด 2: แผนกต้อนรับและการจอง (Front Desk & Reservations)

| ลำดับ | รหัสภาพ | พาธไฟล์เป้าหมาย | Route / หน้าจอ | บทบาททดสอบ | สถานะ |
|---|---|---|---|---|---|
| 7 | SS-07 | `assets/screenshots/front-desk/today-board.png` | `/` | Front Desk | Pending |
| 8 | SS-08 | `assets/screenshots/front-desk/booking-dialog-direct.png` | Modal `+ New booking` | Front Desk | Pending |
| 9 | SS-09 | `assets/screenshots/front-desk/booking-dialog-walkin.png` | Modal `+ New booking` (โหมด Walk-in) | Front Desk | Pending |
| 10 | SS-10 | `assets/screenshots/front-desk/tape-chart-daily.png` | `/tape` (มุมมองรายวัน + Monthly Quota) | Front Desk | Pending |
| 11 | SS-11 | `assets/screenshots/front-desk/tape-chart-hourly.png` | `/tape` (มุมมองรายชั่วโมง Day-use) | Front Desk | Pending |
| 12 | SS-12 | `assets/screenshots/front-desk/reservation-detail.png` | `/reservations` (เปิดรายละเอียดรายการจอง) | Front Desk | Pending |
| 13 | SS-13 | `assets/screenshots/front-desk/guided-checkin.png` | Modal `CheckInDialog` | Front Desk | Pending |
| 14 | SS-14 | `assets/screenshots/front-desk/in-house-tabs.png` | `/in-house` (Arrivals / In House / Departures) | Front Desk | Pending |
| 15 | SS-15 | `assets/screenshots/front-desk/room-board.png` | `/room-board` | Front Desk | Pending |
| 16 | SS-16 | `assets/screenshots/front-desk/guest-journey.png` | `/guests/:name` | Front Desk | Pending |
| 17 | SS-17 | `assets/screenshots/front-desk/tm30-review.png` | `/tm30` | Front Desk | Pending |
| 18 | SS-18 | `assets/screenshots/front-desk/rr4-register.png` | `/rr4` | Front Desk / Hotel Admin | Pending |
| 19 | SS-19 | `assets/screenshots/front-desk/groups-and-blocks.png` | `/groups` | Front Desk | Pending |
| 20 | SS-20 | `assets/screenshots/front-desk/travigo-agent.png` | `/assistant` | Front Desk | Pending |

### หมวด 3: ที่พักรายวันและรายเดือน (Apartment & Utility Meters)

| ลำดับ | รหัสภาพ | พาธไฟล์เป้าหมาย | Route / หน้าจอ | บทบาททดสอบ | สถานะ |
|---|---|---|---|---|---|
| 21 | SS-21 | `assets/screenshots/apartment/lease-list-and-create.png` | `/apartment` (ฟอร์มสร้างสัญญา + ตารางงวดประมาณการ) | Front Desk / Finance | Pending |
| 22 | SS-22 | `assets/screenshots/apartment/lease-detail-and-deposit.png` | `/apartment` (รายละเอียดสัญญา + Deposit facts + Meters) | Finance | Pending |
| 23 | SS-23 | `assets/screenshots/apartment/apartment-billing.png` | `/apartment` (ส่วนผูกบัญชีผู้จ่าย + ออกบิล + บันทึกรับเงิน) | Finance | Pending |
| 24 | SS-24 | `assets/screenshots/apartment/utility-meters-building.png` | `/apartment-meters` | Front Desk / Finance | Pending |
| 25 | SS-25 | `assets/screenshots/apartment/apartment-work-queue.png` | `/apartment-work` | Front Desk / Housekeeping | Pending |

### หมวด 4: แม่บ้านและปฏิบัติการ (Housekeeping & Operations)

| ลำดับ | รหัสภาพ | พาธไฟล์เป้าหมาย | Route / หน้าจอ | บทบาททดสอบ | สถานะ |
|---|---|---|---|---|---|
| 26 | SS-26 | `assets/screenshots/housekeeping/hk-board.png` | `/housekeeping-board` | Housekeeping Supervisor | Pending |
| 27 | SS-27 | `assets/screenshots/housekeeping/hk-phone-app.png` | `/hk` (มุมมองมือถือ) | Housekeeping | Pending |
| 28 | SS-28 | `assets/screenshots/housekeeping/laundry.png` | `/laundry` | Front Desk / HK | Pending |
| 29 | SS-29 | `assets/screenshots/operations/tickets.png` | `/tickets` | Front Desk | Pending |
| 30 | SS-30 | `assets/screenshots/operations/whatsapp-chat.png` | `/whatsapp` | Front Desk | Pending |

### หมวด 5: ห้องอาหารและงานจัดเลี้ยง (F&B & Banquets)

| ลำดับ | รหัสภาพ | พาธไฟล์เป้าหมาย | Route / หน้าจอ | บทบาททดสอบ | สถานะ |
|---|---|---|---|---|---|
| 31 | SS-31 | `assets/screenshots/fnb/restaurant-pos.png` | `/pos` | F&B Manager / Front Desk | Pending |
| 32 | SS-32 | `assets/screenshots/fnb/kitchen-display.png` | `/kitchen` | F&B Manager | Pending |
| 33 | SS-33 | `assets/screenshots/banquet/banquet-desk.png` | `/banquet` | Revenue Manager / Front Desk | Pending |
| 34 | SS-34 | `assets/screenshots/banquet/banquet-diary.png` | `/banquet-diary` | Revenue Manager | Pending |

### หมวด 6: การเงิน แคชเชียร์ และปิดยอดวัน (Finance, Billing & Night Audit)

| ลำดับ | รหัสภาพ | พาธไฟล์เป้าหมาย | Route / หน้าจอ | บทบาททดสอบ | สถานะ |
|---|---|---|---|---|---|
| 35 | SS-35 | `assets/screenshots/finance/folio-view.png` | `/billing/:name` | Front Desk / Finance | Pending |
| 36 | SS-36 | `assets/screenshots/finance/cashier-till.png` | `/cashier` | Front Desk / Finance | Pending |
| 37 | SS-37 | `assets/screenshots/finance/end-of-day-wizard.png` | `/end-of-day/:property` | Night Auditor / Finance | Pending |
| 38 | SS-38 | `assets/screenshots/finance/hotel-finance-daily-close.png` | `/hotel-finance` (แท็บ Daily close & Match) | Finance | Pending |
| 39 | SS-39 | `assets/screenshots/finance/receivables.png` | `/receivables` | Finance | Pending |
| 40 | SS-40 | `assets/screenshots/finance/payables.png` | `/payables` | Finance | Pending |
| 41 | SS-41 | `assets/screenshots/finance/allowances.png` | `/allowances` | Finance / Hotel Admin | Pending |

### หมวด 7: รายได้ การเชื่อมต่อ และผู้ดูแลระบบ (Revenue, Integrations, Booking Engine & Admin)

| ลำดับ | รหัสภาพ | พาธไฟล์เป้าหมาย | Route / หน้าจอ | บทบาททดสอบ | สถานะ |
|---|---|---|---|---|---|
| 42 | SS-42 | `assets/screenshots/revenue/revenue-dashboard.png` | `/dashboard` | Revenue Manager | Pending |
| 43 | SS-43 | `assets/screenshots/revenue/rate-calendar.png` | `/rate-calendar` | Revenue Manager | Pending |
| 44 | SS-44 | `assets/screenshots/booking-engine/public-booking.png` | `/book` | Guest (ไม่ต้องล็อกอิน) | Pending |
| 45 | SS-45 | `assets/screenshots/integrations/beds24-settings.png` | `/settings/integrations/beds24` *(ปิดบัง Token)* | System Manager | Pending |
| 46 | SS-46 | `assets/screenshots/integrations/ttlock-settings.png` | `/settings/integrations/ttlock` *(ปิดบัง Token)* | System Manager / Hotel Admin | Pending |
| 47 | SS-47 | `assets/screenshots/admin/staff-and-access.png` | `/settings/staff` | Hotel Admin | Pending |
| 48 | SS-48 | `assets/screenshots/admin/unit-owners.png` | `/unit-owners` | Hotel Admin / Owner | Pending |
