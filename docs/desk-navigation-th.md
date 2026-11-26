# เมนู Desk แบบย่อ — UI เท่านั้น

## ผล audit และขอบเขต

อ้างอิง audit ที่แชมป์ให้: codex://threads/6b082efd-5bdc-83ec-9bfa-d5ef6a67d025?hostId=durable
และ source `develop` ที่ `2565fbda9f188153cc93e36147a109cad2cc0b9c`.

- ลูกค้าทำงานประจำใน PMS: จอง เช็กอิน จัดห้อง บิล และ Staff & Access ตามสิทธิ์เดิม
- การเปิดบริษัทใช้ **PMS Company**; ผูกโรงแรมใช้ช่อง **PMS Company** ใน **Property** ไม่ใช้ Legal Name
- `staff.py` และ `authz.IT_ADMIN` ระบุ System Manager เป็น IT แต่ไม่มี role setup แยกอยู่ จึงไม่สมมติว่า System Manager ทุกคนต้องเห็นเมนูเทคนิค
- PMS Company ให้ System Manager สร้าง/แก้ไขได้ ส่วน Hotel Admin อ่าน/เลือกได้เท่านั้น; บทบาทธุรกิจไม่ถูกเพิ่มสิทธิ์
- Workflow DEV ติดตาม Frappe `version-16`; README quickstart ระบุ `v16.25.0`. audit ที่เข้าถึงได้ยังยืนยัน revision ของ Frappe ที่รันจริงไม่ได้
- ตรวจ DOM กับ source ทางการทั้ง v16.25.0 และ version-16 ณ วันที่ทำงาน ใช้การตรวจโครงสร้างก่อนซ่อน หากโครงสร้างไม่ตรงจะคง UI เดิมไว้

## เมนูตามบทบาท

| ผู้ใช้ | เก็บเมนู | ซ่อนจากเมนูปกติ |
|---|---|---|
| Hotel Admin / Front Desk / Revenue / Finance / Night Auditor / F&B / Housekeeping / Owner / custom roles | TravigoPMS กลับ PMS UI | รายการ workspace/module/Build และเมนูเทคนิคของ Desk |
| System Manager ปกติ รวม mixed business roles | TravigoPMS, PMS Company, Property (แต่ละลิงก์ต้องมี read permission และอยู่ใน boot can_read เดิม) | เมนู Desk อื่น, Build, DocType, Customize Form, Scripts, permission/admin tools |
| System Manager ที่อยู่ในรายชื่อ technical users แบบตรงตัว | เมนู Frappe เดิมทั้งหมดตามสิทธิ์ รวม Build/DocType/Customize Form/Scripts/User Permission | ไม่มีการซ่อนโดยฟีเจอร์นี้ |
| Administrator | เมนูเดิมทั้งหมด สำหรับ maintenance | ไม่มีการซ่อนโดยฟีเจอร์นี้ |
| Guest | ไม่มีการเปลี่ยนแปลง | ใช้การเข้าสู่ระบบเดิม |

ผู้ใช้ที่เป็น custom setup role ยังคง direct access ตามสิทธิ์เดิม แต่เมนูแบบย่อไม่ได้เดาบทบาทนี้เป็น System Manager. ต้องตรวจ policy ของ deployment ก่อน rollout หากใช้ role setup ที่กำหนดเอง

## วิธีทำงาน

`boot_session` เพิ่มเพียง `kamra_desk_navigation` ลงใน boot ของผู้ใช้ปัจจุบัน ไม่มี whitelist API ใหม่ ไม่มีการอ่านรายชื่อผู้ใช้ทั้งระบบ ไม่มีการเขียนฐานข้อมูล

client สร้าง panel ลิงก์แบบย่อ และซ่อนเฉพาะบริเวณเมนู native ที่รู้จักหลังจาก panel พร้อมใช้งาน เก็บช่องค้นหา การแจ้งเตือน และเมนูบัญชีไว้ การค้นหายังค้นสิ่งที่ผู้ใช้มีสิทธิ์เดิมได้ นี่จึงเป็นการลดความรก ไม่ใช่การจำกัดการเข้าถึง

ไม่ลบหรือแก้ Workspace, Workspace Sidebar, Desktop Icon, Role, DocPerm, User Permission, blocked modules หรือข้อมูล tenant. ไม่แก้ `boot.workspaces`, `user.can_read`, `page_info`, รายงาน หรือ metadata ที่ router ใช้ ไม่มี redirect, route interception, permission bypass หรือ impersonation

ลิงก์ Frappe Desk ใน PMS ยังให้เฉพาะ System Manager/Administrator เห็นตามเดิม แต่เปิด `/desk` แทน `/app/build`. บริษัทและโรงแรมเปิดที่ `/desk/kamra/pms-company` และ `/desk/kamra/property`

direct URL ไป Build, DocType, Customize Form, Client/Server Script, User Permission หรือหน้า maintenance อื่นยังทำงานภายใต้การตรวจสิทธิ์เดิม การซ่อนเมนูไม่ใช่ security boundary; หากต้องแยกสิทธิ์ setup ออกจาก System Manager จริง ต้องเป็นงานออกแบบสิทธิ์ที่แยกต่างหาก

## การตั้งค่าและ rollback (ยังไม่ได้รันบน tenant)

ค่าเริ่มต้นเปิดเมนูย่อ. กำหนดเฉพาะบัญชี IT ที่ตรวจสอบแล้วใน site_config:

```json
{
  "kamra_desk_navigation_enabled": 1,
  "kamra_desk_technical_users": ["verified-it-account@example.invalid"]
}
```

รายชื่อนี้ไม่มีผลกับผู้ใช้ที่ไม่มี System Manager และไม่เพิ่มสิทธิ์ให้ใคร ใช้ exact username; ไม่ใช้ wildcard, substring, role label หรือรายชื่อจากลูกค้าโดยอัตโนมัติ

rollback ได้โดยตั้ง `kamra_desk_navigation_enabled: 0` แล้ว clear boot cache ตามกระบวนการ maintenance ปกติ/โหลด Desk ใหม่ หรือ revert PR และ rebuild assets. ไม่ต้อง restore ข้อมูลหรือ workspace. การเปลี่ยน role/รายชื่อ IT ต้อง clear boot cache ของผู้ใช้ด้วย ไม่มีการเปลี่ยน config บน live ในงานนี้

## ทดสอบและข้อจำกัด

- Offline Python role/config/permission fixtures: `python -B -m unittest kamra.tests.test_desk_navigation -v`
- Client dependency-free DOM logic fixtures: `node scripts/test_desk_navigation_mock.mjs`
- Client browser DOM fixtures: `node scripts/test_desk_navigation.mjs` (ต้องมี Playwright Chromium; ในเครื่องงานนี้ดาวน์โหลดถูกปฏิเสธ 403 จึงให้ CI เป็นผู้รัน browser check)
- Frontend production build: `npm run build --prefix frontend`
- CI เพิ่ม job เฉพาะเมนู Desk; CI backend เดิมยังตรวจสิทธิ์และ tenant scope ตามปกติ
- ทดสอบด้วยข้อมูลและ DOM จำลอง ไม่เปลี่ยน user/permissions บน live tenant และไม่ได้ deploy
- ต้อง smoke test หลังล็อกอินด้วยบัญชีจริงที่ได้รับอนุญาตใน staging หลังยืนยัน Frappe revision ก่อน rollout; ผลจำลองไม่ยืนยันว่าทุก custom theme/app จะใช้ DOM เดียวกัน
- native search และ direct access ยังคงสิ่งที่มีสิทธิ์เดิม บาง custom module menu อาจอยู่นอก container ที่รองรับและจะไม่ถูกซ่อน

## แหล่งอ้างอิง Frappe

- [boot hook v16.25.0](https://github.com/frappe/frappe/blob/v16.25.0/frappe/boot.py)
- [sidebar v16.25.0](https://github.com/frappe/frappe/blob/v16.25.0/frappe/public/js/frappe/ui/sidebar/sidebar.js)
- [router v16.25.0](https://github.com/frappe/frappe/blob/v16.25.0/frappe/public/js/frappe/router.js)
- [boot version-16](https://github.com/frappe/frappe/blob/version-16/frappe/boot.py)
