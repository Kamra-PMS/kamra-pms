# แผนทดสอบและเปิดใช้โควตารายคืนรวม 60 ห้อง

สถานะ ณ 26 พฤศจิกายน 2026: เอกสารตรวจสอบและแผนสำหรับ Draft PR เท่านั้น ฟีเจอร์ปิดโดยค่าเริ่มต้น ไม่มีหลักฐานว่าเปิดใช้กับโรงแรมจริง และยังไม่ใช่คำรับรองว่าพร้อม production หรือป้องกัน overbooking ข้าม OTA ได้แล้ว งานนี้ไม่ deploy ไม่เปลี่ยนโควตา ราคา inventory การจองหรือการชำระเงินจริง

## 1. ขอบเขตที่ต้องรักษา

- มีห้องกายภาพ 180 ห้องตามโจทย์ธุรกิจ แต่ต้องตรวจทะเบียนห้องและตัวตนโรงแรมจริงก่อนเปิดใช้ ตัวเลขนี้ไม่ใช่หลักฐานว่ามีห้องพร้อมขายครบ 180 ห้องทุกคืน
- ขายแบบ **Nightly รวมทุกช่องทางได้ไม่เกิน 60 ห้องต่อคืน** รวมเว็บตรง แชท Front Desk และ Agoda ผ่าน Beds24 ไม่ใช่ 60 ต่อช่องทางหรือต่อประเภทห้อง
- แต่ละประเภทมีเพดานที่กำหนดได้และแก้เฉพาะวันได้ ไม่มีสัดส่วนถาวร ไม่มีการกันเลขห้องชุดหนึ่งให้ OTA หากไม่ระบุประเภทหรือเพดานเป็น 0 ให้ปิดขายประเภทนั้นในวันที่เกี่ยวข้อง
- การพักแบบ Resident ใช้ห้องกายภาพจริง การยกเว้นเพดานธุรกิจรายคืนต้องเป็นการจัดประเภทอย่างชัดเจนโดย IT และผูกห้องที่กำหนดแล้ว ห้ามอนุมานจากจำนวนวันพัก ราคา หรือคำว่า monthly ในหมายเหตุ
- ต้องยืนยัน Company, PMS Property ID, Room Type IDs, time zone และ mapping จริง ห้ามนำชื่อคล้ายกันหรือ Beds24 trial เดิมมาแทนตัวตนโรงแรม 180 ห้องโดยอัตโนมัติ

## 2. สิ่งที่ตรวจพบ กับสิ่งที่ยังไม่ได้พิสูจน์

ฐานอ้างอิงจากการ audit: PMS `2bb786`, API `a108ae48`, Stay/widget `e37d65e` และเว็บ `3e97545` เป็นการตรวจ source ไม่ใช่หลักฐานของเวอร์ชันที่รัน production โฟลเดอร์ทำงานนี้เป็น staged source สำหรับตรวจและสร้าง patch ไม่ใช่หลักฐาน deployment

| ชั้นหลักฐาน | สิ่งที่พบหรือข้อกำหนด | สถานะ |
| --- | --- | --- |
| Source PMS เดิม | ไม่พบเพดานรวม 60 ข้ามประเภทและทุกแหล่งจอง; Reservation guard นับ Held/Pending Payment แต่บาง availability read ไม่ตรงกัน | ต้องแก้และทดสอบเส้นทางอ่าน/เขียนร่วมกัน |
| Source PMS เดิม | Hold expiry เสี่ยงแข่งกับชำระเงิน/ยืนยัน; allocator เดิมมีการ assign ด้วย SQL ตรง; จำนวนว่างรายคืนไม่ได้พิสูจน์ห้องต่อเนื่องทั้งการพัก | ต้องใช้ lock และ admission guard เดียวกัน |
| Source PMS เดิม | ยังไม่มีการจำแนก Resident ที่ใช้ยกเว้น business cap อย่างตรวจสอบได้ | ห้าม backfill จากการเดาระยะพัก |
| Source รับ OTA | OTA confirmed ที่กลายเป็น Requested/NeedsReview อาจไม่กิน inventory ใน PMS | ต้องกันภาระ OTA แยกไว้ ห้ามตีความว่าห้องว่างกลับมาแล้ว |
| Source Stay/widget | ใช้ PostgreSQL inventory แยก และยังไม่พิสูจน์สะพานสู่ PMS admission เดียวกัน | **ยังรวมยอด Stay ไม่ได้**; เป็น blocker ก่อนขายร่วม pool |
| Source เว็บ | เว็บที่ audit เป็นงาน tours ไม่ใช่หลักฐานว่าใช้ PMS room inventory เดียวกัน | ห้ามนับว่าเชื่อมครบแล้ว |
| Vendor design | Beds24 รองรับแนวคิด pooled inventory และเพดานบางระดับ | ไม่ใช่หลักฐานของ business cap 60 จาก 180 ข้ามประเภท |
| Draft PR นี้ | เพิ่ม local nightly policy, admission, read cap และ lifecycle guards โดยปิดค่าเริ่มต้น | ต้องตรวจ diff และผลทดสอบจริงก่อนรับเข้า develop |
| Production | ไม่มีหลักฐาน target deployment, scope, mapping, vendor close-out หรือ end-to-end race | **No-go สำหรับเปิดขายจริง** |

จุดตรวจ source สำคัญ: [`Reservation`](../kamra/kamra/doctype/reservation/reservation.py), [`reservation_state.py`](../kamra/reservation_state.py), [`allocation.py`](../kamra/allocation.py), [`api.py`](../kamra/api.py), [`nightly_quota.py`](../kamra/nightly_quota.py), [`quota_math.py`](../kamra/quota_math.py), [`channel_ari.py`](../kamra/channel_ari.py) และ [`beds24_bookings.py`](../kamra/beds24_bookings.py) ผลทดสอบในข้อ 7 ต้องแยกจากข้อค้นพบ source ข้างต้น

หลักฐาน entry points ที่ตรวจ (ลิงก์ตรึง commit สำหรับก่อนแก้):

| Repository / commit | File / function ที่ตรวจ | ความหมาย |
| --- | --- | --- |
| PMS `2bb7867882cf94c49757979ff7f8ccc752de7560` | [reservation.py](https://github.com/champ6803/travigo-pms/blob/2bb7867882cf94c49757979ff7f8ccc752de7560/kamra/kamra/doctype/reservation/reservation.py): `validate`, `lock_property_for_inventory`, `validate_type_capacity` | Property lock เดิมเป็นจุดรวมสำหรับ Document saves; ไม่มี business cap ข้าม types |
| PMS commit เดียวกัน | [allocation.py](https://github.com/champ6803/travigo-pms/blob/2bb7867882cf94c49757979ff7f8ccc752de7560/kamra/allocation.py): `suggest_allocation`, `apply_allocation`; [reservation_state.py](https://github.com/champ6803/travigo-pms/blob/2bb7867882cf94c49757979ff7f8ccc752de7560/kamra/reservation_state.py): `expire_holds` | จุดจัดห้องภายหลังและปล่อย hold ที่ต้องรักษา lock/current-read |
| PMS commit เดียวกัน | [api.py](https://github.com/champ6803/travigo-pms/blob/2bb7867882cf94c49757979ff7f8ccc752de7560/kamra/api.py): `available_rooms`, `inventory_availability`, `availability_calendar`, `record_advance`; [SIU availability](https://github.com/champ6803/travigo-pms/blob/2bb7867882cf94c49757979ff7f8ccc752de7560/kamra/siu/availability.py) | Desk/public reads และ payment/hold lock order ต้องสอดคล้อง admission |
| PMS commit เดียวกัน | [channel_manager.py](https://github.com/champ6803/travigo-pms/blob/2bb7867882cf94c49757979ff7f8ccc752de7560/kamra/channel_manager.py): `_sellable`, `ari_snapshot`; [beds24_bookings.py](https://github.com/champ6803/travigo-pms/blob/2bb7867882cf94c49757979ff7f8ccc752de7560/kamra/beds24_bookings.py) | Per-type outbound ไม่ใช่ global escrow; inbound revision/replay และ NeedsReview ไม่ใช่สิทธิ์ขายใหม่ |
| Travigo API `a108ae4824776cb00b9fdde8d9c848b10f48efd9` | [stay/service/checkout.go](https://github.com/champ6803/travigo-api/blob/a108ae4824776cb00b9fdde8d9c848b10f48efd9/stay/service/checkout.go): `Checkout`; [stay/service/cart.go](https://github.com/champ6803/travigo-api/blob/a108ae4824776cb00b9fdde8d9c848b10f48efd9/stay/service/cart.go): `Cart` | Checkout ล็อก Stay Property และตาราง hold ของ PostgreSQL อีกชุด ไม่ได้เข้าร่วม PMS Property transaction |
| Stay/widget `e37d65ece96c100fa5be25a2146fc5b46b59e9a5` | `lib/server/stay-bff.ts` / `/api/stay/cart` → API `/v1/stay/chat/cart`; API LINE completion → `Checkout` | เส้นทางเว็บ/แชทเหล่านี้ต้องมี unified admission bridge ก่อนนับรวมใน pool |

ไม่พบหลักฐาน production ว่าทุกเว็บ แชท หรือ front-desk writer วิ่งผ่าน revision เดียวกัน การ audit repository จึงไม่ใช้แทนการตรวจ topology ที่ deploy จริง

## 3. นโยบายและสมการ admission

Draft ใช้ DocType **Nightly Sales Policy** (`nightly_sales_policy`) ต่อ Property และต้องตรงกับ server allowlist `nightly_sales_pilot_properties` ด้วย **exact Property IDs** เปิดเพียง flag ฝั่งฟอร์มหรือส่ง Property อื่นมาไม่ได้ `global_limit` ต้องไม่เกิน 60, type caps ต้องระบุชัด และ dated override 0 หมายถึงปิด ประเภทที่ขาดค่าไม่ใช้ fallback แบบเปิดขาย

ก่อน activation/admission ต้อง resolve controller ของทั้ง 8 DocTypes ที่เกี่ยวข้องแล้วพบ `InventoryLockMixin` จริง หากมี custom DocType หรือ override ที่ทำให้ extension หายให้ปฏิเสธโดยไม่เปิด pilot การพบ mixin เป็นเพียง structural prerequisite ไม่ใช่หลักฐานว่า native database, extension ของ app อื่น หรือ non-ORM writers ผ่าน concurrency test แล้ว

Reservation ใช้ `inventory_purpose = Nightly` เป็นค่าเริ่มต้น การเปลี่ยนเป็น `Resident` ต้องผ่านสิทธิ์ IT และมี assigned unit การคงค่าเดิมหรือย้ายห้องต้องผ่าน guard เช่นเดียวกับการจองใหม่ ไม่ใช้เส้นทางนี้แก้ guest/payment หรือจัดประเภทโรงแรมอื่น

ให้ `d` เป็นแต่ละคืนในช่วง `[check_in, check_out)` และ `t` เป็นประเภทห้อง:

```text
G(d)             = เพดานรวมรายคืนที่อนุมัติ, 0 <= G(d) <= 60
Q_t(d)           = เพดานประเภท t ในคืนนั้น; ไม่มีค่า = 0
N_t(d)           = Nightly units ที่ถือ inventory ของประเภท t
N(d)             = ผลรวม N_t(d) ทุกประเภท ทุกแหล่งจอง

รับ Nightly ใหม่ได้ต่อเมื่อทุกคืนผ่านพร้อมกัน:
N(d)   + demand(d)   <= G(d)
N_t(d) + demand_t(d) <= Q_t(d)
และพิสูจน์ physical-room feasibility ตลอดช่วงพักได้
```

นี่คือเพดานห้องที่ถือ inventory ต่อคืน ไม่ใช่จำนวน booking references หรือจำนวนแขก สถานะ LIVE คือ `Confirmed`, `Checked In`, `Held`, `Pending Payment` ส่วน Requested/Inquiry/Quoted/Waitlist และสถานะจบไม่กิน local inventory การครบเวลา hold **ยังไม่ปล่อยห้อง** จนกว่างาน expiry จะตรวจและเปลี่ยนสถานะสำเร็จใน transaction

Resident, ห้อง Out of Service และ dated Room Blocks ยังลด physical capacity ต้องหักข้อจำกัดห้องเดียวกันเพียงครั้งเดียว และตรวจตลอด stay แม้ business cap ยังเหลือ ห้ามใช้ `180 - Nightly` เป็นจำนวนขายได้

สำหรับการแสดงจำนวนต่อคืน ให้เริ่มจากเซตเลขห้องจริง `U_t` แล้วตัด **union** ของ OOS, dated blocks, Resident ที่ assigned และ Nightly ที่ assigned ออก จากนั้นหัก unassigned Nightly ของคืนนั้นอีกครั้งเดียว ค่าที่เสนอขายเป็นค่าต่ำสุดของ residual นี้, `G(d)-N(d)` และ `Q_t(d)-N_t(d)` โดยไม่ต่ำกว่า 0 จำนวนรายคืนดังกล่าวยังต้องผ่าน whole-stay proof เพิ่มก่อนรับจริง เพราะห้องว่างสลับกันคนละคืนใช้แทนห้องเดียวกันตลอด stay ไม่ได้

### ตัวอย่างสถานะจำลอง ไม่มีสัดส่วนถาวร

คืนหนึ่งตั้ง caps ประเภท A/B/C เป็น 28/22/18 รวม 68 แต่ `G = 60` ขณะนั้น Nightly LIVE เป็น 19/21/18 รวม 58 จึงเหลือ global budget เพียง 2 ไม่ใช่ 10 วันถัดไปเปลี่ยน type caps ได้อิสระตามนโยบาย ไม่มีการผูกกับเลขห้องหรือส่วนแบ่งเดิม

หาก physical feasibility ผ่าน คำสั่งจอง A หนึ่งห้องและ B หนึ่งห้องที่ถูก admission แบบ atomic จะทำให้รวมเป็น 60; คำสั่งที่ 61 ของประเภทใดต้องถูกปฏิเสธ C ปิดสำหรับคำสั่งใหม่ตั้งแต่ชน type cap แล้ว ตัวอย่างนี้เป็นกรณีทดสอบ PMS ไม่ใช่การอ้างว่า OTA network สามารถเข้าร่วม transaction นี้ได้ทันที

### ห้องต้องว่างต่อเนื่อง ไม่ใช่แค่ว่างแต่ละคืน

สำหรับ unassigned stays ให้ `L_i` เป็นชุดห้องที่รองรับ stay `i` ได้ทั้งช่วง หลังตัด assigned stays, Resident, OOS และ blocks และให้ `degree_i` เป็นจำนวน unassigned stays ที่ overlap กันใน component เดียวกัน ใช้เงื่อนไขเพียงพอแบบ conservative:

```text
|L_i| >= degree_i + 1   สำหรับทุก vertex ใน overlap component ที่เกี่ยวข้องครบชุด
```

เงื่อนไขนี้อาจปฏิเสธแผนที่จริงจัดห้องได้ จึงรายงาน `assignment_not_proven` แทนคำอ้างว่าโรงแรมเต็มจริง ตัวอย่าง stay A ทับ B, B ทับ C แต่ A ไม่ทับ C และทุก stay มีห้องใช้ได้ 2 ห้อง: อาจจัด A/C ใช้ห้องเดียวกันและ B อีกห้องได้ แต่ certificate ของ B ไม่ผ่าน ต้องไม่อ้างว่าเป็น optimal allocator

ตรวจคืนสุดท้ายด้วย แม้พัก 367 หรือ 730 คืน ช่วงที่เกินขอบเขตรองรับต้อง reject ชัดเจน การเชื่อมต่อแบบ transitive อาจทำให้ component ยาวกว่า stay เดียว ถ้าพิสูจน์ component ครบไม่ได้ต้อง fail closed ห้าม truncate แล้วรับจอง

## 4. Transaction และ lifecycle ที่ต้องผ่าน gate

PMS จะเป็น source of truth สำหรับ unified admission ในอนาคต ก็ต่อเมื่อทุก writer รวม API, public booking, chat, Front Desk และ bridge ใช้ guard เดียวกันใน transaction:

1. Lock Property ก่อน (`FOR UPDATE`) จากนั้นใช้ **current locking reads** ของ LIVE reservations และข้อจำกัดห้องที่เกี่ยวข้อง ไม่พึ่ง snapshot เก่าจากการอ่านธรรมดา
2. ยืนยัน scope, policy, purpose, วันพัก, type/global budget และ physical feasibility ก่อนเขียน การแก้วัน/ประเภท/ห้องต้องแทนผลของรายการเดิม ไม่บวกเก่าและใหม่ซ้ำ
3. Assign และเปลี่ยนสถานะผ่าน Document validation ไม่ update `room` ด้วย SQL ตรง บันทึกสำเร็จแล้วจึงปล่อย lock
4. Replay/idempotency key เดิมคืนผลเดิม ไม่กินช่องเพิ่ม Cancel และ amendment ปลดหรือย้ายยอดใน transaction เดียวกัน
5. Expiry ต้อง lock Property แล้วโหลด Reservation ปัจจุบันแบบ locking read ตรวจ status, property, expiry และ `advance_paid` ใหม่ หากยืนยันแล้ว จ่ายแม้เพียงบางส่วน หรือขยายเวลาแล้ว ต้องไม่ cancel; restore flags เดิมและ rollback เมื่อ save ไม่สำเร็จ

เส้นทางชำระเงิน/ยืนยันต้องมี lock order สอดคล้องกันด้วย การทดสอบ expiry mock เพียงอย่างเดียวไม่พิสูจน์ว่า payment callback และ transaction จริงไม่ deadlock หรือปล่อยห้องผิด การแก้ OOS/Room Block/Resident/assignment ที่ทำให้ capacity ลดต้อง revalidate ภายใต้ inventory lock เดียวกัน

ข้อค้นพบจาก [Frappe v16 source](https://github.com/frappe/frappe/blob/8b19f8c8e334b48e14ecee7231a1a98774c2ebd5/frappe/model/document.py): parent `_save` ทำ `check_if_latest` และล็อกเอกสารก่อน validation hook ดังนั้นการใส่ Property lock ใน `validate` อย่างเดียวไม่พอ Draft จึงเพิ่ม [`InventoryLockMixin`](../kamra/inventory_lock.py) ผ่าน [hook `extend_doctype_class` ของ v16+](https://docs.frappe.io/framework/user/en/python-api/hooks#extend-doctype-class) ให้ cooperative ORM save/insert ล็อก old/new/bound Property ตามลำดับก่อนเรียก parent และตรวจ identity ปัจจุบันอีกครั้ง ไม่ใช้ flag ที่ผู้เรียกส่งมาเพื่อข้าม guard

การลบผ่าน framework มี row lock ก่อน `on_trash` จึงใช้ Property lock แบบ NOWAIT ใน guard ลบและปฏิเสธการลบ config ของ pilot ที่เปิดอยู่ การเปลี่ยน physical inventory, Room Block, group หรือ channel configuration ยังถูก freeze ใน pilot; housekeeping ปกติที่ไม่ข้าม Out of Order ทำต่อได้ ไม่ใช่รองรับการย้าย inventory สดอย่างสมบูรณ์ ต้องทดสอบ Frappe revision/installed class MRO จริง รวมถึง migration, payment callbacks, raw `db_set`/SQL และ privileged maintenance ที่ข้าม hooks ก่อน production ไม่มีคำรับรองว่าชุด mock พิสูจน์เส้นทางเหล่านี้แล้ว

## 5. Beds24/Agoda: สิ่งที่ vendor รองรับยังไม่ใช่ business cap 60

| เอกสารทางการ | ข้อเท็จจริงที่ใช้ประกอบการออกแบบ | ยังต้องพิสูจน์กับบัญชีและ mapping จริง |
| --- | --- | --- |
| [Beds24 Channel Inventory](https://wiki.beds24.com/index.php/Channel_Inventory) | มีเพดาน accepted bookings ระดับ channel/room/date | ไม่ใช่เพดานรวม 60 ข้าม room types และ direct sales |
| [Beds24 Channel Manager](https://wiki.beds24.com/index.php/Category:Channel_Manager) และ [Overbooking](https://wiki.beds24.com/index.php/Overbooking) | อธิบาย pooled allotment และการป้องกันตามจำนวนห้องที่ตั้งไว้ | จำนวนห้องกายภาพ 180 ไม่ได้ทำให้เกิด business cap 60 เอง และ error อาจทำให้ update ไม่สำเร็จ |
| [Initial setup](https://wiki.beds24.com/index.php/Do_the_initial_Setup) และ [API V2 schema](https://beds24.com/api/v2/apiV2.yaml) | `numAvail` และ overrides มี semantics เฉพาะ; schema อนุญาตค่าบางกรณีที่ไม่ใช่จำนวนขายคงเหลือธรรมดา | ต้องทดสอบการหัก bookings/override จริง ห้าม reset blackout โดยไม่มี explicit inventory แล้วสมมติว่ายังปิดอยู่ |
| [Agoda setup](https://wiki.beds24.com/index.php/Agoda.com) | ต้องมี active prices สำหรับ availability; existing bookings ไม่ถูกนำเข้าทั้งหมดโดยอัตโนมัติ | ต้อง reconcile booking เดิมและ mapping ก่อนเปิด ไม่ถือข้อความว่า update ทันทีเป็น bounded acknowledgement/SLA |
| [Agoda Auto Top-Up](https://partnerhub.agoda.com/why-my-allotment-is-reopened-auto-top-up/) | การเติม allotment เป็นเหตุหนึ่งที่ทำให้จำนวนที่เคยตั้งเป็น 0 เปิดกลับได้ | ต้องตรวจโหมดบัญชีจริงและหลักฐานปิดขาย ไม่ใช้การส่ง 0 ครั้งเดียวเป็น close-out proof |
| [Beds24 API V2](https://wiki.beds24.com/index.php/Category:API_V2) | API ใช้ credit allowance ร่วมระดับ account | 100 credits ต่อ 5 นาทีเป็น API quota ไม่ใช่เพดาน 60 ห้อง และไม่รับรอง atomic sale ข้าม OTA |

การ cancel ใน PMS/Beds24 ไม่ควรถูกตีความว่าการจองบน OTA ถูก cancel แล้ว ต้องตรวจ canonical OTA state แยกต่างหาก ห้ามเปลี่ยนจำนวนกายภาพให้เป็น 60 เพื่อเลียนแบบ business cap โดยไม่พิสูจน์ผลต่อการจอง Resident, room-type mapping และ inventory ทั้งระบบ

### เงื่อนไขที่ต้องมีก่อนอนุญาต live publisher

Draft นี้ **บล็อก provider publishing ของ Property ที่เปิด nightly policy** และ local pilot ปฏิเสธ active channel-manager connection, group/hybrid inventory หรือภาระ Beds24 ที่ยัง unresolved ตาม safety guard ไม่ส่ง inventory ทดลองไป property จริงและไม่เปิด OTA ผ่าน PR นี้ การมี read cap ใน PMS หรือ cron sync ถี่ขึ้นไม่ทำให้ export เป็น atomic admission

แนวทางถัดไปคือ **exclusive OTA allotment/escrow** ที่จอง budget ไว้ใน PMS ก่อน export ไม่ใช่ให้ direct และ OTA ขาย budget ก้อนเดียวกันระหว่างที่รอ sync ถ้า `E_t(d)` เป็นสิทธิ์ขายที่ export แล้วและยังไม่ drain/reconcile:

```text
N(d)   + E(d)   <= G(d)
N_t(d) + E_t(d) <= Q_t(d)
```

ต้องสำรอง physical feasibility ของ exposure นี้ด้วย รวมความต่อเนื่องของ stay และเงื่อนไขขายที่ OTA อนุญาต สมการจำนวนรายคืนอย่างเดียวไม่พิสูจน์การ assign ห้องทั้งช่วงพัก กลไก escrow/bridge นี้เป็น **ข้อกำหนดออกแบบที่ยังไม่ถือว่าทำเสร็จใน local policy PR**

เมื่อรับ OTA booking ต้องแปลง escrow เป็น reservation แบบ atomic และ dedupe ด้วย canonical reference/revision ไม่กินซ้ำ แต่เมื่อ OTA ยืนยันแล้วและ PMS รับเข้าได้เพียง NeedsReview ต้องคงภาระ exposure ไว้และ quarantine ไม่ถือว่า Requested จึงว่าง หาก response หายหรือ close-out ยังไม่ยืนยัน **ห้ามนำ escrow กลับไปขาย direct** จน drain และ reconcile สำเร็จตามขั้นตอนที่พิสูจน์แล้ว

## 6. แผนเปิดใช้ทีละ gate

| Gate | งานและหลักฐานก่อนผ่าน | สถานะ/ข้อห้าม |
| --- | --- | --- |
| 0. ยืนยันตัวตนและทะเบียน | exact Company/Property/type IDs, physical rooms, Resident ที่จัดประเภทและ assigned แล้ว, OOS/blocks, time zone และรายการจองเดิม | ยังไม่มีหลักฐานโรงแรมจริงในงานนี้; ห้ามเดา ID หรือ activation |
| 1. Review Draft PR | ตรวจ policy off default + server exact-ID allowlist, missing type closed, global <=60, dated overrides, permission และ lifecycle/read surfaces | เฉพาะ source/patch; ไม่ใช่เปิดใช้ |
| 2. Isolated local tests | fixtures สังเคราะห์, document admission และ entry points ที่ผู้ใช้ใช้งานจริง; native database concurrency + regression + CI | ผ่าน mock อย่างเดียวไม่พอ ต้องเก็บคำสั่งและผลจริงในข้อ 7 |
| 3. Unified admission bridge | ทุก direct writer ใช้ PMS transaction/idempotency เดียวกัน; Stay PostgreSQL inventory ไม่ถือเป็น authority อีกชุด; stale/error ต้อง fail closed | Stay bridge ยังเป็น blocker ไม่อนุญาตเปิดขายร่วม pool |
| 4. Vendor contract และ escrow | ยืนยัน room/rate mapping, quantities, effective inventory, close-out/ack, booking new/change/cancel/replay, stale/lost response และ escrow reserved-before-export ใน sandbox ที่อนุญาต | ต้องมี scope อนุญาตใหม่สำหรับการทดสอบ write; PR ปัจจุบันยังบล็อก publisher |
| 5. Pilot ที่อนุมัติแล้ว | เลือก Property เดียวด้วย exact-ID allowlist, ระยะขายสั้นที่ตกลง, ผู้เฝ้าระบบและ rollback owner; ตรวจทุกเกณฑ์ Go/No-go | ยังไม่อนุมัติ production ในเอกสารนี้ ห้ามอ้างเปิดใช้ครบทุก repository/vendor |

ยังไม่รองรับการเปิด pilot ที่พึ่ง group blocks, multi-room quantity, SIU/composite/whole-property units หรือชนิด inventory ที่ยังไม่ได้พิสูจน์ Individual SIU ต้องผูกเลขห้องจริงหนึ่งห้องแบบ one-to-one ที่ property/type ตรงกัน ต้อง reject หรือแยกกรณีอื่นออกจาก pilotอย่างตรวจสอบได้ ห้ามนับหนึ่ง group reference เป็นหนึ่งห้อง ไม่มีการ rollout ข้ามหลาย repositories หรือ activate vendor จากเอกสารนี้

## 7. เกณฑ์ Go/No-go และผลทดสอบ

ตารางนี้เป็น acceptance gates จนกว่าจะมีผลรันจริงแนบ ห้ามเปลี่ยนคำว่า pending เป็นผ่านจากการอ่านโค้ดหรือจากผล Swagger/การทดสอบ Beds24 adapter ครั้งก่อน

| กรณี | ผลที่ต้องได้ | หลักฐานปัจจุบัน |
| --- | --- | --- |
| 59 → 60 และคำสั่งที่ 61 ข้าม types/ทุก source | รับถึง 60 ปฏิเสธ 61 แม้ type อื่นยังเหลือ; type cap เต็มต้องปฏิเสธก่อน global เต็ม | Math/service mock ผ่าน; native concurrent commit ยัง pending |
| direct กับ simulated OTA ชิง slot สุดท้ายพร้อมกัน | มีผู้ชนะตาม capacity เพียงรายเดียวภายใต้ lock; ไม่มี counter lost update | Pending native concurrency; ไม่เท่ากับ live OTA proof |
| วันที่มี override 0 / type ไม่ระบุ / global 0 | ไม่รับ Nightly ที่กิน capacity ใหม่และไม่เสนอขายผ่าน read; ไม่ใช้ legacy fallback แต่ยัง cancel/replay/shorten เดิมได้โดยไม่เพิ่มภาระ | Math/service/read mock ผ่าน รวม emergency reductions เมื่อ safety gate ปิด |
| stay 367/730 คืน และ conflict เฉพาะคืนสุดท้าย | ตรวจพบ; 731 คืนหรือ component เกินขอบเขตต้อง reject explicit | Math/model/read boundary mock ผ่าน |
| Hold/Pending Payment และ expiry/payment race | LIVE ยังกิน budget จน cancel สำเร็จ; confirm/positive advance/extended expiry ไม่ถูกปล่อย; lock order ไม่สวนกัน | Lifecycle mock ผ่าน 33 tests; native payment race ยัง pending |
| Resident/OOS/Room Block | Resident ที่อนุมัติและ assigned ยกเว้น business cap เท่านั้น; ทุกข้อจำกัดลด physical; ซ้ำห้องเดิมไม่หักซ้ำ; ไม่ assigned/unknown ไม่ bypass | Math/service/housekeeping boundary mock ผ่าน; native/ทะเบียนจริงยัง pending |
| ห้องว่างสลับคนละห้องในแต่ละคืน | whole-stay feasibility ปฏิเสธเมื่อห้องต่อเนื่องไม่พอ; conservative rejection บอก assignment_not_proven | Math graph tests ผ่าน รวม feasible-chain ที่จงใจปฏิเสธแบบ conservative |
| เปลี่ยนวัน/type/room/purpose, cancel และ replay | แทนผลเก่า atomic, ไม่มี double count, ไม่มี raw assignment bypass; replay ไม่กินเพิ่ม | Model/service/assignment/check-in picker mock ผ่าน; native transactions ยัง pending |
| OTA confirmed แต่ PMS NeedsReview | ไม่ขาย exposure ซ้ำ; quarantine และเก็บเหตุผลโดยไม่ลบ booking | Pending escrow + canonical reconciliation |
| lost acknowledgement/stale inventory | ไม่คืน escrow ไม่ retry แบบไม่รู้ผล; admission ที่พึ่ง bridge เก่าต้องปิด | Pending vendor + bridge tests |
| ปิด policy/allowlist ไม่ตรง | behavior เดิมของ Property อื่นไม่ถูกเปิด pilot โดยอ้อม; เปิด flag อย่างเดียวไม่ผ่าน allowlist | Legacy-off/allowlist/regression mock ผ่าน; installed framework/MRO ยังต้องตรวจ |

ผลที่รันจริงวันที่ 26 พฤศจิกายน 2026 บน staged source ของ Draft PR นี้:

| คำสั่ง/สภาพแวดล้อม | ผล | ขอบเขตที่พิสูจน์ |
| --- | --- | --- |
| `python -B -m unittest discover -s kamra/tests -p 'test_nightly_quota*.py'`, Python 3.12.14 | **147 tests, OK**, 2.236 วินาที | Math 29, service 32, Reservation entrypoint 6, lifecycle 33, SIU 18, API/publication surfaces 19, pre-parent-save mixin 10; ทุกชุด pure/mock boundary ไม่มี network/provider/guest fixtures จริง |
| `t_agoda_daily_quota_guard` check body ผ่าน isolated runner | **ผ่าน**; เรียก suite เดียวกัน 147 tests และ boundary assertions โดย mock เฉพาะ metadata | ต่อเข้ากับ `eval_harness.execute()` ที่ CI เดิมเรียก ไม่มีการแก้ workflow; **ยังไม่ใช่การรัน native harness ทั้งชุด** |
| `t_agoda_native_admission` ใน native eval harness | เพิ่มกรณีไว้ให้ CI ตรวจ; **รัน locally ไม่ได้** เพราะไม่มี Frappe site | สร้าง Property/2 types/rooms สังเคราะห์ใน savepoint; เปิด cap 1 ชั่วคราวเพื่อพิสูจน์ shared cap, Held, assign เดิมเมื่อเต็ม, emergency zero และ replay ผ่าน ORM จริง; rollback และ restore allowlist ทุกครั้ง พร้อมบล็อก mail/HTTP; ไม่ใช่การทดสอบ transaction แข่งกัน |
| AST parse และ JSON parse บน staged files | **ผ่าน 32 Python files และ 4 schemas** | ตรวจ syntax/schema JSON ที่ materialize; ไม่ใช่ fresh-install migration proof |
| Native Frappe/DB และ transaction concurrency | **ยังไม่ได้รัน**; runtime นี้ไม่มี `frappe`/`bench` และไม่ได้ติดตั้งเพิ่ม | ยังพิสูจน์ payment callback, row locks จริง, isolation/deadlock และ same-slot race ไม่ได้ |
| Vendor/Stay bridge/live OTA/production | **ยังไม่ได้รันและไม่เปิดใช้** | ไม่มีหลักฐานรวม inventory หรือ close-out จริง |

ชุดทดสอบที่ผ่านยังไม่ใช่ผล runtime สุดท้ายของฟีเจอร์ทั้งหมด Source folder ไม่มี Git metadata จึงต้องผูก artifact/diff และ test results กับ PR revision จริงก่อนผ่าน gate ไม่ถือ source audit, mock หรือ CI ของคนละ commit เป็น production evidence รายงานต้องไม่ใส่ credentials หรือ guest PII

## 8. Monitoring, stale inventory และ rollback

ก่อน pilot ต้องมีผู้รับผิดชอบและ alert สำหรับ remaining global/type budget รายคืน, physical feasibility refusals, holds/expiry lag, NeedsReview, bridge freshness, outbox age, last confirmed acknowledgement, canonical poll checkpoint และ escrow/exposure ที่ยังไม่ reconcile แยกตาม Property และ source ใช้ IDs/counters/เหตุผล ไม่เก็บข้อมูลบัตรหรือ guest PII ที่ไม่จำเป็น

เมื่อ bridge, vendor acknowledgement หรือ inventory state เก่าเกิน freshness contract ที่อนุมัติ ให้หยุด admission ใหม่ที่พึ่งข้อมูลนั้นและ quarantine รายการที่ยังไม่ทราบผล กำหนด threshold จาก contract/test ที่ตรวจจริง ไม่แต่ง SLA หรือถือว่า successful HTTP เพียงครั้งเดียวเท่ากับยอดขายที่ OTA เห็นแล้ว

Rollback ต้องทำตามลำดับเชิงปฏิบัติการ:

1. คง quota guard เปิดอยู่และ freeze การขายใหม่ด้วย cap/dated overrides 0 หรือ server admission gate ที่ตรวจแล้ว ห้ามปิด policy แล้วตกกลับ legacy path ที่ไม่มีเพดาน 60
2. ขอ **explicit close-out ที่รองรับจริง** ทุก OTA/rate/date ที่ export และตรวจ acknowledgement พร้อม effective availability ฝั่ง OTA การหยุด sync, revoke token, ส่ง `numAvail=0` หรือ null price อย่างเดียวไม่ใช่หลักฐานว่าปิดขายแล้ว
3. เก็บ uncertain OTA allotment/escrow ไว้ ห้ามปล่อยกลับ direct ระหว่างรอ acknowledgement หรือการจองที่อาจค้าง ใช้ canonical new/change/cancel reads และ checkpoint ที่ครบเพื่อ drain/reconcile รวมรายการเดิมก่อนเปิดอีกครั้ง
4. รักษาการจองและ payment เดิม ไม่ลบรายการ ไม่สร้าง cancellation/refund เพื่อทำให้ counter ดูตรง ส่ง NeedsReview ให้ผู้รับผิดชอบแก้ตามสิทธิ์และหลักฐาน
5. พิจารณาถอย code/config ได้หลัง close-out และ exposure reconciliation สำเร็จเท่านั้น หากยังพิสูจน์ไม่ได้ ให้คงการขายใหม่ปิดและคง quota ไม่ลบหลักฐานหรือเปิดระบบเก่าทดแทน

**Go** ได้เมื่อ target identity, unified admission, native race tests, mapping/escrow contract, stale/quarantine behavior และ rollback rehearsal ผ่านครบพร้อมหลักฐานของ revision เดียวกัน หากข้อใดขาดให้ **No-go** โดยคงฟีเจอร์และ live publishing ปิดไว้ ไม่มีหลักฐานในเอกสารนี้ให้ข้าม gate ไป production
