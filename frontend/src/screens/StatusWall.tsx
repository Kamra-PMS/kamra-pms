import { useCallback, useEffect, useState, type ReactNode } from "react"
import {
  Ban,
  BedDouble,
  ChefHat,
  CircleCheckBig,
  ConciergeBell,
  DoorOpen,
  LogIn,
  LogOut,
  SearchCheck,
  Sparkles,
  SprayCan,
  Users,
  Wrench,
  type LucideIcon,
} from "lucide-react"

import { call, getCurrentProperty } from "../lib/api"
import { subscribeRealtime } from "../lib/realtime"
import { serverError } from "../lib/resource"
import { useT } from "../lib/i18n"

/*  Hotel status wall: the whole hotel on one TV screen in the back office,
    the way the kitchen display is for food. Read-only; it re-fetches the
    moment a room, task, ticket, order or reservation changes. Open it at
    /kamra/status-wall on the TV's browser and leave it. Laid out for a
    portrait TV, and still reads on a landscape one. */

interface WallItem {
  name: string
  subject?: string
  status?: string
  room_no?: string | null
  table_no?: string | null
  order_type?: string
  kot_no?: string | null
  outlet?: string | null
  assigned_to?: string | null
  age_mins: number | null
  late: boolean
}
interface Queue {
  count: number
  late: number
  top: WallItem[]
}
interface Staff {
  name: string
  open: number
  late: number
}
interface Done {
  total: number
  hk_tasks: number
  requests?: number
  work_orders?: number
  food?: number
}
interface Wall {
  property_name: string
  rooms: Record<string, number> & { occupied: number; vacant: number; total: number }
  movement: { arriving: number; departing: number; in_house: number }
  hk_tasks: Queue
  requests: Queue | null
  work_orders: Queue | null
  food: Queue | null
  late: number
  staff: Staff[]
  done_today: Done
}

// The doctypes the wall is built from; anything else on the property is noise.
const WATCHED = new Set(["Room", "Housekeeping Task", "Service Ticket", "POS Order", "Reservation"])

function age(mins: number | null): string {
  if (mins === null) return ""
  if (mins < 60) return `${mins}m`
  const h = Math.floor(mins / 60)
  return h < 24 ? `${h}h` : `${Math.floor(h / 24)}d`
}

function initials(name: string): string {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]).join("").toUpperCase()
}

/*  Look: Kamra's own - white cards with a hairline border, the soft-green
    icon chip, a quiet label over a big number, the green primary button for
    anything you press. Late is dark red, so it reads from across the room. */

function Avatar({ name, late = false }: { name?: string | null; late?: boolean }) {
  let tone = "bg-zinc-100 text-zinc-400"
  if (late) tone = "bg-red-100 text-red-600"
  else if (name) tone = "bg-brand-50 text-brand-700"
  return (
    <span className={`flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${tone}`}>
      {name ? initials(name) : "?"}
    </span>
  )
}

/** A section heading, as Kamra's other screens set them. */
function SectionTitle({ children }: { children: ReactNode }) {
  return <h2 className="mb-2.5 text-base font-semibold text-zinc-900">{children}</h2>
}

/** Kamra's icon chip; dark red when the tile is late. */
function Chip({ icon: Icon, late = false, tone }: { icon: LucideIcon; late?: boolean; tone?: string }) {
  return (
    <span className={`grid size-9 shrink-0 place-items-center rounded-lg ${
      tone ?? (late ? "bg-red-50 text-red-600" : "bg-brand-50 text-brand-700")}`}>
      <Icon className="size-5" strokeWidth={1.9} />
    </span>
  )
}

/** "2 late" (solid dark red) or "On time" (Kamra's green badge). */
function Status({ late, children }: { late: boolean; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium ${
      late ? "bg-red-100 text-red-600 ring-1 ring-inset ring-red-500/20" : "bg-brand-50 text-brand-700 ring-1 ring-inset ring-brand-600/20"}`}>
      {children}
    </span>
  )
}

/** What a tile shows when there is nothing waiting. */
function AllClear({ icon: Icon }: { icon: LucideIcon }) {
  return (
    <div className="flex flex-1 items-center justify-center py-3">
      <div className="relative">
        <div className="grid size-14 place-items-center rounded-2xl bg-brand-50">
          <Icon className="size-7 text-brand-600/50" strokeWidth={1.5} />
        </div>
        <CircleCheckBig className="absolute -bottom-1.5 -right-1.5 size-6 rounded-full bg-white text-brand-600" />
      </div>
    </div>
  )
}

/** Kamra's card; a late one gets a dark red edge down its left side. */
const card = (late: boolean) =>
  `flex flex-col rounded-xl border bg-white p-4 shadow-sm ${
    late ? "border-red-200 border-l-4 border-l-red-400" : "border-zinc-200"}`

/** Kamra's primary button, small: the thing on the wall you can press. */
const action = "inline-flex items-center gap-1 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-brand-700"

function TaskCard({ title, icon, q, done, label, href }: {
  title: string
  icon: LucideIcon
  q: Queue
  done: number
  label: (i: WallItem) => string
  href: string
}) {
  const { t, tn } = useT()
  // the share of today's work already finished; a late item turns it red
  const pct = q.count + done ? Math.round((100 * done) / (q.count + done)) : 100
  const late = q.late > 0
  return (
    <div className={`min-h-56 ${card(late)}`}>
      <div className="flex items-center gap-2.5">
        <Chip icon={icon} late={late} />
        <span className="flex-1 truncate text-[13px] font-medium text-zinc-500">{title}</span>
        <Status late={late}>{late ? tn(q.late, "{n} late", "{n} late") : t("On time")}</Status>
      </div>
      <div className={`mt-2.5 text-2xl font-semibold tracking-tight ${late ? "text-red-600" : "text-zinc-900"}`}>
        {q.count ? tn(q.count, "{n} pending", "{n} pending") : t("All done")}
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-zinc-100">
        <div className={`h-full rounded-full ${late ? "bg-red-400" : "bg-brand-600"}`}
          style={{ width: `${Math.max(pct, 4)}%` }} />
      </div>

      {q.count === 0 ? (
        <AllClear icon={icon} />
      ) : (
        <ul className="mt-3 divide-y divide-zinc-100">
          {q.top.map((i) => (
            <li key={i.name} className="flex items-center gap-3 py-2">
              <Avatar name={i.assigned_to} late={i.late} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium text-zinc-800">{label(i)}</div>
                {!i.late && i.status && <div className="text-xs text-zinc-400">{t(i.status)}</div>}
              </div>
              <span className={`shrink-0 rounded-md px-1.5 py-0.5 text-xs font-semibold tabular-nums ${
                i.late ? "bg-red-50 text-red-600 ring-1 ring-inset ring-red-500/20" : "text-zinc-400"}`}>
                {i.late ? t("Late") : ""}
                {i.late && i.age_mins !== null ? " · " : ""}
                {i.age_mins !== null && age(i.age_mins)}
              </span>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-auto flex justify-end pt-3">
        <a href={href} className={action}>
          {q.count > q.top.length ? t("View all {n}", { n: q.count }) : t("View all")} →
        </a>
      </div>
    </div>
  )
}

/** The chip colours of a room-state tile, by what the state means. */
const TONES = {
  amber: "bg-amber-50 text-amber-600",
  brand: "bg-brand-50 text-brand-700",
  sky: "bg-sky-50 text-sky-600",
  red: "bg-red-50 text-red-600",
  zinc: "bg-zinc-100 text-zinc-500",
} as const

/** A room count, laid out like Kamra's KPI cards. */
function StateTile({ label, value, icon, tone }: {
  label: string
  value: number
  icon: LucideIcon
  tone: keyof typeof TONES
}) {
  return (
    <div className="rounded-xl border border-zinc-200 bg-white p-4 shadow-sm">
      <div className="flex items-center gap-2">
        <Chip icon={icon} tone={TONES[tone]} />
        <span className="truncate text-[13px] font-medium text-zinc-500">{label}</span>
      </div>
      <div className="mt-2 text-3xl font-semibold tracking-tight tabular-nums text-zinc-900">{value}</div>
    </div>
  )
}

export default function StatusWall() {
  const { t, tn } = useT()
  const [wall, setWall] = useState<Wall | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [clock, setClock] = useState(() => new Date())

  const load = useCallback(() => {
    call<Wall>("kamra.dashboards.status_wall", { property: getCurrentProperty() })
      .then((w) => {
        setWall(w)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [])

  useEffect(() => {
    load()
    const property = getCurrentProperty()
    const unsub = subscribeRealtime(load, {
      filter: (e) => !!e.doctype && WATCHED.has(e.doctype) && (!e.property || e.property === property),
      fallbackMs: 15_000,
    })
    // ages and "late" move with the clock even when nothing changes
    const refresh = setInterval(load, 60_000)
    const tick = setInterval(() => setClock(new Date()), 30_000)
    return () => {
      unsub()
      clearInterval(refresh)
      clearInterval(tick)
    }
  }, [load])

  const where = (i: WallItem) =>
    i.room_no ? t("Room {v0}", { v0: i.room_no }) : i.table_no ? t("Table {v0}", { v0: i.table_no }) : ""
  const line = (i: WallItem) => [where(i), i.subject ? t(i.subject) : ""].filter(Boolean).join(" · ")
  const foodLine = (i: WallItem) =>
    [where(i) || (i.order_type ? t(i.order_type) : ""), i.kot_no ? `KOT ${i.kot_no}` : "", i.outlet ?? ""]
      .filter(Boolean).join(" · ")

  const done = wall?.done_today
  const doneRows: [LucideIcon, string, number | undefined][] = done ? [
    [ConciergeBell, t("Guest requests"), done.requests],
    [Wrench, t("Work orders"), done.work_orders],
    [Sparkles, t("Housekeeping"), done.hk_tasks],
    [ChefHat, t("Food orders"), done.food],
  ] : []
  const staffLate = !!wall?.staff.some((s) => s.late > 0)

  return (
    <div className="min-h-screen bg-zinc-50 text-zinc-800">
      <div className="mx-auto max-w-6xl px-5 py-5">
        <header className="mb-5 flex items-center justify-between gap-6 rounded-xl border border-brand-100 bg-brand-50 px-5 py-4 shadow-sm">
          <div className="flex items-center gap-3">
            <span className="grid size-11 place-items-center rounded-xl bg-brand-600 text-white">
              <BedDouble className="size-6" strokeWidth={1.9} />
            </span>
            <div>
              <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">{t("Hotel Status")}</h1>
              <p className="text-sm text-zinc-500">{wall?.property_name ?? ""}</p>
            </div>
          </div>
          <div className="flex items-center gap-4">
            <span className="inline-flex items-center gap-1.5 rounded-md bg-white px-2 py-1 text-xs font-medium text-brand-700 ring-1 ring-inset ring-brand-600/20">
              <span className="relative flex size-2">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-brand-600 opacity-60" />
                <span className="relative inline-flex size-2 rounded-full bg-brand-600" />
              </span>
              {t("Live")}
            </span>
            <div className="text-right">
              <div className="text-3xl font-semibold tabular-nums tracking-tight text-zinc-900">
                {clock.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              </div>
              <div className="text-sm text-zinc-500">
                {clock.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" })}
              </div>
            </div>
          </div>
        </header>

        {error && (
          <div className="mb-5 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
            {t(error)}
          </div>
        )}

        {wall && done && (
          <div className="space-y-6">
            <section className="grid grid-cols-1 gap-x-2.5 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
              {wall.requests && (
                <TaskCard title={t("Guest requests")} icon={ConciergeBell} q={wall.requests}
                  done={done.requests ?? 0} label={line} href="/kamra/tickets" />
              )}
              {wall.work_orders && (
                <TaskCard title={t("Work orders")} icon={Wrench} q={wall.work_orders}
                  done={done.work_orders ?? 0} label={line} href="/kamra/tickets" />
              )}
              <TaskCard title={t("Housekeeping tasks")} icon={Sparkles} q={wall.hk_tasks}
                done={done.hk_tasks} label={line} href="/kamra/housekeeping-board" />
              {wall.food && (
                <TaskCard title={t("Food orders")} icon={ChefHat} q={wall.food}
                  done={done.food ?? 0} label={foodLine} href="/kamra/kitchen" />
              )}

              {/* the one tile meant to be seen from across the room */}
              <div className={`flex min-h-56 flex-col overflow-hidden rounded-xl border bg-white shadow-sm sm:col-span-2 ${
                wall.late ? "border-red-200" : "border-zinc-200"}`}>
                <div className={`flex items-center gap-3 px-4 py-3 ${wall.late ? "border-b border-red-100 bg-red-50 text-red-600" : ""}`}>
                  <Chip icon={SearchCheck}
                    tone={wall.late ? "bg-white text-red-600 ring-1 ring-red-100" : "bg-brand-50 text-brand-700"} />
                  <span className={`flex-1 text-[13px] font-medium ${wall.late ? "text-red-500" : "text-zinc-500"}`}>
                    {t("Running late")}
                  </span>
                  <span className={`text-2xl font-semibold tracking-tight ${wall.late ? "" : "text-zinc-900"}`}>
                    {wall.late ? tn(wall.late, "{n} late", "{n} late") : t("Nothing late")}
                  </span>
                </div>
                {wall.late ? (
                  <div className="grid flex-1 grid-cols-3 gap-2.5 p-4">
                    {([
                      [ConciergeBell, t("Guest requests"), wall.requests?.late],
                      [Wrench, t("Work orders"), wall.work_orders?.late],
                      [Sparkles, t("Housekeeping"), wall.hk_tasks.late],
                    ] as [LucideIcon, string, number | undefined][])
                      .filter(([, , n]) => n !== undefined)
                      .map(([Icon, label, n]) => (
                        <div key={label} className={`flex flex-col justify-center rounded-lg border p-4 ${
                          n ? "border-red-200 bg-red-50" : "border-zinc-200 bg-zinc-50"}`}>
                          <div className="flex items-center gap-1.5 text-xs font-medium text-zinc-500">
                            <Icon className="size-3.5" strokeWidth={2} />
                            <span className="truncate">{label}</span>
                          </div>
                          <div className={`mt-1 text-4xl font-semibold tabular-nums ${n ? "text-red-600" : "text-zinc-300"}`}>{n}</div>
                        </div>
                      ))}
                  </div>
                ) : (
                  <div className="flex flex-1 p-4">
                    <AllClear icon={SearchCheck} />
                  </div>
                )}
              </div>
            </section>

            <section>
              <SectionTitle>{t("Tasks & Staff")}</SectionTitle>
              <div className="grid grid-cols-1 gap-x-2.5 gap-y-3 lg:grid-cols-3">
                <div className={card(false)}>
                  <div className="flex items-center gap-2.5">
                    <Chip icon={CircleCheckBig} />
                    <span className="text-[13px] font-medium text-zinc-500">{t("Done today")}</span>
                  </div>
                  <div className="mt-2.5 text-2xl font-semibold tracking-tight text-zinc-900">
                    {tn(done.total, "{n} task", "{n} tasks")}
                  </div>
                  <ul className="mt-3 space-y-2.5">
                    {doneRows.filter(([, , n]) => n !== undefined).map(([Icon, label, n]) => (
                      <li key={label}>
                        <div className="flex items-center gap-2 text-sm text-zinc-600">
                          <Icon className="size-4 text-brand-600" strokeWidth={2} />
                          <span className="flex-1">{label}</span>
                          <span className="font-semibold tabular-nums text-zinc-900">{n}</span>
                        </div>
                        {/* each kind's share of the day's finished work */}
                        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-zinc-100">
                          <div className="h-full rounded-full bg-brand-600"
                            style={{ width: `${done.total ? Math.round((100 * (n ?? 0)) / done.total) : 0}%` }} />
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
                <div className={`lg:col-span-2 ${card(staffLate)}`}>
                  <div className="flex items-center gap-2.5">
                    <Chip icon={Users} late={staffLate} />
                    <span className="text-[13px] font-medium text-zinc-500">{t("Staff on tasks")}</span>
                  </div>
                  <div className="mt-2.5 text-2xl font-semibold tracking-tight text-zinc-900">
                    {wall.staff.length ? tn(wall.staff.length, "{n} person", "{n} people") : t("Nobody assigned")}
                  </div>
                  {wall.staff.length > 0 && (
                    <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {wall.staff.map((s) => (
                        <div key={s.name}
                          className={`flex items-center gap-3 rounded-lg border px-3 py-2 ${
                            s.late ? "border-red-200 bg-red-50" : "border-zinc-200 bg-zinc-50"}`}>
                          <Avatar name={s.name} late={s.late > 0} />
                          <div className="min-w-0 flex-1 leading-tight">
                            <div className="truncate text-sm font-medium text-zinc-900">{s.name}</div>
                            <div className="text-xs text-zinc-500">{tn(s.open, "{n} open", "{n} open")}</div>
                          </div>
                          {s.late > 0 && <Status late>{tn(s.late, "{n} late", "{n} late")}</Status>}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </section>

            <section>
              <SectionTitle>{t("Rooms")}</SectionTitle>
              <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-zinc-400">
                {t("Room state")} · {tn(wall.rooms.total, "{n} room", "{n} rooms")}
              </p>
              <div className="grid grid-cols-2 gap-x-2.5 gap-y-3 lg:grid-cols-4">
                <StateTile label={t("Dirty")} value={wall.rooms.Dirty ?? 0} icon={SprayCan} tone="amber" />
                <StateTile label={t("Clean")} value={wall.rooms.Clean ?? 0} icon={Sparkles} tone="brand" />
                <StateTile label={t("Inspected")} value={wall.rooms.Inspected ?? 0} icon={SearchCheck} tone="sky" />
                <StateTile label={t("Out of Order")} value={wall.rooms["Out of Order"] ?? 0} icon={Ban} tone="red" />
              </div>
              <p className="mb-2 mt-4 text-xs font-semibold uppercase tracking-wide text-zinc-400">
                {t("Occupancy status")}
              </p>
              <div className="grid grid-cols-2 gap-x-2.5 gap-y-3 lg:grid-cols-4">
                <StateTile label={t("Arriving")} value={wall.movement.arriving} icon={LogIn} tone="brand" />
                <StateTile label={t("Occupied")} value={wall.rooms.occupied} icon={BedDouble} tone="sky" />
                <StateTile label={t("Departing")} value={wall.movement.departing} icon={LogOut} tone="amber" />
                <StateTile label={t("Vacant")} value={wall.rooms.vacant} icon={DoorOpen} tone="zinc" />
              </div>
            </section>
          </div>
        )}
      </div>
    </div>
  )
}
