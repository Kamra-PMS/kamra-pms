# ศูนย์รวมคู่มือการใช้งานระบบ TravigoPMS (Kamra)

ยินดีต้อนรับสู่ชุดเอกสารคู่มือการใช้งาน **TravigoPMS** (ชื่อโค้ดฐานระบบ Frappe App: `kamra`) สำหรับโรงแรม รีสอร์ต เซอร์วิสอพาร์ตเมนต์ และที่พักแบบผสมผสานทั้งรายวันและรายเดือน เอกสารชุดนี้จัดทำขึ้นจากการวิเคราะห์ซอร์สโค้ดจริงทั้งฝั่งหน้าจอผู้ใช้ (Frontend React SPA) และฝั่งประมวลผลหลังบ้าน (Backend Frappe/Python) เพื่อความถูกต้อง ตรงตามการทำงานจริงของระบบ และใช้งานได้จริงโดยไม่ต้องอาศัยนักพัฒนามาคอยอธิบาย

---

## โครงสร้างเอกสารทั้งหมด

| เอกสาร | วัตถุประสงค์ | กลุ่มผู้อ่านหลัก |
|---|---|---|
| [PMS_USER_MANUAL_TH.md](./PMS_USER_MANUAL_TH.md) | **คู่มือการใช้งานฉบับสมบูรณ์** ครอบคลุมทุกโมดูล ช่องข้อมูล กฎทางธุรกิจ แบบฝึกหัดปฏิบัติจริง คำถามที่พบบ่อย และอภิธานศัพท์ | พนักงานทุกแผนก, ผู้จัดการโรงแรม, เจ้าของกิจการ, ฝ่ายฝึกอบรม |
| [PMS_QUICK_START_TH.md](./PMS_QUICK_START_TH.md) | **คู่มือเริ่มต้นใช้งานด่วน** สำหรับพนักงานใหม่ในวันแรก เน้นงานประจำวันที่ใช้บ่อยที่สุด | พนักงานต้อนรับใหม่, แม่บ้านใหม่, พนักงานแคชเชียร์ใหม่ |
| [PMS_WORKFLOWS_TH.md](./PMS_WORKFLOWS_TH.md) | **กระบวนการทำงานข้ามโมดูลแบบครบวงจร (End-to-End Workflows A–H)** พร้อมผังการทำงาน Mermaid | หัวหน้าแผนก, ผู้จัดการฝ่ายปฏิบัติการ, ฝ่ายฝึกอบรม |
| [PMS_ROLE_PERMISSION_MATRIX.md](./PMS_ROLE_PERMISSION_MATRIX.md) | **ตารางสิทธิ์ตามบทบาทผู้ใช้ (Role-Permission Matrix)** อ้างอิงจาก Custom Permission Types, DocType Permissions และหน้าจอจริง | ผู้ดูแลระบบโรงแรม (Hotel Admin), ผู้ดูแลระบบ IT (System Manager), ผู้ตรวจสอบบัญชี |
| [PMS_TROUBLESHOOTING_TH.md](./PMS_TROUBLESHOOTING_TH.md) | **คู่มือแก้ปัญหาและข้อความแจ้งเตือนจริงจากระบบ** พร้อมสาเหตุ วิธีแก้ไข และแนวทางการส่งต่อปัญหา | พนักงานหน้างาน, หัวหน้ากะ, ฝ่ายสนับสนุนลูกค้า, IT |
| [PMS_KNOWN_LIMITATIONS.md](./PMS_KNOWN_LIMITATIONS.md) | **ข้อจำกัด ฟีเจอร์ที่ยังไม่เปิดใช้งานเต็มรูปแบบ และจุดที่ต้องตรวจสอบเพิ่มเติม** | ผู้จัดการโรงแรม, ที่ปรึกษาการติดตั้งระบบ, นักพัฒนา |
| [PMS_DOCUMENTATION_COVERAGE.md](./PMS_DOCUMENTATION_COVERAGE.md) | **ตารางความครอบคลุมและการตรวจสอบย้อนกลับไปยังซอร์สโค้ด (Traceability Matrix)** | นักพัฒนา, ผู้ดูแลเอกสาร, ฝ่ายประกันคุณภาพ (QA) |
| [PMS_SCREENSHOT_CHECKLIST.md](./PMS_SCREENSHOT_CHECKLIST.md) | **รายการภาพหน้าจอที่ต้องบันทึกเพิ่มเติม** เมื่อเปิดใช้งานสภาพแวดล้อมทดสอบ (Staging/Demo) | ฝ่ายจัดทำเอกสาร, ฝ่าย QA |

---

## คำอธิบายสถานะการตรวจสอบความถูกต้อง

ทุกฟีเจอร์ในชุดเอกสารนี้ระบุสถานะการตรวจสอบตามหลักฐานจริง ดังนี้:

- **Verified at Runtime:** ทดสอบและตรวจสอบบนระบบที่รันจริงในสภาพแวดล้อมทดสอบที่ได้รับอนุญาตแล้ว
- **Verified from Source Code:** ตรวจสอบจากซอร์สโค้ด Frontend, Backend, Schema และชุดทดสอบอัตโนมัติครบถ้วน แต่ยังไม่ได้ทดสอบบนเซิร์ฟเวอร์ที่รันจริง
- **Partially Implemented:** มีบางส่วนของโค้ดหรือหน้าจออยู่แล้ว แต่ขั้นตอนยังไม่สมบูรณ์ หรือมีโหมดจำลอง (Mock) / ปิดล็อกการทำงานบางส่วนไว้
- **Not Implemented:** ไม่พบการทำงานจริงในซอร์สโค้ด
- **Unable to Verify:** ไม่มีข้อมูล การตั้งค่า หรือสิทธิ์เข้าถึงเพียงพอสำหรับการยืนยัน

> **หมายเหตุ:** ในรอบการจัดทำเอกสารฉบับนี้ ไม่มีเซิร์ฟเวอร์พัฒนาหรือคอนเทนเนอร์ Docker ที่รันอยู่ในเครื่อง จึงไม่ได้บันทึกภาพหน้าจอจริง และไม่มีการกล่าวอ้างว่าผ่านการทดสอบแบบ Runtime ฟีเจอร์ทั้งหมดที่ใช้งานได้จริงจึงระบุสถานะเป็น **Verified from Source Code** และระบุตำแหน่งภาพหน้าจอที่ต้องบันทึกเพิ่มเติมไว้ใน [PMS_SCREENSHOT_CHECKLIST.md](./PMS_SCREENSHOT_CHECKLIST.md)

---

## แนวทางการอ่านตามบทบาทหน้าที่

1. **พนักงานต้อนรับ (Front Desk) / พนักงานใหม่:** เริ่มจาก [PMS_QUICK_START_TH.md](./PMS_QUICK_START_TH.md) → [PMS_USER_MANUAL_TH.md (หมวด Front Desk)](./PMS_USER_MANUAL_TH.md#71-แผนกต้อนรับ-front-desk) → [Workflows A, B, D](./PMS_WORKFLOWS_TH.md)
2. **พนักงานดูแลห้องเช่ารายเดือน / เซอร์วิสอพาร์ตเมนต์:** อ่าน [หมวดการบริหารที่พักรายวันและรายเดือน](./PMS_USER_MANUAL_TH.md#72-การบริหารที่พักรายวันและรายเดือน-daily--monthly-accommodation) → [Workflows C, G](./PMS_WORKFLOWS_TH.md)
3. **แคชเชียร์ / บัญชี / Night Auditor:** อ่าน [หมวดการเงิน โฟลิโอ และปิดยอดวัน](./PMS_USER_MANUAL_TH.md#78-การเงิน-แคชเชียร์-โฟลิโอ-และปิดยอดวัน-finance) → [Workflow F](./PMS_WORKFLOWS_TH.md#workflow-f-การแก้ไขรายการทางการเงิน-financial-correction)
4. **แม่บ้านและหัวหน้าแม่บ้าน (Housekeeping / Supervisor):** อ่าน [หมวดแม่บ้านและซักรีด](./PMS_USER_MANUAL_TH.md#73-แม่บ้านและซักรีด-housekeeping) → [Workflow E](./PMS_WORKFLOWS_TH.md#workflow-e-การดำเนินงานแม่บ้าน-housekeeping-operations)
5. **ผู้จัดการโรงแรม (Hotel Admin) / ฝ่ายรายได้ (Revenue Manager) / IT (System Manager):** อ่าน [PMS_ROLE_PERMISSION_MATRIX.md](./PMS_ROLE_PERMISSION_MATRIX.md) → [Workflow H](./PMS_WORKFLOWS_TH.md#workflow-h-การตั้งค่าโรงแรมใหม่ตั้งแต่ต้น-new-property-setup) → [หมวดการเชื่อมต่อ Beds24, TTLock และระบบภายนอก](./PMS_USER_MANUAL_TH.md#11-การใช้งานการเชื่อมต่อระบบภายนอก-integrations) → [PMS_KNOWN_LIMITATIONS.md](./PMS_KNOWN_LIMITATIONS.md)
