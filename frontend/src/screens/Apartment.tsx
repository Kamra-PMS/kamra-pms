import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { useSearchParams } from "react-router-dom"
import { Building2, Plus, RefreshCw } from "lucide-react"
import { Button } from "../components/ui/button"
import ApartmentLeaseFacts from "../components/ApartmentLeaseFacts"
import ApartmentWorkOrders from "../components/ApartmentWorkOrders"
import ApartmentImport from "../components/ApartmentImport"
import ApartmentBilling from "../components/ApartmentBilling"
import { ApartmentMoveOut } from "../components/ApartmentMoveOut"
import { call, getCurrentProperty, serverError } from "../lib/api"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import {
  APARTMENT_BILLING_INTERVALS, APARTMENT_MANAGE_ROLES, APARTMENT_READ_ROLES,
  apartmentCreateParams, apartmentDraftIssue, apartmentDraftKey, apartmentPreviewParams,
  apartmentTermEnd, apartmentInclusiveEnd, apartmentExclusiveEnd, apartmentAmount, apartmentPendingUnits, isApartmentDate,
  type ApartmentDraft, type ApartmentLease, type ApartmentLeaseDetail,
  type ApartmentOptions, type ApartmentPeriod, type ApartmentSchedule, type ApartmentOccupancySegment,
} from "../lib/apartment"

const field = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50"
const panel = "rounded-xl border border-zinc-200 bg-white p-4 sm:p-5"
type LeaseAction = "renew" | "move" | "close" | "handover"
const ACTION_TITLES: Record<LeaseAction, string> = { renew: "Renew lease", move: "Move room", close: "Close lease", handover: "Confirm handover ready" }
const ACTION_DATES: Record<LeaseAction, string> = { renew: "New contract end (exclusive)", move: "Move date", close: "Close date (exclusive)", handover: "Room ready date (exclusive)" }

function today() {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`
}

export default function Apartment() {
  const { t } = useT()
  const { allowed, roles } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()
  const prefillApplied = useRef(false)
  const property = getCurrentProperty()
  const canRead = allowed("Apartment Lease", "read", APARTMENT_READ_ROLES)
  const canWrite = allowed("Apartment Lease", "write", APARTMENT_MANAGE_ROLES)
  const canReadWork = allowed("Apartment Work Order", "read", ["Front Desk", "Finance", "Hotel Admin", "System Manager", "Administrator"])
  const [options, setOptions] = useState<ApartmentOptions | null>(null)
  const [leases, setLeases] = useState<ApartmentLease[]>([])
  const [detail, setDetail] = useState<ApartmentLeaseDetail | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [revision, setRevision] = useState(0)
  const [creating, setCreating] = useState(false)
  const [room, setRoom] = useState("")
  const [tenant, setTenant] = useState("")
  const [start, setStart] = useState(today)
  const [end, setEnd] = useState("")
  const [term, setTerm] = useState("1")
  const [customMonths, setCustomMonths] = useState("18")
  const [cadence, setCadence] = useState(1)
  const [rent, setRent] = useState("")
  const [preview, setPreview] = useState<{ key: string; data: ApartmentSchedule } | null>(null)
  const [createNeedsReload, setCreateNeedsReload] = useState(false)
  const [action, setAction] = useState<LeaseAction | null>(null)
  const [actionDate, setActionDate] = useState("")
  const [actionReason, setActionReason] = useState("")
  const [actionRoom, setActionRoom] = useState("")
  const [actionChecked, setActionChecked] = useState(false)
  const [actionNeedsReload, setActionNeedsReload] = useState(false)
  const [unitHandover, setUnitHandover] = useState<ApartmentOccupancySegment | null>(null)
  const [unitReadyDate, setUnitReadyDate] = useState("")
  const [unitReadyReason, setUnitReadyReason] = useState("")
  const [unitReadyChecked, setUnitReadyChecked] = useState(false)
  const [unitNeedsReload, setUnitNeedsReload] = useState(false)
  const mounted = useRef(true)
  const operation = useRef(0)
  const submitLock = useRef(false)
  const createKey = useRef<{ draft: string; key: string } | null>(null)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; operation.current++ } }, [])

  useEffect(() => {
    if (!canRead) return
    let live = true
    setLoading(true)
    Promise.all([
      call<ApartmentOptions>("kamra.apartment.options", { property }),
      call<ApartmentLease[]>("kamra.apartment.list_leases", { property }),
    ]).then(([nextOptions, rows]) => {
      if (!live) return
      setOptions(nextOptions); setLeases(rows); setCreateNeedsReload(false)
    }).catch((e) => { if (live) setError(serverError(e)) })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [property, canRead, revision])

  const manage = canWrite && options?.can_manage === true

  useEffect(() => {
    if (prefillApplied.current || !options) return
    if (searchParams.get("create") !== "1") return
    prefillApplied.current = true
    const reqRoom = (searchParams.get("room") || "").trim()
    const reqStart = (searchParams.get("start") || "").trim()
    if (!manage) {
      setError(t("You do not have permission to create a monthly lease at this property."))
      return
    }
    setCreating(true)
    if (reqStart && isApartmentDate(reqStart)) {
      setStart(reqStart)
    }
    if (reqRoom && options.rooms.some((r) => r.name === reqRoom)) {
      setRoom(reqRoom)
    }
    const next = new URLSearchParams(searchParams)
    next.delete("create")
    next.delete("room")
    next.delete("start")
    setSearchParams(next, { replace: true })
  }, [options, manage, searchParams, setSearchParams, t])
  const businessDate = options?.today || today()
  const months = term === "dates" ? undefined : Number(term === "custom" ? customMonths : term)
  const draft: ApartmentDraft = {
    property, room, tenant_name: tenant, start_date: start,
    end_date: months === undefined ? end : "", term_months: months,
    billing_interval_months: cadence, monthly_rent: rent,
  }
  const draftKey = apartmentDraftKey(draft)
  const issue = apartmentDraftIssue(draft)
  const reviewed = preview?.key === draftKey ? preview.data : null
  const dateHint = months === undefined ? end : apartmentTermEnd(start, months)
  const money = (value: string) => `${options?.currency_symbol || options?.currency || ""} ${apartmentAmount(value)}`

  const openDetail = useCallback(async (lease: string) => {
    if (submitLock.current) return
    const request = ++operation.current
    setBusy(true); setError("")
    try {
      const next = await call<ApartmentLeaseDetail>("kamra.apartment.get_lease", { lease })
      if (!mounted.current || request !== operation.current) return
      setDetail(next); setAction(null); setActionReason(""); setActionChecked(false); setActionNeedsReload(false)
      setUnitHandover(null); setUnitReadyReason(""); setUnitReadyChecked(false); setUnitNeedsReload(false)
    } catch (e) { if (mounted.current && request === operation.current) setError(serverError(e)) }
    finally { if (mounted.current && request === operation.current) setBusy(false) }
  }, [])

  async function previewSchedule(event: FormEvent) {
    event.preventDefault()
    if (!manage || issue || submitLock.current) return
    submitLock.current = true
    const request = ++operation.current
    setBusy(true); setError(""); setNotice(""); setPreview(null)
    try {
      const data = await call<ApartmentSchedule>("kamra.apartment.preview_schedule", apartmentPreviewParams(draft))
      if (mounted.current && request === operation.current) setPreview({ key: draftKey, data })
    } catch (e) { if (mounted.current && request === operation.current) setError(serverError(e)) }
    finally { submitLock.current = false; if (mounted.current && request === operation.current) setBusy(false) }
  }

  async function createLease() {
    if (!manage || !reviewed || issue || createNeedsReload || submitLock.current) return
    submitLock.current = true
    if (createKey.current?.draft !== draftKey) createKey.current = { draft: draftKey, key: crypto.randomUUID() }
    setBusy(true); setError(""); setNotice("")
    try {
      const saved = await call<ApartmentLeaseDetail>("kamra.apartment.create_lease", apartmentCreateParams(draft, reviewed, createKey.current.key))
      if (!mounted.current) return
      setDetail(saved); setCreating(false); setPreview(null); setAction(null); setActionNeedsReload(false); createKey.current = null
      setRoom(""); setTenant(""); setRent(""); setRevision((v) => v + 1)
      setNotice(t("Lease created. The room stays blocked until handover is confirmed ready."))
    } catch (e) { if (mounted.current) { setError(serverError(e)); setCreateNeedsReload(true) } }
    finally { submitLock.current = false; if (mounted.current) setBusy(false) }
  }

  function beginAction(next: LeaseAction) {
    if (!detail) return
    setUnitHandover(null)
    setAction(next); setActionChecked(false); setActionReason(""); setActionRoom("")
    setActionDate(next === "renew" ? apartmentTermEnd(detail.end_date, 12) : next === "close" ? (detail.end_date > businessDate ? businessDate : detail.end_date) : businessDate)
  }

  async function saveAction(event: FormEvent) {
    event.preventDefault()
    if (!manage || !detail || !action || !actionChecked || !actionReason.trim() || actionNeedsReload || !isApartmentDate(actionDate) || submitLock.current || (action === "move" && !actionRoom)) return
    submitLock.current = true
    setBusy(true); setError(""); setNotice("")
    try {
      const dateField = { renew: "end_date", move: "move_date", close: "close_date", handover: "ready_date" }[action]
      const next = await call<ApartmentLeaseDetail>(`kamra.apartment.${action}_lease`, {
        lease: detail.name, [dateField]: actionDate, reason: actionReason.trim(),
        ...(action === "move" ? { room: actionRoom } : {}),
      })
      if (!mounted.current) return
      setDetail(next); setAction(null); setActionChecked(false); setActionReason(""); setRevision((v) => v + 1)
      setNotice(t("Lease updated. The lease ID and its deposit history are preserved."))
    } catch (e) {
      if (mounted.current) { setError(serverError(e)); setActionChecked(false); setActionNeedsReload(true) }
    } finally { submitLock.current = false; if (mounted.current) setBusy(false) }
  }

  function beginUnitHandover(segment: ApartmentOccupancySegment) {
    setAction(null); setUnitHandover(segment); setUnitReadyDate(businessDate)
    setUnitReadyReason(""); setUnitReadyChecked(false); setUnitNeedsReload(false)
  }

  async function saveUnitHandover(event: FormEvent) {
    event.preventDefault()
    if (!manage || !detail || !unitHandover || unitNeedsReload || !unitReadyChecked || !unitReadyReason.trim()
      || !isApartmentDate(unitReadyDate) || unitReadyDate < unitHandover.to_date || unitReadyDate > businessDate || submitLock.current) return
    submitLock.current = true
    setBusy(true); setError(""); setNotice("")
    try {
      const next = await call<ApartmentLeaseDetail>("kamra.apartment.handover_unit", {
        lease: detail.name, room_block: unitHandover.room_block,
        ready_date: unitReadyDate, reason: unitReadyReason.trim(),
      })
      if (!mounted.current) return
      setDetail(next); setUnitHandover(null); setUnitReadyChecked(false); setUnitReadyReason("")
      setRevision((value) => value + 1)
      setNotice(t("Previous room handover recorded. The current room stays blocked until its own handover."))
    } catch (e) {
      if (mounted.current) { setError(serverError(e)); setUnitReadyChecked(false); setUnitNeedsReload(true) }
    } finally { submitLock.current = false; if (mounted.current) setBusy(false) }
  }

  if (!canRead) return <p role="alert" className="p-4 text-sm text-zinc-600">{t("You do not have permission to view apartment leases.")}</p>

  return <div className="mx-auto max-w-6xl space-y-5">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div><h1 className="flex items-center gap-2 text-2xl font-semibold"><Building2 className="size-6" aria-hidden />{t("Apartment")}</h1><p className="mt-1 text-sm text-zinc-500">{t("Lease terms, independent billing schedules and room availability.")}</p></div>
      <div className="flex gap-2"><Button aria-label={t("Refresh leases")} variant="outline" disabled={loading || busy} onClick={() => { setError(""); setRevision((v) => v + 1); if (detail) void openDetail(detail.name) }}><RefreshCw className="size-4" aria-hidden />{t("Refresh")}</Button>{manage && <Button disabled={busy} onClick={() => { setCreating(true); setDetail(null); setAction(null); setNotice("") }}><Plus className="size-4" aria-hidden />{t("New lease")}</Button>}</div>
    </header>
    <p className="rounded-lg bg-blue-50 px-4 py-3 text-sm text-blue-900">{t("Contract end dates are exclusive. A room stays blocked after the contract ends until the lease is closed and handover is confirmed ready. Billing schedules are estimates, without invoices or accounting entries.")}</p>
    {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
    {notice && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>}
    {loading && <p role="status" className="text-sm text-zinc-500">{t("Loading leases…")}</p>}
    <ApartmentImport property={property} currency={options?.currency || ""} canApply={manage && roles.some((role) => ["Finance", "Hotel Admin"].includes(role))} revision={revision} onApplied={() => setRevision((value) => value + 1)} onOpen={(lease) => { setCreating(false); void openDetail(lease) }} />
    {creating && manage && <section className={panel} aria-label={t("New apartment lease")}>
      <h2 className="mb-4 text-lg font-semibold">{t("New lease")}</h2>
      <form onSubmit={previewSchedule} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <label className="space-y-1 text-sm"><span>{t("Room")}</span><select aria-label={t("Room")} className={field} required value={room} disabled={busy} onChange={(e) => setRoom(e.target.value)}><option value="">{t("Select a room")}</option>{options?.rooms.map((row) => <option key={row.name} value={row.name}>{row.room_number} · {row.room_type}</option>)}</select></label>
        <label className="space-y-1 text-sm"><span>{t("Tenant name")}</span><input aria-label={t("Tenant name")} className={field} required maxLength={140} value={tenant} disabled={busy} onChange={(e) => setTenant(e.target.value)} /></label>
        <label className="space-y-1 text-sm"><span>{t("Lease term")}</span><select aria-label={t("Lease term")} className={field} value={term} disabled={busy} onChange={(e) => setTerm(e.target.value)}>{[1, 6, 12].map((n) => <option key={n} value={n}>{t("{n} months", { n })}</option>)}<option value="custom">{t("Custom months")}</option><option value="dates">{t("Custom start and end dates")}</option></select></label>
        {term === "custom" && <label className="space-y-1 text-sm"><span>{t("Number of lease months")}</span><input aria-label={t("Number of lease months")} className={field} type="number" min="1" step="1" required value={customMonths} disabled={busy} onChange={(e) => setCustomMonths(e.target.value)} /><span className="block text-xs text-zinc-500">{t("For example: 18, 24 or more months.")}</span></label>}
        <label className="space-y-1 text-sm"><span>{t("Lease start date")}</span><input aria-label={t("Lease start date")} className={field} type="date" required value={start} disabled={busy} onChange={(e) => setStart(e.target.value)} /></label>
        <label className="space-y-1 text-sm"><span>{t("End date")}</span><input aria-label={t("End date")} className={field} type="date" required value={apartmentInclusiveEnd(dateHint)} disabled={busy} readOnly={term !== "dates"} onChange={(e) => setEnd(apartmentExclusiveEnd(e.target.value))} /><span className="block text-xs text-zinc-500">{t("Room stays blocked until handover is confirmed ready.")}</span></label>
        <label className="space-y-1 text-sm"><span>{t("Billing interval")}</span><select aria-label={t("Billing interval")} className={field} value={cadence} disabled={busy} onChange={(e) => setCadence(Number(e.target.value))}>{APARTMENT_BILLING_INTERVALS.map((n) => <option key={n} value={n}>{t("Every {n} months", { n })}</option>)}</select><span className="block text-xs text-zinc-500">{t("Billing frequency does not change the lease end date.")}</span></label>
        <label className="space-y-1 text-sm"><span>{t("Monthly rent")} {options?.currency}</span><input aria-label={`${t("Monthly rent")} ${options?.currency || ""}`} className={field} inputMode="decimal" required value={rent} disabled={busy} onChange={(e) => setRent(e.target.value)} /></label>
        <div className="flex items-end gap-2 sm:col-span-2 lg:col-span-3"><Button type="submit" disabled={busy || !!issue}>{t("Preview schedule")}</Button><Button type="button" variant="ghost" disabled={busy} onClick={() => setCreating(false)}>{t("Close")}</Button></div>
        {issue && <p className="text-sm text-zinc-500 sm:col-span-2 lg:col-span-3">{t(issue)}</p>}
      </form>
      {reviewed && <div className="mt-5 space-y-4 border-t border-zinc-200 pt-4"><ScheduleTable rows={reviewed.schedule} total={reviewed.total} money={money} /><p className="text-sm text-zinc-600">{t("Contract: {start} to {end}. Creating this lease blocks the room until handover is confirmed ready.", { start: reviewed.start_date, end: apartmentInclusiveEnd(reviewed.term_end || reviewed.end_date) })}</p><Button disabled={busy || createNeedsReload} onClick={() => void createLease()}>{t("Create lease and block room")}</Button></div>}
      {createNeedsReload && <p role="status" className="mt-4 text-sm text-amber-800">{t("Creation did not return a confirmed result. Refresh leases before trying again; your draft is kept.")}</p>}
      {preview && !reviewed && <p role="status" className="mt-4 text-sm text-amber-800">{t("The draft changed. Preview the schedule again before creating the lease.")}</p>}
    </section>}
    <section className={panel} aria-label={t("Apartment leases")}>
      <h2 className="mb-3 text-lg font-semibold">{t("Leases")}</h2>
      {!loading && !leases.length ? <p className="text-sm text-zinc-500">{t("No apartment leases for this property.")}</p> : <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="border-b border-zinc-200 text-xs text-zinc-500"><tr>{["Room", "Tenant name", "Lease start date", "End date", "Billing interval", "Status", "Details"].map((label) => <th key={label} className="px-2 py-2 font-medium">{t(label)}</th>)}</tr></thead><tbody>{leases.map((row) => <tr key={row.name} className="border-b border-zinc-100"><td className="px-2 py-3 font-medium">{row.room_number}</td><td className="px-2 py-3">{row.tenant_name}</td><td className="whitespace-nowrap px-2 py-3">{row.start_date}</td><td className="whitespace-nowrap px-2 py-3">{apartmentInclusiveEnd(row.end_date)}</td><td className="px-2 py-3">{t("Every {n} months", { n: row.billing_interval_months })}</td><td className="px-2 py-3">{t(row.status)}</td><td className="px-2 py-3"><Button variant="outline" disabled={busy} onClick={() => { setCreating(false); void openDetail(row.name) }}>{t("Open")}</Button></td></tr>)}</tbody></table></div>}
    </section>
    {detail && <section className={panel} aria-label={t("Lease details")}>
      <div className="flex flex-wrap justify-between gap-3"><div><h2 className="text-lg font-semibold">{detail.room_number} · {detail.tenant_name}</h2><p className="mt-1 text-sm text-zinc-500">{detail.name} · {t(detail.status)}</p></div>{manage && <div className="flex flex-wrap gap-2">{detail.status === "Active" && (["renew", "move", "close"] as const).map((next) => <Button key={next} variant="outline" disabled={busy} onClick={() => beginAction(next)}>{t(ACTION_TITLES[next])}</Button>)}{detail.status === "Handover Pending" && <Button variant="outline" disabled={busy} onClick={() => beginAction("handover")}>{t(ACTION_TITLES.handover)}</Button>}</div>}</div>
      <dl className="my-4 grid gap-3 text-sm sm:grid-cols-3"><div><dt className="text-zinc-500">{t("Contract dates")}</dt><dd>{detail.start_date} → {apartmentInclusiveEnd(detail.end_date)}</dd></div><div><dt className="text-zinc-500">{t("Room block")}</dt><dd>{detail.status === "Closed" || detail.status === "Released" ? t("Handover complete") : t("Held until handover ready")}</dd></div><div><dt className="text-zinc-500">{t("Monthly rent")}</dt><dd>{money(detail.monthly_rent)} · {t("Every {n} months", { n: detail.billing_interval_months })}</dd></div></dl>
      {detail.original_end_date && <p className="mb-3 text-xs text-zinc-500">{t("Original contract")}: {detail.original_start_date || detail.start_date} → {apartmentInclusiveEnd(detail.original_end_date)}</p>}
      {detail.close_date && <p className="mb-3 text-sm text-zinc-600">{t("Closed for handover")}: {detail.close_date} · {detail.close_reason}</p>}
      {detail.ready_date && <p className="mb-3 text-sm text-zinc-600">{t("Room ready")}: {detail.ready_date} · {detail.ready_reason}</p>}
      <ScheduleTable rows={detail.schedule} total={detail.schedule_total} money={money} />
      {apartmentPendingUnits(detail).length > 0 && <section className="mt-5 space-y-3 rounded-lg border border-amber-200 bg-amber-50 p-4" aria-label={t("Pending previous-room handovers")}>
        <h3 className="font-semibold">{t("Pending previous-room handovers")}</h3>
        <p className="text-sm text-amber-900">{t("Moving the tenant keeps the previous room blocked. Complete that room's cleaning and inspection, then confirm its handover separately. The current room remains held.")}</p>
        {apartmentPendingUnits(detail).map((segment) => {
          const number = options?.rooms.find((row) => row.name === segment.room)?.room_number || segment.room
          return <div key={segment.room_block} className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-white p-3 text-sm"><div><p className="font-medium">{t("Room")} {number}</p><p className="mt-1 text-zinc-600">{t("Tenant moved out")}: {segment.to_date} · {t("Awaiting cleaning and inspection")}</p></div>{manage && <Button variant="outline" disabled={busy} onClick={() => beginUnitHandover(segment)}>{t("Confirm room {room} ready", { room: number })}</Button>}</div>
        })}
        {unitHandover && <form onSubmit={saveUnitHandover} className="space-y-3 border-t border-amber-200 pt-3" aria-label={t("Previous-room handover")}>
          <h4 className="font-medium">{t("Confirm previous room {room} ready", { room: options?.rooms.find((row) => row.name === unitHandover.room)?.room_number || unitHandover.room })}</h4>
          <div className="grid gap-3 sm:grid-cols-2"><label className="space-y-1 text-sm"><span>{t("Previous-room ready date (exclusive)")}</span><input aria-label={t("Previous-room ready date (exclusive)")} type="date" className={field} required min={unitHandover.to_date} max={businessDate} value={unitReadyDate} disabled={busy || unitNeedsReload} onChange={(event) => setUnitReadyDate(event.target.value)} /></label><label className="space-y-1 text-sm"><span>{t("Previous-room handover reason")}</span><input aria-label={t("Previous-room handover reason")} className={field} required maxLength={500} value={unitReadyReason} disabled={busy || unitNeedsReload} onChange={(event) => setUnitReadyReason(event.target.value)} /></label></div>
          <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={unitReadyChecked} disabled={busy || unitNeedsReload} onChange={(event) => setUnitReadyChecked(event.target.checked)} />{t("I checked this previous room's cleaning and inspection.")}</label>
          {unitNeedsReload && <p role="status" className="text-sm text-amber-900">{t("The previous-room handover was not confirmed. Complete the required inspection and refresh this lease before retrying.")}</p>}
          <div className="flex gap-2"><Button type="submit" disabled={busy || unitNeedsReload || !unitReadyChecked || !unitReadyReason.trim() || !isApartmentDate(unitReadyDate) || unitReadyDate < unitHandover.to_date || unitReadyDate > businessDate}>{t("Confirm previous-room handover")}</Button><Button type="button" variant="ghost" disabled={busy} onClick={() => setUnitHandover(null)}>{t("Cancel")}</Button></div>
        </form>}
      </section>}
      <div className="mt-5"><ApartmentLeaseFacts lease={detail.name} leaseStatus={detail.status} canManage={manage} currency={options?.currency || ""} currencySymbol={options?.currency_symbol || ""} revision={revision} /></div>
      <ApartmentMoveOut lease={detail.name} canManage={manage} currency={options?.currency || ""} revision={revision} />
      <ApartmentBilling lease={detail.name} canManage={manage} revision={revision} />
      {canReadWork && <ApartmentWorkOrders lease={detail.name} revision={revision} rooms={detail.occupancy_segments?.filter((segment) => segment.room === detail.room || segment.handover_status === "Pending").map((segment) => ({ room: segment.room, room_number: options?.rooms.find((row) => row.name === segment.room)?.room_number }))} />}
      {action && <form onSubmit={saveAction} className="mt-5 space-y-3 rounded-lg border border-amber-200 bg-amber-50 p-4" aria-label={t(ACTION_TITLES[action])}>
        <h3 className="font-semibold">{t(ACTION_TITLES[action])}</h3>
        <p className="text-sm text-amber-900">{t(action === "handover" ? "Confirm only after the room has been returned, inspected and is ready for daily sale. Other room blocks and bookings still apply." : action === "close" ? "Record move-out or cancellation. Closing marks handover pending; the room remains blocked until a separate handover-ready confirmation." : action === "move" ? "Record an actual move today. The previous room remains blocked until its own cleaning, inspection and handover. The same lease and deposit history follow the tenant; record final and initial meter readings for the two rooms." : "Renewal extends this contract and keeps its lease ID, monthly rent, billing interval and deposit history.")}</p>
        <div className="grid gap-3 sm:grid-cols-2"><label className="space-y-1 text-sm"><span>{t(ACTION_DATES[action])}</span><input type="date" className={field} required min={action === "renew" ? detail.end_date : action === "handover" ? detail.close_date : action === "move" ? detail.start_date : undefined} max={action === "renew" ? undefined : businessDate} value={actionDate} disabled={busy || actionNeedsReload || action === "move"} onChange={(e) => setActionDate(e.target.value)} /></label>
          {action === "move" && <label className="space-y-1 text-sm"><span>{t("New room")}</span><select aria-label={t("New room")} className={field} required value={actionRoom} disabled={busy || actionNeedsReload} onChange={(e) => setActionRoom(e.target.value)}><option value="">{t("Select a room")}</option>{options?.rooms.filter((row) => row.name !== detail.room).map((row) => <option key={row.name} value={row.name}>{row.room_number} · {row.room_type}</option>)}</select></label>}
          <label className="space-y-1 text-sm"><span>{t("Reason")}</span><input className={field} required maxLength={500} value={actionReason} disabled={busy || actionNeedsReload} onChange={(e) => setActionReason(e.target.value)} /></label>
        </div>
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={actionChecked} disabled={busy || actionNeedsReload} onChange={(e) => setActionChecked(e.target.checked)} />{t("I checked the lease, room, date and recorded facts.")}</label>
        {actionNeedsReload && <p role="status" className="text-sm text-amber-900">{t("The update result could not be confirmed. Refresh this lease before trying again.")}</p>}
        <div className="flex gap-2"><Button type="submit" disabled={busy || actionNeedsReload || !actionChecked || !actionReason.trim() || !actionDate || (action === "move" && !actionRoom)}>{t("Confirm change")}</Button><Button type="button" variant="ghost" disabled={busy} onClick={() => setAction(null)}>{t("Cancel")}</Button></div>
      </form>}
      {!!detail.occupancy_segments?.length && <section className="mt-5 border-t border-zinc-200 pt-4"><h3 className="font-medium">{t("Room occupancy history")}</h3><ul className="mt-2 space-y-2 text-sm">{detail.occupancy_segments.map((segment, i) => <li key={`${segment.room}:${i}`} className="rounded-lg bg-zinc-50 p-3"><p>{t("Room")} {options?.rooms.find((row) => row.name === segment.room)?.room_number || segment.room} · {segment.from_date} → {segment.to_date === "9999-12-31" ? t("Held until handover ready") : segment.to_date}</p>{segment.handover_status === "Pending" && <p className="mt-1 text-amber-800">{t("Previous room remains blocked pending cleaning and inspection.")}</p>}{segment.handover_status === "Ready" && <p className="mt-1 text-zinc-600">{t("Room ready")}: {segment.ready_date} · {segment.ready_reason}</p>}</li>)}</ul></section>}
      {!!detail.history?.length && <section className="mt-5 border-t border-zinc-200 pt-4"><h3 className="font-medium">{t("Lease history")}</h3><ul className="mt-2 space-y-2 text-sm">{detail.history.map((entry, i) => <li key={`${entry.recorded_at}:${i}`} className="rounded-lg bg-zinc-50 p-3"><p className="font-medium">{t(entry.action)} · {entry.recorded_at} · {entry.recorded_by}</p>{entry.reason && <p>{entry.reason}</p>}{entry.previous_room && <p>{entry.previous_room} → {entry.room} · {entry.move_date}</p>}{entry.previous_end_date && <p>{entry.previous_end_date} → {entry.end_date}</p>}{entry.close_date && <p>{t("Close date")}: {entry.close_date}</p>}{entry.ready_date && <p>{t("Room ready date")}: {entry.ready_date}</p>}</li>)}</ul></section>}
    </section>}
  </div>
}

function ScheduleTable({ rows, total, money }: { rows: ApartmentPeriod[]; total: string; money: (value: string) => string }) {
  const { t } = useT()
  return <div><h3 className="mb-2 font-medium">{t("Estimated billing schedule")}</h3><div className="max-h-80 overflow-auto"><table className="w-full text-left text-sm"><thead className="sticky top-0 bg-zinc-50 text-xs text-zinc-500"><tr>{["Period start", "Period end", "Due date", "Estimated rent"].map((label) => <th key={label} className="px-2 py-2 font-medium">{t(label)}</th>)}</tr></thead><tbody>{rows.map((row) => <tr key={row.period_start} className="border-b border-zinc-100"><td className="whitespace-nowrap px-2 py-2">{row.period_start}</td><td className="whitespace-nowrap px-2 py-2">{apartmentInclusiveEnd(row.period_end)}</td><td className="whitespace-nowrap px-2 py-2">{row.due_date}</td><td className="whitespace-nowrap px-2 py-2">{money(row.amount)}</td></tr>)}</tbody><tfoot><tr><th className="px-2 pt-3" colSpan={3}>{t("Estimated total")}</th><td className="px-2 pt-3 font-semibold">{money(total)}</td></tr></tfoot></table></div></div>
}
