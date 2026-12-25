import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Link, useOutletContext } from "react-router-dom"
import type { ShellContext } from "../AppShell"
import {
  ArrowLeftRight, CalendarPlus, CalendarRange, ChevronDown, ChevronLeft, ChevronRight, ExternalLink,
  Inbox, Lock, LogIn, LogOut, Sparkles, Star,
} from "lucide-react"
import { useAuth } from "../lib/auth"
import { OUT_KINDS } from "../components/RoomDrawer"
import { amendStay, amendStayPreview, call, getCurrentProperty, type RepricePreview } from "../lib/api"
import { serverError } from "../lib/resource"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import { Sheet } from "../components/ui/sheet"
import { cn } from "../lib/utils"
import { parseDate, shiftDate } from "../lib/stay"
import { cur, moneyLocale } from "../lib/money"
import { useT, t as translate, uiDateLocale } from "../lib/i18n"
import CheckOutDialog from "../components/CheckOutDialog"
import CheckInDialog from "../components/CheckInDialog"
import RoomChangeDialog from "../components/RoomChangeDialog"
import HoldCountdown, { holdLeftText } from "../components/HoldCountdown"


/** The tape chart: rooms × dates, bookings as bars. Click a bar to open the
 *  stay panel (move room, change dates, check in / out); with a mouse, drag a
 *  bar to another room or drag its ends to change dates (in the hourly view,
 *  a day-use bar's hours). Every change goes
 *  through a confirm step and the server's own preview / guard. */

interface TapeBooking {
  name: string
  room: string
  guest_name: string
  /** Held / Pending Payment: an unconfirmed hold, drawn dashed */
  status: "Confirmed" | "Checked In" | "Held" | "Pending Payment"
  hold_seconds_left?: number | null
  check_in_date: string
  check_out_date: string
  is_day_use: 0 | 1
  vip?: 0 | 1
  source?: string
  booking_type?: string
  company?: string | null
  travel_agent?: string | null
  group_booking?: string | null
  planned_check_in_time?: string | null
  planned_check_out_time?: string | null
  /** left out for a user who doesn't handle money */
  balance_due?: number
  paid_total?: number
}

/** "14:30:00" → "14:30" for display. */
const hhmm = (t?: string | null) => (t ? String(t).slice(0, 5) : "")

interface TapeBlock {
  name: string
  reason: string
  from_date: string
  to_date: string
  note?: string | null
}

interface TapeRoom {
  name: string
  room_number: string
  room_type: string
  room_type_name?: string
  floor?: string | null
  housekeeping_status: string
  occupancy_status?: string
  bookings: TapeBooking[]
  blocks?: TapeBlock[]
}

/** The room's label on the tape: Occupied once a guest is checked in,
 *  otherwise its housekeeping state (Clean, Dirty, Out of Order). */
function RoomStatus({ room }: { room: { housekeeping_status: string; occupancy_status?: string } }) {
  const { t } = useT()
  const occupied = room.occupancy_status === "Occupied"
  let tone = "text-zinc-400"
  if (occupied) tone = "text-brand-700"
  else if (room.housekeeping_status === "Dirty") tone = "text-amber-600"
  else if (room.housekeeping_status === "Out of Order") tone = "text-rose-600"
  return (
    <span className={cn("ms-1.5 align-middle text-[9px] font-medium uppercase", tone)}>
      {occupied ? t("Occupied") : t(room.housekeeping_status)}
    </span>
  )
}

/** Who is coming - a visible marker on the bar + a label for the tooltip. */
function segment(b: TapeBooking): { label: string; dot: string; vip: boolean } {
  if (b.vip) return { label: "VIP", dot: "bg-amber-300", vip: true }
  if (b.booking_type === "Group" || b.group_booking)
    return { label: "Group", dot: "bg-sky-200", vip: false }
  if (b.booking_type === "Corporate" || b.company)
    return { label: "Corporate", dot: "bg-violet-300", vip: false }
  if (b.travel_agent)
    return { label: "Travel agent", dot: "bg-teal-300", vip: false }
  if (b.source === "OTA")
    return { label: "OTA", dot: "bg-orange-300", vip: false }
  if (b.source === "Walk-in")
    return { label: "Walk-in", dot: "bg-zinc-300", vip: false }
  return { label: b.source || "Direct", dot: "bg-white/70", vip: false }
}

interface PositionCell {
  date: string
  sold: number
  capacity: number
  occupancy: number
  limit: number
  overbooked: boolean
  premium_pct: number
  min_rate: number
}
interface Changeover {
  room: string
  room_number: string
  date: string
  out_res: string
  out_guest: string
  etd: string
  in_res: string
  in_guest: string
  eta: string
}
interface TapeData {
  start: string
  dates: string[]
  rooms: TapeRoom[]
  position: PositionCell[]
  conflicts: Changeover[]
}

interface HourlyBooking extends TapeBooking {
  overnight: 0 | 1
  from_hour?: string
  to_hour?: string
}
interface HourlyRoom {
  name: string
  room_number: string
  room_type: string
  room_type_name?: string
  housekeeping_status: string
  occupancy_status?: string
  bookings: HourlyBooking[]
}
interface HourlyData {
  date: string
  start_hour: number
  end_hour: number
  rooms: HourlyRoom[]
}
const hhmmToNum = (t?: string) => {
  if (!t) return 0
  const [h, m] = t.split(":").map(Number)
  return h + (m || 0) / 60
}

interface AllocProposal {
  reservation: string
  guest_name: string
  vip: 0 | 1
  room_type_name: string
  suggested_room: string
  room_number: string
  why: string
  needs_review: 0 | 1
}
interface AllocData {
  date: string
  proposals: AllocProposal[]
  unfittable: { reservation: string; guest_name: string; reason: string }[]
}

/** The views of the tape: how many days it shows, or one day by the hour.
 *  The choice is kept per user on this device. */
const VIEWS = [
  { id: "1", label: "Day" },
  { id: "7", label: "Week" },
  { id: "10", label: "10 days" },
  { id: "14", label: "14 days" },
  { id: "30", label: "Month" },
  { id: "hour", label: "Hourly" },
] as const
type View = (typeof VIEWS)[number]["id"]

/** A stay still waiting for the desk: no room yet, or an enquiry / payment hold. */
interface WaitingStay {
  name: string
  guest_name: string
  status: string
  room: string | null
  room_number: string | null
  room_type: string
  room_type_name: string
  check_in_date: string
  check_out_date: string
  is_day_use: 0 | 1
  hold_expires_on: string | null
}

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

/** Today on this device's calendar (YYYY-MM-DD). */
function todayIso() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

/** Whole days from `a` to `b` (YYYY-MM-DD). */
const dayDiff = (a: string, b: string) =>
  Math.round((new Date(b).getTime() - new Date(a).getTime()) / 86_400_000)

type DragMode = "move" | "start" | "end"
interface Drag {
  b: TapeBooking
  mode: DragMode
  x0: number
  y0: number
  dy: number
  days: number
  room: string
  active: boolean
  /** dragged from the waiting list: only a drop on a room counts */
  fromList?: boolean
}

export default function TapeChart() {
  const { t, tn } = useT()
  const [start, setStart] = useState(todayIso())
  const [data, setData] = useState<TapeData | null>(null)
  const [sel, setSel] = useState<TapeBooking | null>(null)
  const [checkingOut, setCheckingOut] = useState<string | null>(null)
  const [checkingIn, setCheckingIn] = useState<string | null>(null)
  // the room move dialog (price preview + reason), from the panel or a drop
  const [moving, setMoving] = useState<{
    reservation: string
    roomNumber: string | null
    initialRoom?: string
  } | null>(null)
  const [draft, setDraft] = useState({
    check_in: "", check_out: "", from_time: "", to_time: "",
  })
  const [datesOpen, setDatesOpen] = useState(false)
  // the day-use hours in the panel came from dragging the bar
  const [hoursMoved, setHoursMoved] = useState(false)
  const [datePreview, setDatePreview] = useState<RepricePreview | null>(null)
  const [drag, setDrag] = useState<Drag | null>(null)
  const dragRef = useRef<Drag | null>(null)
  const suppressClick = useRef(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [rtFilter, setRtFilter] = useState("")
  const { user, allowed } = useAuth()
  const viewKey = `kamra:tape-view:${user ?? ""}`
  const [view, setViewState] = useState<View>(() => {
    const v = localStorage.getItem(viewKey)
    return VIEWS.some((x) => x.id === v) ? (v as View) : "14"
  })
  const setView = (v: View) => {
    setViewState(v)
    localStorage.setItem(viewKey, v)
  }
  const mode = view === "hour" ? "hour" : "day"
  const DAYS = view === "hour" ? 1 : Number(view)
  const canBlock = allowed("Room Block", "manage_blocks", ["Front Desk", "Kamra Agent", "Hotel Admin", "System Manager", "Administrator"])
  // a click on a free night: choose New booking or Block room
  const [cellMenu, setCellMenu] = useState<{ x: number; y: number; room: TapeRoom; date: string } | null>(null)
  const [blocking, setBlocking] = useState<{ room: TapeRoom; from: string; to: string; kind: string; note: string } | null>(null)
  const [waiting, setWaiting] = useState<WaitingStay[]>([])
  const [listOpen, setListOpen] = useState(() => localStorage.getItem("kamra:tape-waiting") === "1")
  const [hourly, setHourly] = useState<HourlyData | null>(null)
  const [alloc, setAlloc] = useState<AllocData | null>(null)
  const [allocBusy, setAllocBusy] = useState(false)
  const [collapsed, setCollapsed] = useState<Set<string>>(() => {
    try {
      return new Set(JSON.parse(localStorage.getItem("kamra:tape-collapsed") || "[]"))
    } catch {
      return new Set()
    }
  })
  const toggleGroup = (name: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name)
      else next.add(name)
      localStorage.setItem("kamra:tape-collapsed", JSON.stringify([...next]))
      return next
    })

  const { refreshKey, canBook, openBooking: newBooking } = useOutletContext<ShellContext>()

  // rooms grouped by room type, honoring the filter (rooms arrive ordered)
  const groups = useMemo(() => {
    const out: { key: string; label: string; rooms: TapeRoom[] }[] = []
    for (const r of data?.rooms ?? []) {
      const label = r.room_type_name || r.room_type
      if (rtFilter && label !== rtFilter) continue
      let g = out.find((x) => x.label === label)
      if (!g) {
        g = { key: r.room_type, label, rooms: [] }
        out.push(g)
      }
      g.rooms.push(r)
    }
    return out
  }, [data, rtFilter])

  const roomTypeNames = useMemo(
    () =>
      Array.from(
        new Set((data?.rooms ?? []).map((r) => r.room_type_name || r.room_type)),
      ),
    [data],
  )

  const load = useCallback(() => {
    if (!parseDate(start)) return // the date input is mid-edit
    if (mode === "day") {
      call<TapeData>("kamra.api.tape_chart", {
        property: getCurrentProperty(), start_date: start, days: DAYS,
      }).then(setData)
      call<WaitingStay[]>("kamra.api.tape_chart_waiting", {
        property: getCurrentProperty(), start_date: start, days: DAYS,
      }).then(setWaiting).catch(() => setWaiting([]))
    } else {
      call<HourlyData>("kamra.api.tape_chart_hourly", {
        property: getCurrentProperty(), date: start,
      }).then(setHourly)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [start, refreshKey, mode, DAYS])

  useEffect(load, [load])

  /** Open the stay panel. `dates` pre-fills Change dates and `hours` the
   *  day-use hours (a dragged bar); nothing is saved until the desk confirms. */
  function openBooking(b: TapeBooking, dates?: { check_in: string; check_out: string },
    hours?: { from: string; to: string }) {
    setSel(b)
    setError(null)
    setDatePreview(null)
    setDatesOpen(!!dates)
    setHoursMoved(!!hours)
    const hb = b as HourlyBooking
    setDraft({
      check_in: dates?.check_in ?? b.check_in_date,
      check_out: dates?.check_out ?? b.check_out_date,
      from_time: hours?.from ?? (hhmm(b.planned_check_in_time) || hb.from_hour || ""),
      to_time: hours?.to ?? (hhmm(b.planned_check_out_time) || hb.to_hour || ""),
    })
  }

  const roomNumber = (room: string) =>
    data?.rooms.find((r) => r.name === room)?.room_number ??
    hourly?.rooms.find((r) => r.name === room)?.room_number ?? null

  const datesChanged = !!sel &&
    (draft.check_in !== sel.check_in_date || draft.check_out !== sel.check_out_date)
  // a day-use stay checks out the day it arrives; any other stay a day later
  const datesValid = !!draft.check_in && !!draft.check_out &&
    (sel?.is_day_use === 1 ? draft.check_in === draft.check_out : draft.check_in < draft.check_out)

  // new dates re-price the stay: show the server's preview before the desk
  // confirms; amend_stay refuses a changed total without confirm_price
  useEffect(() => {
    setDatePreview(null)
    if (!sel || !datesOpen || !datesChanged || !datesValid) return
    let live = true
    setError(null)
    amendStayPreview(sel.name, draft.check_in, draft.check_out)
      .then((p) => live && setDatePreview(p))
      .catch((e) => live && setError(serverError(e)))
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sel, datesOpen, draft.check_in, draft.check_out])

  const money = (n: number) =>
    `${cur()}${Math.abs(Math.round(n)).toLocaleString(moneyLocale())}`

  async function act(fn: () => Promise<unknown>) {
    setBusy(true)
    setError(null)
    try {
      await fn()
      setSel(null)
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  async function suggestAlloc() {
    setAllocBusy(true)
    try {
      const d = await call<AllocData>("kamra.allocation.suggest_allocation", {
        property: getCurrentProperty(), date: start,
      })
      setAlloc(d)
    } catch (e) {
      setError(serverError(e))
    } finally {
      setAllocBusy(false)
    }
  }

  async function applyAlloc() {
    if (!alloc) return
    setAllocBusy(true)
    try {
      await call("kamra.allocation.apply_allocation", {
        property: getCurrentProperty(),
        assignments: JSON.stringify(alloc.proposals),
      })
      setAlloc(null)
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setAllocBusy(false)
    }
  }

  // px per day: a short view gets wider days
  const cellW = DAYS === 1 ? 320 : DAYS <= 7 ? 120 : DAYS <= 10 ? 88 : 64

  /* Drag (mouse / pen only; a tap or click opens the panel). Dropping on
     another room's row opens the room move dialog with that room picked;
     dragging the bar sideways or its ends opens Change dates with the new
     dates filled in. Nothing changes until the desk confirms there. */
  function beginDrag(e: React.PointerEvent, b: TapeBooking, mode: DragMode) {
    if (e.pointerType === "touch" || e.button !== 0) return
    e.stopPropagation()
    dragRef.current = {
      b, mode, x0: e.clientX, y0: e.clientY, dy: 0, days: 0, room: b.room, active: false,
    }
  }

  useEffect(() => {
    function onMove(e: PointerEvent) {
      const d = dragRef.current
      if (!d) return
      const dx = e.clientX - d.x0
      const dy = e.clientY - d.y0
      if (!d.active && Math.hypot(dx, dy) < 6) return
      const rtl = document.documentElement.dir === "rtl"
      let days = Math.round((rtl ? -dx : dx) / cellW)
      let room = d.b.room
      const nights = Math.max(1, dayDiff(d.b.check_in_date, d.b.check_out_date))
      if (d.mode === "move") {
        const row = document.elementFromPoint(e.clientX, e.clientY)
          ?.closest<HTMLElement>("[data-room]")
        if (row?.dataset.room) room = row.dataset.room
        // a room move keeps the dates and an in-house guest's arrival is
        // fixed; a day-use booking moves to another day (its hours are
        // dragged in the hourly view)
        if (room !== d.b.room || d.b.status === "Checked In" || d.fromList) days = 0
      } else if (d.mode === "start") {
        days = Math.min(days, nights - 1)
      } else {
        days = Math.max(days, 1 - nights)
      }
      const next = { ...d, dy, days, room, active: true }
      dragRef.current = next
      setDrag(next)
    }
    function onUp() {
      const d = dragRef.current
      dragRef.current = null
      setDrag(null)
      if (!d?.active) return
      // the click that follows this pointerup must not also open the panel
      suppressClick.current = true
      window.setTimeout(() => (suppressClick.current = false), 0)
      if (d.mode === "move" && d.room !== d.b.room) {
        setMoving({
          reservation: d.b.name,
          roomNumber: roomNumber(d.b.room),
          initialRoom: d.room,
        })
        return
      }
      if (!d.days) return
      const ci = d.mode === "end" ? d.b.check_in_date : shiftDate(d.b.check_in_date, d.days)
      const co = d.mode === "start" ? d.b.check_out_date : shiftDate(d.b.check_out_date, d.days)
      openBooking(d.b, { check_in: ci, check_out: co })
    }
    function onCancel() {
      dragRef.current = null
      setDrag(null)
    }
    window.addEventListener("pointermove", onMove)
    window.addEventListener("pointerup", onUp)
    window.addEventListener("pointercancel", onCancel)
    return () => {
      window.removeEventListener("pointermove", onMove)
      window.removeEventListener("pointerup", onUp)
      window.removeEventListener("pointercancel", onCancel)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, cellW])

  /** Drag a waiting stay onto a room's row: the room move dialog opens with
   *  that room picked (price and free rooms shown there). */
  function beginListDrag(e: React.PointerEvent, w: WaitingStay) {
    beginDrag(e, {
      name: w.name, room: w.room ?? "", guest_name: w.guest_name,
      // ponytail: only read for "Checked In", which a waiting stay never is
      status: w.status as TapeBooking["status"],
      check_in_date: w.check_in_date, check_out_date: w.check_out_date, is_day_use: w.is_day_use,
    }, "move")
    if (dragRef.current) dragRef.current.fromList = true
  }

  useEffect(() => {
    if (!cellMenu) return
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent && e.key !== "Escape") return
      setCellMenu(null)
    }
    window.addEventListener("keydown", close)
    window.addEventListener("scroll", close, true)
    return () => {
      window.removeEventListener("keydown", close)
      window.removeEventListener("scroll", close, true)
    }
  }, [cellMenu])

  async function saveBlock() {
    if (!blocking) return
    const k = OUT_KINDS.find((x) => x.id === blocking.kind) ?? OUT_KINDS[0]
    setBusy(true)
    setError(null)
    try {
      await call("kamra.api.create_room_block", {
        property: getCurrentProperty(), room: blocking.room.name,
        from_date: blocking.from, to_date: blocking.to,
        reason: k.reason, note: blocking.note.trim() || undefined,
      })
      setBlocking(null)
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  async function confirmDates() {
    if (!sel || !datePreview) return
    await act(() => amendStay(sel.name, draft.check_in, draft.check_out,
      datePreview.needs_confirmation ? 1 : 0))
  }

  const checkInDue = !!sel && sel.status === "Confirmed" && sel.check_in_date <= todayIso()
  // the stay's planned times (a day-use slot, or an overnight ETA / ETD)
  const selIn = sel ? (sel as HourlyBooking).from_hour || hhmm(sel.planned_check_in_time) : ""
  const selOut = sel ? (sel as HourlyBooking).to_hour || hhmm(sel.planned_check_out_time) : ""

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <h1 className="text-lg font-semibold">{t("Tape chart")}</h1>
        <select
          className={cn(inputCls, "w-auto py-1.5")}
          value={rtFilter}
          onChange={(e) => setRtFilter(e.target.value)}
          aria-label={t("Filter by room type")}
        >
          <option value="">{t("All room types")}</option>
          {roomTypeNames.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
        <div className="inline-flex flex-wrap rounded-lg border border-zinc-200 p-0.5 text-sm"
          role="radiogroup" aria-label={t("Calendar view")}>
          {VIEWS.map((v) => (
            <button
              key={v.id}
              role="radio"
              aria-checked={view === v.id}
              onClick={() => setView(v.id)}
              className={cn(
                "rounded-md px-2.5 py-1 font-medium transition",
                view === v.id
                  ? "bg-brand-50 text-brand-700"
                  : "text-zinc-500 hover:text-zinc-700",
              )}
            >
              {t(v.label)}
            </button>
          ))}
        </div>
        <Button variant="outline" disabled={allocBusy} onClick={suggestAlloc}>
          <Sparkles className="size-4 text-brand-600" />
          {allocBusy ? t("Thinking...") : t("Auto-assign arrivals")}
        </Button>
        {mode === "day" && (
          <Button variant="outline" aria-expanded={listOpen}
            className={cn(listOpen && "border-brand-600 bg-brand-50 text-brand-700")}
            onClick={() => {
              localStorage.setItem("kamra:tape-waiting", listOpen ? "0" : "1")
              setListOpen(!listOpen)
            }}>
            <Inbox className="size-4" aria-hidden />
            {t("Waiting for a room ({n})", { n: waiting.length })}
          </Button>
        )}
        <div className="ms-auto flex items-center gap-1">
          <Button variant="outline" aria-label={t("Previous")}
            onClick={() => setStart(shiftDate(start, -Math.min(DAYS, 7)) || todayIso())}>
            <ChevronLeft className="size-4 rtl:rotate-180" />
          </Button>
          <input type="date" className={cn(inputCls, "w-40")} value={start}
            onChange={(e) => setStart(e.target.value)} />
          <Button variant="outline" aria-label={t("Next")}
            onClick={() => setStart(shiftDate(start, Math.min(DAYS, 7)) || todayIso())}>
            <ChevronRight className="size-4 rtl:rotate-180" />
          </Button>
        </div>
      </div>

      {mode === "hour" && hourly && (
        <TapeHourly data={hourly} onOpen={(b) => openBooking(b)}
          onHours={(b, h) => openBooking(b, undefined, h)}
          onMoveRoom={(b, room) => setMoving({
            reservation: b.name, roomNumber: roomNumber(b.room), initialRoom: room,
          })} />
      )}

      {/* back-to-back conflicts: the incoming guest lands before the room frees */}
      {mode === "day" && (data?.conflicts?.length ?? 0) > 0 && (
        <div className="mb-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          <span className="font-semibold">
            {tn(data!.conflicts.length, "{n} changeover conflict", "{n} changeover conflicts")}:
          </span>{" "}
          {data!.conflicts.map((c) => (
            <span key={c.in_res} className="me-3 whitespace-nowrap">
              {t("Room {room} on {date}: out {etd} ({out}) / in {eta} ({in})", {
                room: c.room_number,
                date: new Date(c.date + "T00:00:00").toLocaleDateString(uiDateLocale(moneyLocale()), { day: "numeric", month: "short" }),
                etd: c.etd, out: c.out_guest, eta: c.eta, in: c.in_guest,
              })}
            </span>
          ))}
        </div>
      )}

      {mode === "day" && (
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start">
      <div className="min-w-0 flex-1 overflow-x-auto rounded-xl border border-zinc-200 bg-white shadow-sm">
        <div style={{ minWidth: 130 + DAYS * cellW }}>
          {/* header row */}
          <div className="flex border-b border-zinc-200 bg-zinc-50 text-xs font-medium text-zinc-500">
            <div className="w-[130px] shrink-0 px-3 py-2">{t("Room")}</div>
            {data?.dates.map((d) => {
              const day = new Date(d)
              const weekend = day.getDay() === 0 || day.getDay() === 6
              return (
                <div key={d} style={{ width: cellW }}
                  className={cn("shrink-0 border-l border-zinc-100 px-1 py-2 text-center",
                    weekend && "bg-brand-50 text-brand-700")}>
                  {day.toLocaleDateString(uiDateLocale(moneyLocale()), { weekday: "short" })}{" "}
                  <span className="font-semibold">{day.getDate()}</span>
                </div>
              )
            })}
          </div>
          {/* house position: sold/capacity per day, demand premium, overbooking */}
          <div className="flex border-b border-zinc-200 bg-white text-[10px]">
            <div className="w-[130px] shrink-0 px-3 py-1 font-medium uppercase tracking-wide text-zinc-400">
              {t("Position")}
            </div>
            {data?.position?.map((p) => (
              <div key={p.date} style={{ width: cellW }}
                title={[
                  t("{sold}/{capacity} sold ({occupancy}%)", { sold: p.sold, capacity: p.capacity, occupancy: p.occupancy }),
                  p.limit > p.capacity ? t("can sell to {limit} (overbooking)", { limit: p.limit }) : null,
                  p.premium_pct ? t("demand premium +{premium}%", { premium: p.premium_pct }) : null,
                  p.min_rate ? t("hurdle {amount}", { amount: `${cur()}${p.min_rate.toLocaleString(moneyLocale())}` }) : null,
                ].filter(Boolean).join(" · ")}
                className={cn("shrink-0 border-l border-zinc-100 px-1 py-1 text-center tabular-nums",
                  p.overbooked ? "bg-rose-50 font-bold text-rose-600"
                    : p.occupancy >= 80 ? "bg-emerald-50 font-semibold text-emerald-700"
                      : p.occupancy >= 50 ? "text-amber-600" : "text-zinc-400")}>
                {p.sold}/{p.capacity}
                {p.premium_pct > 0 && <span className="ms-0.5 text-emerald-600">▲</span>}
                {p.overbooked && translate(" OB")}
              </div>
            ))}
          </div>

          {data &&
            groups.map((g) => {
              const isCollapsed = collapsed.has(g.label)
              const booked = g.rooms.filter((r) => r.bookings.length > 0).length
              return (
                <div key={g.key}>
                  <button
                    onClick={() => toggleGroup(g.label)}
                    style={{ minWidth: 130 + DAYS * cellW }}
                    className="flex w-full items-center gap-2 border-b border-zinc-200 bg-zinc-50/80 px-3 py-1.5 text-start text-xs font-semibold uppercase tracking-wide text-zinc-600 hover:bg-zinc-100"
                  >
                    <ChevronDown
                      className={cn("size-3.5 transition-transform", isCollapsed && "-rotate-90 rtl:rotate-90")}
                      aria-hidden
                    />
                    {translate(g.label)}
                    <span className="font-normal normal-case tracking-normal text-zinc-400">
                      {t("{rooms} rooms · {booked} in use", {
                        rooms: g.rooms.length,
                        booked,
                      })}
                    </span>
                  </button>
                  {!isCollapsed &&
                    g.rooms.map((room) => (
                      <div key={room.name} data-room={room.name}
                        className={cn("relative flex border-b border-zinc-100",
                          drag?.active && drag.room === room.name && drag.room !== drag.b.room &&
                            "bg-brand-50 outline-2 -outline-offset-2 outline-brand-600/40")}>
                        <div className="w-[130px] shrink-0 px-3 py-2.5">
                          <span className="text-sm font-semibold">{room.room_number}</span>
                          <RoomStatus room={room} />
                        </div>
                        {/* vacant cell: bars and blocks sit on top, so a click here is a free night */}
                        {data.dates.map((d) => (canBook || canBlock) && d >= todayIso() ? (
                          <button key={d} type="button" style={{ width: cellW }}
                            aria-label={canBlock ? t("New booking or block room") : t("New booking")}
                            onClick={(ev) => {
                              if (!canBlock) {
                                newBooking({ room_type: room.room_type, room: room.name,
                                  room_number: room.room_number, date: d })
                                return
                              }
                              setCellMenu({ x: ev.clientX, y: ev.clientY, room, date: d })
                            }}
                            className="shrink-0 border-l border-zinc-100 hover:bg-brand-50" />
                        ) : (
                          <div key={d} style={{ width: cellW }}
                            className="shrink-0 border-l border-zinc-100" />
                        ))}
                        {/* held-out-of-sale bands (house use, VIP, maintenance) */}
                        {(room.blocks ?? []).map((k) => {
                          const s = Math.max(0,
                            (new Date(k.from_date).getTime() - new Date(data.start).getTime()) / 86_400_000)
                          const e = Math.min(DAYS,
                            (new Date(k.to_date).getTime() - new Date(data.start).getTime()) / 86_400_000)
                          if (e <= 0 || s >= DAYS) return null
                          return (
                            <div key={k.name}
                              style={{
                                insetInlineStart: 130 + s * cellW + 2,
                                width: (e - s) * cellW - 4,
                                backgroundImage:
                                  "repeating-linear-gradient(45deg, #d4d4d8 0 6px, #e4e4e7 6px 12px)",
                              }}
                              className="absolute top-1.5 flex h-8 items-center gap-1 truncate rounded-md border border-zinc-300 px-1.5 text-start text-[11px] font-medium text-zinc-600"
                              title={`${t(k.reason)}${k.note ? ` · ${k.note}` : ""} · ${k.from_date} → ${k.to_date}`}>
                              <Lock className="size-3 shrink-0" aria-hidden />
                              <span className="truncate">{k.reason}</span>
                            </div>
                          )
                        })}
                        {/* booking bars */}
                        {room.bookings.map((b) => {
                          const dd = drag?.active && drag.b.name === b.name ? drag : null
                          let s0 = dayDiff(data.start, b.check_in_date)
                          let e0 = b.is_day_use ? s0 + 1 : dayDiff(data.start, b.check_out_date)
                          // live preview of the drag: sideways / edges snap to whole days
                          if (dd?.mode === "move") { s0 += dd.days; e0 += dd.days }
                          if (dd?.mode === "start") s0 += dd.days
                          if (dd?.mode === "end") e0 += dd.days
                          const s = Math.max(0, s0)
                          const e = Math.min(DAYS, e0)
                          if (e <= 0 || s >= DAYS) return null
                          const seg = segment(b)
                          const eta = hhmm(b.planned_check_in_time)
                          const etd = hhmm(b.planned_check_out_time)
                          const inConflict = data.conflicts?.some(
                            (c) => c.in_res === b.name || c.out_res === b.name)
                          const roomDrop = dd?.mode === "move" && dd.room !== b.room
                          const resizable = !b.is_day_use
                          const held = b.status === "Held" || b.status === "Pending Payment"
                          return (
                            <button key={b.name}
                              type="button"
                              data-stay={b.name}
                              onPointerDown={(ev) => beginDrag(ev, b, "move")}
                              onClick={() => {
                                if (suppressClick.current) return
                                openBooking(b)
                              }}
                              style={{
                                insetInlineStart: 130 + s * cellW + 2,
                                width: Math.max(8, (e - s) * cellW - 4),
                                transform: roomDrop ? `translateY(${dd!.dy}px)` : undefined,
                              }}
                              className={cn(
                                "group absolute top-1.5 flex h-8 cursor-pointer select-none items-center gap-1 truncate rounded-md px-1.5 text-start text-xs font-medium",
                                b.status === "Checked In" ? "bg-brand-600 text-white hover:bg-brand-700"
                                  : held ? "border-2 border-dashed border-amber-500 bg-amber-100 text-amber-900 hover:bg-amber-200"
                                  : "bg-sky-500 text-white hover:bg-sky-600",
                                inConflict && "ring-2 ring-rose-500 ring-offset-1",
                                dd && "pointer-events-none z-20 cursor-grabbing opacity-90 shadow-lg ring-2 ring-white",
                              )}
                              title={(`${b.guest_name} · ${t(seg.label)} · ${b.check_in_date}${eta ? ` ${eta}` : ""} → ${b.check_out_date}${etd ? ` ${etd}` : ""}` +
                                (held && b.hold_seconds_left != null ? ` · ${holdLeftText(b.hold_seconds_left)}` : "") +
                                (inConflict ? ` · ${t("CHANGEOVER CONFLICT")}` : ""))}>
                              {/* drag handles: arrival (not once checked in) and departure */}
                              {resizable && b.status === "Confirmed" && s0 >= 0 && (
                                <span aria-hidden data-handle="start"
                                  onPointerDown={(ev) => beginDrag(ev, b, "start")}
                                  className="absolute inset-y-0 start-0 w-2 cursor-ew-resize rounded-s-md group-hover:bg-white/30" />
                              )}
                              {resizable && e0 <= DAYS && (
                                <span aria-hidden data-handle="end"
                                  onPointerDown={(ev) => beginDrag(ev, b, "end")}
                                  className="absolute inset-y-0 end-0 w-2 cursor-ew-resize rounded-e-md group-hover:bg-white/30" />
                              )}
                              {seg.vip ? (
                                <Star className="size-3 shrink-0 fill-amber-300 text-amber-300" aria-hidden />
                              ) : (
                                <span className={cn("size-2 shrink-0 rounded-full", seg.dot)} aria-hidden />
                              )}
                              <span className="truncate">
                                {eta && <span className="me-1 font-normal opacity-75">{eta}</span>}
                                {b.guest_name}
                              </span>
                              {held && b.hold_seconds_left != null && (e - s) >= 2 ? (
                                <HoldCountdown key={b.hold_seconds_left} seconds={b.hold_seconds_left}
                                  className="ms-auto shrink-0 truncate font-normal" />
                              ) : etd && (e - s) >= 2 && (
                                <span className="ms-auto shrink-0 font-normal opacity-75">{etd}</span>
                              )}
                            </button>
                          )
                        })}
                      </div>
                    ))}
                </div>
              )
            })}
        </div>
      </div>
      {listOpen && (
        <aside className="w-full shrink-0 rounded-xl border border-zinc-200 bg-white p-3 shadow-sm lg:w-72"
          aria-label={t("Waiting for a room")}>
          <h2 className="text-sm font-semibold text-zinc-800">{t("Waiting for a room")}</h2>
          <p className="mb-2 text-xs text-zinc-500">
            {t("Stays with no room, enquiry holds and stays waiting for payment in these dates. Drag one onto a room, or press Assign room.")}
          </p>
          {waiting.length === 0 && (
            <p className="text-sm text-zinc-400">{t("Nothing is waiting in these dates.")}</p>
          )}
          <ul className="space-y-2">
            {waiting.map((w) => (
              <li key={w.name}
                onPointerDown={(ev) => canBook && beginListDrag(ev, w)}
                className={cn("rounded-lg border px-2.5 py-2 text-sm select-none",
                  canBook && "cursor-grab",
                  w.status === "Confirmed" ? "border-zinc-200"
                    : "border-dashed border-amber-400 bg-amber-50/60")}>
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-medium">{w.guest_name}</span>
                  <Badge tone={w.status === "Confirmed" ? "sky" : "amber"}>{t(w.status)}</Badge>
                </div>
                <div className="text-xs text-zinc-500">
                  {w.room_type_name} · {w.check_in_date} → {w.check_out_date}
                  {w.room_number ? ` · ${t("Room {n}", { n: w.room_number })}` : ""}
                </div>
                <div className="mt-1.5 flex items-center gap-3 text-xs">
                  {canBook && (
                    <button type="button" className="font-medium text-brand-700 hover:underline"
                      onPointerDown={(ev) => ev.stopPropagation()}
                      onClick={() => setMoving({ reservation: w.name, roomNumber: w.room_number })}>
                      {w.room ? t("Move room") : t("Assign room")}
                    </button>
                  )}
                  <Link to={`/reservations?open=${encodeURIComponent(w.name)}`}
                    onPointerDown={(ev) => ev.stopPropagation()}
                    className="text-zinc-500 hover:underline">
                    {t("Open reservation")}
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        </aside>
      )}
      </div>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-zinc-400">
        <span className="flex items-center gap-1.5">
          <Badge tone="sky">{t("Confirmed")}</Badge>
          <Badge tone="brand">{t("Checked in")}</Badge>
        </span>
        <span className="flex items-center gap-1">
          <Star className="size-3 fill-amber-400 text-amber-400" /> {t("VIP")}
        </span>
        <span className="flex items-center gap-1">
          <span className="size-2 rounded-full bg-violet-400" /> {t("Corporate")}
        </span>
        <span className="flex items-center gap-1">
          <span className="size-2 rounded-full bg-sky-300" /> {t("Group")}
        </span>
        <span className="flex items-center gap-1">
          <span className="size-2 rounded-full bg-orange-400" /> {t("OTA")}
        </span>
        <span className="flex items-center gap-1">
          <Lock className="size-3 text-zinc-500" /> {t("Held (house use / VIP / maintenance)")}
        </span>
        <span className="flex items-center gap-1">
          <span className="h-2.5 w-4 rounded-sm border border-dashed border-amber-500 bg-amber-100" /> {t("Enquiry hold, not confirmed")}
        </span>
        <span>
          {mode === "day"
            ? t("Click a bar to move the room, change dates, check in or check out. With a mouse, drag a bar to another room or drag its ends to change dates.")
            : t("Click a bar to move the room, change dates, check in or check out.")}
        </span>
      </div>

      {alloc && (
        <Sheet
          title={t("Auto-assign arrivals")}
          description={t("Suggested room plan for {date}", { date: alloc.date })}
          onClose={() => setAlloc(null)}
          footer={
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setAlloc(null)}>{t("Close")}</Button>
              {alloc.proposals.length > 0 && (
                <Button disabled={allocBusy} onClick={applyAlloc}>
                  {allocBusy
                    ? t("Assigning...")
                    : tn(
                        alloc.proposals.length,
                        "Assign {n} room",
                        "Assign {n} rooms",
                      )}
                </Button>
              )}
            </div>
          }
        >
          <div className="space-y-3">
            {alloc.proposals.length === 0 && alloc.unfittable.length === 0 && (
              <p className="text-sm text-zinc-500">
                {t("Every arrival for this day already has a room.")}
              </p>
            )}
            {alloc.proposals.map((p) => (
              <div key={p.reservation}
                className="flex items-start gap-3 rounded-xl border border-zinc-200 p-3">
                <div className="flex-1">
                  <div className="flex items-center gap-1.5 font-medium">
                    {p.vip === 1 && (
                      <Star className="size-3.5 fill-amber-400 text-amber-400" />
                    )}
                    {p.guest_name}
                    <span className="text-xs font-normal text-zinc-400">
                      · {p.room_type_name}
                    </span>
                  </div>
                  <p className="mt-0.5 text-xs text-zinc-500">{translate(p.why)}</p>
                </div>
                <div className="text-right">
                  <div className="text-sm font-semibold">{t("Room {n}", { n: p.room_number })}</div>
                  {p.needs_review === 1 && (
                    <span className="text-[10px] font-medium uppercase tracking-wide text-amber-600">
                      {t("Review")}
                    </span>
                  )}
                </div>
              </div>
            ))}
            {alloc.unfittable.map((u) => (
              <div key={u.reservation}
                className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
                {u.guest_name} - {u.reason}
              </div>
            ))}
            <p className="text-xs text-zinc-400">
              {t("Rooms are matched to each guest's type and preferences. Assigning places them now; \"Review\" flags a choice worth a second look.")}
            </p>
          </div>
        </Sheet>
      )}

      {cellMenu && (
        <>
          <div className="fixed inset-0 z-40" aria-hidden onClick={() => setCellMenu(null)} />
          <div role="menu" style={{ left: cellMenu.x, top: cellMenu.y }}
            className="fixed z-50 min-w-44 rounded-lg border border-zinc-200 bg-white p-1 text-sm shadow-lg">
            <p className="px-2.5 py-1 text-xs text-zinc-500">
              {t("Room {n}", { n: cellMenu.room.room_number })} · {cellMenu.date}
            </p>
            {canBook && (
              <button role="menuitem" autoFocus
                className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-start hover:bg-zinc-100"
                onClick={() => {
                  const c = cellMenu
                  setCellMenu(null)
                  newBooking({ room_type: c.room.room_type, room: c.room.name,
                    room_number: c.room.room_number, date: c.date })
                }}>
                <CalendarPlus className="size-4" aria-hidden /> {t("New booking")}
              </button>
            )}
            <button role="menuitem" autoFocus={!canBook}
              className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-start hover:bg-zinc-100"
              onClick={() => {
                const c = cellMenu
                setCellMenu(null)
                setError(null)
                setBlocking({ room: c.room, from: c.date, to: shiftDate(c.date, 1) || c.date,
                  kind: "ooo", note: "" })
              }}>
              <Lock className="size-4" aria-hidden /> {t("Block room")}
            </button>
          </div>
        </>
      )}
      {blocking && (
        <Sheet
          title={t("Block room {n}", { n: blocking.room.room_number })}
          description={t("Hold the room out of sale. It shows on the tape and in Room Blocks.")}
          onClose={() => setBlocking(null)}
          footer={
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setBlocking(null)}>{t("Cancel")}</Button>
              <Button disabled={busy || !blocking.from || !blocking.to || blocking.to <= blocking.from}
                onClick={saveBlock}>
                {t("Block room")}
              </Button>
            </div>
          }
        >
          <div className="space-y-3">
            <div>
              <p className="mb-1.5 text-sm font-medium text-zinc-600">{t("Why?")}</p>
              <div className="flex flex-wrap gap-2">
                {OUT_KINDS.map((k) => (
                  <button key={k.id} type="button" aria-pressed={blocking.kind === k.id}
                    onClick={() => setBlocking({ ...blocking, kind: k.id })}
                    className={cn("rounded-lg border px-3 py-1.5 text-sm font-medium",
                      blocking.kind === k.id
                        ? "border-brand-600 bg-brand-50 text-brand-800"
                        : "border-zinc-200 text-zinc-700 hover:border-zinc-400")}>
                    {t(k.label)}
                  </button>
                ))}
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <label className="block text-sm text-zinc-600">
                {t("From")}
                <input type="date" className={cn(inputCls, "mt-1")} value={blocking.from} min={todayIso()}
                  onChange={(e) => setBlocking({ ...blocking, from: e.target.value })} />
              </label>
              <label className="block text-sm text-zinc-600">
                {t("Back on (first night it can be sold)")}
                <input type="date" className={cn(inputCls, "mt-1")} value={blocking.to} min={blocking.from}
                  onChange={(e) => setBlocking({ ...blocking, to: e.target.value })} />
              </label>
            </div>
            <label className="block text-sm text-zinc-600">
              {t("Note (what is wrong, who is fixing it)")}
              <textarea rows={2} className={cn(inputCls, "mt-1")} value={blocking.note}
                onChange={(e) => setBlocking({ ...blocking, note: e.target.value })} />
            </label>
            {error && (
              <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
                {translate(error)}
              </div>
            )}
          </div>
        </Sheet>
      )}
      {checkingIn && (
        <CheckInDialog
          reservation={checkingIn}
          onClose={() => setCheckingIn(null)}
          onDone={() => {
            setCheckingIn(null)
            load()
          }}
        />
      )}
      {checkingOut && (
        <CheckOutDialog
          reservation={checkingOut}
          onClose={() => setCheckingOut(null)}
          onDone={() => {
            setCheckingOut(null)
            load()
          }}
          onOpenReservation={(name) => setCheckingOut(name)}
        />
      )}
      {moving && (
        <RoomChangeDialog
          reservation={moving.reservation}
          currentRoomNumber={moving.roomNumber}
          initialRoom={moving.initialRoom}
          onClose={() => setMoving(null)}
          onMoved={() => {
            setSel(null)
            load()
          }}
        />
      )}
      {sel && (
        <Sheet
          title={translate(sel.guest_name)}
          description={(`${sel.name} · ${t(sel.status)}`)}
          onClose={() => setSel(null)}
          footer={
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Link to={`/reservations?open=${encodeURIComponent(sel.name)}`}
                className="inline-flex items-center gap-1.5 text-sm font-medium text-brand-700 hover:underline">
                <ExternalLink className="size-4" aria-hidden />
                {t("Open reservation")}
              </Link>
              <Button variant="outline" onClick={() => setSel(null)}>{t("Close")}</Button>
            </div>
          }
        >
          <div className="space-y-4">
            {sel.hold_seconds_left != null && (
              <p className="rounded-lg border border-dashed border-amber-400 bg-amber-50 px-3 py-2 text-sm font-medium text-amber-900">
                <HoldCountdown key={sel.hold_seconds_left} seconds={sel.hold_seconds_left} />
                {" · "}
                {t("Open the reservation to confirm or release it.")}
              </p>
            )}
            {/* the stay at a glance */}
            <dl className="grid grid-cols-3 gap-3 rounded-lg border border-zinc-200 bg-zinc-50 p-3 text-sm">
              <div>
                <dt className="text-xs text-zinc-500">{t("Room")}</dt>
                <dd className="font-semibold">{roomNumber(sel.room) ?? "-"}</dd>
              </div>
              <div>
                <dt className="text-xs text-zinc-500">{t("Check-in")}</dt>
                <dd className="font-semibold tabular-nums">{sel.check_in_date}</dd>
                {selIn && <dd className="text-xs tabular-nums text-zinc-600">{selIn}</dd>}
              </div>
              <div>
                <dt className="text-xs text-zinc-500">{t("Check-out")}</dt>
                <dd className="font-semibold tabular-nums">{sel.check_out_date}</dd>
                {selOut && <dd className="text-xs tabular-nums text-zinc-600">{selOut}</dd>}
              </div>
              {sel.is_day_use === 1 && selIn && selOut && (
                <div className="col-span-3">
                  <dt className="text-xs text-zinc-500">{t("Day-use hours")}</dt>
                  <dd className="font-semibold tabular-nums">
                    {selIn}-{selOut} · {t("{n} h", { n: String(hhmmToNum(selOut) - hhmmToNum(selIn)) })}
                  </dd>
                </div>
              )}
              {sel.balance_due !== undefined && (
                <>
                  <div>
                    <dt className="text-xs text-zinc-500">{t("Paid")}</dt>
                    <dd className="font-semibold tabular-nums">{money(sel.paid_total ?? 0)}</dd>
                  </div>
                  <div className="col-span-2">
                    <dt className="text-xs text-zinc-500">{t("Balance due")}</dt>
                    <dd className={cn("font-semibold tabular-nums",
                      sel.balance_due > 0 ? "text-rose-600" : "text-emerald-700")}>
                      {money(sel.balance_due)}
                    </dd>
                  </div>
                </>
              )}
            </dl>

            {/* what the desk can do with it - always visible */}
            <div className="grid grid-cols-2 gap-2" role="group" aria-label={t("Stay actions")}>
              <Button variant="outline" disabled={busy} className="justify-start"
                onClick={() => setMoving({ reservation: sel.name, roomNumber: roomNumber(sel.room) })}>
                <ArrowLeftRight className="size-4" aria-hidden />
                {t("Move room")}
              </Button>
              <Button variant="outline" disabled={busy} aria-expanded={datesOpen}
                className={cn("justify-start", datesOpen && "border-brand-600 bg-brand-50 text-brand-700")}
                onClick={() => {
                  setDatesOpen(!datesOpen)
                  setError(null)
                  setDraft({ ...draft, check_in: sel.check_in_date, check_out: sel.check_out_date })
                }}>
                <CalendarRange className="size-4" aria-hidden />
                {t("Change dates")}
              </Button>
              {checkInDue && (
                <Button className="justify-start" onClick={() => {
                  setCheckingIn(sel.name)
                  setSel(null)
                }}>
                  <LogIn className="size-4" aria-hidden />
                  {t("Check in")}
                </Button>
              )}
              {sel.status === "Checked In" && (
                <Button className="justify-start" onClick={() => {
                  setCheckingOut(sel.name)
                  setSel(null)
                }}>
                  <LogOut className="size-4" aria-hidden />
                  {t("Check out")}
                </Button>
              )}
            </div>
            {sel.status === "Confirmed" && !checkInDue && (
              <p className="text-xs text-zinc-500">
                {t("Check-in opens on the arrival date ({date}).", { date: sel.check_in_date })}
              </p>
            )}

            {datesOpen && (
              <div className="space-y-3 rounded-lg border border-brand-600/30 p-3">
                <div className="grid grid-cols-2 gap-3">
                  <label className="block">
                    <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Check-in")}</span>
                    <input type="date" className={inputCls} value={draft.check_in}
                      disabled={sel.status === "Checked In"}
                      onChange={(e) => setDraft({
                        ...draft, check_in: e.target.value,
                        // a day-use stay leaves the day it arrives
                        ...(sel.is_day_use === 1 ? { check_out: e.target.value } : {}),
                      })} />
                  </label>
                  <label className="block">
                    <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Check-out")}</span>
                    <input type="date" className={inputCls} value={draft.check_out}
                      min={draft.check_in} disabled={sel.is_day_use === 1}
                      onChange={(e) => setDraft({ ...draft, check_out: e.target.value })} />
                  </label>
                </div>
                {!datesChanged ? (
                  <p className="text-xs text-zinc-500">{t("Pick the new dates.")}</p>
                ) : !datesValid ? (
                  <p className="text-xs text-rose-600">{t("Check-out must be after check-in.")}</p>
                ) : !datePreview ? (
                  !error && <p className="text-xs text-zinc-400">{t("Checking price")}</p>
                ) : datePreview.difference === 0 ? (
                  <p className="text-sm text-zinc-600">
                    {t("{n} nights. No change to the price.", { n: dayDiff(draft.check_in, draft.check_out) })}
                  </p>
                ) : (
                  <p className={cn("text-sm", datePreview.difference > 0 ? "text-amber-700" : "text-emerald-700")}>
                    {datePreview.difference > 0
                      ? t("{n} nights. Stay total {from} to {to} (+{amt}).", {
                          n: dayDiff(draft.check_in, draft.check_out),
                          from: money(datePreview.current_amount),
                          to: money(datePreview.new_amount),
                          amt: money(datePreview.difference),
                        })
                      : t("{n} nights. Stay total {from} to {to} (-{amt}).", {
                          n: dayDiff(draft.check_in, draft.check_out),
                          from: money(datePreview.current_amount),
                          to: money(datePreview.new_amount),
                          amt: money(datePreview.difference),
                        })}
                  </p>
                )}
                {datesChanged && datesValid && datePreview?.charged_nights && (
                  <p className="text-xs text-zinc-500">
                    {datePreview.charged_nights.credit_total < 0
                      ? t("Nights already charged keep their line; Kamra credits {amt} for the lower rate.", {
                          amt: money(-datePreview.charged_nights.credit_total),
                        })
                      : datePreview.charged_nights.kept_difference > 0
                        ? t("Nights already charged keep their rate; difference {amt} can be given as an allowance.", {
                            amt: money(datePreview.charged_nights.kept_difference),
                          })
                        : t("Nights already charged keep their rate.")}
                  </p>
                )}
                <div className="flex justify-end gap-2">
                  <Button variant="ghost" onClick={() => {
                    setDatesOpen(false)
                    setError(null)
                    setDraft({ ...draft, check_in: sel.check_in_date, check_out: sel.check_out_date })
                  }}>
                    {t("Cancel")}
                  </Button>
                  <Button disabled={busy || !datesChanged || !datesValid || !datePreview}
                    onClick={confirmDates}>
                    {datePreview?.needs_confirmation ? t("Confirm new dates and price") : t("Confirm new dates")}
                  </Button>
                </div>
              </div>
            )}

            <div className={cn("rounded-lg border p-3",
              hoursMoved ? "border-brand-600/40 bg-brand-50" : "border-zinc-200")}>
              <span className="mb-2 block text-sm font-medium text-zinc-600">
                {sel.is_day_use === 1 ? t("Day-use hours") : t("Arrival / departure times (ETA · ETD)")}
              </span>
              {hoursMoved && (
                <p className="mb-2 text-sm text-brand-700">
                  {t("New hours {from}-{to}. Press Set to save them; the price is worked out again for the new hours.", {
                    from: draft.from_time, to: draft.to_time,
                  })}
                </p>
              )}
              <div className="flex items-end gap-2">
                <input type="time" className={inputCls} value={draft.from_time}
                  onChange={(e) => setDraft({ ...draft, from_time: e.target.value })} />
                <span className="pb-2 text-zinc-400">{t("to")}</span>
                <input type="time" className={inputCls} value={draft.to_time}
                  onChange={(e) => setDraft({ ...draft, to_time: e.target.value })} />
                <Button variant="outline" disabled={busy}
                  onClick={() => act(() => call("kamra.api.set_stay_times", {
                    reservation: sel.name, eta: draft.from_time,
                    etd: draft.to_time }))}>
                  {t("Set")}
                </Button>
              </div>
              {sel.is_day_use !== 1 && (
                <p className="mt-1.5 text-xs text-zinc-400">
                  {t("Times drive the house position: back-to-back rooms flag a conflict when the arrival lands before the departure.")}
                </p>
              )}
            </div>
            <p className="text-xs text-zinc-400">
              {t("Date changes re-price automatically (unless the booking holds a manual amount) and the double-booking guard re-checks the room.")}
            </p>
            {error && (
              <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
                {translate(error)}
              </div>
            )}
          </div>
        </Sheet>
      )}
    </div>
  )
}

/** Single-day, rooms x hours. Day-use bookings sit at their planned times;
 *  overnight stays crossing the day show as a full-width occupied band.
 *
 *  With a mouse, drag a day-use bar sideways to move its hours, drag its
 *  ends to make it shorter or longer (in half hours), or drop it on another
 *  room's row to move room. Nothing is saved on the drop: new hours open the
 *  stay panel with them filled in, another room opens the room move dialog. */
type HourDragMode = "move" | "start" | "end"
interface HourDrag {
  b: HourlyBooking
  mode: HourDragMode
  x0: number
  y0: number
  dy: number
  steps: number // half hours moved
  room: string
  active: boolean
}

/** 10.5 → "10:30" */
const numToHhmm = (n: number) =>
  `${String(Math.floor(n)).padStart(2, "0")}:${n % 1 >= 0.5 ? "30" : "00"}`

/** The hours a drag gives a bar: moved whole, or one end moved, in half
 *  hours, kept inside the day and at least half an hour long. */
function draggedHours(b: HourlyBooking, mode: HourDragMode, steps: number) {
  const from = hhmmToNum(b.from_hour)
  const to = hhmmToNum(b.to_hour)
  const shift = steps / 2
  if (mode === "move") {
    const s = Math.min(Math.max(shift, -from), 24 - to)
    return { from: from + s, to: to + s }
  }
  if (mode === "start") return { from: Math.min(Math.max(0, from + shift), to - 0.5), to }
  return { from, to: Math.max(Math.min(24, to + shift), from + 0.5) }
}

function TapeHourly({
  data,
  onOpen,
  onHours,
  onMoveRoom,
}: {
  data: HourlyData
  onOpen: (b: TapeBooking) => void
  /** a bar was dragged to new hours: confirm them in the stay panel */
  onHours: (b: TapeBooking, hours: { from: string; to: string }) => void
  /** a bar was dropped on another room's row */
  onMoveRoom: (b: TapeBooking, room: string) => void
}) {
  const { t } = useT()
  const hours: number[] = []
  for (let h = data.start_hour; h <= data.end_hour; h++) hours.push(h)
  const hourW = 56
  const gridW = hours.length * hourW
  const [drag, setDrag] = useState<HourDrag | null>(null)
  const dragRef = useRef<HourDrag | null>(null)
  const suppressClick = useRef(false)

  // each column is one hour, from its label to the next one
  const left = (n: number) => (n - data.start_hour) * hourW
  const width = (from: number, to: number) => Math.max(hourW * 0.4, (to - from) * hourW)

  function beginDrag(e: React.PointerEvent, b: HourlyBooking, mode: HourDragMode) {
    if (e.pointerType === "touch" || e.button !== 0) return
    e.stopPropagation()
    dragRef.current = { b, mode, x0: e.clientX, y0: e.clientY, dy: 0, steps: 0, room: b.room, active: false }
  }

  useEffect(() => {
    function onMove(e: PointerEvent) {
      const d = dragRef.current
      if (!d) return
      const dx = e.clientX - d.x0
      const dy = e.clientY - d.y0
      if (!d.active && Math.hypot(dx, dy) < 6) return
      const rtl = document.documentElement.dir === "rtl"
      let steps = Math.round((rtl ? -dx : dx) / (hourW / 2))
      let room = d.b.room
      if (d.mode === "move") {
        const row = document.elementFromPoint(e.clientX, e.clientY)
          ?.closest<HTMLElement>("[data-hour-room]")
        if (row?.dataset.hourRoom) room = row.dataset.hourRoom
        // a room move keeps the hours; an in-house guest's start is fixed
        if (room !== d.b.room || d.b.status === "Checked In") steps = 0
      }
      const next = { ...d, dy, steps, room, active: true }
      dragRef.current = next
      setDrag(next)
    }
    function onUp() {
      const d = dragRef.current
      dragRef.current = null
      setDrag(null)
      if (!d?.active) return
      // the click that follows this pointerup must not also open the panel
      suppressClick.current = true
      window.setTimeout(() => (suppressClick.current = false), 0)
      if (d.mode === "move" && d.room !== d.b.room) {
        onMoveRoom(d.b, d.room)
        return
      }
      if (!d.steps) return
      const h = draggedHours(d.b, d.mode, d.steps)
      onHours(d.b, { from: numToHhmm(h.from), to: numToHhmm(h.to) })
    }
    function onCancel() {
      dragRef.current = null
      setDrag(null)
    }
    window.addEventListener("pointermove", onMove)
    window.addEventListener("pointerup", onUp)
    window.addEventListener("pointercancel", onCancel)
    return () => {
      window.removeEventListener("pointermove", onMove)
      window.removeEventListener("pointerup", onUp)
      window.removeEventListener("pointercancel", onCancel)
    }
  }, [onHours, onMoveRoom])

  return (
    <div className="overflow-x-auto rounded-xl border border-zinc-200 bg-white shadow-sm">
      <div style={{ minWidth: 130 + gridW }}>
        <div className="flex border-b border-zinc-200 bg-zinc-50 text-xs font-medium text-zinc-500">
          <div className="w-[130px] shrink-0 px-3 py-2">{t("Room")}</div>
          {hours.map((h) => (
            <div
              key={h}
              style={{ width: hourW }}
              className="shrink-0 border-l border-zinc-100 px-1 py-2 text-center"
            >
              {String(h).padStart(2, "0")}:00
            </div>
          ))}
        </div>
        {data.rooms.map((room) => (
          <div key={room.name} data-hour-room={room.name}
            className={cn("relative flex border-b border-zinc-100",
              drag?.active && drag.room === room.name && drag.room !== drag.b.room &&
                "bg-brand-50 outline-2 -outline-offset-2 outline-brand-600/40")}>
            <div className="w-[130px] shrink-0 px-3 py-3">
              <span className="text-sm font-semibold">{room.room_number}</span>
              <RoomStatus room={room} />
              <span className="block text-[9px] uppercase text-zinc-400">
                {room.room_type_name}
              </span>
            </div>
            {hours.map((h) => (
              <div key={h} style={{ width: hourW }} className="shrink-0 border-l border-zinc-100" />
            ))}
            {room.bookings.map((b) => {
              const seg = segment(b)
              if (b.overnight) {
                return (
                  <button
                    key={b.name}
                    onClick={() => onOpen(b)}
                    style={{ insetInlineStart: 130, width: gridW }}
                    className="absolute top-2 flex h-9 items-center gap-1 rounded-md bg-zinc-200/70 px-2 text-start text-xs font-medium text-zinc-600 hover:bg-zinc-300/70"
                    title={(`${b.guest_name} · ${t("overnight stay")}`)}
                  >
                    {seg.vip && <Star className="size-3 fill-amber-400 text-amber-400" />}
                    <span className="truncate">{b.guest_name} · {t("staying over")}</span>
                  </button>
                )
              }
              const dd = drag?.active && drag.b.name === b.name ? drag : null
              const h = dd ? draggedHours(b, dd.mode, dd.steps)
                : { from: hhmmToNum(b.from_hour), to: hhmmToNum(b.to_hour) }
              const from = numToHhmm(h.from)
              const to = numToHhmm(h.to)
              const roomDrop = dd?.mode === "move" && dd.room !== b.room
              return (
                <button
                  key={b.name}
                  type="button"
                  onPointerDown={(ev) => beginDrag(ev, b, "move")}
                  onClick={() => {
                    if (suppressClick.current) return
                    onOpen(b)
                  }}
                  style={{
                    insetInlineStart: 130 + left(h.from) + 2,
                    width: width(h.from, h.to) - 4,
                    transform: roomDrop ? `translateY(${dd!.dy}px)` : undefined,
                  }}
                  className={cn(
                    "group absolute top-2 flex h-9 cursor-pointer select-none items-center gap-1 truncate rounded-md px-1.5 text-start text-xs font-medium text-white",
                    b.status === "Checked In" ? "bg-brand-600 hover:bg-brand-700" : "bg-sky-500 hover:bg-sky-600",
                    dd && "pointer-events-none z-20 cursor-grabbing opacity-90 shadow-lg ring-2 ring-white",
                  )}
                  title={translate("{v0} · {v1}-{v2} · day use", { v0: String(b.guest_name), v1: from, v2: to })}
                >
                  {/* drag handles: the start (not once checked in) and the end */}
                  {b.status === "Confirmed" && (
                    <span aria-hidden data-handle="start"
                      onPointerDown={(ev) => beginDrag(ev, b, "start")}
                      className="absolute inset-y-0 start-0 w-2 cursor-ew-resize rounded-s-md group-hover:bg-white/30" />
                  )}
                  <span aria-hidden data-handle="end"
                    onPointerDown={(ev) => beginDrag(ev, b, "end")}
                    className="absolute inset-y-0 end-0 w-2 cursor-ew-resize rounded-e-md group-hover:bg-white/30" />
                  {seg.vip ? (
                    <Star className="size-3 shrink-0 fill-amber-300 text-amber-300" />
                  ) : (
                    <span className={cn("size-2 shrink-0 rounded-full", seg.dot)} />
                  )}
                  <span className="truncate">
                    {b.guest_name} · {from}-{to}
                  </span>
                </button>
              )
            })}
          </div>
        ))}
      </div>
    </div>
  )
}
