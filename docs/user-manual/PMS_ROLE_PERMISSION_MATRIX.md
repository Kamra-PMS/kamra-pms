# ตารางสิทธิ์การใช้งานตามบทบาท (Role-Permission Matrix)

**สถานะการตรวจสอบ:** Verified from Source Code (`kamra/staff.py`, `kamra/install.py`, `kamra/authz.py`, `frontend/src/lib/apps.ts`, `kamra/kamra/doctype/*/*.json` และ `kamra/kamra/permission_type/*/*.json`)

---

## 1. สถาปัตยกรรมการควบคุมสิทธิ์ใน TravigoPMS

TravigoPMS ใช้ระบบสิทธิ์ 3 ชั้นทำงานร่วมกัน:

1. **สิทธิ์ระดับแอปและฟังก์ชัน (`@require_perm` และ Custom Permission Types):**
   - Backend แทบทุก Endpoint (`660` Endpoints) ควบคุมสิทธิ์ด้วย `@require_perm("<DocType>", "<perm_type>")` ซึ่งอ้างอิงจาก **Permission Type** มาตรฐานทั้งหมด `142` รายการในระบบ สามารถปรับแต่งเพิ่มเติมได้ใน **Role Permission Manager** ของ Frappe Desk
   - เฉพาะงานระดับระบบ IT เช่น คีย์นักพัฒนา การสร้างที่พักใหม่ หรือการตั้งค่า Beds24 จะบังคับใช้ `@require_it_admin` (`System Manager` / `Administrator` เท่านั้น — **ไม่รวม** `Hotel Admin`)
   - มี `2` Endpoint ของ TTLock (`kamra.ttlock_settings.get_settings` / `save_settings`) ที่ยังใช้ `@require_roles(*ADMIN)` และบังคับตรวจสอบสิทธิ์เพิ่มเติมในระดับบริษัท/ที่พัก
2. **สิทธิ์ระดับที่พัก (Property Scope / User Permissions):**
   - กำหนดผ่าน `User Permission` ของ DocType `Property` หากพนักงานถูกจำกัดให้ดูแลเฉพาะบางโรงแรม ระบบจะบล็อกทั้งการอ่านและการแก้ไขข้อมูลของโรงแรมอื่นอัตโนมัติ (ทั้งผ่าน API, รายการ, และไฟล์แนบ)
   - สำหรับโมดูลที่มีข้อมูลอ่อนไหวสูง ได้แก่ **Apartment (`Apartment Lease`, `Apartment Meter Reading`, `Apartment Work Order`)**, **TM30 Review**, **R.R.4 Register**, **Beds24 Credentials** และ **Manual Payouts (`Vendor Bill`)** ระบบบังคับใช้หลัก **Fail-Closed** — ต้องมี `User Permission` ระบุ Property ชัดเจน (แม้ไม่ได้เปิด `kamra_strict_property_scope` และสำหรับ TM30 จะไม่ข้ามสิทธิ์ให้แม้เป็น Administrator/System Manager)
3. **การยืนยันตัวตนขั้นที่ 2 สำหรับการเงิน (Cashier PIN & Supervisor Approval):**
   - เมื่อโรงแรมเปิดใช้ `require_cashier_pin` ในตั้งค่าการเงิน พนักงานต้องใส่ **Cashier PIN ส่วนตัว** เพื่อปลดล็อกหน้าต่างการทำงานก่อนทำรายการเงิน (ล็อกอัตโนมัติเมื่อกดผิดครบ `pin_max_attempts` ค่าเริ่มต้น 5 ครั้ง เป็นเวลา `pin_lock_minutes` ค่าเริ่มต้น 15 นาที)
   - การอนุมัติรายการพิเศษ (เช่น Void อาหารที่ส่งครัวแล้ว, อนุมัติ Allowance, แก้ไขคืนที่ลงบิลแล้ว) ต้องใช้ **หัวหน้างาน (Supervisor)** ที่มีสิทธิ์ `Folio.approve` (หรือ `POS Order.approve_voids` สำหรับ POS) และมี Cashier PIN

---

## 2. บทบาททั้งหมดที่พบจริงในซอร์สโค้ด

### 2.1 บทบาทพนักงานและผู้ใช้งานหลัก (11 บทบาทใน `kamra/staff.py`)

| บทบาท (Role) | ชื่อแสดงผล | คำอธิบายตามระบบ | ใครมอบหมายได้ |
|---|---|---|---|
| **Hotel Admin** | Hotel Admin | ผู้จัดการทั่วไป / ผู้ดูแลโรงแรม เข้าถึงทุกแอปของโรงแรม ตั้งค่าระบบ และจัดการพนักงานได้ (ยกเว้นสิทธิ์ IT) | Hotel Admin, IT |
| **Front Desk** | Front Desk | พนักงานต้อนรับ จัดการการจอง เช็กอิน/เช็กเอาต์ แขก โฟลิโอ ลิ้นชักแคชเชียร์ งานเลี้ยง และคำร้องของแขก | Hotel Admin, IT |
| **Revenue Manager** | Revenue | ผู้จัดการรายได้ จัดการราคา ฤดูกาล แผนราคา กรอบราคา ช่องทางขาย Booking Engine และงานเลี้ยง | Hotel Admin, IT |
| **Finance** | Finance | ฝ่ายบัญชี/การเงิน จัดการโฟลิโอ ลิ้นชัก ปิดยอดวัน อนุมัติส่วนลด/เจ้าหนี้ บัญชีแยกประเภท Hotel Finance และส่งออกบัญชี | Hotel Admin, IT |
| **Night Auditor** | Night Auditor | พนักงานตรวจสอบรอบดึก ดำเนินการ End of Day / Night Audit ตรวจแขกเข้า-ออก ปิดยอดวัน และดูชุดเอกสาร Audit Pack | Hotel Admin, IT |
| **F&B Manager** | F&B Manager | ผู้จัดการห้องอาหาร จัดการจุดขาย เมนู พนักงานเสิร์ฟ จอครัว สต็อกครัว เครื่องพิมพ์ และอนุมัติ Void ของ POS | Hotel Admin, IT |
| **Housekeeping Supervisor** | Housekeeping Supervisor | หัวหน้าแม่บ้าน ดูภาพรวมกระดานห้องพัก มอบหมายงาน ตรวจรับห้อง (Inspected/Ready) ตั้งราคาซักรีด และจัดการห้อง Out of Order | Hotel Admin, IT |
| **Housekeeping** | Housekeeping | พนักงานแม่บ้าน ทำงานตามคิวของตนเอง เปลี่ยนสถานะห้อง `Clean` / `Dirty` บันทึกซักรีด และของหายได้คืน (เน้นใช้งานผ่าน `/hk`) | Hotel Admin, IT |
| **POS Integrator** | POS integration | บัญชีบริการสำหรับระบบ POS ภายนอก ค้นหาห้องที่เข้าพักอยู่และส่งค่าใช้จ่ายเข้าห้องพักเท่านั้น | Hotel Admin, IT |
| **System Manager** | IT administrator | ผู้ดูแลระบบ IT จัดการคีย์นักพัฒนา (Developers), สร้าง Property ใหม่, Marketplace, Beds24 และ Frappe Desk | **IT เท่านั้น** |
| **Owner** | Unit owner | เจ้าของห้อง/ยูนิต ดูอัตราการเข้าพัก การจอง รายได้ และใบแจ้งยอดของยูนิตตนเอง (และบล็อก/จอง/ตั้งราคาหากได้รับสิทธิ์ `Manage`) | Hotel Admin, IT |

### 2.2 บทบาทพิเศษของระบบ (System & AI Roles)

- **`Administrator`:** ผู้ดูแลสูงสุดของ Frappe ผ่านการตรวจสอบสิทธิ์มาตรฐานทั้งหมด (ยกเว้นจุดที่บังคับ Property User Permission แบบเคร่งครัด เช่น TM30)
- **`Kamra Agent` (`agent@kamra.local`):** บทบาทควบคุมการทำงานของ AI / ระบบอัตโนมัติ มีกฎเหล็กใน `kamra/authz.py` ว่า **AI Agent ไม่สามารถอนุมัติรายการทางการเงินแทนหัวหน้างานมนุษย์ (`is_supervisor`) ได้**
- **`Kamra Service Account`, `MCP Read`, `MCP Manage`:** บทบาทสำหรับ Service Account และสิทธิ์เชื่อมต่อ AI ผ่าน MCP

### 2.3 ชุดบทบาทสำเร็จรูป (Role Profiles ใน `kamra/install.py`)

ระบบสร้าง Role Profile มาตรฐาน 7 ชุดให้เลือกใช้งานได้ทันทีใน Frappe Desk:

| Role Profile | บทบาทที่ได้รับร่วมกัน |
|---|---|
| `Receptionist` | `Front Desk` |
| `Front Office Manager` | `Front Desk`, `Night Auditor`, `Revenue Manager` |
| `Duty Manager` | `Front Desk`, `Night Auditor`, `Housekeeping Supervisor` |
| `Night Auditor` | `Night Auditor`, `Front Desk` |
| `F&B Manager` | `F&B Manager` |
| `Finance Manager` | `Finance`, `Night Auditor` |
| `General Manager` | `Hotel Admin`, `Finance` |

---

## 3. ตารางสิทธิ์การเข้าถึงแต่ละแอป (App Visibility Matrix)

> สัญลักษณ์: `✓` = เข้าถึงได้ตามค่าเริ่มต้น | `—` = ไม่มีสิทธิ์ | *(หมายเหตุ: หากโรงแรมปิดโมดูลนั้นใน `Settings → Modules` แอปจะถูกซ่อนจากทุกบทบาท ยกเว้น `My units`)*

| แอป (App) | Permission (`Property.*`) | System Mgr | Hotel Admin | Front Desk | Revenue Mgr | Finance | Night Auditor | F&B Mgr | HK Sup | HK | Owner |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **แผนกต้อนรับ (Front Desk)** | `app_front_desk` | ✓ | ✓ | ✓ | — | — | ✓ | — | — | — | — |
| **แม่บ้าน (Housekeeping)** | `app_housekeeping` | ✓ | ✓ | ✓ | — | — | — | — | ✓ | ✓ | — |
| **ปฏิบัติการ (Operations)** | `app_operations` | ✓ | ✓ | ✓ | — | — | — | — | — | — | — |
| **F&B** | `app_fnb` | ✓ | ✓ | ✓ | — | ✓ | — | ✓ | — | — | — |
| **Banquets & Groups** | `app_events` | ✓ | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| **รายได้ (Revenue)** | `app_revenue` | ✓ | ✓ | — | ✓ | — | — | — | — | — | — |
| **การเงิน (Finance)** | `app_finance` | ✓ | ✓ | ✓ | — | ✓ | ✓ | — | — | — | — |
| **Booking Engine** | `app_booking_engine` | ✓ | ✓ | — | ✓ | — | — | — | — | — | — |
| **ผู้ดูแล (Admin)** | `app_admin` | ✓ | ✓ | — | — | — | — | — | — | — | — |
| **ยูนิตของฉัน (My units)** | `Owner` role (`always`) | — | — | — | — | — | — | — | — | — | ✓ |

---

## 4. ตารางสิทธิ์การปฏิบัติงานหลัก (Operational & Financial Permission Matrix)

| หมวดงาน / การกระทำ | Permission Type (Backend) | Sys Mgr | Hotel Admin | Front Desk | Revenue Mgr | Finance | Night Auditor | F&B Mgr | HK Sup | HK | Owner |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ดูรายการจอง (`view_stays`) | `Reservation.view_stays` | ✓ | ✓ | ✓ | ✓ | ✓ | — | — | — | — | เฉพาะยูนิตตน |
| สร้าง/แก้ไข/ยกเลิกการจอง (`handle_stays`) | `Reservation.handle_stays` | ✓ | ✓ | ✓ | — | — | — | — | — | — | โหมด Manage |
| เช็กอิน / เช็กเอาต์ (`check_in_out`) | `Reservation.check_in_out` | ✓ | ✓ | ✓ | — | — | ✓ | — | — | — | — |
| เช็กอินแบบมีขั้นตอน (`guided_check_in`) | `Reservation.guided_check_in` | ✓ | ✓ | ✓ | — | — | ✓ | — | — | — | — |
| ยกเลิกการเช็กเอาต์ (`reinstate_checkout`) | `Reservation.reinstate_checkout` | ✓ | ✓ | ✓ | — | ✓ | — | — | — | — | — |
| ดูผังห้อง / จัดการบล็อกห้อง | `Room.view_tape` / `Room Block.manage_blocks` | ✓ | ✓ | ✓ | — | — | — | — | — | — | เฉพาะยูนิตตน |
| จัดการแขก / ตรวจบัตร ID | `Guest.handle_guests` / `Guest.verify_id` | ✓ | ✓ | ✓ | — | — | — | — | — | — | — |
| ดู/ตรวจทาน ตม.30 (`/tm30`) | `Guest.handle_guests` + `Reservation.view_stays` + Property Perm | ต้องมี Prop Perm | ต้องมี Prop Perm | ต้องมี Prop Perm | — | — | — | — | — | — | — |
| ดู/แก้ไข ทะเบียน ร.ร.4 (`/rr4`) | `RR4 Registration.view_register/edit_register` | ✓ | ✓ | ✓ | — | — | — | — | — | — | — |
| จัดการชุดส่งออก/ตารางเวลา ร.ร.4 | `RR4 Export Batch.manage_batches` / `RR4 Schedule.configure_schedule` | ✓ | ✓ | — | — | — | — | — | — | — | — |
| ดูสัญญาเช่าอพาร์ตเมนต์ / มิเตอร์ | `Apartment Lease.read` (+ Property Perm) | ✓ | ✓ | ✓ | ✓ | ✓ | — | — | — | — | — |
| สร้าง/แก้ไข/ต่ออายุ/ย้าย/ปิดสัญญาเช่า | `Apartment Lease.write` (+ Property Perm) | ✓ | ✓ | ✓ | — | ✓ | — | — | — | — | — |
| ยืนยันผูกบัญชีผู้จ่าย/ออกบิล/รับเงินรายเดือน | `Apartment Lease.write` + `Folio.bill` + `City Ledger` | ✓ | ✓ | บางส่วน* | — | ✓ | — | — | — | — | — |
| อนุมัติหัก/คืนเงินประกันรายเดือน | `Apartment Deposit` (`Finance` / `Hotel Admin`) | ✓ | ✓ | — | — | ✓ | — | — | — | — | — |
| เปลี่ยนสถานะห้อง (Clean/Dirty) | `Room.update_rooms` | ✓ | ✓ | ✓ | — | — | — | — | ✓ | ✓ | — |
| ตรวจรับห้อง (Inspected/Ready) / Out of Order / มอบหมายงานแม่บ้าน | `Housekeeping Task.supervise` | ✓ | ✓ | ✓ | — | — | — | — | ✓ | — | — |
| ดูโฟลิโอ / ออกบิล / รับชำระเงิน | `Folio.view_folio` / `Folio.bill` | ✓ | ✓ | ✓ | — | ✓ | ดูเท่านั้น | — | — | — | — |
| อนุมัติ Void / Allowance / ยอดต่าง | `Folio.approve` / `Folio.audit_voids` | ✓ | ✓ | — | — | ✓ | — | — | — | — | — |
| แก้ไขค่าห้องคืนที่ลงบิลแล้ว | `Folio.correct_charges` | ✓ | ✓ | — | — | ✓ | — | — | — | — | — |
| ออกใบลดหนี้ (Credit Note) | `Folio.issue_credit_note` | ✓ | ✓ | — | — | ✓ | — | — | — | — | — |
| เปิด/ปิดลิ้นชักของตนเอง | `Cashier Session.operate_till` | ✓ | ✓ | ✓ | — | ✓ | — | — | — | — | — |
| จัดการ Cash Office / อนุมัติ Variance | `Cashier Session.manage_cash_office` | ✓ | ✓ | — | — | ✓ | — | — | — | — | — |
| รัน Night Audit / กู้คืน Business Date | `Night Audit Run.run_audit` / `recover_date` | ✓ | ✓ | run เท่านั้น | — | ✓ | ✓ | — | — | — | — |
| Hotel Finance (สร้าง OTA Claim / นำเข้า & จับคู่ Statement) | `OTA Finance Claim.create_claim` | ✓ | ✓ | — | — | ✓ | — | — | — | — | — |
| อนุมัติ/จ่ายบิลเจ้าหนี้ (Vendor Bill / Manual Payout) | `Vendor Bill.approve_bills` / `pay_bills` | ✓ | ✓ | — | — | ✓ | — | — | — | — | — |
| ส่งออกบัญชี (`Accounting Export`) | `Folio Ledger Entry.export_books` | ✓ | ✓ | — | — | ✓ | — | — | — | — | — |
| รับออเดอร์ POS / ชาร์จเข้าห้อง | `POS Order.take_orders` | ✓ | ✓ | ✓ | — | ✓ | — | ✓ | — | — | — |
| อนุมัติ Void ใน POS | `POS Order.approve_voids` | ✓ | ✓ | — | — | ✓ | — | ✓ | — | — | — |
| ตั้งราคาห้องพัก / ช่องทางขาย | `Rate Plan.set_rates` / `Channel Manager.sync_channels` | ✓ | ✓ | — | ✓ | — | — | — | — | — | — |
| ดูแดชบอร์ดรายได้ / รายงาน Flash | `Property.view_dashboard` / `view_flash` | ✓ | ✓ | dashboard | ✓ | ✓ | ✓ | — | — | — | — |
| รันรายงาน (`Reports`) | `Kamra Custom Report.run_reports` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| จัดการพนักงานและสิทธิ์ (`Staff & Access`) | `Property.configure` | ✓ | ✓ (ยกเว้น IT) | — | — | — | — | — | — | — | — |
| ตั้งค่า Beds24 / Developers / New Property / Marketplace | `@require_it_admin` | ✓ | — | — | — | — | — | — | — | — | — |
| ตั้งค่า TTLock | `kamra.ttlock_settings` (`*ADMIN` + company/property check) | ✓ | ✓ | — | — | — | — | — | — | — | — |

*\*หมายเหตุเรื่อง Apartment Billing: การผูกบัญชีผู้จ่าย (`bind_account`) และการนำเข้าสัญญาจำนวนมาก (`ApartmentImport` apply) อนุญาตเฉพาะ `Finance` หรือ `Hotel Admin` เท่านั้น*

---

## 5. พฤติกรรมของระบบเมื่อผู้ใช้ไม่มีสิทธิ์

1. **ฝั่งหน้าจอ (Frontend):**
   - แอปหรือเมนูที่ไม่มีสิทธิ์จะถูกซ่อนออกจาก App Switcher และ Sidebar โดยอัตโนมัติ
   - หากผู้ใช้พิมพ์ URL ตรงไปยังหน้าที่ไม่มีสิทธิ์ (เช่น `/rr4`, `/apartment`, `/hotel-finance`, `/sales-channels`, `/apartment-work`) หน้าจอจะแสดงข้อความแจ้งเตือนสีเทา/เหลืองชัดเจน เช่น `"ไม่มีสิทธิ์ดูทะเบียน ร.ร.4 ของโรงแรมนี้"` หรือ `"You do not have access to hotel finance."`
   - ปุ่มคำสั่งที่ไม่มีสิทธิ์ (เช่น `+ New booking`, `Delete`, `Approve`) จะไม่แสดงหรือถูกปิดใช้งาน (`disabled`)
2. **ฝั่งเซิร์ฟเวอร์ (Backend):**
   - ทุก Endpoint ตรวจสอบสิทธิ์ซ้ำเสมอ แม้ผู้ใช้จะยิง API โดยตรง ระบบจะปฏิเสธด้วย `frappe.PermissionError` (HTTP 403) พร้อมข้อความระบุบทบาทที่ต้องการ เช่น:
     - `"Not permitted - needs one of: Finance, Hotel Admin."`
     - `"Needs a System / site administrator (IT)."`
     - `"You don't have access to <property>."`

---

## 6. ข้อสังเกตและความไม่สอดคล้องระหว่าง Frontend และ Backend ที่พบจากซอร์สโค้ด

จากการเปรียบเทียบโค้ด Frontend (`frontend/src/lib/apps.ts`, `App.tsx`, `screens/*`) กับ Backend (`kamra/authz.py`, `kamra/kamra/doctype/*/*.json`) พบจุดที่ควรทราบสำหรับผู้ดูแลระบบและนักพัฒนา ดังนี้:

| ลำดับ | จุดที่พบ | พฤติกรรม Frontend | พฤติกรรม Backend | ผลกระทบ / คำแนะนำ |
|---|---|---|---|---|
| 1 | **หน้า Today (`/` vs `App.tsx`)** | `TODAY_ROLES` รวม `Finance` และ `Revenue Manager` แต่ `Property.app_front_desk` ไม่มี `Finance` และ `Revenue Manager` | `kamra.api.front_desk_snapshot` ใช้ `Property.view_snapshot` (ซึ่งมี `Finance` และ `Revenue Manager`) | เมื่อ `Finance` ล็อกอินจะเปิดหน้า Today ได้ แต่ Sidebar อาจแสดงแอป `Finance` แทน `Front Desk` (เป็นพฤติกรรมตั้งใจ แต่ควรทราบเมื่ออบรมพนักงาน) |
| 2 | **TM30 Review (`/tm30`)** | เมนูแสดงเมื่อมี `Guest.handle_guests` | บังคับ `Guest.handle_guests` + `Reservation.view_stays` + **Property User Permission แบบ explicit** (ไม่มี bypass ให้ Administrator/System Manager) | หาก `System Manager` หรือ `Front Desk` ไม่มี `User Permission` ระบุ Property ใน Frappe Desk จะเห็นเมนูแต่กดดึงข้อมูลไม่ได้ ต้องเพิ่ม Property User Permission ก่อน |
| 3 | **Sales Channels (`/sales-channels`)** | แสดงเมนูในแอป `Revenue` (`Revenue Manager`, `Hotel Admin`, `System Manager`) | ใน `SalesChannels.tsx` ตรวจสอบสิทธิ์ `Hotel Admin` หรือ `System Manager` + `Channel Manager Connection.configure` | `Revenue Manager` เห็นเมนู `Sales Channels` ในแถบข้าง แต่เมื่อคลิกเข้าไปจะเจอข้อความแจ้งเตือนว่าต้องใช้สิทธิ์ `Hotel Admin` (และหน้านี้อยู่ในโหมด MOCK ด้วย) |
| 4 | **TTLock Settings (`/settings/integrations/ttlock`)** | แสดงใน Settings Hub สำหรับ `schema.is_admin` (`Hotel Admin` และ `System Manager`) | `kamra/ttlock_settings.py` ใช้ `@require_roles(*ADMIN)` (legacy decorator ไม่ใช่ `@require_perm`) และตรวจสอบสิทธิ์บริษัท/ที่พักเพิ่มเติม | แตกต่างจาก Beds24 ที่จำกัดเฉพาะ `IT Admin` (`System Manager`) ทำให้ `Hotel Admin` เห็นและบันทึกตั้งค่า TTLock ได้หากมีสิทธิ์ Property/Company ครบ |
| 5 | **Apartment Import (`ApartmentImport.tsx`)** | ปุ่ม `Apply` ตรวจ `roles.some(["Finance", "Hotel Admin"])` แบบ hardcoded | Backend `kamra/apartment_import.py` ตรวจสิทธิ์ DocPerm และ Property User Permission แบบ fail-closed | หากสร้าง Custom Role ให้สิทธิ์ Apartment Lease ใน Role Permission Manager ผู้ใช้ Custom Role จะไม่สามารถกดปุ่ม Apply บนหน้าจอ Import ได้ |
