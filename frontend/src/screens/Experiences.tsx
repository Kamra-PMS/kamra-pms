/** Experience bookings: tours, excursions, classes and transfers that run at
 *  set times with a number of places. Sessions are added on Schedule; a hotel
 *  guest's booking goes on their room bill when they turn up, a walk-in pays
 *  at the desk with the tax a guest's bill would add. The price list
 *  (Experience) is the same one Revenue > Experiences edits: shown here on
 *  Catalogue. An experience with no sessions still sells as a plain add-on. */

import { useCallback, useEffect, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { call, getCurrentProperty, serverError } from "../lib/api"
import { listResource } from "../lib/resource"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import { fmtMoney, locale } from "../lib/money"
import { addDays, todayPlus } from "../lib/stay"
import { ResourceScreen } from "../components/ResourceScreen"
import { experiencesConfig } from "./configs"

interface Session {
  name: string
  experience: string
  experience_name: string
  starts_at: string
  ends_at: string
  capacity: number
  taken: number
  left: number
  guide: string | null
  operator: string | null
  meeting_point: string | null
  status: string
}
interface Booking {
  name: string
  session: string
  experience_name: string
  starts_at: string
  reservation: string | null
  who: string
  adults: number
  children: number
  status: string
  payment: string
  amount: number
  tax: number
  rounding: number
  cancel_fee: number
  refunded: number
}
interface Overview { sessions: number; booked: number; left: number; bookings: number; revenue: number; upcoming: Session[] }
interface Experience { name: string; experience_name: string; capacity_default: number | null }
interface Stay { name: string; guest_name: string; room: string | null; room__room_number: string | null }
type Tab = "today" | "schedule" | "bookings" | "catalogue"
const TABS: Tab[] = ["today", "schedule", "bookings", "catalogue"]
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

const inputCls =
  "w-full min-w-0 rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
const card = "space-y-2 rounded-2xl border border-zinc-200 bg-white p-4"
const primary = "rounded-lg bg-zinc-900 px-3 py-2 text-sm text-white disabled:opacity-50"
const secondary = "rounded-lg border border-zinc-300 px-3 py-2 text-sm disabled:opacity-50"

const when = (iso: string) => iso.slice(0, 16).replace("T", " ")
const hhmm = (iso: string) => iso.slice(11, 16)

export default function Experiences() {
  const { t } = useT()
  const [params, setParams] = useSearchParams()
  const tab = (TABS as string[]).includes(params.get("tab") ?? "") ? (params.get("tab") as Tab) : "today"
  const property = getCurrentProperty()
  const [error, setError] = useState("")
  const labels: Record<Tab, string> = {
    today: t("Today"), schedule: t("Schedule"), bookings: t("Bookings"), catalogue: t("Catalogue"),
  }
  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4">
      <h1 className="text-lg font-semibold text-zinc-900">{t("Experience bookings")}</h1>
      <p className="text-sm text-zinc-500">
        {t("Tours, excursions, classes and transfers that run at set times. A hotel guest's booking goes on their room bill when they turn up. Gym, pool and spa stay in Recreation.")}
      </p>
      <nav className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 text-sm" role="tablist">
        {TABS.map((k) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k}
            className={"shrink-0 rounded-lg border px-3 py-2 " + (tab === k ? "border-zinc-900 bg-zinc-900 text-white" : "border-zinc-300 bg-white")}
            onClick={() => { setError(""); setParams({ tab: k }, { replace: true }) }}>
            {labels[k]}
          </button>
        ))}
      </nav>
      {error && <p className="text-sm text-red-700" role="alert">{error}</p>}
      {tab === "today" && <Today property={property} onError={setError} />}
      {tab === "schedule" && <Schedule property={property} onError={setError} />}
      {tab === "bookings" && <Bookings property={property} onError={setError} />}
      {tab === "catalogue" && (
        <div className="space-y-2" data-tour="experience-catalogue">
          <p className="text-sm text-zinc-500">
            {t("The same price list as Revenue > Experiences.")}{" "}
            <Link className="text-brand-700 underline" to="/experiences">{t("Open it there")}</Link>
          </p>
          <ResourceScreen config={experiencesConfig} />
        </div>
      )}
    </div>
  )
}

function Figure({ label, value }: Readonly<{ label: string; value: string }>) {
  return (
    <div className="rounded-xl border border-zinc-200 bg-white p-3">
      <div className="text-xs text-zinc-500">{label}</div>
      <div className="text-lg font-semibold text-zinc-900">{value}</div>
    </div>
  )
}

function Today({ property, onError }: Readonly<{ property: string; onError: (e: string) => void }>) {
  const { t } = useT()
  const [data, setData] = useState<Overview | null>(null)
  const [booking, setBooking] = useState<Session | null>(null)
  const load = useCallback(() => {
    call<Overview>("kamra.experiences.overview", { property }).then(setData).catch((e) => onError(serverError(e)))
  }, [property, onError])
  useEffect(load, [load])
  if (!data) return null
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Figure label={t("Sessions today")} value={String(data.sessions)} />
        <Figure label={t("Places booked")} value={String(data.booked)} />
        <Figure label={t("Places left")} value={String(data.left)} />
        <Figure label={t("Experience revenue today")} value={String(fmtMoney(data.revenue))} />
      </div>
      <SessionList sessions={data.upcoming} onBook={setBooking} empty={t("No sessions today. Add them on Schedule.")} />
      {booking && <BookForm session={booking} property={property} onError={onError}
        onDone={() => { setBooking(null); load() }} />}
      <BookingList property={property} day={todayPlus(0)} days={1} onError={onError} reloadKey={data.booked} />
    </div>
  )
}

function SessionList({ sessions, onBook, empty }: Readonly<{
  sessions: Session[]; onBook: (s: Session) => void; empty: string
}>) {
  const { t } = useT()
  const { allowed } = useAuth()
  const canBook = allowed("Experience Booking", "create", ["Front Desk", "Hotel Admin"])
  if (!sessions.length) return <p className="text-sm text-zinc-400">{empty}</p>
  return (
    <ul className="divide-y divide-zinc-100 rounded-2xl border border-zinc-200 bg-white">
      {sessions.map((s, i) => (
        <li key={s.name} className="flex flex-wrap items-center gap-3 p-3">
          <div className="min-w-0 flex-1">
            <div className="text-sm font-medium">{s.experience_name}</div>
            <div className="text-xs text-zinc-500">
              {when(s.starts_at)}-{hhmm(s.ends_at)}
              {s.meeting_point ? ` · ${s.meeting_point}` : ""}
              {s.guide ? ` · ${s.guide}` : ""}
              {s.operator ? ` · ${s.operator}` : ""}
            </div>
          </div>
          <span className="text-xs text-zinc-600">
            {t("{left} of {capacity} places left", { left: s.left, capacity: s.capacity })}
          </span>
          {s.status !== "Scheduled" && <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs">{t(s.status)}</span>}
          {canBook && s.status === "Scheduled" && s.left > 0 && (
            <button type="button" className={secondary} data-tour={i === 0 ? "experience-book" : undefined}
              onClick={() => onBook(s)}>{t("Book")}</button>
          )}
        </li>
      ))}
    </ul>
  )
}

function BookForm({ session, property, onError, onDone }: Readonly<{
  session: Session; property: string; onError: (e: string) => void; onDone: () => void
}>) {
  const { t } = useT()
  const [stays, setStays] = useState<Stay[]>([])
  const [reservation, setReservation] = useState("")
  const [who, setWho] = useState("")
  const [phone, setPhone] = useState("")
  const [adults, setAdults] = useState(1)
  const [children, setChildren] = useState(0)
  const [payNow, setPayNow] = useState(true)
  const [mode, setMode] = useState("Cash")
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    listResource("Reservation", {
      fields: ["name", "guest_name", "room", "room.room_number as room__room_number"],
      filters: [["property", "=", property], ["status", "=", "Checked In"]],
      limit: 200,
    }).then((r) => setStays(r as unknown as Stay[])).catch(() => setStays([]))
  }, [property])
  const submit = () => {
    setBusy(true)
    call("kamra.experiences.book", {
      session: session.name, adults, children, reservation: reservation || null,
      who: reservation ? null : who, phone: reservation ? null : phone,
      pay_now: !reservation && payNow ? 1 : 0, mode,
    }).then(onDone).catch((e) => onError(serverError(e))).finally(() => setBusy(false))
  }
  return (
    <div className={card}>
      <div className="text-sm font-medium">{t("Book {name}", { name: session.experience_name })} · {when(session.starts_at)}</div>
      <label className="block text-sm">{t("Hotel guest")}
        <select className={inputCls} value={reservation} onChange={(e) => setReservation(e.target.value)}>
          <option value="">{t("Walk-in (not staying)")}</option>
          {stays.map((s) => <option key={s.name} value={s.name}>{s.guest_name}{s.room ? ` · ${s.room__room_number || s.room}` : ""}</option>)}
        </select>
      </label>
      {!reservation && (
        <div className="grid gap-2 sm:grid-cols-2">
          <input className={inputCls} placeholder={t("Name")} aria-label={t("Name")} value={who} onChange={(e) => setWho(e.target.value)} />
          <input className={inputCls} placeholder={t("Phone")} aria-label={t("Phone")} value={phone} onChange={(e) => setPhone(e.target.value)} />
        </div>
      )}
      <div className="grid grid-cols-2 gap-2">
        <label className="text-sm">{t("Adults")}
          <input className={inputCls} type="number" min={0} value={adults} onChange={(e) => setAdults(Number(e.target.value))} />
        </label>
        <label className="text-sm">{t("Children")}
          <input className={inputCls} type="number" min={0} value={children} onChange={(e) => setChildren(Number(e.target.value))} />
        </label>
      </div>
      {reservation ? (
        <p className="text-xs text-zinc-500">{t("Charged to the room bill when they check in to the experience.")}</p>
      ) : (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={payNow} onChange={(e) => setPayNow(e.target.checked)} />{t("Pays now")}
          </label>
          {payNow && (
            <select className={inputCls + " w-auto"} value={mode} onChange={(e) => setMode(e.target.value)} aria-label={t("Payment mode")}>
              {["Cash", "Card", ...(locale().instant_payment_modes ?? [])].map((m) => <option key={m} value={m}>{t(m)}</option>)}
            </select>
          )}
        </div>
      )}
      <div className="flex gap-2">
        <button type="button" className={primary} disabled={busy || (!reservation && !who.trim())} onClick={submit}>{t("Book")}</button>
        <button type="button" className={secondary} onClick={onDone}>{t("Close")}</button>
      </div>
    </div>
  )
}

function BookingList({ property, day, days, onError, reloadKey }: Readonly<{
  property: string; day: string; days: number; onError: (e: string) => void; reloadKey?: unknown
}>) {
  const { t } = useT()
  const { allowed } = useAuth()
  const canWrite = allowed("Experience Booking", "write", ["Front Desk", "Hotel Admin"])
  const [rows, setRows] = useState<Booking[]>([])
  const [busy, setBusy] = useState("")
  const load = useCallback(() => {
    call<Booking[]>("kamra.experiences.bookings", { property, day, days }).then(setRows).catch((e) => onError(serverError(e)))
  }, [property, day, days, onError])
  useEffect(load, [load, reloadKey])
  const act = (method: string, booking: string, extra: Record<string, unknown> = {}) => {
    setBusy(booking)
    call(`kamra.experiences.${method}`, { booking, ...extra }).then(load)
      .catch((e) => onError(serverError(e))).finally(() => setBusy(""))
  }
  if (!rows.length) return <p className="text-sm text-zinc-400">{t("No bookings.")}</p>
  return (
    <ul className="divide-y divide-zinc-100 rounded-2xl border border-zinc-200 bg-white">
      {rows.map((b) => {
        const open = b.status === "Pending" || b.status === "Confirmed"
        const total = b.amount + b.tax + b.rounding
        return (
          <li key={b.name} className="flex flex-wrap items-center gap-2 p-3 text-sm">
            <div className="min-w-0 flex-1">
              <div className="font-medium">{b.who} · {b.experience_name}</div>
              <div className="text-xs text-zinc-500">
                {when(b.starts_at)} · {t("{adults} adults, {children} children", { adults: b.adults, children: b.children })}
                {" · "}{fmtMoney(total)} · {t(b.payment)}
                {b.cancel_fee ? ` · ${t("Fee {amount}", { amount: fmtMoney(b.cancel_fee) })}` : ""}
                {b.refunded ? ` · ${t("Refunded {amount}", { amount: fmtMoney(b.refunded) })}` : ""}
              </div>
            </div>
            <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs">{t(b.status)}</span>
            {canWrite && open && (
              <>
                {b.status === "Pending" && <button type="button" className={secondary} disabled={!!busy} onClick={() => act("confirm", b.name)}>{t("Confirm")}</button>}
                <button type="button" className={secondary} disabled={!!busy} onClick={() => act("check_in", b.name)}>{t("Check in")}</button>
                <button type="button" className={secondary} disabled={!!busy} onClick={() => act("cancel", b.name)}>{t("Cancel")}</button>
                <button type="button" className={secondary} disabled={!!busy} onClick={() => act("cancel", b.name, { no_show: 1 })}>{t("No show")}</button>
              </>
            )}
            {canWrite && b.payment === "Unpaid" && (open ? total > 0 : b.cancel_fee > 0) && (
              <button type="button" className={secondary} disabled={!!busy} onClick={() => act("pay", b.name)}>{t("Take payment")}</button>
            )}
          </li>
        )
      })}
    </ul>
  )
}

function Schedule({ property, onError }: Readonly<{ property: string; onError: (e: string) => void }>) {
  const { t } = useT()
  const { allowed } = useAuth()
  const canAdd = allowed("Experience Session", "create", ["Hotel Admin", "Revenue Manager"])
  const [day, setDay] = useState(todayPlus(0))
  const [days, setDays] = useState(1)
  const [rows, setRows] = useState<Session[]>([])
  const [adding, setAdding] = useState(false)
  const [booking, setBooking] = useState<Session | null>(null)
  const load = useCallback(() => {
    call<Session[]>("kamra.experiences.schedule", { property, day, days }).then(setRows).catch((e) => onError(serverError(e)))
  }, [property, day, days, onError])
  useEffect(load, [load])
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={secondary} onClick={() => setDay(addDays(day, -days))} aria-label={t("Earlier")}>‹</button>
        <input type="date" className={inputCls + " w-auto"} value={day} onChange={(e) => setDay(e.target.value)} aria-label={t("Date")} />
        <button type="button" className={secondary} onClick={() => setDay(addDays(day, days))} aria-label={t("Later")}>›</button>
        <button type="button" className={days === 1 ? primary : secondary} onClick={() => setDays(1)}>{t("Day")}</button>
        <button type="button" className={days === 7 ? primary : secondary} onClick={() => setDays(7)}>{t("Week")}</button>
        {canAdd && (
          <button type="button" className={primary + " ml-auto"} data-tour="experience-add-session"
            onClick={() => setAdding(true)}>{t("Add session")}</button>
        )}
      </div>
      {adding && <SessionForm property={property} day={day} onError={onError}
        onDone={() => { setAdding(false); load() }} />}
      <SessionList sessions={rows} onBook={setBooking} empty={t("No sessions in this period.")} />
      {booking && <BookForm session={booking} property={property} onError={onError}
        onDone={() => { setBooking(null); load() }} />}
    </div>
  )
}

function SessionForm({ property, day, onError, onDone }: Readonly<{
  property: string; day: string; onError: (e: string) => void; onDone: () => void
}>) {
  const { t } = useT()
  const [list, setList] = useState<Experience[]>([])
  const [experience, setExperience] = useState("")
  const [start, setStart] = useState(`${day}T09:00`)
  const [end, setEnd] = useState(`${day}T11:00`)
  const [capacity, setCapacity] = useState("")
  const [guide, setGuide] = useState("")
  const [operator, setOperator] = useState("")
  const [meeting, setMeeting] = useState("")
  const [repeat, setRepeat] = useState<number[]>([])
  const [until, setUntil] = useState("")
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    listResource("Experience", {
      fields: ["name", "experience_name", "capacity_default"],
      filters: [["property", "=", property], ["disabled", "=", 0], ["posts_as", "=", "Charge"]],
      limit: 500,
    }).then((r) => setList(r as unknown as Experience[])).catch(() => setList([]))
  }, [property])
  const submit = () => {
    setBusy(true)
    call("kamra.experiences.save_session", {
      property, experience, starts_at: start.replace("T", " "), ends_at: end.replace("T", " "),
      capacity: capacity ? Number(capacity) : null, guide, operator, meeting_point: meeting,
      repeat_days: repeat.length && until ? repeat : null, repeat_until: repeat.length && until ? until : null,
    }).then(onDone).catch((e) => onError(serverError(e))).finally(() => setBusy(false))
  }
  return (
    <div className={card}>
      <label className="block text-sm">{t("Experience")}
        <select className={inputCls} value={experience} onChange={(e) => setExperience(e.target.value)}>
          <option value="">{t("Choose")}</option>
          {list.map((x) => <option key={x.name} value={x.name}>{x.experience_name}</option>)}
        </select>
      </label>
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="text-sm">{t("Starts")}
          <input type="datetime-local" className={inputCls} value={start} onChange={(e) => setStart(e.target.value)} />
        </label>
        <label className="text-sm">{t("Ends")}
          <input type="datetime-local" className={inputCls} value={end} onChange={(e) => setEnd(e.target.value)} />
        </label>
        <label className="text-sm">{t("Places")}
          <input type="number" min={1} className={inputCls} value={capacity} onChange={(e) => setCapacity(e.target.value)}
            placeholder={String(list.find((x) => x.name === experience)?.capacity_default || 1)} />
        </label>
        <label className="text-sm">{t("Meeting point")}
          <input className={inputCls} value={meeting} onChange={(e) => setMeeting(e.target.value)} />
        </label>
        <label className="text-sm">{t("Guide")}
          <input className={inputCls} value={guide} onChange={(e) => setGuide(e.target.value)} />
        </label>
        <label className="text-sm">{t("Outside operator")}
          <input className={inputCls} value={operator} onChange={(e) => setOperator(e.target.value)} />
        </label>
      </div>
      <fieldset className="text-sm">
        <legend>{t("Repeat on")}</legend>
        <div className="mt-1 flex flex-wrap gap-2">
          {WEEKDAYS.map((d, i) => (
            <label key={d} className="flex items-center gap-1">
              <input type="checkbox" checked={repeat.includes(i)}
                onChange={(e) => setRepeat(e.target.checked ? [...repeat, i] : repeat.filter((x) => x !== i))} />
              {t(d)}
            </label>
          ))}
        </div>
        {repeat.length > 0 && (
          <label className="mt-2 block">{t("Until")}
            <input type="date" className={inputCls} value={until} onChange={(e) => setUntil(e.target.value)} />
          </label>
        )}
      </fieldset>
      <div className="flex gap-2">
        <button type="button" className={primary} disabled={busy || !experience} onClick={submit}>{t("Save")}</button>
        <button type="button" className={secondary} onClick={onDone}>{t("Close")}</button>
      </div>
    </div>
  )
}

function Bookings({ property, onError }: Readonly<{ property: string; onError: (e: string) => void }>) {
  const { t } = useT()
  const [day, setDay] = useState(todayPlus(0))
  const [days, setDays] = useState(7)
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <input type="date" className={inputCls + " w-auto"} value={day} onChange={(e) => setDay(e.target.value)} aria-label={t("Date")} />
        <button type="button" className={days === 1 ? primary : secondary} onClick={() => setDays(1)}>{t("Day")}</button>
        <button type="button" className={days === 7 ? primary : secondary} onClick={() => setDays(7)}>{t("Week")}</button>
      </div>
      <BookingList property={property} day={day} days={days} onError={onError} />
    </div>
  )
}
