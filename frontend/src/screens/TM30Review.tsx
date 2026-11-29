import { useEffect, useRef, useState } from "react"
import { Download, FileSearch, ShieldCheck, RefreshCw } from "lucide-react"
import { getCurrentProperty } from "../lib/api"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import { bangkokToday, tm30Api, type TM30Person, type TM30Review as Review } from "../lib/tm30"
import { Button } from "../components/ui/button"

const issueText: Record<string, [string, string]> = {
  nationality_unknown: ["ยังระบุสัญชาติไม่ได้: ตรวจข้อมูลต้นทาง ไม่สรุปว่าเป็นคนไทยหรือต่างชาติ", "Nationality is unknown: check the source; neither Thai nor foreign is assumed."],
  name_missing: ["ยังไม่มีชื่อผู้พัก", "Guest name is missing."],
  passport_type_missing: ["ยังไม่ได้ระบุเอกสารเป็น Passport", "The document type is not recorded as Passport."],
  passport_missing_or_redacted: ["ไม่มีเลขพาสปอร์ตฉบับเต็ม หรือข้อมูลถูกปิดบัง", "Passport number is missing or redacted."],
  privacy_unavailable: ["ข้อมูลของการพักนี้ถูกลบหรือไม่เก็บตามนโยบายความเป็นส่วนตัว", "This stay's details are unavailable under its privacy policy."],
  room_missing: ["ยังไม่มีห้องพัก", "Room is missing."],
  invalid_text: ["ข้อมูลมีอักขระที่ต้องตรวจสอบ", "Check invalid characters in the source data."],
  tm30_property_denied: ["ต้องมีสิทธิ์ Property ของโรงแรมนี้โดยตรง", "An explicit Property permission is required for this hotel."],
  tm30_access_denied: ["ไม่มีสิทธิ์ตรวจทานข้อมูลผู้พัก", "You do not have permission to review guests."],
  tm30_sensitive_denied: ["ไม่มีสิทธิ์ดูข้อมูลเอกสารฉบับเต็ม", "You do not have permission to view full identity details."],
  tm30_invalid_range: ["เลือกช่วงวันที่ถูกต้อง ไม่เกิน 31 วัน", "Choose a valid date range of at most 31 days."],
  tm30_range_too_large: ["รายการมากเกินไป กรุณาลดช่วงวันที่", "Too many records. Choose a shorter date range."],
  tm30_thailand_only: ["หน้านี้ใช้สำหรับที่พักในประเทศไทย", "This page is for properties in Thailand."],
  tm30_source_unavailable: ["ข้อมูลต้นทางเปลี่ยนหรือเปิดไม่ได้ กรุณาโหลดใหม่", "The source changed or is unavailable. Refresh the review."],
  tm30_source_invalid: ["ข้อมูลผู้ร่วมพักไม่ตรงกับการพัก กรุณาตรวจต้นทาง", "An occupant does not match the stay. Check the source."],
  tm30_timezone_invalid: ["เขตเวลาของระบบไม่ถูกต้อง", "The site's storage timezone is invalid."],
  tm30_audit_unavailable: ["บันทึกการเข้าถึงไม่ได้ จึงไม่แสดงข้อมูล กรุณาลองใหม่", "Access could not be audited, so details were not returned. Please retry."],
}

export default function TM30Review() {
  const { lang } = useT()
  const { allowed } = useAuth()
  const th = lang === "th"
  const text = (a: string, b: string) => th ? a : b
  const canReview = allowed("Guest", "handle_guests") && allowed("Reservation", "view_stays")
  const [property, setProperty] = useState(getCurrentProperty)
  const [start, setStart] = useState(bangkokToday)
  const [end, setEnd] = useState(bangkokToday)
  const [data, setData] = useState<Review | null>(null)
  const [person, setPerson] = useState<TM30Person | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const sequence = useRef(0)
  const detailHeading = useRef<HTMLHeadingElement>(null)
  const opener = useRef<HTMLButtonElement | null>(null)
  const issue = (code: string) => issueText[code]?.[th ? 0 : 1] || text("เปิดข้อมูลไม่ได้ กรุณาลองใหม่", "Could not load the review. Please retry.")
  const reset = () => { sequence.current++; setData(null); setPerson(null); setError(""); setBusy(false) }

  useEffect(() => {
    const change = () => { reset(); setProperty(getCurrentProperty()) }
    const clear = () => { reset(); setError("tm30_access_denied") }
    const hide = () => { if (document.hidden) { sequence.current++; setPerson(null); setBusy(false) } }
    window.addEventListener("kamra:property", change)
    window.addEventListener("kamra:auth-error", clear)
    document.addEventListener("visibilitychange", hide)
    return () => { sequence.current++; window.removeEventListener("kamra:property", change); window.removeEventListener("kamra:auth-error", clear); document.removeEventListener("visibilitychange", hide) }
  }, [])

  useEffect(() => { reset() }, [canReview])
  useEffect(() => {
    if (!person) return
    detailHeading.current?.focus()
    const timer = window.setTimeout(() => setPerson(null), 120_000)
    return () => window.clearTimeout(timer)
  }, [person])

  async function load() {
    const token = ++sequence.current
    setData(null); setPerson(null); setError(""); setBusy(true)
    try {
      const result = await tm30Api.review(property, start, end)
      if (token === sequence.current && result.property === getCurrentProperty()) setData(result)
    } catch (e) {
      if (token === sequence.current) setError((e as Error).message)
    } finally { if (token === sequence.current) setBusy(false) }
  }

  async function reveal(row: TM30Person, button: HTMLButtonElement) {
    opener.current = button
    const token = ++sequence.current
    setPerson(null); setError(""); setBusy(true)
    try {
      const result = await tm30Api.person(property, row.reservation, row.key, start, end)
      if (token === sequence.current && property === getCurrentProperty()) setPerson(result)
    } catch (e) {
      if (token === sequence.current) { setError((e as Error).message); setData(null) }
    } finally { if (token === sequence.current) setBusy(false) }
  }

  async function exportExcel() {
    const token = ++sequence.current
    setError(""); setBusy(true)
    try {
      await tm30Api.exportExcel(property, start, end)
    } catch (e) {
      if (token === sequence.current) setError((e as Error).message)
    } finally { if (token === sequence.current) setBusy(false) }
  }

  if (!canReview) return <p role="alert" className="p-6">{issue("tm30_access_denied")}</p>

  return <main className="min-w-0 space-y-5" aria-busy={busy}>
    <header><div className="mb-2 flex items-center gap-2 text-brand-700"><FileSearch className="size-5" /><span className="text-xs font-semibold">TM30 · {text("ตรวจทานเท่านั้น", "Review only")}</span></div>
      <h1 className="text-xl font-semibold">{text("ตรวจทาน ตม.30", "TM30 review")}</h1>
      <p className="mt-1 text-sm text-zinc-500">{property} · {text("วันเข้าพักจริงตามเวลาไทย", "Actual arrivals in Thailand time")}</p></header>
    <section className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950" aria-label={text("สถานะการส่งออก", "Export status")}>
      <p className="font-semibold">{text("ส่งออกไฟล์ Excel ตม.30", "Export TM30 Excel")}</p>
      <p className="mt-1">{text("ยังไม่ยืนยันเทมเพลตและชุดรหัสปัจจุบันของตรวจคนเข้าเมือง หน้านี้ไม่ส่งแจ้ง ไม่ใช่หลักฐานการแจ้ง และไม่ใช่ทะเบียน ร.ร.3/ร.ร.4", "The current Immigration template and codebooks are not verified. This page does not submit a notification, prove filing, or replace R.R.3/R.R.4.")}</p>
      <Button variant="outline" disabled={busy || !property || !start || !end} className="mt-3" onClick={() => void exportExcel()}><Download className="size-4" />{text("ส่งออกไฟล์ Excel ตม.30", "Export TM30 Excel")}</Button>
    </section>
    <form className="flex flex-wrap items-end gap-3 rounded-xl border border-zinc-200 bg-white p-4" onSubmit={e => { e.preventDefault(); void load() }}>
      <label className="min-w-40 flex-1 text-sm">{text("วันเข้าพัก ตั้งแต่", "Arrival date from")}<input className="mt-1 block w-full rounded-md border border-zinc-300 p-2" type="date" required value={start} onChange={e => { reset(); setStart(e.target.value) }} /></label>
      <label className="min-w-40 flex-1 text-sm">{text("ถึงวันที่", "Through date")}<input className="mt-1 block w-full rounded-md border border-zinc-300 p-2" type="date" required value={end} onChange={e => { reset(); setEnd(e.target.value) }} /></label>
      <Button type="submit" disabled={busy}><RefreshCw className="size-4" />{text("แสดงรายการตรวจทาน", "Show review")}</Button>
      <p className="w-full text-xs text-zinc-500">{text("ไม่เกิน 31 วัน · เฉพาะผู้พักที่มีเวลาเข้าพักจริง ไม่รวมผู้จองแทน จำนวนคนในบุ๊กกิง หรือผู้ยังไม่เข้าพัก สัญชาติที่ไม่ชัดเจนจะแยกให้ตรวจ", "Up to 31 days. Uses actual staying guests and individual arrival times, excluding bookers, booking headcounts and future arrivals. Unknown nationality is flagged for review.")}</p>
    </form>
    {error && <p role="alert" className="rounded-lg bg-rose-50 p-4 text-sm text-rose-800">{issue(error)}</p>}
    {data && <section aria-label={text("รายการผู้พัก", "Guest review list")} className="space-y-3">
      <p role="status" className="text-sm text-zinc-600">{text(`${data.rows.length} รายการสำหรับตรวจทาน · ไม่ยืนยันว่าข้อมูลครบสำหรับยื่น`, `${data.rows.length} review candidates · completeness for filing is not verified`)}</p>
      {!data.rows.length && <p className="rounded-xl border p-6 text-sm">{text("ไม่พบผู้พักต่างชาติหรือสัญชาติที่ต้องตรวจในช่วงนี้ ไม่ใช่ข้อยืนยันว่าแจ้งครบแล้ว", "No foreign or unknown-nationality arrivals found in this range. This does not confirm that filing is complete.")}</p>}
      {data.rows.map(row => <article key={row.key} className="rounded-xl border border-zinc-200 bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3"><div><p className="font-medium">{text("ห้อง", "Room")} {row.room || "—"} · {row.name || text("ยังไม่มีชื่อ", "Name missing")}</p><p className="mt-1 break-all text-xs text-zinc-500">{row.reservation} · {new Intl.DateTimeFormat(th ? "th-TH" : "en-GB", { timeZone: "Asia/Bangkok", dateStyle: "medium", timeStyle: "short" }).format(new Date(row.arrived_at))} ICT</p></div>
          {data.can_view_sensitive && !row.issues.includes("privacy_unavailable") && <Button variant="outline" disabled={busy} onClick={e => void reveal(row, e.currentTarget)}>{text("ตรวจข้อมูลเฉพาะราย", "Review this guest")}</Button>}</div>
        <p className="mt-3 text-sm">{row.nationality || text("ไม่ทราบสัญชาติ", "Nationality unknown")} · Passport {row.passport || "—"}</p>
        <ul className="mt-2 space-y-1 text-sm text-amber-800">{row.issues.map(code => <li key={code}>{issue(code)}</li>)}</ul>
        {!row.issues.length && <p className="mt-2 text-xs text-zinc-500">{text("มีข้อมูลพื้นฐานสำหรับตรวจทาน ยังไม่ยืนยันข้อมูลตามแบบราชการ", "Basic details are available for review; government-format validation is pending.")}</p>}
      </article>)}
    </section>}
    {person && <section className="rounded-xl border border-brand-200 bg-white p-5" aria-labelledby="tm30-detail-title">
      <h2 ref={detailHeading} tabIndex={-1} id="tm30-detail-title" className="flex items-center gap-2 font-semibold"><ShieldCheck className="size-4" />{text("ข้อมูลเฉพาะรายสำหรับตรวจทาน", "Individual details for review")}</h2>
      <p className="my-2 text-xs text-zinc-500">{text("บันทึกการเข้าถึงแล้ว ข้อมูลจะซ่อนเมื่อเปลี่ยนโรงแรม ช่วงวัน แท็บ หรือครบ 2 นาที ตรวจความถูกต้องที่ข้อมูลต้นทาง", "Access is audited. Details hide on property/date changes, leaving this tab, or after 2 minutes. Verify the current source details.")}</p>
      <dl className="space-y-2 break-words text-sm"><div><dt className="text-zinc-500">{text("ชื่อผู้พัก", "Guest name")}</dt><dd>{person.name || "—"}</dd></div><div><dt className="text-zinc-500">Passport</dt><dd>{person.passport || "—"}</dd></div><div><dt className="text-zinc-500">{text("สัญชาติ", "Nationality")}</dt><dd>{person.nationality || "—"}</dd></div></dl>
      <Button variant="outline" className="mt-4" onClick={() => { setPerson(null); opener.current?.focus() }}>{text("ซ่อนข้อมูลเฉพาะราย", "Hide individual details")}</Button>
    </section>}
  </main>
}
