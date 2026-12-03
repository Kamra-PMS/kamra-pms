import { useEffect, useRef, useState } from "react"
import { Download, FileSearch, ShieldCheck, RefreshCw } from "lucide-react"
import { getCurrentProperty } from "../lib/api"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import { bangkokToday, tm30Api, type ExportConfirmation, type OfficialPreflight, type TM30Person, type TM30Review as Review } from "../lib/tm30"
import { Button } from "../components/ui/button"

const issueText: Record<string, [string, string]> = {
  nationality_unknown: ["ยังระบุสัญชาติไม่ได้: ตรวจข้อมูลต้นทาง ไม่สรุปว่าเป็นคนไทยหรือต่างชาติ", "Nationality is unknown: check the source; neither Thai nor foreign is assumed."],
  name_missing: ["ยังไม่มีชื่อผู้พัก", "Guest name is missing."],
  passport_type_missing: ["ยังไม่ได้ระบุเอกสารเป็น Passport", "The document type is not recorded as Passport."],
  passport_missing_or_redacted: ["ไม่มีเลขพาสปอร์ตฉบับเต็ม หรือข้อมูลถูกปิดบัง", "Passport number is missing or redacted."],
  privacy_unavailable: ["ข้อมูลของการพักนี้ถูกลบหรือไม่เก็บตามนโยบายความเป็นส่วนตัว", "This stay's details are unavailable under its privacy policy."],
  room_missing: ["ยังไม่มีห้องพัก", "Room is missing."],
  invalid_text: ["ข้อมูลมีอักขระที่ต้องตรวจสอบ", "Check invalid characters in the source data."],
  thai: ["สัญชาติไทย", "Thai nationality"],
  first_name_missing: ["ขาดชื่อจริงที่แยกจากนามสกุล", "Structured first name missing"],
  gender_missing_or_unsupported: ["เพศไม่ครบหรือไม่รองรับในแบบฟอร์ม", "Gender missing or unsupported by the template"],
  nationality_code_unmapped: ["ยังไม่มีรหัสสัญชาติที่ยืนยันได้", "Nationality code could not be resolved"],
  passport_invalid: ["รูปแบบเลขพาสปอร์ตไม่ถูกต้อง", "Passport number format is invalid"],
  date_invalid: ["วันที่ไม่ถูกต้อง", "Invalid date"],
  tm30_confirmation_invalid: ["ข้อมูลผู้พักเปลี่ยนหรือการยืนยันไม่ถูกต้อง ตรวจความพร้อมใหม่", "The guest source changed or confirmation is invalid. Check readiness again."],
  tm30_official_incomplete: ["ข้อมูลสำหรับไฟล์อัปโหลดไม่ครบ ตรวจความพร้อมอีกครั้ง", "Upload details are incomplete. Check readiness again."],
  tm30_official_one_arrival_day: ["เลือกวันเข้าพักวันเดียว", "Select a single arrival day."],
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
  const canSensitive = allowed("Guest", "verify_id")
  const canReview = allowed("Guest", "handle_guests") && allowed("Reservation", "view_stays")
  const [property, setProperty] = useState(getCurrentProperty)
  const [start, setStart] = useState(bangkokToday)
  const [end, setEnd] = useState(bangkokToday)
  const [data, setData] = useState<Review | null>(null)
  const [confirmations, setConfirmations] = useState<Record<string, ExportConfirmation>>({})
  const [preflight, setPreflight] = useState<OfficialPreflight | null>(null)
  const [person, setPerson] = useState<TM30Person | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const sequence = useRef(0)
  const detailHeading = useRef<HTMLHeadingElement>(null)
  const opener = useRef<HTMLButtonElement | null>(null)
  const issue = (code: string) => issueText[code]?.[th ? 0 : 1] || text("เปิดข้อมูลไม่ได้ กรุณาลองใหม่", "Could not load the review. Please retry.")
  const reset = () => { sequence.current++; setData(null); setPreflight(null); setConfirmations({}); setPerson(null); setError(""); setBusy(false) }

  useEffect(() => {
    const change = () => { reset(); setProperty(getCurrentProperty()) }
    const clear = () => { reset(); setError("tm30_access_denied") }
    const hide = () => { if (document.hidden) { sequence.current++; setPerson(null); setPreflight(null); setConfirmations({}); setBusy(false) } }
    window.addEventListener("kamra:property", change)
    window.addEventListener("kamra:auth-error", clear)
    document.addEventListener("visibilitychange", hide)
    return () => { sequence.current++; window.removeEventListener("kamra:property", change); window.removeEventListener("kamra:auth-error", clear); document.removeEventListener("visibilitychange", hide) }
  }, [])

  useEffect(() => { reset() }, [canReview])
  useEffect(() => {
    if (canSensitive) return
    // A 403 revalidates roles asynchronously. Clear identity details without
    // erasing the denial message raised by the same response.
    sequence.current++; setBusy(false)
    setPerson(null); setPreflight(null); setConfirmations({})
  }, [canSensitive])
  useEffect(() => {
    if (!preflight) return
    const timer = window.setTimeout(() => { setPreflight(null); setConfirmations({}) }, 120_000)
    return () => window.clearTimeout(timer)
  }, [preflight])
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

  async function exportExcel(official = false) {
    const token = ++sequence.current
    setError(""); setBusy(true)
    try {
      await tm30Api.exportExcel(property, start, end, official, Object.values(confirmations).filter(c => c.confirmed))
    } catch (e) {
      if (token === sequence.current) setError((e as Error).message)
    } finally { if (token === sequence.current) setBusy(false) }
  }

  async function checkOfficial() {
    const token = ++sequence.current
    setError(""); setBusy(true)
    try {
      const result = await tm30Api.officialPreflight(property, start, end, Object.values(confirmations).filter(c => c.confirmed))
      if (token === sequence.current && property === getCurrentProperty()) setPreflight(result)
    } catch (e) {
      if (token === sequence.current) { setError((e as Error).message); setPreflight(null); setConfirmations({}) }
    } finally { if (token === sequence.current) setBusy(false) }
  }

  if (!canReview) return <p role="alert" className="p-6">{issue("tm30_access_denied")}</p>

  return <main className="min-w-0 space-y-5" aria-busy={busy}>
    <header><div className="mb-2 flex items-center gap-2 text-brand-700"><FileSearch className="size-5" /><span className="text-xs font-semibold">TM30 · {text("ตรวจทานเท่านั้น", "Review only")}</span></div>
      <h1 className="text-xl font-semibold">{text("ตรวจทาน ตม.30", "TM30 review")}</h1>
      <p className="mt-1 text-sm text-zinc-500">{property} · {text("วันเข้าพักจริงตามเวลาไทย", "Actual arrivals in Thailand time")}</p></header>
    <section className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950" aria-label={text("สถานะการส่งออก", "Export status")}>
      <p className="font-semibold">{text("ส่งออกไฟล์ Excel ตม.30", "Export TM30 Excel")}</p>
      <p className="mt-1">{text("ไฟล์ตรวจทานภายในเท่านั้น ใช้ปุ่มแยกสำหรับไฟล์อัปโหลด ตม. หน้านี้ไม่ส่งแจ้ง ไม่ใช่หลักฐานแจ้ง และไม่แทนทะเบียน ร.ร.3/ร.ร.4", "Internal review workbook only. Use the separate manual upload option for the Immigration format. This page does not submit a notification, prove filing, or replace R.R.3/R.R.4.")}</p>
      <Button variant="outline" disabled={busy || !property || !start || !end} className="mt-3" onClick={() => void exportExcel()}><Download className="size-4" />{text("ส่งออกไฟล์ Excel ตม.30", "Export TM30 Excel")}</Button>
    </section>
      {allowed("Guest", "verify_id") && <section aria-label={text("ไฟล์สำหรับอัปโหลด ตม.30", "TM30 manual upload file")} className="rounded-xl border border-zinc-200 p-4 text-sm">
        <p className="font-semibold">{text("ไฟล์สำหรับเจ้าหน้าที่อัปโหลด ตม.30", "TM30 file for manual staff upload")}</p>
        <p>{text("ไฟล์ XLS สำหรับเจ้าหน้าที่อัปโหลดเอง เลือกวันเข้าพักวันเดียว และเลือกวันเดียวกันในระบบ ตม. ระบบนี้ไม่ส่งข้อมูลหรือยืนยันการแจ้ง", "XLS for authorized staff to upload manually. Select one arrival date and the same check-in date in the portal. This system does not submit or prove filing.")}</p>
        <p>{text("ต้องมีชื่อจริงที่แยกไว้ เพศ M/F เลขพาสปอร์ต และรหัสสัญชาติที่รองรับ ไม่เดาชื่อจากชื่อเต็ม หากข้อมูลไม่ครบจะไม่ส่งออก", "Requires structured first name, M/F gender, passport and a supported nationality code. Names are never inferred from full names; incomplete candidates block the entire export.")}</p>
        <Button disabled={busy || !property || !start || start !== end} className="mt-3" variant="outline" onClick={() => void checkOfficial()}>{text("ตรวจความพร้อมไฟล์อัปโหลด", "Check upload file readiness")}</Button>
        {start !== end && <p>{text("เลือกวันเข้าพักวันเดียว", "Select a single arrival day.")}</p>}
        {preflight && <div role="status" aria-label="Upload readiness">
          <p>{text("พร้อมส่งออก", "Ready")}: {preflight.ready_count}</p>
          {Object.entries(preflight.excluded_counts).map(([key, count]) => <p key={key}>{issue(key)}: {count}</p>)}
          {Object.entries(preflight.incomplete_counts).map(([key, count]) => <p key={key}>{issue(key)}: {count}</p>)}
          {(preflight.confirmation_requests || []).map(request => {
            const value = confirmations[request.key] || { key: request.key, revision: request.revision, confirmed: false }
            const change = (patch: Partial<ExportConfirmation>) => {
              setConfirmations(current => ({ ...current, [request.key]: { ...value, ...patch, revision: request.revision } }))
              setPreflight(current => current ? { ...current, allowed: false } : null)
            }
            return <fieldset key={request.key} className="my-3 space-y-2 rounded border p-3" disabled={busy}>
              <legend>{request.reservation} / {request.room} / {request.name} / {request.passport}</legend>
              <p>{text("ตรวจเอกสารของผู้พักรายนี้แล้วกรอกข้อมูลสำหรับไฟล์ครั้งนี้เท่านั้น ไม่บันทึกลงประวัติ และห้ามเดาจากชื่อเต็ม", "Check this guest's document and enter details for this export only. Nothing is saved to their profile; never guess from a full name.")}</p>
              {request.needs_name && <>
                <label className="block">{text("ชื่อจริงตามหนังสือเดินทาง", "Passport first name")}<input autoComplete="off" maxLength={200} className="ml-2 rounded border p-2" value={value.first_name || ""} onChange={e => change({ first_name: e.target.value, confirmed: false })} /></label>
                <label className="block">{text("ชื่อกลางตามหนังสือเดินทาง (ถ้ามี)", "Passport middle name (optional)")}<input autoComplete="off" maxLength={200} className="ml-2 rounded border p-2" value={value.middle_name || ""} onChange={e => change({ middle_name: e.target.value, confirmed: false })} /></label>
                <label className="block">{text("นามสกุลตามหนังสือเดินทาง (ถ้ามี)", "Passport last name (optional)")}<input autoComplete="off" maxLength={200} className="ml-2 rounded border p-2" value={value.last_name || ""} onChange={e => change({ last_name: e.target.value, confirmed: false })} /></label>
              </>}
              {request.needs_gender && <label className="block">{text("เพศตามหนังสือเดินทาง", "Passport gender")}<select aria-label={text("เพศตามหนังสือเดินทาง", "Passport gender")} className="ml-2 rounded border p-2" value={value.gender || ""} onChange={e => change({ gender: e.target.value, confirmed: false })}><option value="">{text("เลือก", "Choose")}</option><option value="M">M</option><option value="F">F</option></select></label>}
              <label className="block"><input type="checkbox" checked={value.confirmed} onChange={e => change({ confirmed: e.target.checked })} /> {text("ตรวจเอกสารและยืนยันข้อมูลของผู้พักรายนี้แล้ว", "I checked this guest's document and confirm these details")}</label>
            </fieldset>
          })}
          <Button disabled={busy || !preflight.allowed} className="mt-3" variant="outline" onClick={() => void exportExcel(true)}>{text("ดาวน์โหลดไฟล์สำหรับอัปโหลด ตม.30", "Download TM30 upload file")}</Button>
        </div>}
      </section>}
    <form className="flex flex-wrap items-end gap-3 rounded-xl border border-zinc-200 bg-white p-4" onSubmit={e => { e.preventDefault(); void load() }}>
      <label className="min-w-40 flex-1 text-sm">{text("วันเข้าพัก ตั้งแต่", "Arrival date from")}<input className="mt-1 block w-full rounded-md border border-zinc-300 p-2" type="date" required value={start} onChange={e => { reset(); setStart(e.target.value) }} /></label>
      <label className="min-w-40 flex-1 text-sm">{text("ถึงวันที่", "Through date")}<input className="mt-1 block w-full rounded-md border border-zinc-300 p-2" type="date" required value={end} onChange={e => { reset(); setEnd(e.target.value) }} /></label>
      <Button type="submit" disabled={busy}><RefreshCw className="size-4" />{text("แสดงรายการตรวจทาน", "Show review")}</Button>
      <p className="w-full text-xs text-zinc-500">{text("ไม่เกิน 31 วัน · เฉพาะผู้พักที่มีเวลาเข้าพักจริง ไม่รวมผู้จองแทน จำนวนคนในบุ๊กกิง หรือผู้ยังไม่เข้าพัก แสดงเฉพาะสัญชาติที่ทราบว่าไม่ใช่ไทยและมีพาสปอร์ต พร้อมจำนวนรายการที่ไม่แสดง", "Up to 31 days. Uses actual staying guests and individual arrival times, excluding bookers, booking headcounts and future arrivals. Only resolved non-Thai nationality with a recorded passport is listed; excluded records are counted.")}</p>
    </form>
    {error && <p role="alert" className="rounded-lg bg-rose-50 p-4 text-sm text-rose-800">{issue(error)}</p>}
    {data && <section aria-label={text("รายการผู้พัก", "Guest review list")} className="space-y-3">
        {data.excluded_counts && <p role="status" aria-label={text("จำนวนที่ไม่แสดง", "Excluded counts")} className="text-sm text-zinc-600">
          {text("ไม่แสดงในตาราง", "Excluded from this table")}: {text("ไทย", "Thai")} {data.excluded_counts.thai}; {text("สัญชาติไม่ชัดเจน", "Unknown nationality")} {data.excluded_counts.nationality_unknown}; {text("พาสปอร์ตขาดหรือใช้ไม่ได้", "Missing or unavailable passport")} {data.excluded_counts.passport_missing_or_redacted}; {text("ข้อมูลถูกลบตามนโยบาย", "Privacy unavailable")} {data.excluded_counts.privacy_unavailable}.
          {" "}{text("ตรวจข้อมูลที่การจองต้นทาง จำนวนนี้ไม่ยืนยันความครบถ้วนสำหรับยื่น", "Check the source reservations. These counts do not certify filing completeness.")}
        </p>}
      <p role="status" className="text-sm text-zinc-600">{text(`${data.rows.length} รายการสำหรับตรวจทาน · ไม่ยืนยันว่าข้อมูลครบสำหรับยื่น`, `${data.rows.length} review candidates · completeness for filing is not verified`)}</p>
      {!data.rows.length && <p className="rounded-xl border p-6 text-sm">{text("ไม่พบผู้พักต่างชาติที่มีพาสปอร์ตตามเงื่อนไขในช่วงนี้ ไม่ได้ยืนยันว่าแจ้งครบแล้ว", "No eligible foreign arrivals with a recorded passport found in this range. This does not confirm that filing is complete.")}</p>}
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
