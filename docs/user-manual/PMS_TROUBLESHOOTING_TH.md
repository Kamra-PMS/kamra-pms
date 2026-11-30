# คู่มือแก้ไขปัญหาและข้อผิดพลาดที่พบบ่อย (Troubleshooting Guide)

**สถานะการตรวจสอบ:** Verified from Source Code (ข้อความข้อผิดพลาดทั้งหมดอ้างอิงจากคำสั่ง `frappe.throw` และข้อความแจ้งเตือนจริงในซอร์สโค้ด)

---

## 1. ปัญหาการเข้าสู่ระบบและสิทธิ์การใช้งาน (Login, Session & Access)

| ข้อความที่พบ / อาการ | สาเหตุที่เป็นไปได้ | วิธีแก้ไขเบื้องต้น | เมื่อใดต้องส่งต่อ |
|---|---|---|---|
| `Wrong email, username, or password.` | อีเมลหรือรหัสผ่านไม่ถูกต้อง หรือพิมพ์ภาษา/ตัวพิมพ์ใหญ่-เล็กผิด | ตรวจสอบภาษาแป้นพิมพ์และ Caps Lock หากลืมให้กด **Forgot password?** เพื่อขอรับลิงก์รีเซ็ตทางอีเมล | หากบัญชีถูกปิดใช้งาน (`Disabled`) ให้แจ้ง **Hotel Admin** ตรวจสอบใน `Admin → Staff & Access` |
| `Your session ended. Sign in to pick up where you left off.` | เซสชันหมดอายุจากการเปิดหน้าจอค้างไว้นาน หรือมีการเข้าสู่ระบบซ้ำ | เข้าสู่ระบบใหม่อีกครั้ง ระบบจะพากลับไปยังหน้าเดิม | หากหลุดบ่อยผิดปกติ ให้แจ้ง **IT** ตรวจการตั้งค่าเซสชัน/คุกกี้ |
| `Not permitted - needs one of: ...` | บทบาทของคุณไม่มีสิทธิ์ใช้งานฟังก์ชันนั้น | ตรวจสอบตารางสิทธิ์ใน [PMS_ROLE_PERMISSION_MATRIX.md](./PMS_ROLE_PERMISSION_MATRIX.md) หรือให้หัวหน้างานทำรายการแทน | แจ้ง **Hotel Admin** เพื่อขอปรับบทบาทใน `Staff & Access` |
| `Needs a System / site administrator (IT).` | ฟังก์ชันสงวนเฉพาะ IT Admin (เช่น Beds24 Setup, Developers, สร้าง Property ใหม่) แม้เป็น Hotel Admin ก็ไม่สามารถทำได้ | ติดต่อผู้ดูแลระบบ IT | ส่งต่อ **System Manager (IT)** |
| `You don't have access to <property>.` | บัญชีของคุณไม่ได้รับ `User Permission` สำหรับที่พักนี้ หรือกำลังเลือกที่พักผิดจากแถบด้านบน | ตรวจสอบช่องเลือก Property ด้านบนซ้ายว่าตรงกับโรงแรมที่ทำงานอยู่หรือไม่ | แจ้ง **Hotel Admin** หรือ **IT** เพิ่มสิทธิ์ Property |
| `You can't change your own access - ask another admin.` | ระบบป้องกันไม่ให้ผู้ดูแลระบบลดสิทธิ์หรือปิดบัญชีตนเองจนล็อกออกจากระบบ | ให้ Hotel Admin หรือ IT คนอื่นเป็นผู้แก้ไขให้ | ส่งต่อผู้ดูแลระบบอีกท่าน |

---

## 2. ปัญหาการจอง เช็กอิน และเช็กเอาต์ (Reservations, Check-in & Check-out)

| ข้อความที่พบ / อาการ | สาเหตุที่เป็นไปได้ | วิธีแก้ไขเบื้องต้น | เมื่อใดต้องส่งต่อ |
|---|---|---|---|
| จองห้องไม่ได้ / ไม่พบห้องว่าง แม้เห็นห้องบนผัง | ห้องถูกกันไว้ด้วย `Room Block`, สัญญาเช่ารายเดือน (`Apartment Lease`), โควต้ารายเดือน (`Monthly Room Quota`), สถานะ `Out of Order`, หรือมี Group Block ที่ยังไม่พ้นวัน Cutoff | เปิด **แผนผังห้อง (Tape Chart)** เพื่อดูแถบสีบล็อกและโควต้ารายเดือน ตรวจว่าห้องใดยังค้าง `Handover Pending` หรือ `Out of Order` | หากต้องปล่อยโควต้ารายเดือนหรือบล็อกห้อง ให้หัวหน้างานจัดการใน `Tape Chart` / `Room Blocks` |
| ปุ่มเช็กอินกดไม่ได้ใน Guided Check-in | ยังไม่ได้ระบุหมายเลขห้องในขั้นตอน **Room** (เป็นขั้นตอนเดียวที่ Hard-block การเช็กอิน) | เลือกห้องว่างที่สะอาดในขั้นตอน **Room** หากเป็นห้อง `Dirty` ให้ประสานแม่บ้านทำความสะอาดหรือเลือกห้องอื่น | หากไม่มีห้องประเภทเดียวกันว่าง พิจารณาอัปเกรดห้องด้วยความเห็นชอบของหัวหน้ากะ |
| `No ID document on file - capture it at the counter.` | แขกยังไม่ได้อัปโหลดบัตรประชาชน/พาสปอร์ต (ระบบเตือนเฉยๆ ไม่บล็อกเช็กอิน) | ถ่ายภาพ/อัปโหลดบัตรในแท็บ Identity หรือขั้นตอน `Guest and IDs` ของ Guided Check-in | — |
| `Cannot release access yet. Failed gates: ...` | ระบบยังไม่อนุญาตให้ปล่อยข้อมูลเข้าห้อง (Access Instructions) เนื่องจากยังไม่ผ่านเงื่อนไข เช่น ยังไม่ชำระมัดจำ หรือยังไม่ทำ Pre-check-in | ตรวจสอบเงื่อนไขที่ขาด (ชำระมัดจำ / ส่ง Pre-check-in) หรือให้ผู้มีสิทธิ์ตรวจสอบก่อนกดปลดล็อก | แจ้งหัวหน้ากะ Front Desk |
| เช็กเอาต์แล้วแต่ยังต้องกลับมาแก้ไขบิลหรือยืดวันพัก | กดเช็กเอาต์ผิดพลาดหรือแขกเปลี่ยนใจอยู่ต่อ | ใช้ฟังก์ชัน **Reinstate Check-out** ในหน้ารายละเอียดการจอง (ต้องใช้สิทธิ์ `Reservation.reinstate_checkout`) | หากเลยวันปิดยอด (Night Audit) แล้ว ให้ปรึกษา **Finance** |
| `Resolve outstanding TTLock credentials before deleting this reservation.` | พยายามลบการจองที่ยังมีรหัส PIN ประตู TTLock ค้างอยู่ | ยกเลิก/เพิกถอนรหัส PIN ของการจองนั้นให้เรียบร้อยก่อน (ปกติควรใช้ **Cancel** แทนการลบ) | หากสถานะ PIN ค้าง `IssueUnknown` / `RevokeUnknown` ให้แจ้ง **IT** |

---

## 3. ปัญหาโฟลิโอ การเงิน แคชเชียร์ และ PIN (Billing, Cashier & Finance)

| ข้อความที่พบ / อาการ | สาเหตุที่เป็นไปได้ | วิธีแก้ไขเบื้องต้น | เมื่อใดต้องส่งต่อ |
|---|---|---|---|
| `NO_OPEN_SESSION: open your till under Finance → Cashier first.` | พนักงานพยายามรับเงิน จ่ายออก หรือรับมัดจำโดยยังไม่ได้เปิดรอบลิ้นชัก | ไปที่ **การเงิน (Finance) → ลิ้นชักของฉัน (My Till)** เลือกเครื่อง/ลิ้นชัก กรอกเงินทอนตั้งต้น แล้วกด **Open Till** | หากลิ้นชักค้างเปิดเป็นชื่อพนักงานกะก่อน ให้แจ้ง **Finance** หรือ **Night Auditor** ช่วยปิด |
| `PIN_NOT_SET` / `PIN_REQUIRED` | โรงแรมเปิดใช้ Cashier PIN แต่พนักงานยังไม่เคยตั้ง PIN หรือยังไม่ได้กรอก PIN | กดตั้งรหัส PIN ส่วนตัวบนหน้าต่าง PinPad หรือกรอก PIN เพื่อปลดล็อกช่วงเวลาทำงาน | — |
| `PIN_LOCKED: too many wrong attempts` | กรอก Cashier PIN ผิดครบจำนวนครั้งสูงสุด (ค่าเริ่มต้น 5 ครั้ง) | รอตามเวลาที่ระบบกำหนด (ค่าเริ่มต้น 15 นาที) แล้วลองใหม่ | หากลืม PIN หรือรีบใช้งาน แจ้ง **Hotel Admin** รีเซ็ต PIN ใน `Admin → Staff & Access` (จะขึ้น `PIN_MUST_RESET` เพื่อให้ตั้งใหม่) |
| `SUPERVISOR_REQUIRED` / `SUPERVISOR_PIN_REQUIRED` | รายการที่ทำ (เช่น Void อาหารที่ส่งครัว, ส่วนลดเกินเกณฑ์) ต้องให้หัวหน้างานยืนยันด้วย PIN | เลือกชื่อหัวหน้างานจากรายการ (`Hotel Admin`, `Finance`, หรือ `F&B Manager` สำหรับ POS) และให้หัวหน้างานกรอก PIN ส่วนตัว | หากไม่พบชื่อหัวหน้างานในรายการ แสดงว่าหัวหน้างานยังไม่ได้ตั้ง Cashier PIN |
| `Alcohol cannot be billed to a company folio.` | กฎธุรกิจห้ามโอนค่าเครื่องดื่มแอลกอฮอล์เข้าโฟลิโอบริษัท (`Company Folio`) | ให้ค่าเครื่องดื่มแอลกอฮอล์อยู่บน **Guest Folio** หรือ **Extra Folio** เพื่อเก็บเงินจากแขกโดยตรง | — |
| `Both folios must be open to transfer charges.` / `split charges` | พยายามโอนหรือแบ่งรายการไปยังโฟลิโอที่ปิดแล้ว (`Closed`) | โอนหรือแบ่งรายการได้เฉพาะโฟลิโอที่สถานะ `Open` เท่านั้น | หากปิดโฟลิโอไปแล้วต้องพิจารณาออก Credit Note หรือ Cancel Invoice (โดย **Finance**) |
| `A voided line and its reversal stay on the folio they were posted to.` | พยายามย้ายหรือแบ่งรายการที่ถูก Void ไปแล้ว | ไม่สามารถย้ายรายการที่ Void ได้เพื่อรักษา Audit Trail ให้สร้างรายการที่ถูกต้องใหม่ในโฟลิโอปลายทางแทน | — |
| `Only the owning cashier (or Finance / the night auditor) can close this till.` | พนักงานพยายามปิดลิ้นชักที่เปิดไว้ในชื่อพนักงานคนอื่น | ให้เจ้าของลิ้นชักเป็นผู้ปิดรอบเอง | หากเจ้าของลิ้นชักเลิกกะไปแล้ว ให้ **Finance** หรือ **Night Auditor** ปิดให้ผ่านหน้า **All Tills** |

---

## 4. ปัญหาปิดยอดวัน (Night Audit / End of Day)

| ข้อความที่พบ / อาการ | สาเหตุที่เป็นไปได้ | วิธีแก้ไขเบื้องต้น | เมื่อใดต้องส่งต่อ |
|---|---|---|---|
| ปุ่มปิดยอดวันถูกบล็อกด้วย **Blocking Checks** | มีรายการค้างที่ตั้งค่าไว้เป็น Blocking เช่น ลิ้นชักที่ยังไม่ปิด (`na_block_open_tills`), แขกที่ถึงกำหนดเข้า/ออกแต่ยังไม่ดำเนินการ, โฟลิโอผิดปกติ | กดเข้าไปจัดการทีละรายการจากปุ่มทางลัดในหน้า **End of Day Wizard** (เช็กอิน / ทำ No-show / เช็กเอาต์ / ปิดลิ้นชัก) | หากรายการจำเป็นต้องยกเว้นจริง ให้ **Supervisor (Finance / Hotel Admin)** กด **Acknowledge** พร้อมระบุเหตุผล |
| Business Date ไม่เลื่อนหลังรัน Night Audit (Stuck Business Date) | รอบ Night Audit ปิดสำเร็จแล้วแต่ตัววันที่ธุรกิจค้างอยู่ | ใช้ปุ่มกู้คืนวันที่ธุรกิจ (**Recover Business Date**) ในหน้า End of Day (ต้องใช้สิทธิ์ `Night Audit Run.recover_date`) | แจ้ง **Finance** หรือ **IT** หากระบบแจ้ง `The business date is not stuck` |
| `Finish End of Day before printing the audit pack.` | พยายามพิมพ์ Audit Pack ของวันที่ยังไม่ได้ปิดยอดสมบูรณ์ | ดำเนินการปิดยอดวันให้เสร็จสิ้นก่อน แล้วจึงเปิดพิมพ์ Audit Pack | — |

---

## 5. ปัญหาที่พักรายเดือนและจดมิเตอร์ (Apartment & Utility Meters)

| ข้อความที่พบ / อาการ | สาเหตุที่เป็นไปได้ | วิธีแก้ไขเบื้องต้น | เมื่อใดต้องส่งต่อ |
|---|---|---|---|
| ห้องยังขายรายวันไม่ได้ แม้เลยวันสิ้นสุดสัญญาเช่าแล้ว | ระบบใช้กลไก **Overbooking Guard** และบังคับขั้นตอน **Close → Handover Ready** ห้องจะยังคงถูกบล็อกจนกว่าจะบันทึกปิดสัญญาและยืนยันตรวจรับห้องเรียบร้อย | ไปที่ **Apartment** → เปิดสัญญา → กด **Close lease** → เมื่อแม่บ้านทำความสะอาดและตรวจห้องแล้ว ให้กด **Confirm handover ready** | หากผู้เช่าย้ายห้องระหว่างสัญญา ให้ตรวจส่วน **Pending previous-room handovers** ด้วย |
| ออกบิลค่าเช่าหรือรับชำระเงินในหน้า Apartment ไม่ได้ (`Finance or Hotel Admin must explicitly bind an existing same-property payer account first.`) | ยังไม่ได้ผูกบัญชีลูกหนี้ (`City Ledger Account`) ของผู้เช่าเข้ากับสัญญา | ให้ **Finance** หรือ **Hotel Admin** เปิดสัญญา → ส่วน **Bills, money received and outstanding** → กรอก **Existing payer account ID** + เหตุผล + ติ๊กยืนยัน แล้วกด **Confirm existing payer** | หากยังไม่มีบัญชีลูกหนี้ ให้สร้างก่อนที่ **Finance → Receivables** หรือ **Companies** |
| `The draft changed. Preview the schedule again before creating the lease.` | มีการแก้ไขอัตราค่าเช่า วันเริ่ม ระยะเวลา หรือรอบบิลหลังจากกดดูตารางงวดประมาณการแล้ว | กดปุ่ม **Preview schedule** ใหม่อีกครั้ง แล้วจึงกด **Create lease and block room** | — |
| `Enter both water and electricity meter readings.` / `Meter reading must be a non-negative number with at most three decimals.` | ในหน้า **Utility meters** กรอกเฉพาะค่าน้ำหรือค่าไฟเพียงช่องเดียว หรือกรอกรูปแบบตัวเลขไม่ถูกต้อง (เช่น ติดลบ หรือทศนิยมเกิน 3 ตำแหน่ง) | กรอกทั้งมิเตอร์น้ำและมิเตอร์ไฟเป็นตัวเลขตั้งแต่ 0 ขึ้นไป ทศนิยมไม่เกิน 3 ตำแหน่ง | หากมิเตอร์เปลี่ยนตัวใหม่หรือเลขลดลง ให้ปรึกษาหัวหน้างานและตรวจสอบค่าก่อนหน้า |
| `Monthly quota exceeds available room capacity for this room type and date range.` | จำนวนห้องที่กำหนดใน `Monthly Room Quota` เกินจำนวนห้องที่ว่างอยู่จริง (หลังหักห้องที่ถูกจองรายวัน บล็อกห้อง และสัญญาเช่าแล้ว) | ลดจำนวนห้องโควต้า หรือตรวจสอบการจอง/บล็อกที่ทับซ้อนในช่วงวันที่ดังกล่าวบน **Tape Chart** | — |

---

## 6. ปัญหา POS ห้องอาหาร และแม่บ้าน (F&B & Housekeeping)

| ข้อความที่พบ / อาการ | สาเหตุที่เป็นไปได้ | วิธีแก้ไขเบื้องต้น | เมื่อใดต้องส่งต่อ |
|---|---|---|---|
| `Room <n> has no checked-in guest.` | พยายามชาร์จค่าอาหารจาก POS เข้าห้องพักที่ยังไม่มีแขกเช็กอิน หรือเช็กเอาต์ไปแล้ว | ตรวจสอบเลขห้องกับแขก หรือให้แขกชำระเงินที่ห้องอาหารโดยตรง | — |
| `Room <n> cannot take charges to the room (set at check-in).` | แผนกต้อนรับตั้งค่าปิดสิทธิ์ **Charges to the room** (No Post) ไว้ตอนเช็กอิน | เก็บเงินจากแขกที่จุดขาย POS โดยตรง หรือประสาน Front Desk หากแขกต้องการเปิดสิทธิ์ชาร์จเข้าห้อง | ประสาน **Front Desk** เพื่อปรับสิทธิ์ `set_room_charges` |
| จอครัว (Kitchen Display) อัปเดตช้า หรือเครื่องพิมพ์ครัวไม่ออกบิล | สัญญาณเน็ต/Socket.io หลุด หรือไม่มีหน้าจอ Kitchen เปิดทำหน้าที่ Print Station | ไปที่ **Settings → F&B → POS speed check** กด **Check speed** เพื่อตรวจแยกปัญหา (เน็ต / เซิร์ฟเวอร์ / Socket.io) และตรวจสถานะเครื่องพิมพ์ที่ **F&B → Printers** | แจ้ง **IT** หาก `Live updates are not reaching this browser` หรือ `No background workers are running` |
| พนักงานแม่บ้านเปลี่ยนสถานะห้องเป็น `Inspected` / `Ready` หรือ `Out of Order` ไม่ได้ | บทบาท `Housekeeping` ทั่วไปสามารถตั้งสถานะได้เฉพาะ `Dirty` และ `Clean` เท่านั้น | ตั้งเป็น `Clean` แล้วแจ้ง **Housekeeping Supervisor** หรือ **Front Desk** ตรวจรับห้องเป็น `Inspected` / `Ready` | — |

---

## 7. ปัญหาการเชื่อมต่อระบบภายนอกและรายงานภาครัฐ (Beds24, TTLock, TM30, R.R.4, Hotel Finance)

| ข้อความที่พบ / อาการ | สาเหตุที่เป็นไปได้ | วิธีแก้ไขเบื้องต้น | เมื่อใดต้องส่งต่อ |
|---|---|---|---|
| **Beds24:** `The confirmed Beds24 and Kamra time zones differ.` | เขตเวลา (Timezone) ใน Property ของ TravigoPMS ไม่ตรงกับ Beds24 (เช่น ไม่ใช่ `Asia/Bangkok` เหมือนกัน) | ตรวจสอบและปรับ Timezone ใน `Settings → Property` และฝั่ง Beds24 ให้ตรงกัน แล้วกด **Run read-only preflight** ใหม่ | ส่งต่อ **System Manager (IT)** |
| **Beds24:** มียอดจอง OTA แต่ไม่เข้า PMS หรือห้องว่างไม่ส่งออก | ยังไม่ได้เปิดสวิตช์ทั้ง 3 ช่องใน Sync Controls, คิวส่งออก (`Changes waiting` / `Failed changes`) ค้าง, หรือยังไม่ได้เชื่อม OTA บนฝั่ง Beds24 | ตรวจหน้า `/settings/integrations/beds24` ดู `Failed changes`, กด `Run read-only preflight` และตรวจสอบว่าเปิดเชื่อม OTA บน Beds24 Extranet แล้ว | ส่งต่อ **System Manager (IT)** |
| **Sales Channels:** ขึ้นแบนเนอร์ `MOCK only: requests are not sent or saved.` | หน้าจอ `/sales-channels` เป็นโหมดจำลองคำขอเท่านั้น ไม่ส่งคำขอเชื่อมต่อจริง | ใช้หน้า `/settings/integrations/beds24` (โดย IT Admin) สำหรับการตั้งค่าและซิงค์ Beds24 จริง | แจ้ง **IT** |
| **TTLock:** `Live provider calls are disabled on this server.` หรือ `Verified guest identity and delivery are not configured.` | เซิร์ฟเวอร์ยังไม่ได้เปิดสวิตช์เรียก TTLock API จริง หรือยังไม่ได้ติดตั้ง Guest PIN Bridge | สามารถบันทึกการตั้งค่าและจับคู่ห้อง-ล็อกเตรียมไว้ได้ แต่การสร้าง/ส่ง PIN จริงยังไม่ทำงานจนกว่า IT จะเปิดใช้งานฝั่งเซิร์ฟเวอร์ | ส่งต่อ **System Manager (IT)** |
| **TM30 / R.R.4:** ไม่สามารถกดส่งออกไฟล์ทางการเพื่ออัปโหลดขึ้นเว็บ ตม. / กรมการปกครองได้ | ระบบจงใจปิดปุ่มส่งออกไฟล์ทางการแบบ Fail-Closed (`official_format_unverified`) จนกว่าจะยืนยันโครงสร้างไฟล์และรหัสทางการฉบับปัจจุบันได้ | ใช้หน้าจอเพื่อ **ตรวจทานความครบถ้วนของข้อมูล** (สำหรับ ตม.30 ดาวน์โหลด Excel ตรวจทานภายในได้) แล้วนำไปกรอก/ยื่นตามขั้นตอนของหน่วยงานรัฐ | — |
| **Hotel Finance:** นำเข้าไฟล์ Statement ของ Agoda / ธนาคารแล้วถูกปฏิเสธ | รูปแบบคอลัมน์ไม่ตรงกับเทมเพลตมาตรฐานของระบบ หรือไฟล์เกิน 1 MB / 2,000 แถว | กดดาวน์โหลด **Agoda manual template** หรือ **Bank manual template** จากหน้า `/hotel-finance` แล้วคัดลอกข้อมูลวางตามหัวคอลัมน์ (UTF-8 CSV, วันที่ `YYYY-MM-DD`) | ปรึกษา **Finance** |

---

## 8. แนวทางการส่งต่อปัญหา (Escalation Matrix)

1. **ระดับที่ 1 — หัวหน้ากะ Front Desk / Housekeeping Supervisor / F&B Manager:** ปัญหาห้องพัก, ย้ายห้อง, อนุมัติ Void POS, ตรวจรับห้อง, การจัดสรรห้องพัก
2. **ระดับที่ 2 — ฝ่ายการเงิน (Finance) / ผู้จัดการโรงแรม (Hotel Admin):** ปัญหาโฟลิโอ, อนุมัติ Allowance/Credit Note, ปิดลิ้นชักแทนกะก่อน, รีเซ็ต Cashier PIN, เพิ่ม/แก้ไขสิทธิ์พนักงาน, ยืนยันบัญชีผู้เช่ารายเดือน, กระทบยอด OTA
3. **ระดับที่ 3 — ผู้ดูแลระบบ IT (System Manager):** ปัญหาเซิร์ฟเวอร์, Socket.io, พื้นหลัง Background Worker, ตั้งค่า Beds24 / TTLock / Webhooks / API Key / MCP, การสร้าง Property ใหม่ และการอัปเดตระบบ *(ย้ำ: ห้ามอัปเดตระบบก่อนทำ `bench --site <site> backup --with-files` สำเร็จ)*
