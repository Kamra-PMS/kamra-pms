import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Link, useOutletContext } from "react-router-dom"
import type { ShellContext } from "../AppShell"
import {
  ArrowLeftRight, BedDouble, Building2, CalendarRange, CheckCircle2,
  ChevronDown, ChevronLeft, ChevronRight, CircleDot, ExternalLink, Filter,
  Layers, Lock, LogIn, LogOut, Minimize2, Maximize2, Plus, Search, Sparkles,
  Star, Trash2, Users, Wrench, X,
} from "lucide-react"
import { amendStay, amendStayPreview, call, getCurrentProperty, type RepricePreview } from "../lib/api"
import { serverError } from "../lib/resource"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import { inputCls } from "../components/ui/input"
import { Sheet } from "../components/ui/sheet"
import { cn } from "../lib/utils"
import { parseDate, shiftDate } from "../lib/stay"
import { cur, moneyLocale } from "../lib/money"
import { useT, t as translate, uiDateLocale } from "../lib/i18n"
import CheckOutDialog from "../components/CheckOutDialog"
import CheckInDialog from "../components/CheckInDialog"
import RoomChangeDialog from "../components/RoomChangeDialog"

interface TapeBooking {
  name: string
  room: string | null
  room_type?: string
  guest_name: string
  status: "Confirmed" | "Checked In"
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
}

const hhmm = (t?: string | null) => (t ? String(t).slice(0, 5) : "")

type BlockCategory = "monthly" | "maintenance" | "held"

interface TapeBlock {
  name: string
  reason: string
  from_date: string
  to_date: string
  note?: string | null
  apartment_lease?: string | null
  lease_tenant?: string | null
  category?: BlockCategory
}

interface TapeRoom {
  name: string
  room_number: string
  room_type: string
  room_type_name?: string
  floor?: string | null
  housekeeping_status: string
  bookings: TapeBooking[]
  blocks?: TapeBlock[]
}

interface RoomTypeDateSummary {
  date: string
  sellable: number
  unassigned_bookings: number
  unassigned_monthly_quota: number
  monthly_quota: number
  monthly_assigned: number
}

interface RoomTypeSummary {
  room_type: string
  room_type_name: string
  total_rooms: number
  dates: RoomTypeDateSummary[]
}

interface MonthlyQuotaRow {
  name: string
  property: string
  room_type: string
  room_type_name?: string
  quota_rooms: number
  from_date: string
  to_date: string
  status: string
  note?: string | null
}

type StatusFilter = "all" | "daily" | "monthly" | "maintenance" | "held" | "unassigned"

function blockCategory(k: TapeBlock): BlockCategory {
  if (k.category) return k.category
  if (k.apartment_lease) return "monthly"
  if (k.reason === "Maintenance") return "maintenance"
  return "held"
}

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
  sellable?: number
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
  unassigned_by_type?: Record<string, TapeBooking[]>
  room_type_summary?: RoomTypeSummary[]
  monthly_quotas?: MonthlyQuotaRow[]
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
  floor?: string | null
  housekeeping_status: string
  bookings: HourlyBooking[]
  blocks?: TapeBlock[]
}

interface HourlyData {
  date: string
  start_hour: number
  end_hour: number
  rooms: HourlyRoom[]
  unassigned_by_type?: Record<string, HourlyBooking[]>
  room_type_summary?: RoomTypeSummary[]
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

const DAY_SPANS = [7, 15, 30] as const
type DaySpan = (typeof DAY_SPANS)[number]
const DEFAULT_SPAN: DaySpan = 15

function todayIso() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

function hkTone(status: string): { cls: string; Icon: typeof CheckCircle2 | typeof Sparkles | typeof Wrench | typeof CircleDot } {
  if (status === "Clean" || status === "Inspected")
    return { cls: "text-emerald-700", Icon: CheckCircle2 }
  if (status === "Dirty")
    return { cls: "text-amber-700", Icon: Sparkles }
  if (status === "Out of Order")
    return { cls: "text-rose-700", Icon: Wrench }
  return { cls: "text-zinc-500", Icon: CircleDot }
}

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
}

interface CellRange {
  room: TapeRoom
  anchor: string
  current: string
  dragging: boolean
}

interface CellMenuState {
  room: TapeRoom
  date: string
  x: number
  y: number
}

function rangeBounds(anchor: string, current: string): { checkIn: string; checkOut: string; nights: number } {
  if (anchor === current) {
    return { checkIn: anchor, checkOut: shiftDate(anchor, 1) || anchor, nights: 1 }
  }
  const checkIn = anchor < current ? anchor : current
  const checkOut = anchor < current ? current : anchor
  return { checkIn, checkOut, nights: Math.max(1, dayDiff(checkIn, checkOut)) }
}

function isNightFree(room: TapeRoom, date: string): boolean {
  if (room.housekeeping_status === "Out of Order") return false
  for (const b of room.bookings) {
    const co = b.is_day_use ? (shiftDate(b.check_in_date, 1) || b.check_out_date) : b.check_out_date
    if (b.check_in_date <= date && date < co) return false
  }
  for (const k of room.blocks ?? []) {
    if (k.from_date <= date && date < k.to_date) return false
  }
  return true
}

function isRangeFree(room: TapeRoom, checkIn: string, checkOut: string): boolean {
  const nights = dayDiff(checkIn, checkOut)
  if (nights <= 0) return false
  for (let i = 0; i < nights; i++) {
    const d = shiftDate(checkIn, i)
    if (!d || !isNightFree(room, d)) return false
  }
  return true
}

function roomMatchesStatus(room: { housekeeping_status: string; bookings: TapeBooking[]; blocks?: TapeBlock[] }, f: StatusFilter): boolean {
  if (f === "all") return true
  if (f === "unassigned") return false
  if (f === "daily") return room.bookings.length > 0
  if (f === "monthly") return (room.blocks ?? []).some((k) => blockCategory(k) === "monthly")
  if (f === "maintenance") {
    return room.housekeeping_status === "Out of Order" || (room.blocks ?? []).some((k) => blockCategory(k) === "maintenance")
  }
  if (f === "held") return (room.blocks ?? []).some((k) => blockCategory(k) === "held")
  return true
}

function roomMatchesSearch(room: { room_number: string; room_type: string; room_type_name?: string; floor?: string | null }, q: string): boolean {
  const needle = q.trim().toLowerCase()
  if (!needle) return true
  return (
    room.room_number.toLowerCase().includes(needle) ||
    (room.room_type_name || room.room_type).toLowerCase().includes(needle) ||
    (room.floor || "").toLowerCase().includes(needle)
  )
}

export default function TapeChart() {
  const { t, tn } = useT()
  const [start, setStart] = useState(todayIso())
  const [spanDays, setSpanDays] = useState<DaySpan>(() => {
    try {
      const raw = Number(localStorage.getItem("kamra:tape-span") || DEFAULT_SPAN)
      return (DAY_SPANS as readonly number[]).includes(raw) ? (raw as DaySpan) : DEFAULT_SPAN
    } catch {
      return DEFAULT_SPAN
    }
  })
  const [data, setData] = useState<TapeData | null>(null)
  const [sel, setSel] = useState<TapeBooking | null>(null)
  const [checkingOut, setCheckingOut] = useState<string | null>(null)
  const [checkingIn, setCheckingIn] = useState<string | null>(null)
  const [moving, setMoving] = useState<{
    reservation: string
    roomNumber: string | null
    initialRoom?: string
  } | null>(null)
  const [draft, setDraft] = useState({
    check_in: "", check_out: "", from_time: "", to_time: "",
  })
  const [datesOpen, setDatesOpen] = useState(false)
  const [datePreview, setDatePreview] = useState<RepricePreview | null>(null)
  const [drag, setDrag] = useState<Drag | null>(null)
  const dragRef = useRef<Drag | null>(null)
  const suppressClick = useRef(false)
  const [cellRange, setCellRange] = useState<CellRange | null>(null)
  const cellRangeRef = useRef<CellRange | null>(null)
  const [rangeAnchor, setRangeAnchor] = useState<{ room: TapeRoom; date: string } | null>(null)
  const [rangeError, setRangeError] = useState<string | null>(null)
  const [cellMenu, setCellMenu] = useState<CellMenuState | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [rtFilter, setRtFilter] = useState("")
  const [floorFilter, setFloorFilter] = useState("")
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all")
  const [search, setSearch] = useState("")
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [compact, setCompact] = useState<boolean>(() => {
    try {
      return localStorage.getItem("kamra:tape-compact") === "1"
    } catch {
      return false
    }
  })
  const [mode, setMode] = useState<"day" | "hour">("day")
  const [hourly, setHourly] = useState<HourlyData | null>(null)
  const [alloc, setAlloc] = useState<AllocData | null>(null)
  const [allocBusy, setAllocBusy] = useState(false)
  const [quotaOpen, setQuotaOpen] = useState(false)
  const [quotas, setQuotas] = useState<MonthlyQuotaRow[]>([])
  const [quotaBusy, setQuotaBusy] = useState(false)
  const [quotaError, setQuotaError] = useState<string | null>(null)
  const [quotaForm, setQuotaForm] = useState({
    room_type: "",
    quota_rooms: "1",
    from_date: todayIso(),
    to_date: shiftDate(todayIso(), 30) || todayIso(),
    note: "",
  })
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

  const toggleCompact = () =>
    setCompact((prev) => {
      const next = !prev
      try {
        localStorage.setItem("kamra:tape-compact", next ? "1" : "0")
      } catch {
        // ignore storage error
      }
      return next
    })

  const setSpan = (n: DaySpan) => {
    setSpanDays(n)
    try {
      localStorage.setItem("kamra:tape-span", String(n))
    } catch {
      // ignore
    }
  }

  const { refreshKey, canBook, openBooking: newBooking } = useOutletContext<ShellContext>()

  const roomColW = compact ? 156 : 184
  const cellW = compact ? 46 : 64
  const rowHCls = compact ? "h-8" : "h-11"
  const barCls = compact ? "top-1 h-6 text-[11px]" : "top-1.5 h-8 text-xs"
  const sellableConfirmed = !!data?.room_type_summary?.length
  const activeFilterCount = [rtFilter, floorFilter, statusFilter !== "all" ? statusFilter : "", search].filter(Boolean).length

  const summaryByType = useMemo(() => {
    const m = new Map<string, RoomTypeSummary>()
    for (const s of data?.room_type_summary ?? []) m.set(s.room_type, s)
    return m
  }, [data])

  const roomTypesList = useMemo(() => {
    const out: { id: string; label: string }[] = []
    const seen = new Set<string>()
    const sourceRooms = mode === "day" ? (data?.rooms ?? []) : (hourly?.rooms ?? [])
    for (const r of sourceRooms) {
      if (seen.has(r.room_type)) continue
      seen.add(r.room_type)
      out.push({ id: r.room_type, label: r.room_type_name || r.room_type })
    }
    return out
  }, [data, hourly, mode])

  const floorsList = useMemo(() => {
    const sourceRooms = mode === "day" ? (data?.rooms ?? []) : (hourly?.rooms ?? [])
    const floors = new Set<string>()
    for (const r of sourceRooms) {
      if (r.floor) floors.add(String(r.floor))
    }
    return [...floors].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }))
  }, [data, hourly, mode])

  const groups = useMemo(() => {
    const out: {
      key: string
      label: string
      rooms: TapeRoom[]
      totalRooms: number
      unassigned: TapeBooking[]
      summary?: RoomTypeSummary
    }[] = []
    const byType = new Map<string, { key: string; label: string; all: TapeRoom[]; shown: TapeRoom[] }>()
    for (const r of data?.rooms ?? []) {
      const label = r.room_type_name || r.room_type
      if (rtFilter && label !== rtFilter) continue
      if (floorFilter && String(r.floor || "") !== floorFilter) continue
      let entry = byType.get(r.room_type)
      if (!entry) {
        entry = { key: r.room_type, label, all: [], shown: [] }
        byType.set(r.room_type, entry)
      }
      entry.all.push(r)
      if (roomMatchesSearch(r, search) && roomMatchesStatus(r, statusFilter)) {
        entry.shown.push(r)
      }
    }
    for (const entry of byType.values()) {
      const unassigned = data?.unassigned_by_type?.[entry.key] ?? []
      const summary = summaryByType.get(entry.key)
      const hasUnassignedQuota = (summary?.dates ?? []).some((d) => d.unassigned_monthly_quota > 0)
      const hasUnassigned = unassigned.length > 0 || hasUnassignedQuota
      const searchMatchesType = !search.trim() || entry.label.toLowerCase().includes(search.trim().toLowerCase())
      if (statusFilter === "unassigned") {
        if (hasUnassigned && searchMatchesType) {
          out.push({ key: entry.key, label: entry.label, rooms: [], totalRooms: entry.all.length, unassigned, summary })
        }
      } else if (entry.shown.length > 0 || (statusFilter === "all" && hasUnassigned && searchMatchesType)) {
        out.push({ key: entry.key, label: entry.label, rooms: entry.shown, totalRooms: entry.all.length, unassigned, summary })
      }
    }
    return out
  }, [data, rtFilter, floorFilter, search, statusFilter, summaryByType])

  const load = useCallback(() => {
    if (!parseDate(start)) return
    if (mode === "day") {
      call<TapeData>("kamra.api.tape_chart", {
        property: getCurrentProperty(), start_date: start, days: spanDays,
      }).then((res) => {
        setData(res)
        if (res.monthly_quotas) setQuotas(res.monthly_quotas)
      })
    } else {
      call<HourlyData>("kamra.api.tape_chart_hourly", {
        property: getCurrentProperty(), date: start,
      }).then(setHourly)
    }
  }, [start, spanDays, refreshKey, mode])

  useEffect(load, [load])

  const openQuotaSheet = async () => {
    setQuotaError(null)
    setQuotaOpen(true)
    if (!quotaForm.room_type && roomTypesList.length > 0) {
      setQuotaForm((prev) => ({ ...prev, room_type: roomTypesList[0].id }))
    }
    try {
      const rows = await call<MonthlyQuotaRow[]>("kamra.monthly_quota.list_monthly_quotas", {
        property: getCurrentProperty(), active_only: 1,
      })
      setQuotas(rows)
    } catch (e) {
      setQuotaError(serverError(e))
    }
  }

  async function saveQuota() {
    if (!quotaForm.room_type) {
      setQuotaError(t("Select a room type."))
      return
    }
    setQuotaBusy(true)
    setQuotaError(null)
    try {
      await call("kamra.monthly_quota.save_monthly_quota", {
        property: getCurrentProperty(),
        room_type: quotaForm.room_type,
        quota_rooms: Number(quotaForm.quota_rooms) || 0,
        from_date: quotaForm.from_date,
        to_date: quotaForm.to_date,
        note: quotaForm.note,
      })
      const rows = await call<MonthlyQuotaRow[]>("kamra.monthly_quota.list_monthly_quotas", {
        property: getCurrentProperty(), active_only: 1,
      })
      setQuotas(rows)
      load()
    } catch (e) {
      setQuotaError(serverError(e))
    } finally {
      setQuotaBusy(false)
    }
  }

  async function releaseQuota(name: string) {
    setQuotaBusy(true)
    setQuotaError(null)
    try {
      await call("kamra.monthly_quota.release_monthly_quota", { name })
      setQuotas((prev) => prev.filter((q) => q.name !== name))
      load()
    } catch (e) {
      setQuotaError(serverError(e))
    } finally {
      setQuotaBusy(false)
    }
  }

  function openBooking(b: TapeBooking, dates?: { check_in: string; check_out: string }) {
    setSel(b)
    setError(null)
    setDatePreview(null)
    setDatesOpen(!!dates)
    const hb = b as HourlyBooking
    setDraft({
      check_in: dates?.check_in ?? b.check_in_date,
      check_out: dates?.check_out ?? b.check_out_date,
      from_time: hhmm(b.planned_check_in_time) || hb.from_hour || "",
      to_time: hhmm(b.planned_check_out_time) || hb.to_hour || "",
    })
  }

  const roomNumber = (room: string | null) =>
    room
      ? (data?.rooms.find((r) => r.name === room)?.room_number ??
         hourly?.rooms.find((r) => r.name === room)?.room_number ?? null)
      : null

  const datesChanged = !!sel &&
    (draft.check_in !== sel.check_in_date || draft.check_out !== sel.check_out_date)
  const datesValid = !!draft.check_in && !!draft.check_out && draft.check_in < draft.check_out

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

  const openRangeBooking = useCallback(
    (room: TapeRoom, anchor: string, current: string) => {
      if (!canBook) return
      const { checkIn, checkOut, nights } = rangeBounds(anchor, current)
      if (checkIn < todayIso()) {
        setRangeError(t("Cannot book past dates."))
        return
      }
      if (!isRangeFree(room, checkIn, checkOut)) {
        setRangeError(
          t("Room {room} is not free for the entire range {from} → {to}.", {
            room: room.room_number,
            from: checkIn,
            to: checkOut,
          }),
        )
        return
      }
      setRangeError(null)
      setRangeAnchor(null)
      newBooking({
        room_type: room.room_type,
        room: room.name,
        room_number: room.room_number,
        date: checkIn,
        stays: nights,
      })
    },
    [canBook, newBooking, t],
  )

  /* Drag existing booking bar (move room or resize dates) */
  function beginDrag(e: React.PointerEvent, b: TapeBooking, dragMode: DragMode) {
    if (e.pointerType === "touch" || e.button !== 0 || !b.room) return
    e.stopPropagation()
    dragRef.current = {
      b, mode: dragMode, x0: e.clientX, y0: e.clientY, dy: 0, days: 0, room: b.room, active: false,
    }
  }

  /* Drag empty cells in same room row to select check-in -> check-out */
  function beginCellDrag(e: React.PointerEvent, room: TapeRoom, date: string) {
    if (!canBook || e.pointerType === "touch" || e.button !== 0) return
    if (date < todayIso() || !isNightFree(room, date)) return
    setCellMenu(null)
    setRangeError(null)
    const next: CellRange = { room, anchor: date, current: date, dragging: true }
    cellRangeRef.current = next
    setCellRange(next)
  }

  function updateCellDrag(room: TapeRoom, date: string) {
    const cr = cellRangeRef.current
    if (!cr || !cr.dragging || cr.room.name !== room.name) return
    if (cr.current === date) return
    const next: CellRange = { ...cr, current: date }
    cellRangeRef.current = next
    setCellRange(next)
  }

  useEffect(() => {
    function onMove(e: PointerEvent) {
      const cr = cellRangeRef.current
      if (cr?.dragging) {
        const el = document.elementFromPoint(e.clientX, e.clientY)?.closest<HTMLElement>("[data-cell-date]")
        if (el?.dataset.cellRoom === cr.room.name && el.dataset.cellDate) {
          if (el.dataset.cellDate !== cr.current) {
            const next = { ...cr, current: el.dataset.cellDate }
            cellRangeRef.current = next
            setCellRange(next)
          }
        }
        return
      }
      const d = dragRef.current
      if (!d) return
      const dx = e.clientX - d.x0
      const dy = e.clientY - d.y0
      if (!d.active && Math.hypot(dx, dy) < 6) return
      const rtl = document.documentElement.dir === "rtl"
      let days = Math.round((rtl ? -dx : dx) / cellW)
      let room = d.b.room || ""
      const nights = Math.max(1, dayDiff(d.b.check_in_date, d.b.check_out_date))
      if (d.mode === "move") {
        const row = document.elementFromPoint(e.clientX, e.clientY)
          ?.closest<HTMLElement>("[data-room]")
        if (row?.dataset.room) room = row.dataset.room
        if (room !== d.b.room || d.b.status === "Checked In" || d.b.is_day_use) days = 0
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
      const cr = cellRangeRef.current
      if (cr?.dragging) {
        cellRangeRef.current = null
        setCellRange(null)
        if (cr.anchor !== cr.current) {
          suppressClick.current = true
          window.setTimeout(() => (suppressClick.current = false), 0)
          openRangeBooking(cr.room, cr.anchor, cr.current)
        }
        return
      }
      const d = dragRef.current
      dragRef.current = null
      setDrag(null)
      if (!d?.active) return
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
      cellRangeRef.current = null
      setCellRange(null)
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
  }, [data, cellW, openRangeBooking])

  useEffect(() => {
    if (!cellMenu) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setCellMenu(null)
    }
    const onClick = () => setCellMenu(null)
    window.addEventListener("keydown", onKey)
    window.addEventListener("click", onClick)
    return () => {
      window.removeEventListener("keydown", onKey)
      window.removeEventListener("click", onClick)
    }
  }, [cellMenu])

  const visibleRoomOrder = useMemo(() => {
    const out: TapeRoom[] = []
    for (const g of groups) {
      if (!collapsed.has(g.label)) out.push(...g.rooms)
    }
    return out
  }, [groups, collapsed])

  function focusGridCell(roomName: string, date: string) {
    const el = document.querySelector<HTMLElement>(
      `[data-cell-room="${CSS.escape(roomName)}"][data-cell-date="${CSS.escape(date)}"]`,
    )
    el?.focus()
  }

  function handleCellKeyDown(e: React.KeyboardEvent<HTMLElement>, room: TapeRoom, dateIdx: number) {
    const dates = data?.dates ?? []
    const date = dates[dateIdx]
    if (!date) return
    if (e.key === "Escape") {
      setCellRange(null)
      cellRangeRef.current = null
      setRangeAnchor(null)
      setCellMenu(null)
      return
    }
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault()
      const nextIdx = e.key === "ArrowRight" ? Math.min(dates.length - 1, dateIdx + 1) : Math.max(0, dateIdx - 1)
      const nextDate = dates[nextIdx]
      if (e.shiftKey && canBook) {
        const anchor = (cellRange && !cellRange.dragging && cellRange.room.name === room.name)
          ? cellRange.anchor
          : date
        const nextRange: CellRange = { room, anchor, current: nextDate, dragging: false }
        setCellRange(nextRange)
      } else {
        setCellRange(null)
      }
      focusGridCell(room.name, nextDate)
      return
    }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault()
      const rIdx = visibleRoomOrder.findIndex((r) => r.name === room.name)
      if (rIdx === -1) return
      const nextRIdx = e.key === "ArrowDown"
        ? Math.min(visibleRoomOrder.length - 1, rIdx + 1)
        : Math.max(0, rIdx - 1)
      setCellRange(null)
      focusGridCell(visibleRoomOrder[nextRIdx].name, date)
      return
    }
    if (e.key === "Enter" && cellRange && !cellRange.dragging && cellRange.room.name === room.name) {
      e.preventDefault()
      const { anchor, current } = cellRange
      setCellRange(null)
      openRangeBooking(room, anchor, current)
      return
    }
    if (e.key === "Enter" || e.key === " " || e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) {
      e.preventDefault()
      const rect = e.currentTarget.getBoundingClientRect()
      setCellMenu({ room, date, x: Math.min(rect.left, window.innerWidth - 240), y: Math.min(rect.bottom + 4, window.innerHeight - 200) })
    }
  }

  function handleCellClick(e: React.MouseEvent, room: TapeRoom, date: string) {
    if (suppressClick.current) return
    if (!canBook) return
    if (e.shiftKey && rangeAnchor && rangeAnchor.room.name === room.name) {
      openRangeBooking(room, rangeAnchor.date, date)
      return
    }
    if (rangeAnchor && rangeAnchor.room.name === room.name) {
      openRangeBooking(room, rangeAnchor.date, date)
      return
    }
    openRangeBooking(room, date, date)
  }

  async function confirmDates() {
    if (!sel || !datePreview) return
    await act(() => amendStay(sel.name, draft.check_in, draft.check_out,
      datePreview.needs_confirmation ? 1 : 0))
  }

  const checkInDue = !!sel && sel.status === "Confirmed" && sel.check_in_date <= todayIso()

  const activeRangeBounds = cellRange ? rangeBounds(cellRange.anchor, cellRange.current) : null

  return (
    <div className="pms-tape space-y-3" data-testid="tape-screen">
      <div className="space-y-2 rounded-2xl border border-zinc-200/80 bg-[#fbfaf8] px-3 py-3 sm:px-4">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-lg font-semibold tracking-tight text-zinc-900">{t("Tape chart")}</h1>
          <label className="relative min-w-0 flex-1 sm:max-w-[14rem] sm:flex-none">
            <Search className="pointer-events-none absolute start-2.5 top-2.5 size-4 text-zinc-400" aria-hidden />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("Search room…")}
              aria-label={t("Search room number or room type")}
              data-testid="tape-search"
              className="w-full rounded-lg border border-zinc-200 bg-white py-1.5 ps-8 pe-2.5 text-base text-zinc-900 placeholder:text-zinc-400 focus:outline-2 focus:outline-offset-1 focus:outline-brand-600 sm:text-sm"
            />
          </label>
          <div
            className="inline-flex rounded-lg border border-zinc-200 bg-white p-0.5 text-sm"
            role="group"
            aria-label={t("Visible days")}
            data-testid="tape-day-span"
          >
            <Button
              variant="ghost"
              className={cn(
                "h-8 rounded-md px-2.5 text-xs font-semibold",
                start === todayIso() ? "bg-brand-600 text-white hover:bg-brand-700 hover:text-white" : "text-zinc-600",
              )}
              onClick={() => setStart(todayIso())}
              data-testid="tape-today-btn"
            >
              {t("Today")}
            </Button>
            {DAY_SPANS.map((n) => (
              <button
                key={n}
                type="button"
                data-testid={`tape-span-${n}`}
                onClick={() => setSpan(n)}
                className={cn(
                  "rounded-md px-2.5 py-1 text-xs font-semibold transition",
                  spanDays === n
                    ? "bg-brand-50 text-brand-800"
                    : "text-zinc-500 hover:text-zinc-800",
                )}
              >
                {t("{n} days", { n })}
              </button>
            ))}
          </div>
          <Button
            variant="outline"
            className="sm:hidden"
            aria-expanded={filtersOpen}
            aria-controls="tape-filters-panel"
            data-testid="tape-filters-toggle"
            onClick={() => setFiltersOpen((v) => !v)}
          >
            <Filter className="size-4" />
            {t("Filters")}
            {activeFilterCount > 0 && (
              <span className="ms-1 rounded-full bg-brand-600 px-1.5 text-[10px] font-semibold text-white">
                {activeFilterCount}
              </span>
            )}
          </Button>
          <div className="pms-tape-date-controls ms-auto flex items-center gap-1">
            <Button variant="outline" aria-label={t("Previous")}
              onClick={() => setStart(shiftDate(start, mode === "day" ? -spanDays : -1) || todayIso())}>
              <ChevronLeft className="size-4 rtl:rotate-180" />
            </Button>
            <input type="date" className={cn(inputCls, "w-36 py-1.5")} value={start}
              onChange={(e) => setStart(e.target.value)} aria-label={t("Start date")} />
            <Button variant="outline" aria-label={t("Next")}
              onClick={() => setStart(shiftDate(start, mode === "day" ? spanDays : 1) || todayIso())}>
              <ChevronRight className="size-4 rtl:rotate-180" />
            </Button>
          </div>
        </div>

        <div
          id="tape-filters-panel"
          className={cn(
            "flex flex-wrap items-center gap-2",
            filtersOpen ? "flex" : "hidden sm:flex",
          )}
        >
          <select
            className={cn(inputCls, "w-auto max-w-[10rem] py-1.5")}
            value={rtFilter}
            onChange={(e) => setRtFilter(e.target.value)}
            aria-label={t("Filter by room type")}
            data-testid="tape-type-filter"
          >
            <option value="">{t("All room types")}</option>
            {roomTypesList.map((rt) => (
              <option key={rt.id} value={rt.label}>
                {rt.label}
              </option>
            ))}
          </select>
          <select
            className={cn(inputCls, "w-auto max-w-[8rem] py-1.5")}
            value={floorFilter}
            onChange={(e) => setFloorFilter(e.target.value)}
            aria-label={t("Filter by floor")}
            data-testid="tape-floor-filter"
          >
            <option value="">{t("All floors")}</option>
            {floorsList.map((fl) => (
              <option key={fl} value={fl}>
                {t("Floor {n}", { n: fl })}
              </option>
            ))}
          </select>
          <select
            className={cn(inputCls, "w-auto max-w-[11rem] py-1.5")}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}
            aria-label={t("Filter by status")}
            data-testid="tape-status-filter"
          >
            <option value="all">{t("All statuses")}</option>
            <option value="daily">{t("Daily bookings")}</option>
            <option value="monthly">{t("Monthly contracts")}</option>
            <option value="maintenance">{t("Maintenance / OOO")}</option>
            <option value="held">{t("Held rooms")}</option>
            <option value="unassigned">{t("Unassigned")}</option>
          </select>
          <div className="inline-flex rounded-lg border border-zinc-200 bg-white p-0.5 text-sm">
            {(["day", "hour"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={cn(
                  "rounded-md px-2.5 py-1 font-medium transition",
                  mode === m
                    ? "bg-brand-50 text-brand-700"
                    : "text-zinc-500 hover:text-zinc-700",
                )}
              >
                {m === "day" ? t("Days") : t("Hourly")}
              </button>
            ))}
          </div>
          <Button variant="outline" className="hidden md:inline-flex" onClick={openQuotaSheet} data-testid="tape-monthly-quota-btn">
            <Layers className="size-4 text-emerald-600" />
            {t("Monthly quota")}
          </Button>
          <Button variant="outline" className="hidden lg:inline-flex" disabled={allocBusy} onClick={suggestAlloc}>
            <Sparkles className="size-4 text-brand-600" />
            {allocBusy ? t("Thinking...") : t("Auto-assign arrivals")}
          </Button>
          <Button
            variant="outline"
            onClick={toggleCompact}
            aria-pressed={compact}
            data-testid="tape-compact-toggle"
            title={t("Toggle compact view for large hotels")}
          >
            {compact ? <Maximize2 className="size-4" /> : <Minimize2 className="size-4" />}
            <span className="hidden sm:inline">{compact ? t("Comfortable") : t("Compact")}</span>
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-zinc-200/70 pt-2 text-[11px] text-zinc-500">
          <span className="inline-flex items-center gap-1"><BedDouble className="size-3 text-sky-600" />{t("Booking")}</span>
          <span className="inline-flex items-center gap-1"><Building2 className="size-3 text-emerald-700" />{t("Monthly")}</span>
          <span className="inline-flex items-center gap-1"><Wrench className="size-3 text-rose-600" />{t("Maintenance")}</span>
          <span className="inline-flex items-center gap-1"><Lock className="size-3 text-zinc-500" />{t("Held")}</span>
          <span className="inline-flex items-center gap-1"><Sparkles className="size-3 text-amber-600" />{t("Housekeeping")}</span>
          <span className="ms-auto text-zinc-400">
            {sellableConfirmed
              ? t("Sellable from availability")
              : t("Sellable not confirmed")}
          </span>
        </div>
      </div>

      {rangeAnchor && (
        <div className="mb-2 flex items-center justify-between rounded-lg border border-brand-200 bg-brand-50 px-3 py-1.5 text-xs text-brand-800">
          <span>
            {t("Range start: Room {room} on {date}. Click an end date on the same row to open Create Reservation.", {
              room: rangeAnchor.room.room_number,
              date: rangeAnchor.date,
            })}
          </span>
          <button type="button" onClick={() => setRangeAnchor(null)} className="font-semibold underline">
            {t("Cancel")}
          </button>
        </div>
      )}

      {rangeError && (
        <div role="alert" className="mb-2 flex items-center justify-between rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs text-rose-700">
          <span>{rangeError}</span>
          <button type="button" onClick={() => setRangeError(null)} aria-label={t("Dismiss")}>
            <X className="size-3.5" />
          </button>
        </div>
      )}

      {activeRangeBounds && cellRange && (
        <div
          className="fixed bottom-[max(1rem,env(safe-area-inset-bottom))] end-[max(1rem,env(safe-area-inset-right))] z-40 rounded-lg border border-sky-300 bg-sky-50 px-3.5 py-2 text-xs font-medium text-sky-900 shadow-lg"
          data-testid="tape-range-preview"
        >
          {t("Room {room}: {from} → {to} ({n} nights)", {
            room: cellRange.room.room_number,
            from: activeRangeBounds.checkIn,
            to: activeRangeBounds.checkOut,
            n: activeRangeBounds.nights,
          })}
          {!cellRange.dragging && (
            <span className="ms-2 font-normal text-sky-700">{t("Press Enter to create reservation, Esc to cancel.")}</span>
          )}
        </div>
      )}

      {mode === "hour" && hourly && (
        <TapeHourly
          data={hourly}
          rtFilter={rtFilter}
          floorFilter={floorFilter}
          statusFilter={statusFilter}
          search={search}
          compact={compact}
          onOpen={openBooking}
          onAssign={(b) => setMoving({ reservation: b.name, roomNumber: null })}
        />
      )}

      {mode === "day" && (data?.conflicts?.length ?? 0) > 0 && (
        <div className="mb-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          <span className="font-semibold">
            {tn(data!.conflicts.length, "{n} changeover conflict", "{n} changeover conflicts")}:
          </span>{" "}
          {data!.conflicts.map((c) => (
            <span key={c.in_res} className="me-3 whitespace-nowrap">
              {t("Room {room} on {date}: out {etd} ({out}) / in {eta} ({in})", {
                room: c.room_number,
                date: new Date(c.date).toLocaleDateString(uiDateLocale(moneyLocale()), { day: "numeric", month: "short" }),
                etd: c.etd, out: c.out_guest, eta: c.eta, in: c.in_guest,
              })}
            </span>
          ))}
        </div>
      )}

      {mode === "day" && (
        <div
          className="max-h-[72vh] overflow-auto rounded-2xl border border-zinc-200 bg-white"
          data-testid="tape-grid-scroll"
        >
          <div style={{ minWidth: roomColW + spanDays * cellW }}>
            {/* sticky header + position block */}
            <div className="sticky top-0 z-20 bg-white shadow-[0_1px_0_0_rgba(228,228,231,1)]">
              <div className="flex border-b border-zinc-200 bg-[#f8f6f3] text-xs font-medium text-zinc-500">
                <div
                  style={{ width: roomColW }}
                  className="sticky start-0 z-30 shrink-0 border-e border-zinc-200 bg-[#f8f6f3] px-3 py-2"
                >
                  {t("Room / Type")}
                </div>
                {data?.dates.map((d) => {
                  const day = new Date(d)
                  const weekend = day.getDay() === 0 || day.getDay() === 6
                  const isToday = d === todayIso()
                  return (
                    <div key={d} style={{ width: cellW }}
                      className={cn(
                        "shrink-0 border-s border-zinc-100 px-1 py-2 text-center",
                        weekend && "bg-brand-50/70 text-brand-800",
                        isToday && "bg-brand-600 text-white",
                      )}>
                      {day.toLocaleDateString(uiDateLocale(moneyLocale()), { weekday: "short" })}{" "}
                      <span className="font-semibold">{day.getDate()}</span>
                    </div>
                  )
                })}
              </div>
              <div className="flex border-b border-zinc-200 bg-white text-[10px]">
                <div
                  style={{ width: roomColW }}
                  className="sticky start-0 z-30 shrink-0 border-e border-zinc-200 bg-white px-3 py-1 font-medium uppercase tracking-wide text-zinc-400"
                >
                  {t("Sellable")}
                </div>
                {data?.position?.map((p) => {
                  const confirmed = sellableConfirmed && p.sellable !== undefined
                  return (
                  <div key={p.date} style={{ width: cellW }}
                    title={confirmed
                      ? [
                          t("{n} sellable", { n: p.sellable ?? 0 }),
                          t("{sold}/{capacity} sold ({occupancy}%)", { sold: p.sold, capacity: p.capacity, occupancy: p.occupancy }),
                          p.limit > p.capacity ? t("can sell to {limit} (overbooking)", { limit: p.limit }) : null,
                          p.premium_pct ? t("demand premium +{premium}%", { premium: p.premium_pct }) : null,
                          p.min_rate ? t("hurdle {amount}", { amount: `${cur()}${p.min_rate.toLocaleString(moneyLocale())}` }) : null,
                        ].filter(Boolean).join(" · ")
                      : t("Sellable not confirmed")}
                    className={cn("shrink-0 border-s border-zinc-100 px-1 py-1 text-center tabular-nums",
                      !confirmed ? "text-zinc-400"
                        : p.overbooked ? "bg-rose-50 font-bold text-rose-600"
                        : (p.sellable ?? 0) === 0 ? "bg-rose-50/60 text-rose-600"
                        : (p.sellable ?? 0) <= 2 ? "text-amber-700"
                          : "text-emerald-700")}>
                    <div className="font-semibold" data-testid={`house-sellable-${p.date}`}>
                      {confirmed ? p.sellable : "—"}
                    </div>
                    <div className="text-[9px] text-zinc-400">
                      {confirmed ? (
                        <>
                          {p.sold}/{p.capacity}
                          {p.premium_pct > 0 && <span className="ms-0.5 text-emerald-600">▲</span>}
                          {p.overbooked && translate(" OB")}
                        </>
                      ) : (
                        t("n/a")
                      )}
                    </div>
                  </div>
                  )
                })}
              </div>
            </div>

            {data && groups.length === 0 && (
              <p className="py-10 text-center text-sm text-zinc-400">
                {t("No rooms match the current filter.")}
              </p>
            )}

            {data &&
              groups.map((g) => {
                const isCollapsed = collapsed.has(g.label)
                const booked = g.rooms.filter((r) => r.bookings.length > 0).length
                const summaryDates = g.summary?.dates ?? []
                const showUnassignedRow =
                  g.unassigned.length > 0 ||
                  summaryDates.some((d) => d.unassigned_monthly_quota > 0) ||
                  statusFilter === "unassigned"
                return (
                  <div key={g.key} data-room-type={g.key}>
                    <div
                      style={{ minWidth: roomColW + spanDays * cellW }}
                      className="flex items-center border-b border-zinc-200 bg-zinc-50/90 text-xs"
                    >
                      <button
                        type="button"
                        onClick={() => toggleGroup(g.label)}
                        style={{ width: roomColW }}
                        className="sticky start-0 z-10 flex shrink-0 items-center gap-1.5 border-e border-zinc-200 bg-zinc-50 px-3 py-1.5 text-start font-semibold uppercase tracking-wide text-zinc-700 hover:bg-zinc-100"
                      >
                        <ChevronDown
                          className={cn("size-3.5 shrink-0 transition-transform", isCollapsed && "-rotate-90 rtl:rotate-90")}
                          aria-hidden
                        />
                        <span className="truncate">{translate(g.label)}</span>
                        <span className="ms-auto shrink-0 font-normal normal-case tracking-normal text-zinc-400">
                          {booked}/{g.totalRooms}
                        </span>
                      </button>
                      {/* per-type sellable from availability API — never from on-screen empty cells */}
                      {data.dates.map((d) => {
                        const cell = summaryDates.find((x) => x.date === d)
                        const confirmed = sellableConfirmed && cell?.sellable !== undefined
                        const avail = cell?.sellable
                        return (
                          <div
                            key={d}
                            style={{ width: cellW }}
                            title={confirmed
                              ? t("{type} · {n} sellable on {date}", { type: g.label, n: avail ?? 0, date: d })
                              : t("Sellable not confirmed")}
                            data-testid={`rt-sellable-${g.key}-${d}`}
                            className={cn(
                              "shrink-0 border-s border-zinc-200/60 px-1 py-1.5 text-center text-[11px] font-semibold tabular-nums",
                              !confirmed ? "text-zinc-400"
                                : avail === 0 ? "bg-rose-50/70 text-rose-600"
                                  : "text-emerald-700",
                            )}
                          >
                            {confirmed ? avail : "—"}
                          </div>
                        )
                      })}
                    </div>

                    {/* Unassigned row per room type & date (unassigned reservations + flexible monthly quota) */}
                    {!isCollapsed && showUnassignedRow && (
                      <div
                        data-unassigned-row={g.key}
                        className={cn("relative flex border-b border-dashed border-amber-300 bg-amber-50/30", rowHCls)}
                      >
                        <div
                          style={{ width: roomColW }}
                          className="sticky start-0 z-10 flex shrink-0 items-center gap-1.5 border-e border-amber-200 bg-amber-50/90 px-3 text-xs font-medium text-amber-800"
                        >
                          <Users className="size-3.5 shrink-0" aria-hidden />
                          <span className="truncate">{t("Unassigned")}</span>
                        </div>
                        {data.dates.map((d) => {
                          const cell = summaryDates.find((x) => x.date === d)
                          const mq = cell?.unassigned_monthly_quota ?? 0
                          return (
                            <div
                              key={d}
                              style={{ width: cellW }}
                              className="flex shrink-0 items-center justify-center border-s border-amber-200/50 px-0.5"
                            >
                              {mq > 0 && (
                                <span
                                  data-testid={`unassigned-mq-${g.key}-${d}`}
                                  title={t("{n} flexible monthly quota rooms not yet assigned", { n: mq })}
                                  className="inline-flex items-center gap-0.5 rounded bg-emerald-100 px-1 py-0.5 text-[10px] font-semibold text-emerald-800"
                                >
                                  <Building2 className="size-2.5 shrink-0" aria-hidden />
                                  +{mq}
                                </span>
                              )}
                            </div>
                          )
                        })}
                        {g.unassigned.map((b) => {
                          const s0 = dayDiff(data.start, b.check_in_date)
                          const e0 = b.is_day_use ? s0 + 1 : dayDiff(data.start, b.check_out_date)
                          const s = Math.max(0, s0)
                          const e = Math.min(spanDays, e0)
                          if (e <= 0 || s >= spanDays) return null
                          return (
                            <button
                              key={b.name}
                              type="button"
                              data-unassigned-stay={b.name}
                              onClick={() => setMoving({ reservation: b.name, roomNumber: null })}
                              style={{
                                insetInlineStart: roomColW + s * cellW + 2,
                                width: Math.max(12, (e - s) * cellW - 4),
                              }}
                              className={cn(
                                "absolute flex cursor-pointer items-center gap-1 truncate rounded-md border border-amber-400 bg-amber-500 px-1.5 text-start font-medium text-white shadow-sm hover:bg-amber-600",
                                barCls,
                              )}
                              title={t("Unassigned: {guest} · {from} → {to} · Click to assign room", {
                                guest: b.guest_name,
                                from: b.check_in_date,
                                to: b.check_out_date,
                              })}
                            >
                              <Users className="size-3 shrink-0" aria-hidden />
                              <span className="truncate">{b.guest_name}</span>
                            </button>
                          )
                        })}
                      </div>
                    )}

                    {!isCollapsed &&
                      g.rooms.map((room) => (
                        <div key={room.name} data-room={room.name}
                          className={cn("relative flex border-b border-zinc-100", rowHCls,
                            drag?.active && drag.room === room.name && drag.room !== drag.b.room &&
                              "bg-brand-50 outline-2 -outline-offset-2 outline-brand-600/40")}>
                          <div
                            style={{ width: roomColW }}
                            className="sticky start-0 z-10 flex shrink-0 items-center justify-between gap-1 border-e border-zinc-200 bg-white px-3"
                          >
                            <div className="min-w-0 truncate">
                              <span className={cn("font-semibold text-zinc-900", compact ? "text-xs" : "text-sm")}>
                                {room.room_number}
                              </span>
                              {room.floor ? (
                                <span className="ms-1.5 text-[10px] text-zinc-400">
                                  {t("Fl. {n}", { n: room.floor })}
                                </span>
                              ) : (
                                <span className="ms-1.5 text-[10px] text-zinc-400">
                                  {room.room_type_name || room.room_type}
                                </span>
                              )}
                            </div>
                            {(() => {
                              const hk = hkTone(room.housekeeping_status)
                              const HkIcon = hk.Icon
                              return (
                                <span
                                  className={cn("inline-flex shrink-0 items-center gap-0.5 text-[9px] font-medium uppercase", hk.cls)}
                                  title={t("Housekeeping: {status}", { status: t(room.housekeeping_status) })}
                                  data-hk-status={room.housekeeping_status}
                                >
                                  <HkIcon className="size-2.5 shrink-0" aria-hidden />
                                  {t(room.housekeeping_status)}
                                </span>
                              )
                            })()}
                          </div>
                          {data.dates.map((d, dIdx) => {
                            const free = isNightFree(room, d)
                            const inSelectedRange =
                              !!activeRangeBounds &&
                              cellRange?.room.name === room.name &&
                              d >= activeRangeBounds.checkIn &&
                              d < activeRangeBounds.checkOut
                            const isAnchor = rangeAnchor?.room.name === room.name && rangeAnchor.date === d
                            const bookable = canBook && d >= todayIso() && free
                            return (
                              <button
                                key={d}
                                type="button"
                                style={{ width: cellW }}
                                data-cell-room={room.name}
                                data-cell-date={d}
                                aria-label={t("Room {room} on {date}", { room: room.room_number, date: d })}
                                onPointerDown={(ev) => beginCellDrag(ev, room, d)}
                                onPointerEnter={() => updateCellDrag(room, d)}
                                onClick={(ev) => bookable && handleCellClick(ev, room, d)}
                                onContextMenu={(ev) => {
                                  ev.preventDefault()
                                  setCellMenu({ room, date: d, x: Math.min(ev.clientX, window.innerWidth - 240), y: Math.min(ev.clientY, window.innerHeight - 200) })
                                }}
                                onKeyDown={(ev) => handleCellKeyDown(ev, room, dIdx)}
                                className={cn(
                                  "shrink-0 border-s border-zinc-100 focus:outline-2 focus:-outline-offset-2 focus:outline-brand-600",
                                  bookable && "hover:bg-brand-50/70",
                                  inSelectedRange && "bg-sky-200/70 ring-1 ring-inset ring-sky-500",
                                  isAnchor && "bg-brand-100 ring-2 ring-inset ring-brand-600",
                                  room.housekeeping_status === "Out of Order" && "bg-rose-50/40",
                                )}
                              />
                            )
                          })}

                          {/* blocks: Monthly lease, Maintenance, or Held */}
                          {(room.blocks ?? []).map((k) => {
                            const s = Math.max(0, dayDiff(data.start, k.from_date))
                            const e = Math.min(spanDays, dayDiff(data.start, k.to_date))
                            if (e <= 0 || s >= spanDays) return null
                            const cat = blockCategory(k)
                            const isMonthly = cat === "monthly"
                            const isMaint = cat === "maintenance"
                            const label = isMonthly
                              ? `${t("Monthly")}${k.lease_tenant ? ` · ${k.lease_tenant}` : ""}`
                              : isMaint
                                ? t("Maintenance")
                                : t(k.reason)
                            return (
                              <div
                                key={k.name}
                                data-block-category={cat}
                                style={{
                                  insetInlineStart: roomColW + s * cellW + 2,
                                  width: Math.max(10, (e - s) * cellW - 4),
                                  backgroundImage: isMonthly
                                    ? "repeating-linear-gradient(45deg, #d1fae5 0 6px, #a7f3d0 6px 12px)"
                                    : isMaint
                                      ? "repeating-linear-gradient(45deg, #fee2e2 0 6px, #fecaca 6px 12px)"
                                      : "repeating-linear-gradient(45deg, #e4e4e7 0 6px, #f4f4f5 6px 12px)",
                                }}
                                className={cn(
                                  "pointer-events-none absolute flex items-center gap-1 truncate rounded-md border px-1.5 text-start font-medium",
                                  barCls,
                                  isMonthly
                                    ? "border-emerald-400 text-emerald-900"
                                    : isMaint
                                      ? "border-rose-400 text-rose-900"
                                      : "border-zinc-300 text-zinc-700",
                                )}
                                title={`${label}${k.note ? ` · ${k.note}` : ""} · ${k.from_date} → ${k.to_date}`}
                              >
                                {isMonthly ? (
                                  <Building2 className="size-3 shrink-0" aria-hidden />
                                ) : isMaint ? (
                                  <Wrench className="size-3 shrink-0" aria-hidden />
                                ) : (
                                  <Lock className="size-3 shrink-0" aria-hidden />
                                )}
                                <span className="truncate">{label}</span>
                              </div>
                            )
                          })}

                          {/* daily booking bars */}
                          {room.bookings.map((b) => {
                            const dd = drag?.active && drag.b.name === b.name ? drag : null
                            let s0 = dayDiff(data.start, b.check_in_date)
                            let e0 = b.is_day_use ? s0 + 1 : dayDiff(data.start, b.check_out_date)
                            if (dd?.mode === "move") { s0 += dd.days; e0 += dd.days }
                            if (dd?.mode === "start") s0 += dd.days
                            if (dd?.mode === "end") e0 += dd.days
                            const s = Math.max(0, s0)
                            const e = Math.min(spanDays, e0)
                            if (e <= 0 || s >= spanDays) return null
                            const seg = segment(b)
                            const eta = hhmm(b.planned_check_in_time)
                            const etd = hhmm(b.planned_check_out_time)
                            const inConflict = data.conflicts?.some(
                              (c) => c.in_res === b.name || c.out_res === b.name)
                            const roomDrop = dd?.mode === "move" && dd.room !== b.room
                            const resizable = !b.is_day_use
                            return (
                              <button key={b.name}
                                type="button"
                                data-stay={b.name}
                                data-booking-category="daily"
                                onPointerDown={(ev) => beginDrag(ev, b, "move")}
                                onClick={() => {
                                  if (suppressClick.current) return
                                  openBooking(b)
                                }}
                                style={{
                                  insetInlineStart: roomColW + s * cellW + 2,
                                  width: Math.max(8, (e - s) * cellW - 4),
                                  transform: roomDrop ? `translateY(${dd!.dy}px)` : undefined,
                                }}
                                className={cn(
                                  "group absolute flex cursor-pointer select-none items-center gap-1 truncate rounded-md px-1.5 text-start font-medium text-white",
                                  barCls,
                                  b.status === "Checked In" ? "bg-brand-600 hover:bg-brand-700"
                                    : "bg-sky-600 hover:bg-sky-700",
                                  inConflict && "ring-2 ring-rose-500 ring-offset-1",
                                  dd && "pointer-events-none z-20 cursor-grabbing opacity-90 shadow-lg ring-2 ring-white",
                                )}
                                title={(`${t("Daily")} · ${b.guest_name} · ${t(seg.label)} · ${b.check_in_date}${eta ? ` ${eta}` : ""} → ${b.check_out_date}${etd ? ` ${etd}` : ""}` +
                                  (inConflict ? ` · ${t("CHANGEOVER CONFLICT")}` : ""))}>
                                {resizable && b.status === "Confirmed" && s0 >= 0 && (
                                  <span aria-hidden data-handle="start"
                                    onPointerDown={(ev) => beginDrag(ev, b, "start")}
                                    className="absolute inset-y-0 start-0 w-2 cursor-ew-resize rounded-s-md group-hover:bg-white/30" />
                                )}
                                {resizable && e0 <= spanDays && (
                                  <span aria-hidden data-handle="end"
                                    onPointerDown={(ev) => beginDrag(ev, b, "end")}
                                    className="absolute inset-y-0 end-0 w-2 cursor-ew-resize rounded-e-md group-hover:bg-white/30" />
                                )}
                                {seg.vip ? (
                                  <Star className="size-3 shrink-0 fill-amber-300 text-amber-300" aria-hidden />
                                ) : (
                                  <BedDouble className="size-3 shrink-0 opacity-90" aria-hidden />
                                )}
                                <span className="truncate">
                                  {eta && <span className="me-1 font-normal opacity-75">{eta}</span>}
                                  {b.guest_name}
                                </span>
                                {etd && (e - s) >= 2 && (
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
      )}

      {/* Keyboard-accessible cell menu */}
      {cellMenu && (
        <div
          role="menu"
          aria-label={t("Cell actions")}
          data-testid="tape-cell-menu"
          style={{ left: cellMenu.x, top: cellMenu.y }}
          onClick={(e) => e.stopPropagation()}
          className="fixed z-50 w-56 rounded-xl border border-zinc-200 bg-white p-1.5 shadow-xl"
        >
          <div className="border-b border-zinc-100 px-2.5 py-1.5 text-xs font-semibold text-zinc-600">
            {t("Room {room} · {date}", { room: cellMenu.room.room_number, date: cellMenu.date })}
          </div>
          {canBook && cellMenu.date >= todayIso() && isNightFree(cellMenu.room, cellMenu.date) && (
            <>
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  const { room, date } = cellMenu
                  setCellMenu(null)
                  openRangeBooking(room, date, date)
                }}
                className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-start text-sm text-zinc-800 hover:bg-zinc-100"
              >
                <Plus className="size-4 text-brand-600" aria-hidden />
                {t("New booking (1 night)")}
              </button>
              {rangeAnchor && rangeAnchor.room.name === cellMenu.room.name ? (
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    const { room, date } = cellMenu
                    const anchor = rangeAnchor.date
                    setCellMenu(null)
                    openRangeBooking(room, anchor, date)
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-start text-sm font-medium text-brand-700 hover:bg-brand-50"
                >
                  <CalendarRange className="size-4" aria-hidden />
                  {t("End range here ({n} nights)", { n: rangeBounds(rangeAnchor.date, cellMenu.date).nights })}
                </button>
              ) : (
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setRangeAnchor({ room: cellMenu.room, date: cellMenu.date })
                    setCellMenu(null)
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-start text-sm text-zinc-800 hover:bg-zinc-100"
                >
                  <CalendarRange className="size-4 text-sky-600" aria-hidden />
                  {t("Start range selection")}
                </button>
              )}
            </>
          )}
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              const rt = cellMenu.room.room_type
              const dt = cellMenu.date
              setCellMenu(null)
              setQuotaForm((prev) => ({
                ...prev,
                room_type: rt,
                from_date: dt,
                to_date: shiftDate(dt, 30) || dt,
              }))
              openQuotaSheet()
            }}
            className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-start text-sm text-zinc-800 hover:bg-zinc-100"
          >
            <Layers className="size-4 text-emerald-600" aria-hidden />
            {t("Manage monthly quota")}
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => setCellMenu(null)}
            className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-start text-xs text-zinc-500 hover:bg-zinc-100"
          >
            <X className="size-3.5" aria-hidden />
            {t("Close menu")}
          </button>
        </div>
      )}

      {/* Legend */}
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-zinc-500">
        <span className="flex items-center gap-1.5">
          <BedDouble className="size-3.5 text-sky-600" aria-hidden />
          <Badge tone="sky">{t("Daily (Confirmed)")}</Badge>
          <Badge tone="brand">{t("Daily (Checked in)")}</Badge>
        </span>
        <span className="flex items-center gap-1 text-emerald-700">
          <Building2 className="size-3.5" aria-hidden /> {t("Monthly contract")}
        </span>
        <span className="flex items-center gap-1 text-rose-700">
          <Wrench className="size-3.5" aria-hidden /> {t("Maintenance / OOO")}
        </span>
        <span className="flex items-center gap-1 text-zinc-600">
          <Lock className="size-3.5" aria-hidden /> {t("Held")}
        </span>
        <span className="flex items-center gap-1 text-amber-700">
          <Users className="size-3.5" aria-hidden /> {t("Unassigned")}
        </span>
        <span className="text-zinc-400">
          {mode === "day"
            ? t("Drag empty cells on a row to book dates (e.g. 1→3 = 2 nights), drag a bar to move rooms, or use Arrow keys + Shift / Enter.")
            : t("Click a bar to open the stay or assign an unassigned reservation.")}
        </span>
      </div>

      {/* Monthly Quota management sheet */}
      {quotaOpen && (
        <Sheet
          title={t("Flexible monthly quota")}
          description={t("Reserve room-type capacity for monthly contracts before assigning specific room numbers.")}
          onClose={() => setQuotaOpen(false)}
          footer={
            <div className="flex justify-end">
              <Button variant="outline" onClick={() => setQuotaOpen(false)}>{t("Close")}</Button>
            </div>
          }
        >
          <div className="space-y-4">
            <div className="space-y-3 rounded-xl border border-zinc-200 bg-zinc-50/70 p-3">
              <h3 className="text-sm font-semibold text-zinc-800">{t("Add monthly quota")}</h3>
              <label className="block">
                <span className="mb-1 block text-xs font-medium text-zinc-600">{t("Room type")}</span>
                <select
                  className={inputCls}
                  value={quotaForm.room_type}
                  onChange={(e) => setQuotaForm({ ...quotaForm, room_type: e.target.value })}
                >
                  {roomTypesList.map((rt) => (
                    <option key={rt.id} value={rt.id}>{rt.label}</option>
                  ))}
                </select>
              </label>
              <div className="grid grid-cols-3 gap-2">
                <label className="block">
                  <span className="mb-1 block text-xs font-medium text-zinc-600">{t("Rooms")}</span>
                  <input
                    type="number"
                    min={1}
                    className={inputCls}
                    value={quotaForm.quota_rooms}
                    onChange={(e) => setQuotaForm({ ...quotaForm, quota_rooms: e.target.value })}
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block text-xs font-medium text-zinc-600">{t("From")}</span>
                  <input
                    type="date"
                    className={inputCls}
                    value={quotaForm.from_date}
                    onChange={(e) => setQuotaForm({ ...quotaForm, from_date: e.target.value })}
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block text-xs font-medium text-zinc-600">{t("To (exclusive)")}</span>
                  <input
                    type="date"
                    className={inputCls}
                    value={quotaForm.to_date}
                    onChange={(e) => setQuotaForm({ ...quotaForm, to_date: e.target.value })}
                  />
                </label>
              </div>
              <label className="block">
                <span className="mb-1 block text-xs font-medium text-zinc-600">{t("Note")}</span>
                <input
                  type="text"
                  className={inputCls}
                  value={quotaForm.note}
                  onChange={(e) => setQuotaForm({ ...quotaForm, note: e.target.value })}
                  placeholder={t("e.g. Monthly corporate pool")}
                />
              </label>
              <Button disabled={quotaBusy} onClick={saveQuota}>
                {quotaBusy ? t("Saving…") : t("Save monthly quota")}
              </Button>
            </div>

            {quotaError && (
              <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
                {translate(quotaError)}
              </div>
            )}

            <div className="space-y-2">
              <h3 className="text-sm font-semibold text-zinc-800">{t("Active monthly quotas")}</h3>
              {quotas.length === 0 ? (
                <p className="text-sm text-zinc-400">{t("No active monthly quotas.")}</p>
              ) : (
                quotas.map((q) => (
                  <div key={q.name} className="flex items-center justify-between gap-3 rounded-xl border border-zinc-200 p-3">
                    <div>
                      <div className="text-sm font-semibold text-zinc-900">
                        {q.room_type_name || q.room_type} · {q.quota_rooms} {t("rooms")}
                      </div>
                      <div className="text-xs text-zinc-500">
                        {q.from_date} → {q.to_date}
                        {q.note ? ` · ${q.note}` : ""}
                      </div>
                    </div>
                    <Button variant="outline" disabled={quotaBusy} onClick={() => releaseQuota(q.name)}>
                      <Trash2 className="size-3.5 text-rose-600" />
                      {t("Release")}
                    </Button>
                  </div>
                ))
              )}
            </div>
          </div>
        </Sheet>
      )}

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
              <Link to={`/reservations?q=${encodeURIComponent(sel.name)}`}
                className="inline-flex items-center gap-1.5 text-sm font-medium text-brand-700 hover:underline">
                <ExternalLink className="size-4" aria-hidden />
                {t("Open reservation")}
              </Link>
              <Button variant="outline" onClick={() => setSel(null)}>{t("Close")}</Button>
            </div>
          }
        >
          <div className="space-y-4">
            <dl className="grid grid-cols-3 gap-3 rounded-lg border border-zinc-200 bg-zinc-50 p-3 text-sm">
              <div>
                <dt className="text-xs text-zinc-500">{t("Room")}</dt>
                <dd className="font-semibold">{roomNumber(sel.room) ?? t("Unassigned")}</dd>
              </div>
              <div>
                <dt className="text-xs text-zinc-500">{t("Check-in")}</dt>
                <dd className="font-semibold tabular-nums">{sel.check_in_date}</dd>
              </div>
              <div>
                <dt className="text-xs text-zinc-500">{t("Check-out")}</dt>
                <dd className="font-semibold tabular-nums">{sel.check_out_date}</dd>
              </div>
            </dl>

            <div className="grid grid-cols-2 gap-2" role="group" aria-label={t("Stay actions")}>
              <Button variant="outline" disabled={busy} className="justify-start"
                onClick={() => setMoving({ reservation: sel.name, roomNumber: roomNumber(sel.room) })}>
                <ArrowLeftRight className="size-4" aria-hidden />
                {sel.room ? t("Move room") : t("Assign room")}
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
                      onChange={(e) => setDraft({ ...draft, check_in: e.target.value })} />
                  </label>
                  <label className="block">
                    <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Check-out")}</span>
                    <input type="date" className={inputCls} value={draft.check_out}
                      min={draft.check_in}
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
                      ? t("Nights already charged keep their line; TravigoPMS credits {amt} for the lower rate.", {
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

            <div className="rounded-lg border border-zinc-200 p-3">
              <span className="mb-2 block text-sm font-medium text-zinc-600">
                {sel.is_day_use === 1 ? t("Day-use hours") : t("Arrival / departure times (ETA · ETD)")}
              </span>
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

function TapeHourly({
  data,
  rtFilter,
  floorFilter,
  statusFilter,
  search,
  compact,
  onOpen,
  onAssign,
}: {
  data: HourlyData
  rtFilter: string
  floorFilter: string
  statusFilter: StatusFilter
  search: string
  compact: boolean
  onOpen: (b: TapeBooking) => void
  onAssign: (b: TapeBooking) => void
}) {
  const { t } = useT()
  const hours: number[] = []
  for (let h = data.start_hour; h <= data.end_hour; h++) hours.push(h)
  const span = data.end_hour - data.start_hour || 1
  const roomColW = compact ? 156 : 184
  const hourW = compact ? 44 : 56
  const gridW = hours.length * hourW
  const rowHCls = compact ? "h-8" : "h-12"
  const barCls = compact ? "top-1 h-6 text-[11px]" : "top-2 h-8 text-xs"

  const left = (tm?: string) =>
    ((hhmmToNum(tm) - data.start_hour) / span) * gridW
  const width = (from?: string, to?: string) =>
    Math.max(hourW * 0.6, ((hhmmToNum(to) - hhmmToNum(from)) / span) * gridW)

  const filteredRooms = useMemo(() => {
    return data.rooms.filter((r) => {
      const label = r.room_type_name || r.room_type
      if (rtFilter && label !== rtFilter) return false
      if (floorFilter && String(r.floor || "") !== floorFilter) return false
      if (!roomMatchesSearch(r, search)) return false
      return roomMatchesStatus(r, statusFilter)
    })
  }, [data.rooms, rtFilter, floorFilter, search, statusFilter])

  const unassignedRows = useMemo(() => {
    const out: { roomType: string; label: string; bookings: HourlyBooking[]; mq: number; sellable: number | null }[] = []
    const sellableConfirmed = !!(data.room_type_summary?.length)
    for (const s of data.room_type_summary ?? []) {
      if (rtFilter && s.room_type_name !== rtFilter) continue
      if (search.trim() && !s.room_type_name.toLowerCase().includes(search.trim().toLowerCase())) continue
      const bookings = data.unassigned_by_type?.[s.room_type] ?? []
      const dCell = s.dates?.[0]
      const mq = dCell?.unassigned_monthly_quota ?? 0
      const sellable = sellableConfirmed && dCell?.sellable !== undefined ? dCell.sellable : null
      if (statusFilter === "unassigned" || bookings.length > 0 || mq > 0) {
        out.push({ roomType: s.room_type, label: s.room_type_name, bookings, mq, sellable })
      }
    }
    return out
  }, [data, rtFilter, search, statusFilter])

  return (
    <div className="max-h-[72vh] overflow-auto rounded-2xl border border-zinc-200 bg-white" data-testid="tape-hourly-grid">
      <div style={{ minWidth: roomColW + gridW }}>
        <div className="sticky top-0 z-20 flex border-b border-zinc-200 bg-zinc-50 text-xs font-medium text-zinc-500">
          <div style={{ width: roomColW }} className="sticky start-0 z-30 shrink-0 border-e border-zinc-200 bg-zinc-50 px-3 py-2">
            {t("Room / Type")} · {data.date}
          </div>
          {hours.map((h) => (
            <div
              key={h}
              style={{ width: hourW }}
              className="shrink-0 border-s border-zinc-100 px-1 py-2 text-center"
            >
              {String(h).padStart(2, "0")}:00
            </div>
          ))}
        </div>

        {unassignedRows.map((u) => (
          <div key={`u-${u.roomType}`} className={cn("flex items-center border-b border-dashed border-amber-300 bg-amber-50/40", rowHCls)}>
            <div style={{ width: roomColW }} className="sticky start-0 z-10 flex shrink-0 items-center justify-between gap-1 border-e border-amber-200 bg-amber-50 px-3 text-xs font-medium text-amber-800">
              <span className="truncate">{t("Unassigned")} · {u.label}</span>
              <span className={cn("shrink-0 text-[10px]", u.sellable === null ? "text-zinc-400" : "text-emerald-700")}>
                {u.sellable === null ? t("Sellable not confirmed") : t("Avail {n}", { n: u.sellable })}
              </span>
            </div>
            <div className="flex flex-1 items-center gap-2 px-3 text-xs">
              {u.mq > 0 && (
                <span className="inline-flex items-center gap-1 rounded bg-emerald-100 px-2 py-0.5 font-semibold text-emerald-800">
                  <Building2 className="size-3" aria-hidden />
                  {t("Monthly quota +{n}", { n: u.mq })}
                </span>
              )}
              {u.bookings.map((b) => (
                <button
                  key={b.name}
                  type="button"
                  onClick={() => onAssign(b)}
                  className="inline-flex items-center gap-1 rounded bg-amber-500 px-2 py-0.5 font-medium text-white hover:bg-amber-600"
                >
                  <Users className="size-3" aria-hidden />
                  {b.guest_name}
                </button>
              ))}
            </div>
          </div>
        ))}

        {filteredRooms.length === 0 && unassignedRows.length === 0 && (
          <p className="py-10 text-center text-sm text-zinc-400">
            {t("No rooms match the current filter.")}
          </p>
        )}

        {filteredRooms.map((room) => (
          <div key={room.name} className={cn("relative flex border-b border-zinc-100", rowHCls)}>
            <div style={{ width: roomColW }} className="sticky start-0 z-10 flex shrink-0 items-center justify-between gap-1 border-e border-zinc-200 bg-white px-3">
              <div className="min-w-0 truncate">
                <span className={cn("font-semibold", compact ? "text-xs" : "text-sm")}>{room.room_number}</span>
                <span className="ms-1.5 text-[10px] text-zinc-400">
                  {room.room_type_name || room.room_type}
                </span>
              </div>
              {room.housekeeping_status === "Out of Order" && (
                <span className="inline-flex items-center gap-0.5 text-[9px] font-medium uppercase text-rose-600">
                  <Wrench className="size-2.5" aria-hidden />
                  {t("Out of Order")}
                </span>
              )}
            </div>
            {hours.map((h) => (
              <div key={h} style={{ width: hourW }} className="shrink-0 border-s border-zinc-100" />
            ))}
            {(room.blocks ?? []).map((k) => {
              const cat = blockCategory(k)
              const isMonthly = cat === "monthly"
              const isMaint = cat === "maintenance"
              const label = isMonthly
                ? `${t("Monthly")}${k.lease_tenant ? ` · ${k.lease_tenant}` : ""}`
                : isMaint
                  ? t("Maintenance")
                  : t(k.reason)
              return (
                <div
                  key={k.name}
                  style={{ insetInlineStart: roomColW + 2, width: gridW - 4 }}
                  className={cn(
                    "pointer-events-none absolute flex items-center gap-1 rounded-md border px-2 font-medium",
                    barCls,
                    isMonthly
                      ? "border-emerald-400 bg-emerald-100/80 text-emerald-900"
                      : isMaint
                        ? "border-rose-400 bg-rose-100/80 text-rose-900"
                        : "border-zinc-300 bg-zinc-200/80 text-zinc-700",
                  )}
                >
                  {isMonthly ? (
                    <Building2 className="size-3 shrink-0" aria-hidden />
                  ) : isMaint ? (
                    <Wrench className="size-3 shrink-0" aria-hidden />
                  ) : (
                    <Lock className="size-3 shrink-0" aria-hidden />
                  )}
                  <span className="truncate">{label}</span>
                </div>
              )
            })}
            {room.bookings.map((b) => {
              const seg = segment(b)
              if (b.overnight) {
                return (
                  <button
                    key={b.name}
                    type="button"
                    onClick={() => onOpen(b)}
                    style={{ insetInlineStart: roomColW, width: gridW }}
                    className={cn("absolute flex items-center gap-1 rounded-md bg-zinc-200/70 px-2 text-start font-medium text-zinc-700 hover:bg-zinc-300/70", barCls)}
                    title={(`${b.guest_name} · ${t("overnight stay")}`)}
                  >
                    {seg.vip ? <Star className="size-3 fill-amber-400 text-amber-400" /> : <BedDouble className="size-3 opacity-70" />}
                    <span className="truncate">{b.guest_name} · {t("staying over")}</span>
                  </button>
                )
              }
              return (
                <button
                  key={b.name}
                  type="button"
                  onClick={() => onOpen(b)}
                  style={{ insetInlineStart: roomColW + left(b.from_hour) + 2, width: width(b.from_hour, b.to_hour) - 4 }}
                  className={cn(
                    "absolute flex items-center gap-1 truncate rounded-md px-1.5 text-start font-medium text-white",
                    barCls,
                    b.status === "Checked In" ? "bg-brand-600 hover:bg-brand-700" : "bg-sky-600 hover:bg-sky-700",
                  )}
                  title={translate("{v0} · {v1}-{v2} · day use", { v0: String(b.guest_name), v1: String(b.from_hour), v2: String(b.to_hour) })}
                >
                  {seg.vip ? (
                    <Star className="size-3 shrink-0 fill-amber-300 text-amber-300" aria-hidden />
                  ) : (
                    <BedDouble className="size-3 shrink-0 opacity-90" aria-hidden />
                  )}
                  <span className="truncate">
                    {b.guest_name} · {b.from_hour}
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
