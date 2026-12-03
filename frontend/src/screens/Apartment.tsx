import { useEffect, useRef, useState, type FormEvent } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import { Building2, Plus, RefreshCw } from "lucide-react"
import { Button } from "../components/ui/button"
import ApartmentImport from "../components/ApartmentImport"
import ApartmentScheduleTable from "../components/ApartmentScheduleTable"
import { call, getCurrentProperty, serverError } from "../lib/api"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import {
  APARTMENT_BILLING_INTERVALS, APARTMENT_MANAGE_ROLES, APARTMENT_READ_ROLES,
  apartmentCreateParams, apartmentDraftIssue, apartmentDraftKey, apartmentPreviewParams,
  apartmentTermEnd, apartmentInclusiveEnd, apartmentExclusiveEnd, apartmentAmount, isApartmentDate,
  type ApartmentDraft, type ApartmentLease, type ApartmentLeaseDetail,
  type ApartmentOptions, type ApartmentSchedule,
} from "../lib/apartment"

const field = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50"
const panel = "rounded-xl border border-zinc-200 bg-white p-4 sm:p-5"

function today() {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`
}

export default function Apartment() {
  const { t } = useT()
  const { allowed, roles } = useAuth()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const prefillApplied = useRef(false)
  const property = getCurrentProperty()
  const canRead = allowed("Apartment Lease", "read", APARTMENT_READ_ROLES)
  const canWrite = allowed("Apartment Lease", "write", APARTMENT_MANAGE_ROLES)
  const [options, setOptions] = useState<ApartmentOptions | null>(null)
  const [leases, setLeases] = useState<ApartmentLease[]>([])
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

  function openLease(lease: string) {
    navigate(`/apartment/${encodeURIComponent(lease)}`)
  }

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
      setCreating(false); setPreview(null); createKey.current = null
      setRoom(""); setTenant(""); setRent(""); setRevision((v) => v + 1)
      navigate(`/apartment/${encodeURIComponent(saved.name)}`, {
        state: { notice: t("Lease created. The room stays blocked until handover is confirmed ready.") },
      })
    } catch (e) { if (mounted.current) { setError(serverError(e)); setCreateNeedsReload(true) } }
    finally { submitLock.current = false; if (mounted.current) setBusy(false) }
  }

  if (!canRead) return <p role="alert" className="p-4 text-sm text-zinc-600">{t("You do not have permission to view apartment leases.")}</p>

  return <div className="mx-auto max-w-6xl space-y-5">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div><h1 className="flex items-center gap-2 text-2xl font-semibold"><Building2 className="size-6" aria-hidden />{t("Apartment")}</h1><p className="mt-1 text-sm text-zinc-500">{t("Lease terms, independent billing schedules and room availability.")}</p></div>
      <div className="flex gap-2"><Button aria-label={t("Refresh leases")} variant="outline" disabled={loading || busy} onClick={() => { setError(""); setRevision((v) => v + 1) }}><RefreshCw className="size-4" aria-hidden />{t("Refresh")}</Button>{manage && <Button disabled={busy} onClick={() => { setCreating(true); setNotice("") }}><Plus className="size-4" aria-hidden />{t("New lease")}</Button>}</div>
    </header>
    <p className="rounded-lg bg-blue-50 px-4 py-3 text-sm text-blue-900">{t("Contract end dates are exclusive. A room stays blocked after the contract ends until the lease is closed and handover is confirmed ready. Billing schedules are estimates, without invoices or accounting entries.")}</p>
    {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
    {notice && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>}
    {loading && <p role="status" className="text-sm text-zinc-500">{t("Loading leases…")}</p>}
    <ApartmentImport property={property} currency={options?.currency || ""} canApply={manage && roles.some((role) => ["Finance", "Hotel Admin"].includes(role))} revision={revision} onApplied={() => setRevision((value) => value + 1)} onOpen={(lease) => { setCreating(false); openLease(lease) }} />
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
      {reviewed && <div className="mt-5 space-y-4 border-t border-zinc-200 pt-4"><ApartmentScheduleTable rows={reviewed.schedule} total={reviewed.total} money={money} /><p className="text-sm text-zinc-600">{t("Contract: {start} to {end}. Creating this lease blocks the room until handover is confirmed ready.", { start: reviewed.start_date, end: apartmentInclusiveEnd(reviewed.term_end || reviewed.end_date) })}</p><Button disabled={busy || createNeedsReload} onClick={() => void createLease()}>{t("Create lease and block room")}</Button></div>}
      {createNeedsReload && <p role="status" className="mt-4 text-sm text-amber-800">{t("Creation did not return a confirmed result. Refresh leases before trying again; your draft is kept.")}</p>}
      {preview && !reviewed && <p role="status" className="mt-4 text-sm text-amber-800">{t("The draft changed. Preview the schedule again before creating the lease.")}</p>}
    </section>}
    <section className={panel} aria-label={t("Apartment leases")}>
      <h2 className="mb-3 text-lg font-semibold">{t("Leases")}</h2>
      {!loading && !leases.length ? <p className="text-sm text-zinc-500">{t("No apartment leases for this property.")}</p> : <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="border-b border-zinc-200 text-xs text-zinc-500"><tr>{["Room", "Tenant name", "Lease start date", "End date", "Billing interval", "Status", "Details"].map((label) => <th key={label} className="px-2 py-2 font-medium">{t(label)}</th>)}</tr></thead><tbody>{leases.map((row) => <tr key={row.name} className="border-b border-zinc-100"><td className="px-2 py-3 font-medium">{row.room_number}</td><td className="px-2 py-3">{row.tenant_name}</td><td className="whitespace-nowrap px-2 py-3">{row.start_date}</td><td className="whitespace-nowrap px-2 py-3">{apartmentInclusiveEnd(row.end_date)}</td><td className="px-2 py-3">{t("Every {n} months", { n: row.billing_interval_months })}</td><td className="px-2 py-3">{t(row.status)}</td><td className="px-2 py-3"><Button variant="outline" disabled={busy} onClick={() => { setCreating(false); openLease(row.name) }}>{t("Open")}</Button></td></tr>)}</tbody></table></div>}
    </section>
  </div>
}
