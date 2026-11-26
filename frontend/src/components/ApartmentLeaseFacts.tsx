import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { call, serverError } from "../lib/api"
import { useT } from "../lib/i18n"
import { apartmentDepositEvents, isApartmentDate } from "../lib/apartment"
import { Button } from "./ui/button"

interface Props {
  lease: string
  canManage: boolean
  currency: string
  currencySymbol: string
  leaseStatus?: string
  revision?: number
}

type DepositType = "Receipt" | "Withheld" | "Applied" | "RefundConfirmed"
const depositLabels: Record<DepositType, string> = {
  Receipt: "Money received", Withheld: "Withheld deduction",
  Applied: "Applied to charges", RefundConfirmed: "Actual refund confirmed",
}
interface DepositEvent {
  name: string
  event_type: DepositType
  amount: string
  reference: string
  reason: string
  evidence?: string
  recorded_by: string
  recorded_at: string
}
interface DepositPosition {
  lease: string
  property: string
  received: string
  withheld: string
  applied: string
  refunded: string
  held: string
  can_manage: boolean
  can_approve_finance?: boolean
  allowed_event_types?: unknown
  nonposting: true
  events: DepositEvent[]
}
type ReadingKind = "initial" | "period" | "final"
interface Reading {
  name: string
  lease: string
  property: string
  room: string
  room_number: string
  reading_date: string
  kind: ReadingKind
  water: string
  electricity: string
  water_delta: string | null
  electricity_delta: string | null
  previous_reading: string | null
  reference?: string
  recorded_by: string
  recorded_at: string
}
interface MeterSegment {
  room: string
  room_number: string
  segment_start: string
  segment_end: string
  reading_date: string
  kind: ReadingKind
  water: string
  electricity: string
  water_delta: string | null
  electricity_delta: string | null
}
interface MeterPosition { readings: Reading[]; latest_deltas: MeterSegment[] }

const field = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50"
const positiveMoney = (value: string) => /^\d+(\.\d{1,2})?$/.test(value) && Number.isFinite(Number(value)) && Number(value) > 0
const meterNumber = (value: string) => /^\d+(\.\d{1,3})?$/.test(value) && Number.isFinite(Number(value))
const today = () => {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`
}

/** Changing leases remounts all forms so private facts and retry keys never cross leases. */
export default function ApartmentLeaseFacts(props: Props) {
  return <FactsBody key={props.lease} {...props} />
}

function FactsBody({ lease, canManage, currency, currencySymbol, leaseStatus, revision = 0 }: Props) {
  return <div className="mt-5 grid gap-5 xl:grid-cols-2">
    <DepositFacts lease={lease} canManage={canManage} currency={currency} currencySymbol={currencySymbol} leaseStatus={leaseStatus} revision={revision} />
    <MeterFacts lease={lease} canManage={canManage} revision={revision} />
  </div>
}

function DepositFacts({ lease, canManage, currency, currencySymbol, leaseStatus, revision = 0 }: Props) {
  const { t } = useT()
  const [position, setPosition] = useState<DepositPosition | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [type, setType] = useState<DepositType | "">("")
  const [amount, setAmount] = useState("")
  const [reference, setReference] = useState("")
  const [reason, setReason] = useState("")
  const [evidence, setEvidence] = useState("")
  const [confirmed, setConfirmed] = useState(false)
  const [needsReload, setNeedsReload] = useState(false)
  const allowedEvents = apartmentDepositEvents(position, leaseStatus)
  const allowedKey = allowedEvents.join("|")
  useEffect(() => { if (!allowedEvents.includes(type as DepositType)) { setType(allowedEvents[0] || ""); setConfirmed(false) } }, [allowedKey, type])
  const mounted = useRef(true)
  const lock = useRef(false)
  const attempt = useRef<{ payload: string; key: string } | null>(null)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const load = useCallback(async () => {
    setLoading(true)
    try {
      const result = await call<DepositPosition>("kamra.apartment_deposit.deposit_position", { lease })
      if (!mounted.current) return
      if (result.lease !== lease) throw new Error("The lease changed. Reload its deposit details.")
      setPosition(result); setNeedsReload(false); setError("")
    } catch (e) { if (mounted.current) setError(serverError(e)) }
    finally { if (mounted.current) setLoading(false) }
  }, [lease])
  useEffect(() => { void load() }, [load, revision])
  const manage = canManage && position?.can_manage === true && allowedEvents.length > 0
  const money = (value: string) => {
    const [whole, fraction = "00"] = value.split(".")
    return `${currencySymbol || currency} ${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${fraction.padEnd(2, "0")}`
  }
  const valid = positiveMoney(amount) && !!reference.trim() && !!reason.trim() && confirmed && allowedEvents.includes(type as DepositType)
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!manage || !valid || busy || loading || needsReload || lock.current) return
    lock.current = true
    const payload = { lease, event_type: type, amount, reference: reference.trim(), reason: reason.trim(), ...(evidence.trim() ? { evidence: evidence.trim() } : {}) }
    const serialized = JSON.stringify(payload)
    if (attempt.current?.payload !== serialized) attempt.current = { payload: serialized, key: crypto.randomUUID() }
    setBusy(true); setError(""); setNotice("")
    try {
      const result = await call<DepositPosition>("kamra.apartment_deposit.record_deposit_event", { ...payload, idempotency_key: attempt.current.key })
      if (!mounted.current) return
      if (result.lease !== lease) throw new Error("The lease changed. Reload its deposit details.")
      setPosition(result); setAmount(""); setReference(""); setReason(""); setEvidence(""); setConfirmed(false); attempt.current = null
      setNotice(t("Deposit fact recorded. Check the updated balance and history below."))
    } catch (e) {
      if (mounted.current) { setError(serverError(e)); setNeedsReload(true); setConfirmed(false) }
    } finally { lock.current = false; if (mounted.current) setBusy(false) }
  }
  const inputDisabled = busy || loading || needsReload
  return <section aria-label={t("Deposit facts")} className="min-w-0 space-y-4 rounded-xl border border-zinc-200 bg-white p-4">
    <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">{t("Deposit facts")}</h3><Button variant="outline" disabled={busy || loading} onClick={() => void load()}>{t("Refresh deposit")}</Button></div>
    <p className="text-sm text-zinc-500">{t("Record money already received or refunded and documented deductions. These records do not move money or post accounting entries.")}</p>
    {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
    {notice && <p role="status" className="text-sm text-emerald-800">{notice}</p>}
    {loading && <p role="status" className="text-sm text-zinc-500">{t("Loading deposit facts…")}</p>}
    {position && <dl className="grid grid-cols-2 gap-3 rounded-lg bg-zinc-50 p-3 text-sm sm:grid-cols-3">{[
      ["Received", position.received], ["Withheld", position.withheld], ["Applied", position.applied], ["Refunded", position.refunded], ["Held", position.held],
    ].map(([label, value]) => <div key={label}><dt className="text-xs text-zinc-500">{t(label)}</dt><dd className="mt-1 font-medium">{money(value)}</dd></div>)}</dl>}
    {manage && <details className="rounded-lg border border-zinc-200 p-3"><summary className="cursor-pointer text-sm font-medium">{t("Record a deposit fact")}</summary><form onSubmit={submit} className="mt-3 space-y-3">
      <label className="block space-y-1 text-sm"><span>{t("Deposit event")}</span><select aria-label={t("Deposit event")} className={field} value={type} disabled={inputDisabled} onChange={(e) => { setType(e.target.value as DepositType); setConfirmed(false) }}>{allowedEvents.map((event) => <option key={event} value={event}>{t(depositLabels[event])}</option>)}</select></label>
      <div className="grid gap-3 sm:grid-cols-2"><label className="space-y-1 text-sm"><span>{t("Deposit amount")} {currency}</span><input className={field} inputMode="decimal" required value={amount} disabled={inputDisabled} onChange={(e) => { setAmount(e.target.value); setConfirmed(false) }} /></label><label className="space-y-1 text-sm"><span>{t("Transaction or document reference")}</span><input className={field} required maxLength={140} value={reference} disabled={inputDisabled} onChange={(e) => { setReference(e.target.value); setConfirmed(false) }} /></label></div>
      <label className="block space-y-1 text-sm"><span>{t("Deposit reason")}</span><textarea className={field} required maxLength={500} value={reason} disabled={inputDisabled} onChange={(e) => { setReason(e.target.value); setConfirmed(false) }} /></label>
      <label className="block space-y-1 text-sm"><span>{t("Evidence reference (optional)")}</span><input className={field} maxLength={500} value={evidence} disabled={inputDisabled} onChange={(e) => { setEvidence(e.target.value); setConfirmed(false) }} /></label>
      <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={confirmed} disabled={inputDisabled} onChange={(e) => setConfirmed(e.target.checked)} />{type === "Receipt" || type === "RefundConfirmed" ? t("I checked the actual transaction and its reference before recording this fact.") : t("I checked the deduction, its reason and supporting reference.")}</label>
      {needsReload && <p role="status" className="text-sm text-amber-800">{t("The result could not be confirmed. Refresh deposit facts before retrying. Your entry and retry reference are kept.")}</p>}
      <Button type="submit" disabled={inputDisabled || !valid}>{t("Record deposit fact")}</Button>
    </form></details>}
    {position && position.can_approve_finance !== true && <p className="text-xs text-zinc-500">{t("Withholding, applying or confirming a refund of the deposit requires Finance or Hotel Admin approval.")}</p>}
    {position && <div className="space-y-2"><h4 className="text-sm font-medium">{t("Deposit history")}</h4>{!position.events.length ? <p className="text-sm text-zinc-500">{t("No deposit facts recorded.")}</p> : <ul className="max-h-72 space-y-2 overflow-auto">{position.events.map((event) => <li key={event.name} className="rounded-lg border border-zinc-100 p-3 text-sm"><div className="flex flex-wrap justify-between gap-2 font-medium"><span>{t(depositLabels[event.event_type])}</span><span>{money(event.amount)}</span></div><p className="mt-1 break-words text-zinc-600">{event.reason}</p><p className="mt-1 break-words text-xs text-zinc-500">{t("Reference")}: {event.reference}</p>{event.evidence && <p className="mt-1 break-words text-xs text-zinc-500">{t("Evidence")}: {event.evidence}</p>}<p className="mt-1 text-xs text-zinc-400">{event.recorded_at} · {event.recorded_by}</p></li>)}</ul>}</div>}
  </section>
}

function MeterFacts({ lease, canManage, revision = 0 }: Pick<Props, "lease" | "canManage" | "revision">) {
  const { t } = useT()
  const [position, setPosition] = useState<MeterPosition | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [kind, setKind] = useState<ReadingKind>("initial")
  const [date, setDate] = useState(today)
  const [water, setWater] = useState("")
  const [electricity, setElectricity] = useState("")
  const [reference, setReference] = useState("")
  const [confirmed, setConfirmed] = useState(false)
  const [needsReload, setNeedsReload] = useState(false)
  const mounted = useRef(true)
  const lock = useRef(false)
  const attempt = useRef<{ payload: string; key: string } | null>(null)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const load = useCallback(async () => {
    setLoading(true)
    try {
      const result = await call<MeterPosition>("kamra.apartment_meters.list_readings", { lease })
      if (mounted.current) { setPosition(result); setNeedsReload(false); setError("") }
    } catch (e) { if (mounted.current) setError(serverError(e)) }
    finally { if (mounted.current) setLoading(false) }
  }, [lease])
  useEffect(() => { void load() }, [load, revision])
  const valid = isApartmentDate(date) && date <= today() && meterNumber(water) && meterNumber(electricity) && confirmed
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!canManage || !valid || busy || loading || needsReload || lock.current) return
    lock.current = true
    const payload = { lease, reading_date: date, water, electricity, kind, ...(reference.trim() ? { reference: reference.trim() } : {}) }
    const serialized = JSON.stringify(payload)
    if (attempt.current?.payload !== serialized) attempt.current = { payload: serialized, key: crypto.randomUUID() }
    setBusy(true); setError(""); setNotice("")
    try {
      const result = await call<MeterPosition>("kamra.apartment_meters.record_reading", { ...payload, idempotency_key: attempt.current.key })
      if (!mounted.current) return
      setPosition(result); setWater(""); setElectricity(""); setReference(""); setConfirmed(false); attempt.current = null
      setNotice(t("Meter reading recorded. Usage is shown only where a baseline exists for the same room segment."))
    } catch (e) { if (mounted.current) { setError(serverError(e)); setNeedsReload(true); setConfirmed(false) } }
    finally { lock.current = false; if (mounted.current) setBusy(false) }
  }
  const inputDisabled = busy || loading || needsReload
  const delta = (value: string | null) => value === null ? t("No baseline") : value
  return <section aria-label={t("Meter readings")} className="min-w-0 space-y-4 rounded-xl border border-zinc-200 bg-white p-4">
    <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">{t("Meter readings")}</h3><Button variant="outline" disabled={busy || loading} onClick={() => void load()}>{t("Refresh meters")}</Button></div>
    <p className="text-sm text-zinc-500">{t("Record raw water and electricity readings. Usage does not calculate a tariff or issue a bill. On a room move, record the old room's final reading and the new room's initial reading at the move date.")}</p>
    {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
    {notice && <p role="status" className="text-sm text-emerald-800">{notice}</p>}
    {loading && <p role="status" className="text-sm text-zinc-500">{t("Loading meter readings…")}</p>}
    {!!position?.latest_deltas.length && <div className="space-y-2">{position.latest_deltas.map((segment) => <div key={`${segment.room}:${segment.segment_start}`} className="rounded-lg bg-zinc-50 p-3 text-sm"><p className="font-medium">{t("Room")} {segment.room_number} · {segment.segment_start} → {segment.segment_end}</p><dl className="mt-2 grid grid-cols-2 gap-3"><div><dt className="text-xs text-zinc-500">{t("Water usage")}</dt><dd>{delta(segment.water_delta)}</dd></div><div><dt className="text-xs text-zinc-500">{t("Electricity usage")}</dt><dd>{delta(segment.electricity_delta)}</dd></div></dl></div>)}</div>}
    {canManage && <details className="rounded-lg border border-zinc-200 p-3"><summary className="cursor-pointer text-sm font-medium">{t("Add meter reading")}</summary><form onSubmit={submit} className="mt-3 space-y-3">
      <div className="grid gap-3 sm:grid-cols-2"><label className="space-y-1 text-sm"><span>{t("Reading kind")}</span><select className={field} value={kind} disabled={inputDisabled} onChange={(e) => { setKind(e.target.value as ReadingKind); setConfirmed(false) }}><option value="initial">{t("Initial reading")}</option><option value="period">{t("Period reading")}</option><option value="final">{t("Final reading")}</option></select></label><label className="space-y-1 text-sm"><span>{t("Reading date")}</span><input type="date" className={field} required max={today()} value={date} disabled={inputDisabled} onChange={(e) => { setDate(e.target.value); setConfirmed(false) }} /></label></div>
      <p className="text-xs text-zinc-500">{t("Initial and final readings use the room segment's start and end dates. Period readings use an occupied date.")}</p>
      <div className="grid gap-3 sm:grid-cols-2"><label className="space-y-1 text-sm"><span>{t("Water meter")}</span><input className={field} inputMode="decimal" required value={water} disabled={inputDisabled} onChange={(e) => { setWater(e.target.value); setConfirmed(false) }} /></label><label className="space-y-1 text-sm"><span>{t("Electricity meter")}</span><input className={field} inputMode="decimal" required value={electricity} disabled={inputDisabled} onChange={(e) => { setElectricity(e.target.value); setConfirmed(false) }} /></label></div>
      <label className="block space-y-1 text-sm"><span>{t("Reading reference (optional)")}</span><input className={field} maxLength={140} value={reference} disabled={inputDisabled} onChange={(e) => { setReference(e.target.value); setConfirmed(false) }} /></label>
      <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={confirmed} disabled={inputDisabled} onChange={(e) => setConfirmed(e.target.checked)} />{t("I checked these readings and the date against the room's meters.")}</label>
      {needsReload && <p role="status" className="text-sm text-amber-800">{t("The result could not be confirmed. Refresh meter readings before retrying. Your entry and retry reference are kept.")}</p>}
      <Button type="submit" disabled={inputDisabled || !valid}>{t("Record meter reading")}</Button>
    </form></details>}
    {position && <div className="space-y-2"><h4 className="text-sm font-medium">{t("Reading history")}</h4>{!position.readings.length ? <p className="text-sm text-zinc-500">{t("No meter readings recorded.")}</p> : <div className="max-h-72 overflow-auto"><table className="w-full text-left text-xs"><thead className="sticky top-0 bg-zinc-50 text-zinc-500"><tr>{["Room", "Date", "Kind", "Water", "Electricity", "Reference"].map((label) => <th key={label} className="px-2 py-2 font-medium">{t(label)}</th>)}</tr></thead><tbody>{position.readings.map((reading) => <tr key={reading.name} className="border-b border-zinc-100"><td className="px-2 py-2">{reading.room_number}</td><td className="whitespace-nowrap px-2 py-2">{reading.reading_date}</td><td className="px-2 py-2">{t(reading.kind)}</td><td className="px-2 py-2">{reading.water}</td><td className="px-2 py-2">{reading.electricity}</td><td className="max-w-40 break-words px-2 py-2">{reading.reference || "—"}</td></tr>)}</tbody></table></div>}</div>}
  </section>
}
