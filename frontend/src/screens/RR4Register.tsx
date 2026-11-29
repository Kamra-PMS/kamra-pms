import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { AlertCircle, CheckCircle2, ClipboardCheck, Clock3, Download, FileSpreadsheet, Loader2, RefreshCw, ShieldCheck, Users, X } from "lucide-react"
import { Button } from "../components/ui/button"
import { Badge } from "../components/ui/badge"
import { Card, CardContent } from "../components/ui/card"
import { getCurrentProperty, serverError } from "../lib/api"
import { useUILanguage } from "../lib/i18n"
import { cn } from "../lib/utils"
import {
  canExport, editableValues, localStamp, localToday, readyForReview, registrationIssueText, rr4Api,
  selectedReadyRows, statusText, validRange,
  type BatchState, type Registration, type RegistrationValues, type RR4Api,
  type RR4Batch, type RR4Register as RR4RegisterData, type RowOutcome,
} from "../lib/rr4"

const inputClass = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900 focus:outline-2 focus:outline-offset-2 focus:outline-brand-600 disabled:bg-zinc-50 disabled:text-zinc-500"
const stamp = (value: string | null | undefined, language: string) => localStamp(value, language)
const tone = (state: BatchState) => ({ draft: "zinc", exported: "sky", accepted: "green", rejected: "rose", partial: "amber" } as const)[state]

function Status({ state, language }: { state: BatchState; language: string }) {
  return <Badge tone={tone(state)}>{statusText(state, language)}</Badge>
}

interface ViewProps {
  data: RR4RegisterData | null
  language?: string
  loading: boolean
  busy: boolean
  error: string | null
  message: string | null
  start: string
  end: string
  onStart: (value: string) => void
  onEnd: (value: string) => void
  onApply: () => void
  onRefresh: () => void
  selected: ReadonlySet<string>
  onSelect: (name: string, checked: boolean) => void
  onSelectReady: () => void
  onEdit: (row: Registration) => void
  onCorrection: (row: Registration) => void
  onReview: () => void
  onBatch: (batch: RR4Batch) => void
  reservation: string
  onReservation: (value: string) => void
  onSync: () => void
  onSyncRange: () => void
  onSchedule?: () => void
}

/** Injectable surface for synthetic UI verification; the production wrapper
 * below supplies the scoped, uncached transport. */
export function RR4RegisterView(props: ViewProps) {
  const { data, loading, busy, error, message, selected, language = "th" } = props
  const text = (th: string, en: string) => language === "th" ? th : en
  const rows = data?.rows ?? []
  const ready = rows.filter(readyForReview)
  const incomplete = rows.filter((row) => row.errors.length > 0 && row.state !== "accepted")
  const selectedRows = selectedReadyRows(rows, selected)
  const canEdit = data?.capabilities.can_edit ?? false
  const canManage = data?.capabilities.can_manage ?? false
  const stats = [
    { label: text("พร้อมตรวจทาน", "Ready for review"), value: ready.length, icon: ClipboardCheck, style: "text-brand-700" },
    { label: text("ข้อมูลยังไม่ครบ", "Needs information"), value: incomplete.length, icon: AlertCircle, style: "text-amber-700" },
    { label: text("ส่งออกแล้ว รอผล", "Exported, awaiting result"), value: rows.filter((r) => r.state === "exported").length, icon: Clock3, style: "text-sky-700" },
    { label: text("ผู้จัดการยืนยันรับแล้ว", "Manager-confirmed accepted"), value: rows.filter((r) => r.state === "accepted").length, icon: ShieldCheck, style: "text-emerald-700" },
  ]
  return (
    <div className="min-w-0 space-y-5" aria-busy={loading || busy}>
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="mb-1 flex items-center gap-2 text-brand-700"><FileSpreadsheet className="size-5" aria-hidden /><span className="text-xs font-semibold uppercase tracking-wider">DOPA · {text("อัปโหลดด้วยผู้จัดการ", "Manager upload")}</span></div>
          <h1 id="rr4-register-title" tabIndex={-1} className="text-xl font-semibold tracking-tight text-zinc-900 focus:outline-none">{text("ทะเบียนผู้พัก ร.ร.4", "R.R.4 Guest Register")}</h1>
          <p className="mt-1 text-sm text-zinc-500">{data?.property || text("โรงแรมที่เลือก", "Selected property")} · {text("ตรวจข้อมูลรายคนก่อนจัดรอบส่ง", "Review actual guests before preparing a batch")}</p>
        </div>
        <Button variant="outline" onClick={props.onRefresh} disabled={loading || busy}><RefreshCw className={cn("size-4", loading && "animate-spin")} aria-hidden />{text("โหลดใหม่", "Refresh")}</Button>
      </header>

      {error && <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700"><AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden /><span>{error}</span></div>}
      {message && <div role="status" className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-700"><CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden /><span>{message}</span></div>}

      <Card><CardContent>
        <form onSubmit={(event) => { event.preventDefault(); props.onApply() }} className="flex flex-wrap items-end gap-3" aria-label={text("เลือกช่วงทะเบียน", "Register date range")}>
          <label className="min-w-[9rem] flex-1 sm:max-w-48"><span className="mb-1 block text-xs font-medium text-zinc-600">{text("วันเข้าพัก ตั้งแต่", "Arrival date, from")}</span><input type="date" className={inputClass} value={props.start} onChange={(event) => props.onStart(event.target.value)} required /></label>
          <label className="min-w-[9rem] flex-1 sm:max-w-48"><span className="mb-1 block text-xs font-medium text-zinc-600">{text("ถึงวันที่", "To date")}</span><input type="date" className={inputClass} value={props.end} onChange={(event) => props.onEnd(event.target.value)} required /></label>
          <Button type="submit" disabled={loading || busy || !validRange(props.start, props.end)}>{text("แสดงทะเบียน", "Show register")}</Button>{canEdit && <Button type="button" variant="outline" onClick={props.onSyncRange} disabled={loading || busy || !validRange(props.start, props.end)}>{text("ดึงผู้พักในช่วงนี้", "Register guests in this range")}</Button>}
          <span className="w-full text-xs text-zinc-500 sm:w-auto sm:pb-2">{text("ใช้วันและเวลาจริงของโรงแรม", "Uses the hotel's actual arrival dates and times")}</span>
        </form>
      </CardContent></Card>

      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        {stats.map(({ label, value, icon: Icon, style }) => <div key={label} className="rounded-xl border border-zinc-200 bg-white p-4"><div className="flex items-start justify-between gap-2"><span className="text-xs font-medium text-zinc-500">{label}</span><Icon className={cn("size-4 shrink-0", style)} aria-hidden /></div><div className={cn("mt-2 text-2xl font-semibold tabular-nums", style)}>{value}</div></div>)}
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <section className="rounded-xl border border-zinc-200 bg-white p-4" aria-labelledby="rr4-completion-title">
          <h2 id="rr4-completion-title" className="flex items-center gap-2 text-sm font-semibold text-zinc-800"><Clock3 className="size-4 text-brand-600" aria-hidden />{text("การบันทึกข้อมูลผู้พัก", "Guest recording deadline")}</h2>
          <p className="mt-2 text-sm leading-relaxed text-zinc-600">{text("บันทึก ร.ร.3 ทันทีเมื่อเข้าพัก และบันทึกลง ร.ร.4 ให้เสร็จภายใน 24 ชั่วโมง ดูเวลาครบกำหนดของแต่ละคนด้านล่าง", "Record RR3 on arrival and complete RR4 within 24 hours. Each guest's completion deadline appears below.")}</p>
          <p className="mt-2 text-xs font-medium text-zinc-500">{text("คำเตือนนี้แยกจากกำหนดส่งสำเนาให้นายทะเบียน", "This reminder is separate from the registrar submission schedule.")}</p>
        </section>
        <section className="rounded-xl border border-zinc-200 bg-white p-4" aria-labelledby="rr4-schedule-title">
          <div className="flex flex-wrap items-center justify-between gap-2"><h2 id="rr4-schedule-title" className="flex items-center gap-2 text-sm font-semibold text-zinc-800"><ClipboardCheck className="size-4 text-brand-600" aria-hidden />{text("รอบส่งสำเนาให้นายทะเบียน", "Registrar submission schedule")}</h2>{data?.capabilities.can_configure_schedule && props.onSchedule && <Button variant="ghost" onClick={props.onSchedule} disabled={busy || loading}>{text("ตั้งค่ารอบส่ง", "Edit schedule")}</Button>}</div>
          <p className="mt-2 text-sm leading-relaxed text-zinc-600">{data?.schedule.instruction || text("ส่งทะเบียนของแต่ละวันทุกสัปดาห์ หรือระยะที่นายทะเบียนแจ้งเฉพาะโรงแรม", "Send daily registers weekly, or on the property's registrar-specific schedule.")}</p>
          {data?.schedule.due_at && <p className="mt-2 text-xs font-medium text-zinc-600">{text("กำหนดที่บันทึกไว้", "Recorded due date")}: {stamp(data.schedule.due_at, language)}</p>}
          <p className="mt-2 text-xs text-zinc-500">{text("เลือกช่วงตรวจทานได้ตามคำสั่งนายทะเบียน ระบบไม่ล็อกรอบวันส่ง", "Choose the review window for your registrar's instructions; the app does not force a submission day.")}</p>
        </section>
      </div>

      {data && !data.export_gate.allowed && <section className="rounded-xl border border-amber-200 bg-amber-50 p-4" aria-labelledby="rr4-export-gate-title">
        <h2 id="rr4-export-gate-title" className="flex items-center gap-2 text-sm font-semibold text-amber-800"><ShieldCheck className="size-4 shrink-0" aria-hidden />{text("ยังเปิดส่งออก Excel สำหรับยื่นกรมไม่ได้", "Official Excel export is not available yet")}</h2>
        <p className="mt-2 text-sm text-amber-800">{text("ยังตรวจทานและแก้ข้อมูลได้ การส่งออกจะเปิดเมื่อเทมเพลตและตารางรหัสกรมที่ตรงรุ่นผ่านการตรวจยืนยัน", "Review and corrections remain available. Export requires a verified official template and matching codebooks.")}</p>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-amber-800">{data.export_gate.reasons.map((reason, i) => <li key={i}>{reason}</li>)}</ul>
      </section>}

      <Card><CardContent>
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div><h2 className="flex items-center gap-2 text-sm font-semibold text-zinc-800"><Users className="size-4 text-brand-600" aria-hidden />{text("ผู้พักจริงรายคน", "Actual guests")}</h2><p className="mt-1 text-xs text-zinc-500">{text("ไม่ใช้จำนวนที่จองสร้างผู้พัก และไม่นำรายการที่รับแล้วมาส่งซ้ำ", "No guest rows are invented from booking counts. Accepted records are excluded from new batches.")}</p></div>
          <div className="flex flex-wrap gap-2"><Button variant="ghost" onClick={props.onSelectReady} disabled={busy || !canManage || ready.length === 0}>{text("เลือกที่พร้อมทั้งหมด", "Select all ready")}</Button><Button onClick={props.onReview} disabled={busy || selectedRows.length === 0 || !canManage}><ClipboardCheck className="size-4" aria-hidden />{text("ตรวจทาน", "Review")} ({selectedRows.length})</Button></div>
        </div>
        {loading && !data ? <p role="status" className="flex items-center justify-center gap-2 py-10 text-sm text-zinc-500"><Loader2 className="size-4 animate-spin" aria-hidden />{text("กำลังโหลดทะเบียน…", "Loading register…")}</p> : rows.length === 0 ? <div className="rounded-lg border border-dashed border-zinc-200 px-4 py-10 text-center"><Users className="mx-auto mb-3 size-7 text-zinc-300" aria-hidden /><p className="text-sm font-medium text-zinc-600">{text("ยังไม่มีผู้พักในช่วงที่เลือก", "No registered guests in this date range")}</p><p className="mt-1 text-xs text-zinc-500">{text("ดึงข้อมูลจากการเข้าพักจริงได้ด้วยเลขการจองด้านล่าง", "Use a reservation below to register its actual checked-in guests.")}</p></div> : <div className="space-y-3">
          {rows.map((row) => <article key={row.name} className={cn("rounded-xl border p-4", row.errors.length && row.state !== "accepted" ? "border-amber-200" : "border-zinc-200")} aria-label={row.full_name}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex min-w-0 flex-1 items-start gap-3"><input type="checkbox" className="mt-1 size-4 shrink-0 accent-brand-600" checked={selected.has(row.name) && readyForReview(row)} onChange={(event) => props.onSelect(row.name, event.target.checked)} disabled={!canManage || busy || !readyForReview(row)} aria-label={`${text("เลือกผู้พัก", "Select guest")} ${row.full_name}`} /><div className="min-w-0"><h3 className="break-words text-sm font-semibold text-zinc-900">{row.full_name || text("ยังไม่ระบุชื่อ", "Name missing")}</h3><p className="mt-1 break-words text-xs text-zinc-500">{text("ห้อง", "Room")} {row.room || "—"} · {text("เข้าพัก", "Arrived")} {stamp(row.check_in, language)}</p></div></div>
              <Status state={row.state} language={language} />
            </div>
            <div className="mt-3 grid gap-3 sm:grid-cols-[1fr_auto] sm:items-end">
              <div><p className="break-words text-xs text-zinc-500">{row.nationality || text("ยังไม่ระบุสัญชาติ", "Nationality missing")} · {row.identity_number || text("ยังไม่มีข้อมูลเอกสาร", "Identity document missing")}</p>{row.state !== "accepted" && <p className={cn("mt-1 text-xs", row.completion_overdue ? "font-medium text-rose-700" : "text-zinc-500")}>{text("บันทึกให้ครบภายใน", "Complete by")}: {stamp(row.completion_due_at, language)}{row.completion_overdue ? ` · ${text("เกินกำหนดกรอกข้อมูล", "Recording overdue")}` : ""}</p>}
                {row.errors.length > 0 && row.state !== "accepted" && <ul className="mt-2 space-y-1 text-xs text-amber-800">{row.errors.map((issue, i) => <li key={`${issue.field}-${issue.code}-${i}`} className="flex items-start gap-1.5"><AlertCircle className="mt-0.5 size-3 shrink-0" aria-hidden /><span>{registrationIssueText(issue, language)}</span></li>)}</ul>}
              </div>
              <div className="flex flex-wrap gap-2">{row.state === "rejected" && canEdit && <Button variant="outline" disabled={busy} onClick={() => props.onCorrection(row)}>{text("สร้างฉบับแก้ไข", "Create correction")}</Button>}<Button variant="outline" onClick={() => props.onEdit(row)} disabled={busy || !canEdit || row.state !== "draft"}>{text("ตรวจและเติมข้อมูล", "Review guest details")}</Button></div>
            </div>
          </article>)}
        </div>}
        {canEdit && <form className="mt-5 flex flex-wrap items-end gap-2 border-t border-zinc-100 pt-4" onSubmit={(event) => { event.preventDefault(); props.onSync() }}><label className="w-full min-w-0 sm:w-auto sm:flex-1 sm:max-w-sm"><span className="mb-1 block text-xs font-medium text-zinc-600">{text("เลขการจองที่เข้าพักจริงแล้ว", "Checked-in reservation reference")}</span><input className={inputClass} value={props.reservation} onChange={(event) => props.onReservation(event.target.value)} autoComplete="off" /></label><Button type="submit" variant="outline" disabled={busy || !props.reservation.trim()}>{text("ดึงผู้พักจากการเข้าพัก", "Register actual guests")}</Button><p className="w-full text-xs text-zinc-500">{text("ดึงเฉพาะผู้พักที่บันทึกจริง ไม่เปลี่ยนสถานะเช็กอิน", "Uses recorded actual guests without changing check-in status.")}</p></form>}
      </CardContent></Card>

      <Card><CardContent><h2 className="text-sm font-semibold text-zinc-800">{text("รอบที่เตรียมไว้และผลอัปโหลด", "Prepared batches and upload results")}</h2><p className="mt-1 text-xs text-zinc-500">{text("ส่งออกไฟล์ ≠ กรมรับแบบแล้ว ผู้จัดการต้องตรวจหลักฐานและยืนยันผลแยกต่างหาก", "Exporting a file does not confirm DOPA acceptance. A manager records the result after checking evidence.")}</p>
        {(data?.batches ?? []).length === 0 ? <p className="py-6 text-sm text-zinc-400">{text("ยังไม่มีรอบที่เตรียมไว้", "No batches prepared yet")}</p> : <div className="mt-4 space-y-2">{data?.batches.map((batch) => <button key={batch.name} type="button" onClick={() => props.onBatch(batch)} className="flex w-full flex-wrap items-center justify-between gap-3 rounded-lg border border-zinc-200 p-3 text-left transition-colors hover:border-brand-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600"><span className="min-w-0"><span className="block break-all text-sm font-medium text-zinc-800">{batch.name}</span><span className="mt-1 block text-xs text-zinc-500">{batch.rows.length} {text("รายการ", "records")} · {stamp(batch.created_at, language)}</span></span><Status state={batch.status} language={language} /></button>)}</div>}
        {!canManage && data && <p className="mt-3 flex items-start gap-2 text-xs text-zinc-500"><ShieldCheck className="size-4 shrink-0" aria-hidden />{text("เฉพาะผู้จัดการที่มีสิทธิ์โรงแรมนี้จัดรอบส่ง ส่งออก และยืนยันผลได้", "Only an authorized manager of this property can prepare batches, export and record results.")}</p>}
      </CardContent></Card>
    </div>
  )
}

const fields: { name: keyof RegistrationValues; th: string; en: string; wide?: boolean }[] = [
  { name: "full_name", th: "ชื่อและนามสกุลผู้พัก", en: "Guest full name", wide: true },
  { name: "nationality", th: "สัญชาติ", en: "Nationality" },
  { name: "identity_type", th: "ประเภทเอกสาร", en: "Document type" },
  { name: "identity_number", th: "เลขบัตรหรือหนังสือเดินทาง", en: "Identity or passport number", wide: true },
  { name: "current_address", th: "ที่อยู่ปัจจุบัน", en: "Current address", wide: true },
  { name: "current_country", th: "ประเทศที่อยู่ปัจจุบัน", en: "Current country" },
  { name: "occupation", th: "อาชีพ", en: "Occupation" },
  { name: "arrived_from", th: "มาจากที่ใด", en: "Arrived from" },
  { name: "arrived_from_country", th: "ประเทศที่มา", en: "Origin country" },
  { name: "departing_to", th: "จะไปที่ใด", en: "Departing to" },
  { name: "departing_to_country", th: "ประเทศที่จะไป", en: "Destination country" },
]

function GuestEditor({ row, language, busy, onClose, onSave }: {
  row: Registration; language: string; busy: boolean; onClose: () => void;
  onSave: (values: RegistrationValues) => Promise<void>;
}) {
  const text = (th: string, en: string) => language === "th" ? th : en
  const [values, setValues] = useState(() => editableValues(row))
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { heading.current?.focus() }, [])
  const submit = (event: FormEvent) => { event.preventDefault(); void onSave(values) }
  return <section className="rounded-xl border border-brand-100 bg-white p-4 sm:p-6" aria-labelledby="rr4-editor-title">
    <div className="mb-4 flex items-start justify-between gap-3"><div><h2 id="rr4-editor-title" ref={heading} tabIndex={-1} className="text-lg font-semibold text-zinc-900 focus:outline-none">{text("ตรวจและเติมข้อมูลผู้พัก", "Review guest details")}</h2><p className="mt-1 text-xs text-zinc-500">{text("ห้อง", "Room")} {row.room} · {stamp(row.check_in, language)} · {text("ฉบับที่", "Revision")} {row.revision}</p></div><Button variant="ghost" onClick={onClose} disabled={busy} aria-label={text("ปิดข้อมูลผู้พัก", "Close guest details")}><X className="size-4" aria-hidden /></Button></div>
    <p className="mb-4 rounded-lg bg-zinc-50 p-3 text-xs leading-relaxed text-zinc-600">{text("กรอกตามเอกสารและข้อเท็จจริงของผู้พัก ไม่เดารหัสกรมหรือสร้างวันเกิดจากอายุ บันทึกไว้ก่อนแล้วกลับมาเติมข้อมูลที่ขาดได้", "Use the guest's documents and actual details. Do not guess official codes or derive a birth date from age. You may save an incomplete draft and return later.")}</p>
    <form onSubmit={submit} autoComplete="off"><fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2"><legend className="sr-only">{text("ข้อมูลทะเบียนผู้พัก", "Guest registration details")}</legend>{fields.map((field) => {
      const issues = row.errors.filter((issue) => issue.field === field.name)
      const id = `rr4-field-${field.name}`
      return <div key={field.name} className={field.wide ? "sm:col-span-2" : ""}><label htmlFor={id} className="mb-1 block text-sm font-medium text-zinc-700">{language === "th" ? field.th : field.en}</label><input id={id} className={inputClass} value={values[field.name]} onChange={(event) => setValues((current) => ({ ...current, [field.name]: event.target.value }))} aria-invalid={issues.length > 0 || undefined} aria-describedby={issues.length ? `${id}-issues` : undefined} spellCheck={false} />{issues.length > 0 && <p id={`${id}-issues`} className="mt-1 text-xs text-amber-800">{issues.map((issue) => registrationIssueText(issue, language)).join(" · ")}</p>}</div>
    })}</fieldset><div className="mt-5 flex flex-wrap justify-end gap-2 border-t border-zinc-100 pt-4"><Button type="button" variant="outline" onClick={onClose} disabled={busy}>{text("ยกเลิก", "Cancel")}</Button><Button type="submit" disabled={busy}>{busy && <Loader2 className="size-4 animate-spin" aria-hidden />}{text("บันทึกฉบับร่าง", "Save draft")}</Button></div></form>
  </section>
}

function BatchPanel({ batch, register, language, busy, onClose, onExport, onResult }: {
  batch: RR4Batch; register: RR4RegisterData; language: string; busy: boolean;
  onClose: () => void; onExport: () => void; onResult: (outcomes: RowOutcome[]) => Promise<void>;
}) {
  const text = (th: string, en: string) => language === "th" ? th : en
  const heading = useRef<HTMLHeadingElement>(null)
  const [reviewed, setReviewed] = useState(false)
  const [evidence, setEvidence] = useState(false)
  const [choices, setChoices] = useState<Record<string, "" | "accepted" | "rejected">>({})
  const [reasons, setReasons] = useState<Record<string, string>>({})
  useEffect(() => { heading.current?.focus() }, [])
  const pending = batch.rows.filter((row) => row.outcome === "pending")
  const canRecord = register.capabilities.can_manage && ["exported", "partial"].includes(batch.status) && pending.length > 0
  const resultReady = canRecord && evidence && pending.every((row) => choices[row.registration] && (choices[row.registration] !== "rejected" || reasons[row.registration]))
  const exportReady = canExport(batch, register) && reviewed
  const sendResult = (event: FormEvent) => {
    event.preventDefault()
    if (!resultReady) return
    void onResult(pending.map((row) => ({
      registration: row.registration,
      outcome: choices[row.registration] as "accepted" | "rejected",
      reason_code: choices[row.registration] === "rejected" ? reasons[row.registration] : "",
    })))
  }
  return <section className="rounded-xl border border-brand-100 bg-white p-4 sm:p-6" aria-labelledby="rr4-batch-title">
    <div className="flex flex-wrap items-start justify-between gap-3"><div><h2 id="rr4-batch-title" tabIndex={-1} ref={heading} className="text-lg font-semibold text-zinc-900 focus:outline-none">{text("ตรวจทานรอบส่ง", "Review batch")}</h2><p className="mt-1 break-all text-xs text-zinc-500">{batch.name} · {text("ฉบับที่", "Revision")} {batch.revision} · {batch.rows.length} {text("รายการ", "records")}</p></div><div className="flex items-center gap-2"><Status state={batch.status} language={language} /><Button variant="ghost" onClick={onClose} disabled={busy} aria-label={text("ปิดรอบส่ง", "Close batch")}><X className="size-4" aria-hidden /></Button></div></div>
    <p className="mt-4 text-sm leading-relaxed text-zinc-600">{text("ตรวจชื่อ ห้อง เวลาเข้าพัก และข้อมูลให้ตรงกับหลักฐานก่อนส่งออก รายการที่ผู้จัดการยืนยันว่ารับแล้วจะไม่ถูกรวมรอบใหม่", "Check names, rooms, arrival times and guest details against the evidence before export. Manager-confirmed accepted records are excluded from new batches.")}</p>
    <form onSubmit={sendResult}>
      <div className="mt-4 space-y-3">{batch.rows.map((row) => <div key={row.registration} className="rounded-lg border border-zinc-200 p-3"><div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><p className="break-words text-sm font-medium text-zinc-800">{row.full_name}</p><p className="mt-1 text-xs text-zinc-500">{text("ห้อง", "Room")} {row.room} · {stamp(row.check_in, language)}</p></div>{row.outcome !== "pending" && <Badge tone={row.outcome === "accepted" ? "green" : "rose"}>{row.outcome === "accepted" ? text("ยืนยันรับแล้ว", "Accepted") : text("ไม่รับ", "Rejected")}</Badge>}</div>{canRecord && row.outcome === "pending" && <div className="mt-3 grid gap-3 sm:grid-cols-2"><label><span id={`rr4-outcome-label-${row.registration}`} className="mb-1 block text-xs font-medium text-zinc-600">{text("ผลของ", "Result for")} {row.full_name}</span><select aria-labelledby={`rr4-outcome-label-${row.registration}`} className={inputClass} value={choices[row.registration] || ""} onChange={(event) => setChoices((old) => ({ ...old, [row.registration]: event.target.value as "" | "accepted" | "rejected" }))} disabled={busy}><option value="">{text("เลือกผลจากหลักฐาน", "Choose verified result")}</option><option value="accepted">{text("รับแล้ว", "Accepted")}</option><option value="rejected">{text("ไม่รับ ต้องแก้ไข", "Rejected, needs correction")}</option></select></label>{choices[row.registration] === "rejected" && <label><span id={`rr4-reason-label-${row.registration}`} className="mb-1 block text-xs font-medium text-zinc-600">{text("เหตุผลที่ไม่รับ", "Rejection reason")}</span><select aria-labelledby={`rr4-reason-label-${row.registration}`} className={inputClass} value={reasons[row.registration] || ""} onChange={(event) => setReasons((old) => ({ ...old, [row.registration]: event.target.value }))} disabled={busy}><option value="">{text("เลือกเหตุผล", "Choose a reason")}</option><option value="missing_data">{text("ข้อมูลไม่ครบ", "Missing information")}</option><option value="invalid_data">{text("ข้อมูลไม่ถูกต้อง", "Invalid information")}</option><option value="duplicate">{text("รายการซ้ำ", "Duplicate")}</option><option value="other">{text("เหตุผลอื่นตามหลักฐาน", "Other evidence-based reason")}</option></select></label>}</div>}{row.reason_code && <p className="mt-2 text-xs text-rose-700">{text("รหัสเหตุผล", "Reason code")}: {row.reason_code}</p>}</div>)}</div>
      {batch.status === "draft" && <div className="mt-4 space-y-3 rounded-lg bg-zinc-50 p-4"><label className="flex items-start gap-2 text-sm text-zinc-700"><input type="checkbox" className="mt-1 size-4 shrink-0 accent-brand-600" checked={reviewed} onChange={(event) => setReviewed(event.target.checked)} disabled={busy || !register.capabilities.can_manage} /><span>{text("ฉันตรวจทานข้อมูลในรอบนี้แล้ว และจะนำไฟล์ไปอัปโหลดบนพอร์ทัลด้วยตนเอง", "I reviewed this batch and will upload the file to the portal myself.")}</span></label><Button type="button" onClick={onExport} disabled={busy || !exportReady} aria-describedby={!register.export_gate.allowed ? "rr4-batch-export-block" : undefined}><Download className="size-4" aria-hidden />{text("ส่งออก Excel สำหรับยื่นกรม", "Export official Excel")}</Button>{!register.export_gate.allowed && <p id="rr4-batch-export-block" className="text-xs leading-relaxed text-amber-800">{text("ยังส่งออกไม่ได้: ต้องยืนยันไฟล์เทมเพลตและตารางรหัสกรมที่ตรงรุ่นก่อน", "Export is blocked until the official template and matching codebooks are verified.")}</p>}</div>}
      {canRecord && <div className="mt-4 space-y-3 rounded-lg border border-sky-200 bg-sky-50 p-4"><p className="text-sm font-medium text-sky-800">{text("บันทึกผลหลังอัปโหลดด้วยผู้จัดการ", "Manager confirmation after manual upload")}</p><p className="text-xs leading-relaxed text-sky-800">{text("เลือกผลรายคนตามหลักฐานรับแบบ ระบบไม่ได้รับผลตอบกลับจากกรมโดยอัตโนมัติ ไม่กรอกเลขบัตรหรือข้อมูลส่วนตัวในรหัสเหตุผล", "Choose each result from the acceptance evidence. The app does not receive DOPA responses automatically. Do not put guest identifiers in reason codes.")}</p><label className="flex items-start gap-2 text-sm text-sky-800"><input type="checkbox" className="mt-1 size-4 shrink-0 accent-brand-600" checked={evidence} onChange={(event) => setEvidence(event.target.checked)} disabled={busy} /><span>{text("ฉันตรวจหลักฐานรับแบบและผลของทุกรายการแล้ว", "I checked the acceptance evidence and every record's result.")}</span></label><Button type="submit" disabled={busy || !resultReady}><ShieldCheck className="size-4" aria-hidden />{text("ยืนยันผลตามหลักฐาน", "Confirm recorded results")}</Button></div>}
    </form>
  </section>
}


function ScheduleEditor({ schedule, language, busy, onClose, onSave }: {
  schedule: RR4RegisterData["schedule"]; language: string; busy: boolean;
  onClose: () => void;
  onSave: (mode: "weekly" | "registrar", instruction: string, due: string | null) => Promise<void>;
}) {
  const text = (th: string, en: string) => language === "th" ? th : en
  const [mode, setMode] = useState(schedule.mode)
  const [instruction, setInstruction] = useState(schedule.instruction)
  const [due, setDue] = useState(schedule.due_at?.replace(" ", "T").slice(0, 16) || "")
  const title = useRef<HTMLHeadingElement>(null)
  useEffect(() => { title.current?.focus() }, [])
  return <section className="rounded-xl border border-brand-100 bg-white p-4 sm:p-6" aria-labelledby="rr4-schedule-editor-title"><h2 id="rr4-schedule-editor-title" ref={title} tabIndex={-1} className="text-lg font-semibold text-zinc-900 focus:outline-none">{text("ตั้งค่ารอบส่งสำเนา", "Registrar submission schedule")}</h2><p className="mt-2 text-sm text-zinc-500">{text("บันทึกตามข้อกำหนดของนายทะเบียน ไม่เปลี่ยนการเตือนบันทึกข้อมูลภายใน 24 ชั่วโมง", "Record the registrar's instructions. This does not change the separate 24-hour recording reminder.")}</p><form className="mt-4 space-y-4" onSubmit={(event) => { event.preventDefault(); void onSave(mode, instruction.trim(), due ? `${due}:00+07:00` : null) }}><fieldset disabled={busy} className="space-y-4"><legend className="sr-only">{text("ข้อกำหนดรอบส่ง", "Submission instructions")}</legend><label className="block"><span id="rr4-schedule-mode-label" className="mb-1 block text-sm font-medium text-zinc-700">{text("รูปแบบรอบส่ง", "Schedule mode")}</span><select aria-labelledby="rr4-schedule-mode-label" className={inputClass} value={mode} onChange={(event) => setMode(event.target.value as "weekly" | "registrar")}><option value="weekly">{text("ทะเบียนรายวัน ส่งทุกสัปดาห์", "Daily registers, submitted weekly")}</option><option value="registrar">{text("ตามระยะที่นายทะเบียนแจ้งเฉพาะโรงแรม", "Property-specific registrar instructions")}</option></select></label><label className="block"><span id="rr4-schedule-instruction-label" className="mb-1 block text-sm font-medium text-zinc-700">{text("ข้อกำหนดหรือคำสั่งเรื่องรอบส่ง", "Submission instructions")}</span><textarea aria-labelledby="rr4-schedule-instruction-label" className={inputClass} rows={3} value={instruction} onChange={(event) => setInstruction(event.target.value)} required={mode === "registrar"} aria-describedby="rr4-schedule-help" /><span id="rr4-schedule-help" className="mt-1 block text-xs text-zinc-500">{text("ระบุเฉพาะคำสั่งเรื่องรอบส่ง ไม่ใส่ข้อมูลส่วนตัวของผู้พัก", "Include schedule instructions only; do not enter guest personal data.")}</span></label><label className="block sm:max-w-sm"><span className="mb-1 block text-sm font-medium text-zinc-700">{text("กำหนดถัดไป เวลาไทย UTC+07:00 (ไม่บังคับ)", "Next due date, Thai time UTC+07:00 (optional)")}</span><input type="datetime-local" className={inputClass} value={due} onChange={(event) => setDue(event.target.value)} /></label></fieldset><div className="flex flex-wrap justify-end gap-2"><Button type="button" variant="outline" onClick={onClose} disabled={busy}>{text("ยกเลิก", "Cancel")}</Button><Button type="submit" disabled={busy || (mode === "registrar" && !instruction.trim())}>{text("บันทึกรอบส่ง", "Save schedule")}</Button></div></form></section>
}

export default function RR4Register({ api = rr4Api }: { api?: RR4Api }) {
  const language = useUILanguage()
  const text = (th: string, en: string) => language === "th" ? th : en
  const property = getCurrentProperty()
  const today = localToday()
  const [start, setStart] = useState(today)
  const [end, setEnd] = useState(today)
  const [range, setRange] = useState({ start: today, end: today })
  const [reload, setReload] = useState(0)
  const [data, setData] = useState<RR4RegisterData | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<string>>(() => new Set())
  const [editor, setEditor] = useState<Registration | null>(null)
  const [batch, setBatch] = useState<RR4Batch | null>(null)
  const [reservation, setReservation] = useState("")
  const [scheduleOpen, setScheduleOpen] = useState(false)
  const returnFocus = useRef<HTMLElement | null>(null)
  const editorRef = useRef<HTMLElement>(null)
  const batchRef = useRef<HTMLElement>(null)
  const scope = `${property}\n${range.start}\n${range.end}`
  const scopeRef = useRef(scope)
  scopeRef.current = scope
  const refresh = useCallback(() => {
    setLoading(true)
    setReload((value) => value + 1)
  }, [])
  const rememberFocus = () => { returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null }
  const closePanels = () => {
    setEditor(null); setBatch(null); setScheduleOpen(false)
    requestAnimationFrame(() => {
      const target = returnFocus.current
      if (target?.isConnected && !(target instanceof HTMLButtonElement && target.disabled)) target.focus()
      else document.getElementById("rr4-register-title")?.focus()
    })
  }

  useEffect(() => {
    let current = true
    setLoading(true); setBusy(false); setData(null); setError(null); setSelected(new Set()); setEditor(null); setBatch(null); setScheduleOpen(false)
    api.register(property, range.start, range.end).then((result) => {
      if (current) setData(result)
    }).catch((issue) => { if (current) setError(serverError(issue)) }).finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  }, [api, property, range.start, range.end, reload])

  async function action(work: () => Promise<void>) {
    if (busy || loading) return
    const requestedScope = scope
    setBusy(true); setError(null); setMessage(null)
    try { await work() } catch (issue) { if (scopeRef.current === requestedScope) setError(serverError(issue)) }
    finally { if (scopeRef.current === requestedScope) setBusy(false) }
  }
  const choose = (name: string, checked: boolean) => setSelected((old) => {
    const next = new Set(old); if (checked) next.add(name); else next.delete(name); return next
  })
  const edit = (row: Registration) => { rememberFocus(); void action(async () => {
    const requestedScope = scope
    const detail = await api.registration(row.name)
    if (scopeRef.current !== requestedScope) return
    setEditor(detail); setBatch(null)
    requestAnimationFrame(() => editorRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }))
  })
  }
  const review = () => { rememberFocus(); void action(async () => {
    if (!data) return
    const requestedScope = scope
    const ready = selectedReadyRows(data.rows, selected)
    if (!ready.length) return
    const result = await api.createBatch(property, range.start, range.end, ready)
    if (scopeRef.current !== requestedScope) return
    setBatch(result); setEditor(null); setSelected(new Set())
    setData((old) => old ? { ...old, batches: [result, ...old.batches.filter((item) => item.name !== result.name)] } : old)
    requestAnimationFrame(() => batchRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }))
  })

  }

  return <>
    <RR4RegisterView onSyncRange={() => void action(async () => { if (!validRange(start, end)) return; const result = await api.syncRange(property, start, end); setMessage(text(`ดึงการเข้าพัก ${result.reservations} รายการ เพิ่มผู้พัก ${result.created} คน`, `Read ${result.reservations} stays; added ${result.created} guests`)); setRange({ start, end }); refresh() })} onSchedule={() => { rememberFocus(); setScheduleOpen(true); setEditor(null); setBatch(null) }} data={data} language={language} loading={loading} busy={busy} error={error} message={message} start={start} end={end} onStart={setStart} onEnd={setEnd} onApply={() => { if (validRange(start, end)) { setMessage(null); setRange({ start, end }) } }} onRefresh={refresh} selected={selected} onSelect={choose} onSelectReady={() => setSelected(new Set(data?.rows.filter(readyForReview).map((row) => row.name)))} onEdit={edit} onReview={review} onCorrection={(row) => void action(async () => { await api.correction(row.name, row.revision); refresh() })} onBatch={(next) => { rememberFocus(); setBatch(next); setEditor(null); requestAnimationFrame(() => batchRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })) }} reservation={reservation} onReservation={setReservation} onSync={() => void action(async () => { await api.sync(reservation.trim()); setReservation(""); refresh() })} />
    {scheduleOpen && data && data.capabilities.can_configure_schedule && typeof data.schedule.revision === "number" && <div className="mt-5"><ScheduleEditor schedule={data.schedule} language={language} busy={busy} onClose={closePanels} onSave={async (mode, instruction, due) => { await action(async () => { await api.saveSchedule(property, data.schedule.revision!, mode, instruction, due); refresh() }) }} /></div>}
    {editor && <section ref={editorRef} className="mt-5 scroll-mt-5"><GuestEditor key={`${editor.name}:${editor.revision}`} row={editor} language={language} busy={busy} onClose={closePanels} onSave={async (values) => { await action(async () => { await api.save(editor.name, editor.revision, values); refresh() }) }} /></section>}
    {batch && data && <section ref={batchRef} className="mt-5 scroll-mt-5"><BatchPanel key={`${batch.name}:${batch.revision}`} batch={batch} register={data} language={language} busy={busy} onClose={closePanels} onExport={() => void action(async () => { await api.exportBatch(batch.name, batch.revision); refresh() })} onResult={async (outcomes) => { await action(async () => { await api.recordResult(batch.name, batch.revision, outcomes, true); refresh() }) }} /></section>}
  </>
}
