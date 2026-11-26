# Nightly sales quota: preparation only

สถานะรุ่นนี้: เตรียม schema และ algorithm เท่านั้น ยังเปิดใช้ quota ไม่ได้

การรวม source ไม่ใช่การเปิด pilot หรือพิสูจน์ business cap บน Agoda/Beds24 ไม่มี config, allowlist, role, request flag หรือ test switch ที่เปิด activation ได้ การเปิดใช้งานในอนาคตต้องผ่าน code review แยกและแก้ publication locking protocol ก่อน

## Runtime ที่อนุญาต

- policy ไม่พบหรือ OFF: ตรวจข้อมูลแบบ nonlocking แล้วใช้เส้นทางเดิมของ PMS
- policy ON, duplicate หรือ malformed: ปฏิเสธก่อน legacy fallback และก่อนส่ง provider
- before_validate ปฏิเสธ enabled=True แม้มี ignore_validate โดยยังคงข้อห้าม disable/delete เมื่อมี LIVE liabilities
- before_migrate อ่าน policy ทั้งหมดโดยไม่เขียนข้อมูล และหยุด rollout หากพบ ON/duplicate/malformed ตรวจ duplicate ตาม collation จริงและหยุดหาก schema/collation ไม่ตรงกับ Link มาตรฐาน ไม่มี auto-reset หรือ backfill เพื่อให้ผ่าน gate
- global InventoryLockMixin และ inventory mutation events ของ quota ไม่ถูกต่อใช้งาน คง occupancy ของ Apartment, Beds24 ingress/import และ advance/housekeeping lock contracts จากฐานเดิม
- รักษา Apartment old-room handover hold: การย้าย lease ยังกันทั้งห้องเก่าและใหม่ จนห้องเก่าผ่าน inspected handover ตาม controller เดิม ไม่มีการนับ Lease ซ้ำเป็น Reservation

หากมี ON เดิมที่ผิด invariant หลัง rollout runtime จะ fail closed และอาจปิดกั้น cancellation/replay/shortening/check-out/handover ด้วย ต้องตรวจและแก้ภายใต้การอนุมัติแยก ห้ามปิด policy ทิ้งหรือปล่อย legacy sales ขณะที่ liabilities ยังมีอยู่ Migration guard ช่วยหยุดก่อนเกิดสถานะนี้กับข้อมูลเดิม

## หลักฐานทดสอบ

ชุด test_nightly_quota ใช้ synthetic policy seams เพื่อทดสอบ prepared algorithms และใช้ real closed guard ใน test_nightly_quota_preparation ไม่ใช่ quotaON native proof ไม่มีการ patch เปิด production gate

CI เพิ่ม test_quota_preparation_integration บน site test_quota_preparation.test ที่ต้อง opt-in และ allow_tests เท่านั้น: generic ORM/API + ignore_validate ต้องเปิดไม่ได้; corrupt ON/malformed ต้องไม่ถึง provider; uniqueness ป้องกัน duplicate จริงโดยไม่แก้ constraint; admission และ canonical Beds24 ingress ต้องเสร็จระหว่าง fake HTTP ถูกพัก ครอบคลุม raw/SIU และ direct/outbox ทั้ง policy absent/OFF ทุก native case ต้องรัน ไม่ยอมรับ skipped result

ทดสอบใช้ fixture สังเคราะห์และ independent DB connections เท่านั้น บล็อก real HTTP/mail/jobs เก็บ Apartment native 9 เคสของฐานเดิมครบ

## งานที่ยังไม่พร้อมเปิดใช้

1. แก้ publication protocol โดยไม่ถือ Property หรือ indirect Policy/CMC lock ที่ทำให้ booking/ingress รอข้าม provider HTTP
2. พิสูจน์ activation/publication/deactivation races และทุก outbox commit boundary บน DB จริง
3. รัน quotaON lease create/move/old-room inspected handover และ continuous-stay atomic rollback สองกรณีที่เตรียมไว้ในแผนเดิม ปัจจุบันยังไม่ได้นำ ON fixtures เหล่านั้นมาอ้างเป็นผล CI
4. ตรวจ mapping, actual room register, BAR, vendor inventory/closure semantics และ cross-channel exposure; ไม่มีการเปิด flags หรือยิง vendor ในงานนี้

Stay เป็น inventory domain แยก ไม่มี bridge/escrow ที่พิสูจน์ shared stock ข้ามระบบ จึงไม่อ้างว่าป้องกัน oversell ข้าม Stay และ PMS/OTA ได้ Production และ live pilot ยังไม่พร้อมจาก source preparation นี้
