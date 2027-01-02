/** Recreation desk (#632, #877): gym, pool and spa access for in-house
 *  guests, plus memberships for external customers. Paid in-house access
 *  posts to the guest folio. A membership or a complimentary visit does
 *  not. Walk-in and membership money goes in the till, with a receipt that
 *  is not a tax invoice. The check-in desk verifies a person before it
 *  admits them; the server refuses double bookings. */

import { useCallback, useEffect, useState } from "react"
import { fmtMoney, locale } from "../lib/money"
import { addDays, todayPlus } from "../lib/stay"
import { call, getCurrentProperty, serverError } from "../lib/api"
import { listResource } from "../lib/resource"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import RecreationReports from "./RecreationReports"
import { MemberActions, TherapistDay, TherapistSetup, type MemberInfo, type Therapist, type Treatment } from "./RecreationSpa"

const ADMIN = ["Hotel Admin", "System Manager", "Administrator"]
const CATEGORIES = ["Gym", "Pool", "Spa", "Sauna", "Steam", "Yoga", "Court", "Other"]
const STATUSES = ["Pending", "Confirmed", "Checked In", "Completed", "Cancelled", "No Show"]

interface Facility {
  name: string
  facility_name: string
  category: string
  capacity: number
  access: string
  price: number
  status: string
  inside: number
  opens: string | null
  closes: string | null
  state: "Open" | "Near capacity" | "Full" | "Closed"
  slot_minutes?: number | null
}
interface Visit {
  name: string
  facility_name: string
  who: string
  payment_mode: string
  amount: number
}
interface Plan {
  name: string; plan_name: string; period: string; price: number; visit_limit: number; facilities: string[]
  members_allowed?: number
  visit_limit_per?: string
}
interface Customer { name: string; full_name: string; phone: string | null }
interface Desk {
  facilities: Facility[]
  visits: Visit[]
  plans: Plan[]
  customers: Customer[]
}
interface Stay { name: string; guest_name: string }
interface Expiring { name: string; customer: string; customer_name: string; plan_name: string; ends_on: string }
type Section = "overview" | "desk" | "schedule" | "members" | "plans" | "spa" | "report"

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
const card = "space-y-2 rounded-2xl border border-zinc-200 bg-white p-4"
const primary = "rounded-lg bg-zinc-900 px-3 py-2 text-sm text-white disabled:opacity-50"
const secondary = "rounded-lg border border-zinc-300 px-3 py-2 text-sm disabled:opacity-50"

export default function Recreation() {
  const { t } = useT()
  const { roles } = useAuth()
  const admin = roles.some((r) => ADMIN.includes(r))
  const property = getCurrentProperty()
  const [desk, setDesk] = useState<Desk | null>(null)
  const [stays, setStays] = useState<Stay[]>([])
  const [error, setError] = useState("")
  const [receipt, setReceipt] = useState<string | null>(null)
  const [section, setSection] = useState<Section>("overview")

  const load = useCallback(() => {
    call<Desk>("kamra.recreation.desk", { property }).then(setDesk).catch((e) => setError(serverError(e)))
    listResource("Reservation", {
      fields: ["name", "guest_name"],
      filters: [["property", "=", property], ["status", "=", "Checked In"]],
      orderBy: "guest_name asc",
      limit: 100,
    }).then((rows) => setStays(rows as unknown as Stay[])).catch(() => {})
  }, [property])
  useEffect(() => { load() }, [load])

  const sections: [Section, string][] = [
    ["overview", t("Overview")],
    ["desk", t("Facility desk")],
    ["schedule", t("Schedule & bookings")],
    ["members", t("Members")],
    ["plans", t("Membership plans")],
    ["spa", t("Treatments & therapists")],
    ["report", t("Reports")],
  ]
  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4">
      <h1 className="text-lg font-semibold text-zinc-900">{t("Recreation")}</h1>
      <p className="text-sm text-zinc-500">
        {t("In-house guests can use the gym free or on the folio. External customers come in on a membership or pay cash at the desk. Cash is not a hotel invoice.")}
      </p>
      <nav className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 text-sm" role="tablist">
        {sections.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={section === k}
            className={"shrink-0 rounded-lg border px-3 py-2 " + (section === k ? "border-zinc-900 bg-zinc-900 text-white" : "border-zinc-300 bg-white")}
            onClick={() => { setError(""); setSection(k) }}>
            {label}
          </button>
        ))}
      </nav>
      {error && <p className="text-sm text-red-700" role="alert">{error}</p>}
      {receipt && <Receipt name={receipt} onClose={() => setReceipt(null)} />}
      {desk && section === "overview" && <Overview property={property} facilities={desk.facilities} onError={setError} />}
      {desk && section === "desk" && (
        <FacilityDesk property={property} desk={desk} admin={admin} reload={load} onError={setError} onReceipt={setReceipt} />
      )}
      {desk && section === "schedule" && (
        <Schedule property={property} facilities={desk.facilities} stays={stays}
          customers={desk.customers} onError={setError} onReceipt={setReceipt} />
      )}
      {desk && section === "members" && (
        <Members property={property} customers={desk.customers} plans={desk.plans} admin={admin}
          reload={load} onError={setError} onReceipt={setReceipt} />
      )}
      {desk && section === "plans" && (
        <Plans property={property} plans={desk.plans} facilities={desk.facilities} admin={admin} reload={load} onError={setError} />
      )}
      {desk && section === "spa" && (
        <TreatmentsAndTherapists property={property} facilities={desk.facilities} admin={admin} onError={setError} />
      )}
      {section === "report" && <Report property={property} onError={setError} />}
      {desk && section === "report" && (
        <RecreationReports property={property} facilities={desk.facilities} onError={setError} onReceipt={setReceipt} />
      )}
    </div>
  )
}

/** Run a server action: clear the error, open the receipt it returns,
 *  then reload. */
function useRun(onError: (e: string) => void, onReceipt?: (name: string) => void, after?: () => void) {
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    onError("")
    try {
      const out = await fn() as { receipt?: string | null } | undefined
      if (out && typeof out === "object" && out.receipt && onReceipt) onReceipt(out.receipt)
      after?.()
      return true
    } catch (e) {
      onError(serverError(e))
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, run }
}

// ── Overview ──────────────────────────────────────────────────────────────────

interface OverviewData {
  visitors: number; inside: number; guests: number; external: number
  active_memberships: number; expiring: Expiring[]
  treatments: number; sessions: number; revenue: number
}

function Overview({ property, facilities, onError }: {
  property: string; facilities: Facility[]; onError: (e: string) => void
}) {
  const { t } = useT()
  const [data, setData] = useState<OverviewData | null>(null)
  useEffect(() => {
    call<OverviewData>("kamra.recreation.overview", { property }).then(setData).catch((e) => onError(serverError(e)))
  }, [property, onError])
  return (
    <div className="space-y-4">
      {data && (
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          <Figure label={t("Visitors today")} value={String(data.visitors)} />
          <Figure label={t("Checked in now")} value={String(data.inside)} />
          <Figure label={t("Hotel guests / outside")} value={`${data.guests} / ${data.external}`} />
          <Figure label={t("Active memberships")} value={String(data.active_memberships)} />
          <Figure label={t("Ending in the next 7 days")} value={String(data.expiring.length)} />
          <Figure label={t("Treatments today")} value={String(data.treatments)} />
          <Figure label={t("Sessions today")} value={String(data.sessions)} />
          <Figure label={t("Recreation revenue today")} value={String(fmtMoney(data.revenue))} />
        </div>
      )}
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {facilities.map((f) => <FacilityCard key={f.name} f={f} />)}
        {!facilities.length && <p className="text-sm text-zinc-400">{t("No facilities yet. A Hotel Admin adds them on Facility desk.")}</p>}
      </div>
      {!!data?.expiring.length && <ExpiringList rows={data.expiring} />}
    </div>
  )
}

const STATE_CLS: Record<Facility["state"], string> = {
  "Open": "bg-emerald-50 text-emerald-800",
  "Near capacity": "bg-amber-50 text-amber-800",
  "Full": "bg-red-50 text-red-800",
  "Closed": "bg-zinc-100 text-zinc-600",
}

function FacilityCard({ f, selected, onClick }: { f: Facility; selected?: boolean; onClick?: () => void }) {
  const { t } = useT()
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="font-medium">{f.facility_name}</div>
          <div className="text-xs text-zinc-500">{t(f.category)}</div>
        </div>
        <span className={"rounded-full px-2 py-0.5 text-xs " + STATE_CLS[f.state]}>{t(f.state)}</span>
      </div>
      <div className="mt-2 flex flex-wrap gap-x-3 text-zinc-600">
        <span>{t("{v0} of {v1} inside", { v0: f.inside, v1: f.capacity })}</span>
        <span>{t("{n} free", { n: Math.max(f.capacity - f.inside, 0) })}</span>
        <span>{f.opens && f.closes ? `${f.opens.slice(0, 5)}-${f.closes.slice(0, 5)}` : t("All day")}</span>
      </div>
    </>
  )
  const cls = "rounded-2xl border p-3 text-start text-sm " + (selected ? "border-zinc-900 bg-white" : "border-zinc-200 bg-white")
  return onClick
    ? <button type="button" className={cls} aria-pressed={selected} onClick={onClick}>{body}</button>
    : <div className={cls}>{body}</div>
}

function ExpiringList({ rows, onPick }: { rows: Expiring[]; onPick?: (customer: string) => void }) {
  const { t } = useT()
  return (
    <div className={card + " text-sm"}>
      <h2 className="font-semibold">{t("Ending in the next 7 days")}</h2>
      <ul className="divide-y divide-zinc-100">
        {rows.map((m) => (
          <li key={m.name} className="flex items-center justify-between gap-2 py-1.5">
            <span>{m.customer_name} · {m.plan_name} · {m.ends_on}</span>
            {onPick && <button type="button" className="underline" onClick={() => onPick(m.customer)}>{t("Open")}</button>}
          </li>
        ))}
      </ul>
    </div>
  )
}

// ── Facility desk: search or scan, verify, admit ─────────────────────────────

interface Found { kind: "guest" | "customer"; reservation?: string; customer?: string; label: string; detail: string | null }
interface MembershipRow extends MemberInfo {
  name: string; plan_name: string; status: string; starts_on: string; ends_on: string
  frozen_on: string | null; visits_left: number | null; facilities: string[]; opens_here: boolean | null
}
interface Verdict {
  who: string; kind: "guest" | "customer" | null; room: string | null; room_number?: string | null; membership: string | null
  mode: string; amount: number; tax: number; rounding: number; inside: number; capacity: number; problems: string[]
  customer: string | null; reservation: string | null; facility_name: string; memberships: MembershipRow[]
}
type Pick = { customer?: string; reservation?: string; code?: string }

function FacilityDesk({ property, desk, admin, reload, onError, onReceipt }: {
  property: string; desk: Desk; admin: boolean; reload: () => void
  onError: (e: string) => void; onReceipt: (name: string) => void
}) {
  const { t } = useT()
  const [facility, setFacility] = useState(desk.facilities[0]?.name ?? "")
  const [q, setQ] = useState("")
  const [found, setFound] = useState<Found[]>([])
  const [pick, setPick] = useState<Pick | null>(null)
  const [verdict, setVerdict] = useState<Verdict | null>(null)
  const [comp, setComp] = useState(false)
  const [mode, setMode] = useState("Cash")
  const { busy, run } = useRun(onError, onReceipt, reload)
  const payModes = ["Cash", "Card", ...locale().instant_payment_modes]

  useEffect(() => {
    if (q.trim().length < 2 || q.trim().startsWith("KRP-")) { setFound([]); return }
    const id = setTimeout(() => {
      call<Found[]>("kamra.recreation.find", { property, q: q.trim() }).then(setFound).catch(() => setFound([]))
    }, 250)
    return () => clearTimeout(id)
  }, [q, property])

  useEffect(() => {
    if (!pick || !facility) { setVerdict(null); return }
    call<Verdict>("kamra.recreation.verify", { facility, ...pick, complimentary: comp ? 1 : 0 })
      .then(setVerdict)
      .catch((e) => { setVerdict(null); onError(serverError(e)) })
  }, [pick, facility, comp, onError])

  function choose(p: Pick) {
    onError("")
    setPick(p)
    setQ("")
    setFound([])
  }

  const admit = () => verdict && run(async () => {
    const out = await call("kamra.recreation.check_in", {
      facility,
      reservation: verdict.reservation ?? undefined,
      customer: verdict.customer ?? undefined,
      complimentary: comp ? 1 : 0,
      mode,
    })
    setPick(null)
    setComp(false)
    return out
  })

  return (
    <div className="space-y-4">
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {desk.facilities.map((f) => (
          <FacilityCard key={f.name} f={f} selected={facility === f.name} onClick={() => setFacility(f.name)} />
        ))}
      </div>
      <div className={card}>
        <h2 className="text-sm font-semibold">{t("Check in")}</h2>
        <input className={inputCls} value={q}
          placeholder={t("Search a guest, room or customer, or scan a pass and press Enter")}
          aria-label={t("Search or scan a pass")}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && q.trim().startsWith("KRP-")) choose({ code: q.trim() })
          }} />
        {found.length > 0 && (
          <ul className="divide-y divide-zinc-100 rounded-lg border border-zinc-200 text-sm">
            {found.map((f) => (
              <li key={f.kind + (f.reservation ?? f.customer)}>
                <button type="button" className="flex w-full justify-between px-3 py-2 text-start hover:bg-zinc-50"
                  onClick={() => choose(f.kind === "guest" ? { reservation: f.reservation } : { customer: f.customer })}>
                  <span>{f.label}{f.detail ? ` · ${f.detail}` : ""}</span>
                  <span className="text-zinc-500">{f.kind === "guest" ? t("Hotel guest") : t("Customer")}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {verdict && (
          <div className="space-y-2 rounded-lg border border-zinc-200 p-3 text-sm">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="font-medium">{verdict.who || "-"}</span>
              <span className="text-zinc-500">
                {verdict.kind === "guest" ? t("Hotel guest") + (verdict.room ? ` · ${t("Room")} ${verdict.room_number || verdict.room}` : "") : t("Customer")}
                {" · "}{verdict.facility_name} · {t("{v0} of {v1} inside", { v0: verdict.inside, v1: verdict.capacity })}
              </span>
            </div>
            {verdict.memberships.length > 0 && (
              <ul className="space-y-1">
                {verdict.memberships.slice(0, 3).map((m) => <MembershipLine key={m.name} m={m} />)}
              </ul>
            )}
            {verdict.kind === "customer" && !verdict.memberships.length && (
              <p className="text-zinc-500">{t("No membership.")}</p>
            )}
            <p>
              {t("Comes in on: {v0}", { v0: t(verdict.mode) })}
              {/* a walk-in pays the tax on top; a guest's bill adds its own */}
              {verdict.amount ? ` · ${fmtMoney(verdict.amount + verdict.tax + verdict.rounding)}` : ""}
            </p>
            {verdict.problems.map((p) => <p key={p} className="text-red-700">{p}</p>)}
            {verdict.kind === "guest" && (
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={comp} onChange={(e) => setComp(e.target.checked)} />
                {t("Complimentary")}
              </label>
            )}
            {verdict.mode === "Cash" && (
              <select className={inputCls} value={mode} onChange={(e) => setMode(e.target.value)} aria-label={t("A walk-in pays by")}>
                {payModes.map((m) => <option key={m} value={m}>{t(m)}</option>)}
              </select>
            )}
            <div className="flex gap-2">
              <button type="button" className={primary} disabled={busy || verdict.problems.length > 0} onClick={() => void admit()}>
                {t("Admit")}
              </button>
              <button type="button" className={secondary} onClick={() => setPick(null)}>{t("Cancel")}</button>
            </div>
          </div>
        )}
      </div>
      <div className="space-y-2">
        <h2 className="text-sm font-semibold">{t("Inside now")}</h2>
        <ul className="space-y-2">
          {desk.visits.map((v) => (
            <li key={v.name} className="flex items-center justify-between rounded-2xl border border-zinc-200 bg-white p-3 text-sm">
              <div>
                <div className="font-medium">{v.who}</div>
                <div className="text-zinc-500">{v.facility_name} · {t(v.payment_mode)}{v.amount ? ` · ${fmtMoney(v.amount)}` : ""}</div>
              </div>
              <button type="button" disabled={busy} className="text-sm underline"
                onClick={() => void run(() => call("kamra.recreation.check_out", { visit: v.name }))}>
                {t("Check out")}
              </button>
            </li>
          ))}
          {!desk.visits.length && <li className="text-sm text-zinc-400">{t("Nobody is inside.")}</li>}
        </ul>
      </div>
      {admin && <AddFacility property={property} run={run} busy={busy} />}
    </div>
  )
}

function MembershipLine({ m }: { m: MembershipRow }) {
  const { t } = useT()
  const bad = m.status !== "Active" || m.opens_here === false || m.visits_left === 0
  return (
    <li className={bad ? "text-amber-800" : "text-zinc-700"}>
      {m.plan_name} · {t(m.status)} · {m.starts_on} - {m.ends_on}
      {m.visits_left != null ? ` · ${t("{n} visits left", { n: m.visits_left })}` : ` · ${t("Unlimited visits")}`}
      {" · "}{m.facilities.length ? m.facilities.join(", ") : t("Every facility")}
      {m.opens_here === false ? ` · ${t("Not for this facility")}` : ""}
    </li>
  )
}

function AddFacility({ property, run, busy }: {
  property: string; run: (fn: () => Promise<unknown>) => Promise<boolean>; busy: boolean
}) {
  const { t } = useT()
  const [name, setName] = useState("")
  const [category, setCategory] = useState("Gym")
  const [capacity, setCapacity] = useState("20")
  const [access, setAccess] = useState("Both")
  const [price, setPrice] = useState("0")
  const [opens, setOpens] = useState("")
  const [closes, setCloses] = useState("")
  const [slot, setSlot] = useState("0")
  return (
    <div className={card}>
      <h2 className="text-sm font-semibold">{t("Add facility")}</h2>
      <div className="grid gap-2 sm:grid-cols-2">
        <input className={inputCls} placeholder={t("Facility name")} value={name} onChange={(e) => setName(e.target.value)} />
        <select className={inputCls} value={category} aria-label={t("Category")}
          onChange={(e) => { setCategory(e.target.value); if (e.target.value === "Spa") setCapacity("1") }}>
          {CATEGORIES.map((c) => <option key={c} value={c}>{t(c)}</option>)}
        </select>
        <label className="text-xs text-zinc-500">{t("Capacity")}
          <input className={inputCls} inputMode="numeric" value={capacity} onChange={(e) => setCapacity(e.target.value)} />
        </label>
        <label className="text-xs text-zinc-500">{t("Session price")}
          <input className={inputCls} inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} />
        </label>
        <label className="text-xs text-zinc-500">{t("Opens")}
          <input type="time" className={inputCls} value={opens} onChange={(e) => setOpens(e.target.value)} />
        </label>
        <label className="text-xs text-zinc-500">{t("Closes")}
          <input type="time" className={inputCls} value={closes} onChange={(e) => setCloses(e.target.value)} />
        </label>
        <select className={inputCls} value={access} onChange={(e) => setAccess(e.target.value)} aria-label={t("Access")}>
          <option value="Both">{t("Free or paid")}</option>
          <option value="Complimentary">{t("Complimentary")}</option>
          <option value="Paid">{t("Paid")}</option>
        </select>
        <label className="text-xs text-zinc-500">{t("Session minutes (pool or court slots, 0 for none)")}
          <input className={inputCls} inputMode="numeric" value={slot} onChange={(e) => setSlot(e.target.value)} />
        </label>
      </div>
      <button type="button" disabled={busy || !name} className={secondary}
        onClick={() => void run(async () => {
          await call("kamra.recreation.save_facility", {
            property, facility_name: name, category, capacity: Number(capacity) || 1,
            access, price: Number(price) || 0, opens: opens || undefined, closes: closes || undefined,
            slot_minutes: Number(slot) || 0,
          })
          setName("")
        })}>
        {t("Add facility")}
      </button>
    </div>
  )
}

// ── Schedule & bookings ──────────────────────────────────────────────────────

interface Booking {
  name: string; facility: string; facility_name: string; treatment: string | null; therapist: string | null
  starts_at: string; ends_at: string; who: string; reservation: string | null; status: string
  price: number; payment: string | null
}
interface Spa { treatments: Treatment[]; therapists: Therapist[] }
interface Free { starts_at: string; ends_at: string; therapists: string[] }
interface Slot { starts_at: string; ends_at: string; free: number }

function Schedule({ property, facilities, stays, customers, onError, onReceipt }: {
  property: string; facilities: Facility[]; stays: Stay[]; customers: Customer[]
  onError: (e: string) => void; onReceipt: (name: string) => void
}) {
  const { t } = useT()
  const [day, setDay] = useState(() => todayPlus(0))
  const [view, setView] = useState<"day" | "week">("day")
  const [by, setBy] = useState<"facility" | "therapist">("facility")
  const [fFacility, setFFacility] = useState("")
  const [fTherapist, setFTherapist] = useState("")
  const [fStatus, setFStatus] = useState("")
  const [rows, setRows] = useState<Booking[]>([])
  const [spa, setSpa] = useState<Spa>({ treatments: [], therapists: [] })
  const [facility, setFacility] = useState(facilities[0]?.name ?? "")
  const [treatment, setTreatment] = useState("")
  const [therapist, setTherapist] = useState("")
  const [time, setTime] = useState("10:00")
  const [who, setWho] = useState("")
  const [pending, setPending] = useState(false)
  const [slots, setSlots] = useState<Slot[]>([])
  const [addons, setAddons] = useState<string[]>([])
  const [free, setFree] = useState<Free[]>([])
  const fac = facilities.find((f) => f.name === facility)
  const roomOf = spa.treatments.find((x) => x.name === treatment)?.facility

  const load = useCallback(() => {
    call<Booking[]>("kamra.recreation.bookings", {
      property, day, days: view === "week" ? 7 : 1,
      facility: fFacility || undefined, therapist: fTherapist || undefined, status: fStatus || undefined,
    }).then(setRows).catch((e) => onError(serverError(e)))
    if (facility && fac?.slot_minutes)
      call<Slot[]>("kamra.recreation.facility_slots", { facility, day }).then(setSlots).catch(() => setSlots([]))
    else setSlots([])
    if (treatment && roomOf)
      call<Free[]>("kamra.recreation.treatment_availability", { treatment, day, therapist: therapist || undefined })
        .then(setFree).catch(() => setFree([]))
    else setFree([])
  }, [property, day, view, fFacility, fTherapist, fStatus, facility, fac?.slot_minutes, treatment, roomOf, therapist, onError])
  useEffect(load, [load])
  useEffect(() => {
    call<Spa>("kamra.recreation.spa_setup", { property }).then(setSpa).catch(() => {})
  }, [property])
  const { busy, run } = useRun(onError, onReceipt, load)

  const treatmentName = (n: string | null) => n ? spa.treatments.find((x) => x.name === n)?.treatment_name ?? n : ""
  const therapistName = (n: string | null) => n ? spa.therapists.find((x) => x.name === n)?.therapist_name ?? n : ""
  const book = (startsAt: string, with_?: string) => run(() => call("kamra.recreation.book", {
    facility, starts_at: startsAt,
    reservation: who.startsWith("res:") ? who.slice(4) : undefined,
    customer: who.startsWith("cus:") ? who.slice(4) : undefined,
    treatment: treatment || undefined, therapist: with_ || therapist || undefined,
    pending: pending ? 1 : 0, addons: addons.length ? JSON.stringify(addons) : undefined,
  }))
  const gives = (x: Therapist) => !treatment || !x.skills.length || x.skills.includes(treatment)

  const live = rows.filter((b) => b.status !== "Cancelled" && b.status !== "No Show")
  const groupOf = (b: Booking) => by === "facility" ? b.facility_name : (therapistName(b.therapist) || t("No therapist"))
  const groups = [...new Set(live.map(groupOf))].sort()
  const week = Array.from({ length: 7 }, (_, i) => addDays(day, i))
  const hm = (s: string) => s.slice(11, 16)

  return (
    <div className="space-y-4">
      <div className={card}>
        <h2 className="text-sm font-semibold">{t("Book a treatment or a session")}</h2>
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          <select className={inputCls} value={facility} onChange={(e) => setFacility(e.target.value)} aria-label={t("Facility")}>
            {facilities.map((f) => <option key={f.name} value={f.name}>{f.facility_name}</option>)}
          </select>
          <select className={inputCls} value={who} onChange={(e) => setWho(e.target.value)} aria-label={t("For")}>
            <option value="">{t("Who is it for?")}</option>
            {stays.map((s) => <option key={s.name} value={`res:${s.name}`}>{s.guest_name}</option>)}
            {customers.map((c) => <option key={c.name} value={`cus:${c.name}`}>{c.full_name}</option>)}
          </select>
          <select className={inputCls} value={treatment} onChange={(e) => {
            setTreatment(e.target.value)
            setAddons([])
            const room = spa.treatments.find((x) => x.name === e.target.value)?.facility
            if (room) setFacility(room)
          }} aria-label={t("Treatment")}>
            <option value="">{t("No treatment (a session)")}</option>
            {spa.treatments.filter((x) => x.kind !== "Add-on").map((x) => (
              <option key={x.name} value={x.name}>
                {x.category ? `${x.category} · ` : ""}{x.treatment_name}{x.kind === "Package" ? ` (${t("package")})` : ""} · {x.duration} min · {fmtMoney(x.price)}
              </option>
            ))}
          </select>
          <select className={inputCls} value={therapist} onChange={(e) => setTherapist(e.target.value)} aria-label={t("Therapist")}>
            <option value="">{t("No therapist")}</option>
            {spa.therapists.filter(gives).map((x) => <option key={x.name} value={x.name}>{x.therapist_name}</option>)}
          </select>
          {!slots.length && (!free.length || addons.length > 0) && (
            <input type="time" className={inputCls} value={time} onChange={(e) => setTime(e.target.value)} aria-label={t("Time")} />
          )}
          <label className="flex items-center gap-2 text-sm text-zinc-700">
            <input type="checkbox" checked={pending} onChange={(e) => setPending(e.target.checked)} />
            {t("Pending (not confirmed yet)")}
          </label>
        </div>
        {treatment && spa.treatments.some((x) => x.kind === "Add-on") && (
          <fieldset className="flex flex-wrap gap-3 text-sm">
            <legend className="mb-1 text-zinc-500">{t("Add-ons")}</legend>
            {spa.treatments.filter((x) => x.kind === "Add-on").map((x) => (
              <label key={x.name} className="flex items-center gap-1.5">
                <input type="checkbox" checked={addons.includes(x.name)}
                  onChange={(e) => setAddons((cur) => e.target.checked ? [...cur, x.name] : cur.filter((a) => a !== x.name))} />
                {x.treatment_name} · +{x.duration} min · {fmtMoney(x.price)}
              </label>
            ))}
          </fieldset>
        )}
        {treatment && roomOf && !free.length && (
          <p className="text-sm text-zinc-400">{t("No free time for this treatment on this day.")}</p>
        )}
        {free.length > 0 && !addons.length ? (
          <div className="space-y-1">
            <p className="text-xs text-zinc-500">{t("Free times for this treatment, with a therapist who gives it")}</p>
            <div className="flex flex-wrap gap-2">
              {free.map((f) => (
                <button key={f.starts_at} type="button" disabled={busy || !who}
                  className="rounded-lg border border-zinc-300 px-2.5 py-1.5 text-sm disabled:opacity-40"
                  onClick={() => void book(f.starts_at, therapist || f.therapists[0])}>
                  {hm(f.starts_at)}{f.therapists.length ? ` · ${therapistName(therapist || f.therapists[0])}` : ""}
                </button>
              ))}
            </div>
          </div>
        ) : slots.length ? (
          <div className="flex flex-wrap gap-2">
            {slots.map((sl) => (
              <button key={sl.starts_at} type="button" disabled={busy || !who || sl.free <= 0}
                className="rounded-lg border border-zinc-300 px-2.5 py-1.5 text-sm disabled:opacity-40"
                onClick={() => void book(sl.starts_at)}>
                {hm(sl.starts_at)} · {t("{n} free", { n: sl.free })}
              </button>
            ))}
          </div>
        ) : (
          <button type="button" disabled={busy || !who || !facility} className={primary}
            onClick={() => void book(`${day} ${time}:00`)}>
            {t("Book")}
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <button type="button" className={secondary} aria-label={t("Earlier")} onClick={() => setDay(addDays(day, view === "week" ? -7 : -1))}>‹</button>
        <input type="date" className={inputCls + " max-w-44"} value={day} onChange={(e) => e.target.value && setDay(e.target.value)} aria-label={t("Day")} />
        <button type="button" className={secondary} aria-label={t("Later")} onClick={() => setDay(addDays(day, view === "week" ? 7 : 1))}>›</button>
        <Toggle value={view} onChange={setView} options={[["day", t("Day")], ["week", t("Week")]]} />
        <Toggle value={by} onChange={setBy} options={[["facility", t("By facility")], ["therapist", t("By therapist")]]} />
      </div>

      {view === "day" && by === "therapist" && (
        <TherapistDay property={property} day={day} onError={onError} refresh={rows.length} />
      )}
      {view === "day" ? (
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {groups.map((g) => (
            <div key={g} className="rounded-2xl border border-zinc-200 bg-white p-3 text-sm">
              <div className="mb-2 font-medium">{g}</div>
              <ul className="space-y-1">
                {live.filter((b) => groupOf(b) === g).map((b) => (
                  <li key={b.name} className="rounded-lg bg-zinc-50 px-2 py-1">
                    <span className="tabular-nums">{hm(b.starts_at)}-{hm(b.ends_at)}</span> · {b.who}
                    <span className="text-zinc-500"> · {by === "facility" ? therapistName(b.therapist) || treatmentName(b.treatment) || t("Session") : b.facility_name} · {t(b.status)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {!groups.length && <p className="text-sm text-zinc-400">{t("No bookings this day.")}</p>}
        </div>
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-zinc-200 bg-white">
          <table className="min-w-[720px] w-full text-left text-xs">
            <thead className="text-zinc-400">
              <tr>
                <th className="p-2" />
                {week.map((d) => <th key={d} className="p-2 font-medium">{d.slice(5)}</th>)}
              </tr>
            </thead>
            <tbody>
              {groups.map((g) => (
                <tr key={g} className="border-t border-zinc-100 align-top">
                  <th className="p-2 font-medium">{g}</th>
                  {week.map((d) => (
                    <td key={d} className="p-2">
                      {live.filter((b) => groupOf(b) === g && b.starts_at.startsWith(d)).map((b) => (
                        <div key={b.name} className="mb-1 rounded bg-zinc-50 px-1.5 py-0.5">{hm(b.starts_at)} {b.who}</div>
                      ))}
                    </td>
                  ))}
                </tr>
              ))}
              {!groups.length && <tr><td className="p-2 text-zinc-400" colSpan={8}>{t("No bookings this week.")}</td></tr>}
            </tbody>
          </table>
        </div>
      )}

      <div className={card + " text-sm"}>
        <h2 className="font-semibold">{t("Booking list")}</h2>
        <div className="grid gap-2 sm:grid-cols-3">
          <select className={inputCls} value={fFacility} onChange={(e) => setFFacility(e.target.value)} aria-label={t("Facility")}>
            <option value="">{t("Every facility")}</option>
            {facilities.map((f) => <option key={f.name} value={f.name}>{f.facility_name}</option>)}
          </select>
          <select className={inputCls} value={fTherapist} onChange={(e) => setFTherapist(e.target.value)} aria-label={t("Therapist")}>
            <option value="">{t("Every therapist")}</option>
            {spa.therapists.map((x) => <option key={x.name} value={x.name}>{x.therapist_name}</option>)}
          </select>
          <select className={inputCls} value={fStatus} onChange={(e) => setFStatus(e.target.value)} aria-label={t("Status")}>
            <option value="">{t("Every status")}</option>
            {STATUSES.map((s) => <option key={s} value={s}>{t(s)}</option>)}
          </select>
        </div>
        <ul className="divide-y divide-zinc-100">
          {rows.map((b) => (
            <li key={b.name} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <div>
                <div className="font-medium">
                  {b.starts_at.slice(0, 10)} {hm(b.starts_at)}-{hm(b.ends_at)} · {b.who}
                  <span className="font-normal text-zinc-500"> · {b.reservation ? t("Hotel guest") : t("Customer")}</span>
                </div>
                <div className="text-zinc-500">
                  {b.facility_name} · {b.treatment ? treatmentName(b.treatment) : t("Session")}
                  {b.therapist ? ` · ${therapistName(b.therapist)}` : ""}
                  {" · "}{t(b.status)}
                  {" · "}{b.payment ? t(b.payment) : t("Not paid yet")}
                  {b.price ? ` · ${fmtMoney(b.price)}` : ""}
                </div>
              </div>
              {(b.status === "Pending" || b.status === "Confirmed") && (
                <span className="flex flex-wrap gap-3">
                  {b.status === "Pending" && (
                    <button type="button" disabled={busy} className="underline" onClick={() => void run(() => call("kamra.recreation.confirm_booking", { booking: b.name }))}>{t("Confirm")}</button>
                  )}
                  <button type="button" disabled={busy} className="underline" onClick={() => void run(() => call("kamra.recreation.arrive", { booking: b.name }))}>{t("Check in")}</button>
                  <button type="button" disabled={busy} className="underline" onClick={() => void run(() => call("kamra.recreation.cancel_booking", { booking: b.name, no_show: 1 }))}>{t("No show")}</button>
                  <button type="button" disabled={busy} className="underline" onClick={() => void run(() => call("kamra.recreation.cancel_booking", { booking: b.name }))}>{t("Cancel")}</button>
                </span>
              )}
            </li>
          ))}
          {!rows.length && <li className="py-2 text-zinc-400">{t("No bookings.")}</li>}
        </ul>
      </div>
    </div>
  )
}

function Toggle<V extends string>({ value, onChange, options }: {
  value: V; onChange: (v: V) => void; options: [V, string][]
}) {
  return (
    <span className="inline-flex overflow-hidden rounded-lg border border-zinc-300">
      {options.map(([v, label]) => (
        <button key={v} type="button" aria-pressed={value === v} onClick={() => onChange(v)}
          className={"px-3 py-2 " + (value === v ? "bg-zinc-900 text-white" : "bg-white")}>
          {label}
        </button>
      ))}
    </span>
  )
}

// ── Members ──────────────────────────────────────────────────────────────────

interface LedgerRow {
  at: string; kind: string; ref: string; detail: string; status?: string
  charged: number; paid: number; visits_left?: number
}
interface Ledger {
  full_name: string; entries: LedgerRow[]; memberships: MembershipRow[]
  charged: number; paid: number; owed: number
}

/** Sell memberships; one member's profile: memberships with freeze,
 *  extend and renew, their QR pass and the ledger. */
function Members({ property, customers, plans, admin, reload, onError, onReceipt }: {
  property: string; customers: Customer[]; plans: Plan[]; admin: boolean; reload: () => void
  onError: (e: string) => void; onReceipt: (name: string) => void
}) {
  const { t } = useT()
  const [customer, setCustomer] = useState("")
  const [ledger, setLedger] = useState<Ledger | null>(null)
  const [pass, setPass] = useState<{ code: string; qr: string } | null>(null)
  const [expiring, setExpiring] = useState<Expiring[]>([])
  const [newName, setNewName] = useState("")
  const [newPhone, setNewPhone] = useState("")
  const [newEmail, setNewEmail] = useState("")
  const [voucher, setVoucher] = useState("")
  const { allowed } = useAuth()
  const mayDiscount = allowed("Recreation Membership", "give_discount", ADMIN)
  const [discount, setDiscount] = useState("")
  const [discountType, setDiscountType] = useState<"Amount" | "Percent">("Amount")
  const [discountReason, setDiscountReason] = useState("")
  const [family, setFamily] = useState<string[]>([])
  const [company, setCompany] = useState("")
  const [companies, setCompanies] = useState<{ name: string; company_name: string }[]>([])
  const [plan, setPlan] = useState(plans[0]?.name ?? "")
  const [mode, setMode] = useState("Cash")
  const [days, setDays] = useState("7")
  const [note, setNote] = useState("")
  const payModes = ["Cash", "Card", ...locale().instant_payment_modes]

  const load = useCallback(() => {
    setPass(null)
    call<OverviewData>("kamra.recreation.overview", { property }).then((o) => setExpiring(o.expiring)).catch(() => {})
    if (!customer) { setLedger(null); return }
    call<Ledger>("kamra.recreation.membership_ledger", { customer }).then(setLedger).catch((e) => onError(serverError(e)))
  }, [property, customer, onError])
  useEffect(load, [load])
  const { busy, run } = useRun(onError, onReceipt, load)
  const act = (method: string, args: Record<string, unknown>) =>
    run(() => call(`kamra.recreation.${method}`, args))
  useEffect(() => {
    if (admin) call<{ name: string; company_name: string }[]>("kamra.recreation.corporate_accounts", { property })
      .then(setCompanies).catch(() => {})
  }, [admin, property])
  const covers = plans.find((p) => p.name === plan)?.members_allowed ?? 0

  return (
    <div className="space-y-4">
      {expiring.length > 0 && <ExpiringList rows={expiring} onPick={setCustomer} />}
      <div className={card}>
        <h2 className="text-sm font-semibold">{t("Sell a membership")}</h2>
        <div className="grid gap-2 sm:grid-cols-4">
          <input className={inputCls} placeholder={t("Customer name")} value={newName} onChange={(e) => setNewName(e.target.value)} />
          <input className={inputCls} placeholder={t("Phone")} value={newPhone} onChange={(e) => setNewPhone(e.target.value)} />
          <input className={inputCls} type="email" placeholder={t("Email")} value={newEmail} onChange={(e) => setNewEmail(e.target.value)} />
          <button type="button" disabled={busy || !newName} className={secondary}
            onClick={() => void run(async () => {
              const out = await call<{ name: string }>("kamra.recreation.register_customer", {
                property, full_name: newName, phone: newPhone || undefined, email: newEmail || undefined,
              })
              setNewName("")
              setNewPhone("")
              setNewEmail("")
              reload()
              setCustomer(out.name)
            })}>
            {t("Add customer")}
          </button>
        </div>
        <div className="grid gap-2 sm:grid-cols-3">
          <select className={inputCls} value={customer} onChange={(e) => setCustomer(e.target.value)} aria-label={t("Customer")}>
            <option value="">{t("Customer")}</option>
            {customers.map((c) => <option key={c.name} value={c.name}>{c.full_name}{c.phone ? ` · ${c.phone}` : ""}</option>)}
          </select>
          <select className={inputCls} value={plan} onChange={(e) => setPlan(e.target.value)} aria-label={t("Plan")}>
            <option value="">{t("Plan")}</option>
            {plans.map((p) => <option key={p.name} value={p.name}>{p.plan_name} · {t(p.period)} · {fmtMoney(p.price)}</option>)}
          </select>
          <select className={inputCls} value={mode} onChange={(e) => setMode(e.target.value)} aria-label={t("Paid by")} disabled={!!company}>
            {payModes.map((m) => <option key={m} value={m}>{t(m)}</option>)}
          </select>
          <input className={inputCls} placeholder={t("Voucher code (optional)")} value={voucher} onChange={(e) => setVoucher(e.target.value)}
            aria-label={t("Voucher code (optional)")} disabled={!!discount} />
          {admin && companies.length > 0 && (
            <select className={inputCls} value={company} onChange={(e) => setCompany(e.target.value)} aria-label={t("Bill to a company")}>
              <option value="">{t("Customer pays")}</option>
              {companies.map((c) => <option key={c.name} value={c.name}>{t("Bill to {v0}", { v0: c.company_name })}</option>)}
            </select>
          )}
        </div>
        {mayDiscount && (
          <div className="grid gap-2 sm:grid-cols-3">
            <div className="flex gap-2">
              <input className={inputCls} inputMode="decimal" placeholder={t("Discount (optional)")} aria-label={t("Discount (optional)")}
                value={discount} disabled={!!voucher} onChange={(e) => setDiscount(e.target.value.replace(/[^\d.]/g, ""))} />
              <select className={inputCls + " w-auto"} value={discountType} aria-label={t("Discount type")}
                onChange={(e) => setDiscountType(e.target.value as "Amount" | "Percent")}>
                <option value="Amount">{t("Amount")}</option>
                <option value="Percent">%</option>
              </select>
            </div>
            {!!discount && (
              <input className={inputCls + " sm:col-span-2"} placeholder={t("Reason for the discount")} aria-label={t("Reason for the discount")}
                value={discountReason} onChange={(e) => setDiscountReason(e.target.value)} />
            )}
          </div>
        )}
        {covers > 1 && (
          <fieldset className="flex flex-wrap gap-3 text-sm">
            <legend className="mb-1 text-zinc-500">{t("Family members (up to {n} besides the holder)", { n: covers - 1 })}</legend>
            {customers.filter((c) => c.name !== customer).map((c) => (
              <label key={c.name} className="flex items-center gap-1.5">
                <input type="checkbox" checked={family.includes(c.name)}
                  onChange={(e) => setFamily((cur) => e.target.checked ? [...cur, c.name] : cur.filter((x) => x !== c.name))} />
                {c.full_name}
              </label>
            ))}
          </fieldset>
        )}
        <button type="button" disabled={busy || !customer || !plan || (!!discount && !discountReason.trim())} className={primary}
          onClick={() => void act("sell_membership", {
            customer, plan, paid: 1, mode, voucher_code: voucher || undefined, company: company || undefined,
            members: covers > 1 && family.length ? JSON.stringify(family) : undefined,
            ...(discount ? { discount: Number(discount), discount_type: discountType, discount_reason: discountReason } : {}),
          }).then((ok) => { if (ok) { setVoucher(""); setFamily([]); setDiscount(""); setDiscountReason("") } })}>
          {t("Sell membership")}
        </button>
      </div>
      {ledger && (
        <div className={card + " text-sm"}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold">{ledger.full_name}</h2>
            <button type="button" className={secondary}
              onClick={() => call<{ code: string; qr: string }>("kamra.recreation.entry_pass", { customer })
                .then(setPass).catch((e) => onError(serverError(e)))}>
              {t("Show pass")}
            </button>
          </div>
          {pass && (
            <div className="flex items-center gap-3">
              <img src={pass.qr} alt={t("Recreation pass")} className="size-40" />
              <code className="break-all text-xs text-zinc-500">{pass.code}</code>
            </div>
          )}
          <div className="grid gap-2 sm:grid-cols-2">
            <input className={inputCls} placeholder={t("Note (why), kept in the history")} value={note} onChange={(e) => setNote(e.target.value)} />
            {admin && (
              <label className="text-xs text-zinc-500">{t("Days to extend by")}
                <input className={inputCls} inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
              </label>
            )}
          </div>
          <ul className="space-y-2">
            {ledger.memberships.map((m) => (
              <li key={m.name} className="rounded-lg border border-zinc-200 p-2">
                <MembershipLine m={m} />
                {m.frozen_on && <p className="text-xs text-zinc-500">{t("Frozen since {v0}", { v0: m.frozen_on })}</p>}
                <div className="mt-1 flex flex-wrap gap-3">
                  {m.status === "Active" && (
                    <button type="button" disabled={busy} className="underline" onClick={() => void act("freeze_membership", { membership: m.name, note })}>{t("Freeze")}</button>
                  )}
                  {m.status === "Frozen" && (
                    <button type="button" disabled={busy} className="underline" onClick={() => void act("unfreeze_membership", { membership: m.name, note })}>{t("Unfreeze")}</button>
                  )}
                  {admin && (
                    <button type="button" disabled={busy} className="underline" onClick={() => void act("extend_membership", { membership: m.name, days: Number(days) || 0, note })}>
                      {t("Extend by {n} days", { n: Number(days) || 0 })}
                    </button>
                  )}
                  <button type="button" disabled={busy} className="underline" onClick={() => void act("renew_membership", { membership: m.name, mode })}>{t("Renew")}</button>
                </div>
                <MemberActions m={m} customers={customers.filter((c) => c.name !== customer)} admin={admin} busy={busy} act={act} note={note} />
              </li>
            ))}
          </ul>
          <table className="w-full text-left">
            <thead className="text-xs uppercase text-zinc-400">
              <tr><th className="py-1">{t("Date")}</th><th>{t("What")}</th><th className="text-right">{t("Charged")}</th><th className="text-right">{t("Paid")}</th><th /></tr>
            </thead>
            <tbody>
              {ledger.entries.map((e) => (
                <tr key={e.ref} className="border-t border-zinc-100">
                  <td className="py-1.5">{e.at.slice(0, 10)}</td>
                  <td>
                    {t(e.kind)} · {e.detail}
                    {e.visits_left != null ? ` · ${t("{n} visits left", { n: e.visits_left })}` : ""}
                    {e.status && e.status !== "Active" ? ` · ${t(e.status)}` : ""}
                  </td>
                  <td className="text-right tabular-nums">{e.charged ? fmtMoney(e.charged) : "-"}</td>
                  <td className="text-right tabular-nums">{e.paid ? fmtMoney(e.paid) : "-"}</td>
                  <td className="text-right">
                    {e.paid > 0 && <button type="button" className="underline" onClick={() => onReceipt(e.ref)}>{t("Receipt")}</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-zinc-600">
            {t("Charged {v0} · paid {v1} · owed {v2}", {
              v0: String(fmtMoney(ledger.charged)), v1: String(fmtMoney(ledger.paid)), v2: String(fmtMoney(ledger.owed)),
            })}
          </p>
        </div>
      )}
    </div>
  )
}

// ── Membership plans ─────────────────────────────────────────────────────────

function Plans({ property, plans, facilities, admin, reload, onError }: {
  property: string; plans: Plan[]; facilities: Facility[]; admin: boolean
  reload: () => void; onError: (e: string) => void
}) {
  const { t } = useT()
  const [name, setName] = useState("")
  const [period, setPeriod] = useState("Month")
  const [price, setPrice] = useState("0")
  const [visits, setVisits] = useState("0")
  const [people, setPeople] = useState("1")
  const [limitPer, setLimitPer] = useState("Each person")
  const [opens, setOpens] = useState<string[]>([])
  const { busy, run } = useRun(onError, undefined, reload)
  const facName = (n: string) => facilities.find((f) => f.name === n)?.facility_name ?? n
  return (
    <div className="space-y-4">
      <ul className="grid gap-2 sm:grid-cols-2">
        {plans.map((p) => (
          <li key={p.name} className="rounded-2xl border border-zinc-200 bg-white p-3 text-sm">
            <div className="font-medium">{p.plan_name}</div>
            <div className="text-zinc-500">
              {t(p.period)} · {fmtMoney(p.price)} · {p.visit_limit ? t("{n} visits", { n: p.visit_limit }) : t("Unlimited visits")}
            </div>
            <div className="text-zinc-500">{p.facilities.length ? p.facilities.map(facName).join(", ") : t("Every facility")}</div>
            {(p.members_allowed ?? 0) > 1 && (
              <div className="text-zinc-500">
                {t("Family: covers {n} people", { n: p.members_allowed ?? 0 })}
                {p.visit_limit ? " · " + (p.visit_limit_per === "Whole family" ? t("visits shared by the family") : t("visits for each person")) : ""}
              </div>
            )}
          </li>
        ))}
        {!plans.length && <li className="text-sm text-zinc-400">{t("No plans yet.")}</li>}
      </ul>
      {admin && (
        <div className={card}>
          <h2 className="text-sm font-semibold">{t("Add plan")}</h2>
          <div className="grid gap-2 sm:grid-cols-2">
            <input className={inputCls} placeholder={t("Plan name")} value={name} onChange={(e) => setName(e.target.value)} />
            <select className={inputCls} value={period} onChange={(e) => setPeriod(e.target.value)} aria-label={t("Valid for")}>
              {["Day", "Week", "Month", "Year"].map((p) => <option key={p} value={p}>{t(p)}</option>)}
            </select>
            <label className="text-xs text-zinc-500">{t("Plan price")}
              <input className={inputCls} inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} />
            </label>
            <label className="text-xs text-zinc-500">{t("Visits (10, 20, 30 ... or 0 for unlimited)")}
              <input className={inputCls} inputMode="numeric" value={visits} onChange={(e) => setVisits(e.target.value)} />
            </label>
            <label className="text-xs text-zinc-500">{t("People covered (2 or more: a family plan)")}
              <input className={inputCls} inputMode="numeric" value={people} onChange={(e) => setPeople(e.target.value)} />
            </label>
            {Number(people) > 1 && (
              <label className="text-xs text-zinc-500">{t("The visit limit is for")}
                <select className={inputCls} value={limitPer} onChange={(e) => setLimitPer(e.target.value)}>
                  <option value="Each person">{t("Each person")}</option>
                  <option value="Whole family">{t("The whole family, shared")}</option>
                </select>
              </label>
            )}
          </div>
          <fieldset className="flex flex-wrap gap-3 text-sm">
            <legend className="mb-1 text-zinc-500">{t("Opens (none ticked: every facility)")}</legend>
            {facilities.map((f) => (
              <label key={f.name} className="flex items-center gap-1.5">
                <input type="checkbox" checked={opens.includes(f.name)}
                  onChange={(e) => setOpens((cur) => e.target.checked ? [...cur, f.name] : cur.filter((x) => x !== f.name))} />
                {f.facility_name}
              </label>
            ))}
          </fieldset>
          <button type="button" disabled={busy || !name} className={secondary}
            onClick={() => void run(async () => {
              await call("kamra.recreation.save_plan", {
                property, plan_name: name, period, price: Number(price) || 0,
                visit_limit: Number(visits) || 0, facilities: JSON.stringify(opens),
                members_allowed: Number(people) || 0, visit_limit_per: limitPer,
              })
              setName("")
              setOpens([])
            })}>
            {t("Add plan")}
          </button>
        </div>
      )}
    </div>
  )
}

// ── Treatments & therapists ──────────────────────────────────────────────────

function TreatmentsAndTherapists({ property, facilities, admin, onError }: {
  property: string; facilities: Facility[]; admin: boolean; onError: (e: string) => void
}) {
  const { t } = useT()
  const [spa, setSpa] = useState<Spa>({ treatments: [], therapists: [] })
  const [day, setDay] = useState(() => todayPlus(0))
  const [tick, setTick] = useState(0)
  const [category, setCategory] = useState("")
  const [kind, setKind] = useState("Treatment")
  const [includes, setIncludes] = useState<string[]>([])
  const [name, setName] = useState("")
  const [minutes, setMinutes] = useState("60")
  const [price, setPrice] = useState("0")
  const [room, setRoom] = useState(facilities.find((f) => f.category === "Spa")?.name ?? facilities[0]?.name ?? "")
  const [therapist, setTherapist] = useState("")
  const load = useCallback(() => {
    call<Spa>("kamra.recreation.spa_setup", { property }).then(setSpa).catch((e) => onError(serverError(e)))
    setTick((n) => n + 1)
  }, [property, onError])
  useEffect(load, [load])
  const { busy, run } = useRun(onError, undefined, load)
  const facName = (n: string | null) => facilities.find((f) => f.name === n)?.facility_name ?? ""
  const trName = (n: string) => spa.treatments.find((x) => x.name === n)?.treatment_name ?? n
  const categories = [...new Set(spa.treatments.map((x) => x.category ?? ""))]
  return (
    <div className="space-y-4">
      <div className={card + " text-sm"}>
        <h2 className="font-semibold">{t("Treatments")}</h2>
        {categories.map((c) => (
          <div key={c}>
            <div className="mt-2 text-xs font-medium uppercase text-zinc-400">{c || t("No category")}</div>
            <ul className="divide-y divide-zinc-100">
              {spa.treatments.filter((x) => (x.category ?? "") === c).map((x) => (
                <li key={x.name} className="py-1.5">
                  {x.treatment_name}{x.kind && x.kind !== "Treatment" ? ` (${x.kind === "Package" ? t("package") : t("add-on")})` : ""}
                  {" · "}{x.duration} min · {fmtMoney(x.price)}{x.facility ? ` · ${facName(x.facility)}` : ""}
                  {x.includes.length > 0 && <span className="text-zinc-500"> · {x.includes.map(trName).join(" + ")}</span>}
                </li>
              ))}
            </ul>
          </div>
        ))}
        {!spa.treatments.length && <p className="py-1.5 text-zinc-400">{t("No treatments yet.")}</p>}
      </div>
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold">{t("Therapists' day")}</h2>
          <input type="date" className={inputCls + " max-w-44"} value={day} onChange={(e) => e.target.value && setDay(e.target.value)} aria-label={t("Day")} />
        </div>
        <TherapistDay property={property} day={day} onError={onError} refresh={tick} />
      </div>
      {admin && spa.therapists.length > 0 && (
        <TherapistSetup property={property} therapists={spa.therapists} treatments={spa.treatments} run={run} busy={busy} />
      )}
      {admin && (
        <div className={card}>
          <h2 className="text-sm font-semibold">{t("Treatments and therapists")}</h2>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            <input className={inputCls} placeholder={t("Treatment name")} value={name} onChange={(e) => setName(e.target.value)} />
            <input className={inputCls} placeholder={t("Category (Massage, Face, ...)")} value={category} onChange={(e) => setCategory(e.target.value)} list="rec-categories" />
            <datalist id="rec-categories">{categories.filter(Boolean).map((c) => <option key={c} value={c} />)}</datalist>
            <select className={inputCls} value={kind} onChange={(e) => setKind(e.target.value)} aria-label={t("Kind")}>
              <option value="Treatment">{t("Treatment")}</option>
              <option value="Package">{t("Package of treatments")}</option>
              <option value="Add-on">{t("Add-on to a treatment")}</option>
            </select>
            {kind !== "Package" && (
              <input className={inputCls} placeholder={t("Minutes")} inputMode="numeric" value={minutes} onChange={(e) => setMinutes(e.target.value)} />
            )}
            <input className={inputCls} placeholder={t("Price")} inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} />
            <select className={inputCls} value={room} onChange={(e) => setRoom(e.target.value)} aria-label={t("Treatment room")}>
              {facilities.map((f) => <option key={f.name} value={f.name}>{f.facility_name}</option>)}
            </select>
          </div>
          {kind === "Package" && (
            <fieldset className="flex flex-wrap gap-3 text-sm">
              <legend className="mb-1 text-zinc-500">{t("Includes (its minutes are theirs added up)")}</legend>
              {spa.treatments.filter((x) => !x.kind || x.kind === "Treatment").map((x) => (
                <label key={x.name} className="flex items-center gap-1.5">
                  <input type="checkbox" checked={includes.includes(x.name)}
                    onChange={(e) => setIncludes((cur) => e.target.checked ? [...cur, x.name] : cur.filter((i) => i !== x.name))} />
                  {x.treatment_name}
                </label>
              ))}
            </fieldset>
          )}
          <button type="button" disabled={busy || !name} className={secondary}
            onClick={() => void run(async () => {
              await call("kamra.recreation.save_treatment", {
                property, treatment_name: name, duration: Number(minutes) || (kind === "Add-on" ? 0 : 60),
                price: Number(price) || 0, facility: kind === "Add-on" ? undefined : room || undefined,
                category: category || undefined, kind, includes: JSON.stringify(includes),
              })
              setName("")
              setIncludes([])
            })}>
            {t("Add treatment")}
          </button>
          <input className={inputCls} placeholder={t("Therapist name")} value={therapist} onChange={(e) => setTherapist(e.target.value)} />
          <button type="button" disabled={busy || !therapist} className={secondary}
            onClick={() => void run(async () => {
              await call("kamra.recreation.save_therapist", { property, therapist_name: therapist })
              setTherapist("")
            })}>
            {t("Add therapist")}
          </button>
        </div>
      )}
    </div>
  )
}

// ── Reports ──────────────────────────────────────────────────────────────────

interface ReportData {
  from_date: string; to_date: string
  attendance: { total: number; by_day: Record<string, number> }
  by_facility: Record<string, { visits: number; revenue: number }>
  use: { guest: number; external: number }
  revenue: { guest: number; external: number; membership: number; external_total: number }
  memberships: { active: number; expired: number; expiring_soon: Expiring[] }
}

function Report({ property, onError }: { property: string; onError: (e: string) => void }) {
  const { t } = useT()
  const today = todayPlus(0)
  const [from, setFrom] = useState(today.slice(0, 8) + "01")
  const [to, setTo] = useState(today)
  const [data, setData] = useState<ReportData | null>(null)
  useEffect(() => {
    call<ReportData>("kamra.recreation.report", { property, from_date: from, to_date: to })
      .then(setData).catch((e) => onError(serverError(e)))
  }, [property, from, to, onError])
  return (
    <div className="space-y-3 rounded-2xl border border-zinc-200 bg-white p-4 text-sm">
      <div className="flex flex-wrap gap-2">
        <input type="date" className={inputCls + " max-w-44"} value={from} onChange={(e) => setFrom(e.target.value)} aria-label={t("From")} />
        <input type="date" className={inputCls + " max-w-44"} value={to} onChange={(e) => setTo(e.target.value)} aria-label={t("To")} />
      </div>
      {data && (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Figure label={t("Visits")} value={String(data.attendance.total)} />
            <Figure label={t("Hotel guests / outside")} value={`${data.use.guest} / ${data.use.external}`} />
            <Figure label={t("Active memberships")} value={String(data.memberships.active)} />
            <Figure label={t("Expired memberships")} value={String(data.memberships.expired)} />
            <Figure label={t("Revenue from guests (folio)")} value={String(fmtMoney(data.revenue.guest))} />
            <Figure label={t("Walk-in payments")} value={String(fmtMoney(data.revenue.external))} />
            <Figure label={t("Membership fees")} value={String(fmtMoney(data.revenue.membership))} />
            <Figure label={t("Outside customers in all")} value={String(fmtMoney(data.revenue.external_total))} />
          </div>
          <table className="w-full text-left">
            <thead className="text-xs uppercase text-zinc-400">
              <tr><th className="py-1">{t("Facility")}</th><th className="text-right">{t("Visits")}</th><th className="text-right">{t("Revenue")}</th></tr>
            </thead>
            <tbody>
              {Object.entries(data.by_facility).map(([name, f]) => (
                <tr key={name} className="border-t border-zinc-100">
                  <td className="py-1.5">{name}</td>
                  <td className="text-right tabular-nums">{f.visits}</td>
                  <td className="text-right tabular-nums">{fmtMoney(f.revenue)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.memberships.expiring_soon.length > 0 && <ExpiringList rows={data.memberships.expiring_soon} />}
          <p className="text-xs text-zinc-400">
            {t("Attendance by day")}: {Object.entries(data.attendance.by_day).map(([d, n]) => `${d.slice(5)} ${n}`).join(" · ") || "-"}
          </p>
        </>
      )}
    </div>
  )
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-zinc-200 bg-white px-3 py-2">
      <div className="text-xs text-zinc-400">{label}</div>
      <div className="text-base font-semibold tabular-nums">{value}</div>
    </div>
  )
}

interface ReceiptData {
  number: string; who: string; item: string; date: string; amount: number; tax: number; rounding: number; total: number
  paid_by: string; note: string
  property: { property_name?: string; address?: string; city?: string }
}

/** A walk-in's or a membership's receipt, to print. Not a tax invoice. */
function Receipt({ name, onClose }: { name: string; onClose: () => void }) {
  const { t } = useT()
  const [r, setR] = useState<ReceiptData | null>(null)
  useEffect(() => { call<ReceiptData>("kamra.recreation.receipt", { name }).then(setR).catch(() => setR(null)) }, [name])
  if (!r) return null
  return (
    <div className="rounded-2xl border border-zinc-300 bg-white p-4 text-sm print:border-0">
      <div className="font-semibold">{r.property.property_name}</div>
      <div className="text-xs text-zinc-500">{[r.property.address, r.property.city].filter(Boolean).join(", ")}</div>
      <div className="mt-2 flex justify-between"><span>{t("Receipt")} {r.number}</span><span>{r.date}</span></div>
      <div className="mt-1">{r.who}</div>
      <div className="mt-1 flex justify-between"><span>{r.item}</span><b className="tabular-nums">{fmtMoney(r.amount)}</b></div>
      {r.tax ? (
        <>
          <div className="flex justify-between"><span>{t("Tax")}</span><span className="tabular-nums">{fmtMoney(r.tax)}</span></div>
          {r.rounding ? <div className="flex justify-between"><span>{t("Rounding")}</span><span className="tabular-nums">{fmtMoney(r.rounding)}</span></div> : null}
          <div className="flex justify-between"><span>{t("Total")}</span><b className="tabular-nums">{fmtMoney(r.total)}</b></div>
        </>
      ) : null}
      <div className="text-zinc-500">{t("Paid by {v0}", { v0: t(r.paid_by) })}</div>
      <p className="mt-2 text-xs text-zinc-500">{r.note}</p>
      <div className="mt-3 flex gap-3 print:hidden">
        <button type="button" className="underline" onClick={() => window.print()}>{t("Print")}</button>
        <button type="button" className="underline" onClick={onClose}>{t("Close")}</button>
      </div>
    </div>
  )
}
