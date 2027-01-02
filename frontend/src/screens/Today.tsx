import { useCallback, useEffect, useState } from "react"
import {
  BedDouble,
  Check,
  ChevronRight,
  LogIn,
  Lock,
  SlidersHorizontal,
  X,
} from "lucide-react"
import { Link, useNavigate, useLocation, useOutletContext } from "react-router-dom"
import {
  call,
  getCurrentProperty,
  getSnapshot,
  setHousekeepingStatus,
  type ReservationRow,
  type RoomRow,
  type Snapshot,
} from "../lib/api"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "../components/ui/card"
import { RoomTag } from "../components/ui/room-tag"
import { Avatar } from "../components/ui/avatar"
import { RoomMediaButton } from "../components/HkMedia"
import { cn } from "../lib/utils"
import type { ShellContext } from "../AppShell"
import CheckInDialog from "../components/CheckInDialog"
import NoShowDialog from "../components/NoShowDialog"
import BookingRequests from "../components/BookingRequests"
import { serverError } from "../lib/resource"
import { amountParts, cur, fmtAmount } from "../lib/money"
import { useT, t as translate, uiDateLocale } from "../lib/i18n"
import CheckOutDialog from "../components/CheckOutDialog"
import RoomDrawer, { type RoomTab } from "../components/RoomDrawer"
import RoomChangeDialog from "../components/RoomChangeDialog"
import CustomizeToday from "../components/CustomizeToday"
import OpenTasksCard from "../components/OpenTasksCard"
import {
  cachedLayout,
  DEFAULT_TODAY_LAYOUT,
  getTodayLayout,
  type TodayLayout,
  type TodayLayoutInfo,
  type WidgetId,
} from "../lib/rooms"

// the menu's status buttons, in the board's colours and workflow order
const HK_CHOICES: { status: RoomRow["housekeeping_status"]; label: string; tone: string }[] = [
  { status: "Dirty", label: "Dirty", tone: "border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100" },
  { status: "Clean", label: "Clean", tone: "border-emerald-300 bg-emerald-50 text-emerald-900 hover:bg-emerald-100" },
  { status: "Inspected", label: "Inspected", tone: "border-sky-300 bg-sky-50 text-sky-900 hover:bg-sky-100" },
  { status: "Out of Order", label: "Out of order", tone: "border-rose-300 bg-rose-50 text-rose-900 hover:bg-rose-100" },
]

const hkTone: Record<RoomRow["housekeeping_status"], string> = {
  Clean: "border-emerald-300 bg-emerald-50 text-emerald-900",
  Inspected: "border-sky-300 bg-sky-50 text-sky-900",
  Dirty: "border-amber-300 bg-amber-50 text-amber-900",
  "Out of Order": "border-rose-300 bg-rose-50 text-rose-900",
}

const inr0 = (n: number) =>
  fmtAmount(n)

/** A large money figure: the amount leads, its symbol and decimals step back. */
function BigMoney({ n }: { n: number }) {
  const [whole, decimals] = amountParts(n)
  const small = "text-base font-medium text-zinc-500"
  return <><span className={small}>{cur()}</span>{whole}<span className={small}>{decimals}</span></>
}

/** Group rooms held but not picked up: a lighter step of the brand ramp. */
const HELD_SHADE = "color-mix(in oklab, var(--color-brand-600) 35%, var(--color-brand-50))"

/** One night on the books: kamra.dashboards.occupancy_forecast. */
interface ForecastDay {
  date: string
  booked: number
  /** group block rooms not yet picked up (released blocks left out) */
  held: number
  available: number
  occupancy_pct: number
  occupancy_with_holds_pct: number
}

/** The next 90 nights as a heat strip (one cell a night, darker = fuller),
 * with 30/60/90 day averages and a weekly table for screen readers. Rooms
 * only: the desk sees it, so no money. */
function OccupancyForecast({ days }: { days: ForecastDay[] }) {
  const { t } = useT()
  const fmt = (d: string, o: Intl.DateTimeFormatOptions) =>
    new Date(d + "T00:00:00").toLocaleDateString(uiDateLocale(undefined), o)
  const avg = (xs: ForecastDay[]) => {
    const rooms = xs.reduce((a, x) => a + x.booked + x.held + x.available, 0)
    return rooms ? Math.round((100 * xs.reduce((a, x) => a + x.booked, 0)) / rooms) : 0
  }
  const spans = [30, 60, 90].map((n) => ({ n, pct: avg(days.slice(0, n)) }))
  const weeks = Array.from({ length: Math.ceil(days.length / 7) }, (_, i) =>
    days.slice(i * 7, i * 7 + 7),
  )
  // the axis ends just above the fullest night, so a quiet season still reads
  const top = Math.min(100, Math.max(25, Math.ceil(Math.max(0, ...days.map((d) => d.occupancy_with_holds_pct)) / 25) * 25))
  // booked fills from the bottom; group holds sit on top in a lighter shade
  const stack = (d: ForecastDay) => {
    const b = (100 * d.occupancy_pct) / top
    const h = (100 * d.occupancy_with_holds_pct) / top
    return `linear-gradient(to top, var(--color-brand-600) ${b}%, ${HELD_SHADE} ${b}% ${h}%, transparent ${h}%)`
  }
  const cols = { gridTemplateColumns: `repeat(${days.length}, minmax(0, 1fr))` }
  const summary = spans.map((s) => t("{n} days {pct}%", s)).join(", ")
  return (
    <div className="rounded-xl border border-zinc-200 bg-white px-5 py-3">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 className="text-sm font-semibold text-zinc-900">
          {t("Occupancy on the books, next 90 days")}
        </h2>
        <div className="flex gap-4 text-xs text-zinc-500">
          {spans.map((s) => (
            <span key={s.n}>
              {t("{n} days", { n: s.n })}{" "}
              <span className="font-medium tabular-nums text-zinc-900">{s.pct}%</span>
            </span>
          ))}
        </div>
      </div>
      <div className="relative me-10">
      <div aria-hidden className="absolute -end-10 -top-2 w-8 text-end text-xs tabular-nums text-zinc-500">{top}%</div>
      <div aria-hidden className="absolute -bottom-2 -end-10 w-8 text-end text-xs tabular-nums text-zinc-500">0%</div>
      <div
        role="img"
        aria-label={t("Occupancy on the books: {summary}", { summary })}
        className="grid gap-px border-y border-zinc-200"
        style={cols}
      >
        {days.map((d) => (
          <div
            key={d.date}
            className="h-16 hover:bg-zinc-100"
            style={{ background: stack(d) }}
            title={t(
              "{date}: {booked} booked, {held} held for groups, of {total} rooms ({pct}%, {pctHolds}% with holds)",
              {
                date: fmt(d.date, { weekday: "short", day: "numeric", month: "short" }),
                booked: d.booked,
                held: d.held,
                total: d.booked + d.held + d.available,
                pct: Math.round(d.occupancy_pct),
                pctHolds: Math.round(d.occupancy_with_holds_pct),
              },
            )}
          />
        ))}
      </div>
      </div>
      <div aria-hidden className="me-10 mt-1 grid text-xs text-zinc-500" style={cols}>
        {days.map((d, i) => (
          <div key={d.date} className="whitespace-nowrap">
            {/* the first label gives way when the next month starts right beside it */}
            {(i === 0 && !days.slice(1, 12).some((x) => x.date.endsWith("-01"))) || d.date.endsWith("-01") ? fmt(d.date, { month: "short" }) : ""}
          </div>
        ))}
      </div>
      <div className="mt-2 flex gap-4 text-xs text-zinc-500">
        <span className="flex items-center gap-1">
          <span aria-hidden className="size-2 rounded-[2px] bg-brand-600" />
          {t("Booked")}
        </span>
        <span className="flex items-center gap-1">
          <span aria-hidden className="size-2 rounded-[2px]" style={{ background: HELD_SHADE }} />
          {t("Held for groups")}
        </span>
      </div>
      <details className="mt-2 text-xs text-zinc-500">
        <summary className="cursor-pointer select-none">{t("By week")}</summary>
        <table className="mt-1 w-full tabular-nums">
          <thead>
            <tr className="text-zinc-400">
              <th className="py-0.5 text-start font-medium">{t("Week of")}</th>
              <th className="py-0.5 text-end font-medium">{t("Room nights booked")}</th>
              <th className="py-0.5 text-end font-medium">{t("Held for groups")}</th>
              <th className="py-0.5 text-end font-medium">{t("Occ %")}</th>
            </tr>
          </thead>
          <tbody>
            {weeks.map((w) => (
              <tr key={w[0].date} className="text-zinc-700">
                <td className="py-0.5">{fmt(w[0].date, { day: "numeric", month: "short" })}</td>
                <td className="py-0.5 text-end">{w.reduce((a, x) => a + x.booked, 0)}</td>
                <td className="py-0.5 text-end">{w.reduce((a, x) => a + x.held, 0)}</td>
                <td className="py-0.5 text-end">{avg(w)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  )
}

/** Paid / due / unpaid at a glance - the folio is the source of truth,
 * this just saves the trip to Billing. */
function PaymentState({ row }: { row: ReservationRow }) {
  const { t } = useT()
  const paid = Number(row.paid_total ?? 0)
  const due = Number(row.balance_due ?? 0)
  if (due <= 0 && paid > 0) return <span className="text-emerald-700">{t("Paid")} · </span>
  if (paid > 0) return <span className="tabular-nums text-amber-800">{cur()}{inr0(due)} {t("due")} · </span>
  if (due > 0) return <span className="text-amber-800">{t("Unpaid")} · </span>
  return null
}

function SourceBadge({ row }: { row: ReservationRow }) {
  const { t } = useT()
  if (row.source === "AI Agent") return <Badge tone="brand">{t("AI Agent")}</Badge>
  if (row.source === "OTA")
    return <Badge tone="indigo">{row.channel || t("OTA")}</Badge>
  return <Badge tone="zinc">{t(row.source)}</Badge>
}

const roomNo = (row: ReservationRow) => row.room?.split("-").pop() ?? ""

function ReservationList(props: {
  rows: ReservationRow[]
  empty: string
  action: (row: ReservationRow) => React.ReactNode
  /** pick stays for a bulk action (BulkStays) */
  selected?: string[]
  onToggle?: (name: string) => void
}) {
  const { t, tn } = useT()
  if (props.rows.length === 0) {
    return <p className="py-3 text-sm text-zinc-500">{translate(props.empty)}</p>
  }
  return (
    <ul className="divide-y divide-zinc-100">
      {props.rows.map((row) => (
        <li key={row.name} className="flex flex-wrap items-start gap-x-3 gap-y-2 py-3 sm:flex-nowrap sm:items-center sm:py-2.5">
          {props.onToggle && (
            <input type="checkbox" className="mt-1 size-4 shrink-0 accent-brand-600 sm:mt-0"
              checked={props.selected?.includes(row.name) ?? false}
              onChange={() => props.onToggle?.(row.name)}
              aria-label={t("Select {name}", { name: row.guest_name })} />
          )}
          <RoomTag title={row.room ? t("Room {n}", { n: roomNo(row) }) : t("Unassigned")}>
            {row.room ? roomNo(row) : undefined}
          </RoomTag>
          <div className="min-w-0 flex-1 basis-40">
            <div className="flex min-h-6 items-center gap-2 sm:flex-wrap sm:gap-y-1">
              <span className="min-w-0 break-words text-sm font-medium">
                {row.guest_name}
              </span>
              {/* on a phone the tags share one column at the end */}
              <span className="ms-auto shrink-0 sm:ms-0"><SourceBadge row={row} /></span>
              {row.precheckin_status === "Submitted" && (
                <Badge tone="green">{t("Pre-checked-in")}</Badge>
              )}
            </div>
            <div className="mt-0.5 text-xs text-zinc-500">
              <PaymentState row={row} />
              {tn(row.nights, "{n} night", "{n} nights")} ·{" "}
              {tn(row.adults, "{n} adult", "{n} adults")}{" "}
              {row.children ? " + " + tn(row.children, "{n} child", "{n} children") : ""}
              {row.eta && translate(" · ETA {v0}", { v0: String(row.eta) })}
              {row.booked_by_name && (
                <span
                  title={
                    ((row.booked_by_phone
                      ? `${row.booked_by_phone} · `
                      : "") +
                    t("send links & updates to: {pref}", {
                      pref: translate(row.contact_preference ?? "Booker"),
                    }))
                  }
                >
                  {" "}
                  · {t("via {name}", { name: row.booked_by_name })}
                  {row.booker_relation ? ` (${translate(row.booker_relation)})` : ""}
                </span>
              )}
              {row.status === "Confirmed" && (
                <Link
                  to={`/grc/${encodeURIComponent(row.name)}`}
                  className="me-2 inline-block text-start font-medium text-brand-700 hover:underline"
                  onClick={(e) => e.stopPropagation()}
                >
                  {t("GRC")}
                </Link>
              )}
              {row.status === "Confirmed" &&
                row.precheckin_status !== "Submitted" &&
                row.precheckin_token && (
                  <button
                    className="me-2 inline-block text-start font-medium text-brand-700 hover:underline"
                    onClick={(e) => {
                      e.stopPropagation()
                      navigator.clipboard.writeText(
                        `${window.location.origin}/checkin/${row.precheckin_token}`,
                      )
                    }}
                    title={
                      (row.contact_preference === "Booker" && row.booked_by_name
                        ? t("Copy the self check-in link - send to the booker, {name}{phone}", {
                            name: row.booked_by_name,
                            phone: row.booked_by_phone ? ` (${row.booked_by_phone})` : "",
                          })
                        : row.contact_preference === "Both" && row.booked_by_name
                          ? t("Copy the self check-in link - send to the guest and the booker ({name})", {
                              name: row.booked_by_name,
                            })
                          : t("Copy the self check-in link - send to the guest"))
                    }
                  >
                    {t("copy check-in link")}
                  </button>
                )}
            </div>
          </div>
          {/* a phone puts the buttons under the guest */}
          <div className="ms-auto shrink-0">{props.action(row)}</div>
        </li>
      ))}
    </ul>
  )
}

type BulkAction = "check_in" | "check_out" | "cancel"
type BulkResult = { reservation: string; done?: number; error?: string }

/** A ReservationList whose stays can be picked and checked in, checked out
 *  or cancelled together. Each stay goes through the same server call as
 *  one at a time (kamra.api.bulk_stays); one that fails is listed with why
 *  and the rest still go through. */
function BulkStays(props: Omit<React.ComponentProps<typeof ReservationList>, "selected" | "onToggle"> & {
  actions: { key: BulkAction; label: string; confirm?: string }[]
  onDone: () => void
}) {
  const { t } = useT()
  const [picked, setPicked] = useState<string[]>([])
  const [confirming, setConfirming] = useState<BulkAction | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [results, setResults] = useState<(BulkResult & { guest: string })[] | null>(null)
  const live = picked.filter((n) => props.rows.some((r) => r.name === n))
  const toggle = (n: string) =>
    setPicked((cur) => (cur.includes(n) ? cur.filter((x) => x !== n) : [...cur, n]))

  async function run(action: BulkAction) {
    const guests = Object.fromEntries(props.rows.map((r) => [r.name, r.guest_name]))
    setBusy(true)
    setError(null)
    try {
      const out = await call<{ results: BulkResult[] }>("kamra.api.bulk_stays", {
        action, reservations: live,
      })
      setResults(out.results.map((r) => ({ ...r, guest: guests[r.reservation] ?? r.reservation })))
      setPicked([])
      props.onDone()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
      setConfirming(null)
    }
  }

  return (
    <>
      {props.rows.length > 1 && (
        <label className="mb-1 flex items-center gap-2 text-xs text-zinc-500">
          <input type="checkbox" className="size-4 accent-brand-600"
            checked={live.length === props.rows.length}
            onChange={() => setPicked(live.length === props.rows.length ? [] : props.rows.map((r) => r.name))} />
          {t("Select all")}
        </label>
      )}
      {live.length > 0 && (
        <div className="mb-2 flex flex-wrap items-center gap-2 rounded-lg bg-zinc-50 px-2 py-1.5 text-sm">
          <span className="font-medium">{t("{n} selected", { n: live.length })}</span>
          {props.actions.map((a) => confirming === a.key ? (
            <span key={a.key} className="flex items-center gap-1.5">
              <span>{a.confirm}</span>
              <Button disabled={busy} onClick={() => void run(a.key)}>{busy ? t("Working…") : t("Yes")}</Button>
              <Button variant="ghost" disabled={busy} onClick={() => setConfirming(null)}>{t("No")}</Button>
            </span>
          ) : (
            <Button key={a.key} variant="outline" disabled={busy}
              onClick={() => (a.confirm ? setConfirming(a.key) : void run(a.key))}>
              {busy ? t("Working…") : a.label}
            </Button>
          ))}
          <Button variant="ghost" disabled={busy} onClick={() => setPicked([])}>{t("Clear")}</Button>
        </div>
      )}
      {error && <p className="mb-2 text-sm text-rose-600">{translate(error)}</p>}
      {results && (
        <div className="mb-2 rounded-lg border border-zinc-200 px-3 py-2 text-sm">
          <ul className="space-y-0.5">
            {results.map((r) => (
              <li key={r.reservation} className="flex gap-2">
                <span className="font-medium">{r.guest}</span>
                {r.error
                  ? <span className="text-rose-700">{translate(r.error)}</span>
                  : <span className="text-emerald-700">{t("Done")}</span>}
              </li>
            ))}
          </ul>
          <button className="mt-1 text-xs font-medium text-brand-700 hover:underline" onClick={() => setResults(null)}>
            {t("Dismiss")}
          </button>
        </div>
      )}
      <ReservationList {...props} selected={live} onToggle={toggle} />
    </>
  )
}

// Rooms saved without a floor still need a row on the board, or they
// silently vanish from Today. They group under this key.
const NO_FLOOR = "__none__"

function ordinalFloor(
  f: string,
  t: (s: string, vars?: Record<string, string | number>) => string,
  lang: string,
) {
  if (f === NO_FLOOR) return t("Unassigned floor")
  const n = Number(f)
  // a named floor ("Garden wing", "Mezzanine") shows as the hotel wrote it
  if (Number.isNaN(n)) return f
  // English ordinals ("1st") only read right in English
  if (!lang.startsWith("en")) return t("{n} Floor", { n })
  const s = ["th", "st", "nd", "rd"]
  const v = n % 100
  return t("{n}{ord} Floor", { n, ord: s[(v - 20) % 10] || s[v] || s[0] })
}

function relDay(
  dateStr: string,
  t: (s: string, vars?: Record<string, string | number>) => string,
  today?: string,
) {
  const base = today ? new Date(today + "T00:00:00") : new Date()
  const d = Math.round(
    (new Date(dateStr + "T00:00:00").getTime() - base.getTime()) / 86_400_000,
  )
  if (d < 0) return t("Overdue")
  if (d === 0) return t("Today")
  if (d === 1) return t("Tomorrow")
  return t("In {n} days", { n: d })
}

function InHouseTable({
  rows,
  today,
}: {
  rows: ReservationRow[]
  today?: string
}) {
  const { t, tn } = useT()
  const navigate = useNavigate()
  const late = (row: ReservationRow) => !!today && row.check_out_date < today
  if (!rows.length) {
    return (
      <p className="px-1 py-3 text-sm text-zinc-400">
        {t("Nobody is checked in right now.")}
      </p>
    )
  }
  return (
    <>
    {/* phones: one card per guest, nothing to scroll sideways */}
    <ul className="divide-y divide-zinc-100 sm:hidden">
      {rows.map((row) => {
        const due = Number(row.balance_due ?? 0)
        return (
          <li key={row.name}>
            <button
              type="button"
              onClick={() => navigate(`/grc/${row.name}`)}
              className="flex w-full items-center gap-3 py-3 text-start"
            >
              <Avatar name={row.guest_name} />
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium text-zinc-800">{row.guest_name}</span>
                <span className="block text-xs text-zinc-500">
                  {row.room ? t("Room {room}", { room: row.room.split("-").pop() ?? "" }) : t("No room yet")}
                  {" · "}
                  {late(row) ? (
                    <span className="font-medium text-rose-700">{t("Overdue")}</span>
                  ) : (
                    t("Leaves {when}", { when: relDay(row.check_out_date, t, today) })
                  )}
                </span>
              </span>
              {due > 0 ? (
                <span className="shrink-0 tabular-nums text-sm text-amber-800">
                  {cur()}
                  {inr0(due)} {t("Due")}
                </span>
              ) : (
                <span className="shrink-0 tabular-nums text-sm text-zinc-400">{cur()}0</span>
              )}
            </button>
          </li>
        )
      })}
    </ul>
    <div className="hidden overflow-x-auto sm:block">
      <table className="w-full min-w-[560px] text-sm">
        <thead>
          <tr className="text-start text-xs text-zinc-500">
            <th className="pb-2 ps-1 text-start font-medium">{t("Guest")}</th>
            <th className="pb-2 pe-3 text-start font-medium">{t("Room")}</th>
            <th className="pb-2 pe-3 text-start font-medium">{t("Source")}</th>
            <th className="pb-2 pe-3 text-start font-medium">{t("Balance")}</th>
            <th className="pb-2 pe-3 text-start font-medium">{t("Stay")}</th>
            <th className="pb-2 pe-1 text-end font-medium">{t("Check-out")}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          {rows.map((row) => {
            const due = Number(row.balance_due ?? 0)
            return (
              <tr
                key={row.name}
                onClick={() => navigate(`/grc/${row.name}`)}
                className="cursor-pointer hover:bg-zinc-50/70"
              >
                <td className="py-2.5 ps-1">
                  <div className="flex items-center gap-2.5">
                    <Avatar name={row.guest_name} />
                    <span className="font-medium text-zinc-800">
                      {row.guest_name}
                    </span>
                  </div>
                </td>
                <td className="py-2.5 pe-3">
                  <RoomTag title={row.room ? t("Room {n}", { n: roomNo(row) }) : t("No room yet")}>
                    {row.room ? roomNo(row) : undefined}
                  </RoomTag>
                </td>
                <td className="py-2.5 pe-3">
                  <SourceBadge row={row} />
                </td>
                <td className="py-2.5 pe-3">
                  {due > 0 ? (
                    <span className="tabular-nums text-amber-800">{cur()}{inr0(due)}</span>
                  ) : (
                    <span className="tabular-nums text-zinc-400">{cur()}0</span>
                  )}
                </td>
                <td className="py-2.5 pe-3 text-zinc-500">
                  {tn(row.nights, "{n} night", "{n} nights")} ·{" "}
                  {tn(row.adults, "{n} adult", "{n} adults")}
                </td>
                <td className="py-2.5 pe-1 text-end">
                  <div className="tabular-nums text-zinc-600">
                    {new Date(row.check_out_date + "T00:00:00").toLocaleDateString(uiDateLocale(undefined), { day: "numeric", month: "short" })}
                  </div>
                  <div className={cn("text-xs", late(row) ? "font-medium text-rose-700" : "text-zinc-500")}>
                    {relDay(row.check_out_date, t, today)}
                  </div>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
    </>
  )
}

export default function Today() {
  const { t, lang } = useT()
  const { refreshKey } = useOutletContext<ShellContext>()
  const navigate = useNavigate()
  const [snap, setSnap] = useState<Snapshot | null>(null)
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [kpi, setKpi] = useState<any>(null)
  // revenue and occupancy only when the server sent them (it leaves them
  // out for the front desk: kamra.dashboards.FIGURE_ROLES)
  const figures = !!kpi && !kpi.figures_hidden
  const [busy, setBusy] = useState<string | null>(null)
  const [checkingIn, setCheckingIn] = useState<string | null>(null)
  const [markingNoShow, setMarkingNoShow] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [floor, setFloor] = useState("All")
  // the widget layout: last one seen paints first, the server copy wins
  const [layout, setLayout] = useState<TodayLayout>(
    () => cachedLayout() ?? DEFAULT_TODAY_LAYOUT,
  )
  const [layoutInfo, setLayoutInfo] = useState<TodayLayoutInfo | null>(null)
  const [customizing, setCustomizing] = useState(false)
  useEffect(() => {
    getTodayLayout()
      .then((info) => {
        if (info && info.layout) {
          setLayoutInfo(info)
          setLayout(info.layout)
        }
      })
      .catch(() => {
        /* keep the cached / built-in layout */
      })
  }, [])

  const refresh = useCallback(async () => {
    try {
      const [s, k] = await Promise.all([
        getSnapshot(),
        call("kamra.dashboards.property_dashboard", {
          property: getCurrentProperty(),
        }).catch(() => null),
      ])
      setSnap(s)
      setKpi(k)
      setError(null)
    } catch (e) {
      setError(serverError(e))
    }
  }, [])

  useEffect(() => {
    refresh()
    // 60s when the tab is visible; pause entirely when hidden so hotel
    // Wi‑Fi is not burned by background polls (was 30s always-on).
    let id: ReturnType<typeof setInterval> | null = null
    const arm = () => {
      if (id) clearInterval(id)
      id = null
      if (document.visibilityState === "hidden") return
      id = setInterval(refresh, 60_000)
    }
    const onVis = () => {
      arm()
      if (document.visibilityState === "visible") void refresh()
    }
    arm()
    document.addEventListener("visibilitychange", onVis)
    return () => {
      if (id) clearInterval(id)
      document.removeEventListener("visibilitychange", onVis)
    }
  }, [refresh, refreshKey])

  // other screens (tape chart, command palette, a group companion) open
  // the check-out sheet here with navigate("/", { state: { checkout } })
  const location = useLocation()
  const [checkingOut, setCheckingOut] = useState<string | null>(null)
  const [roomMenu, setRoomMenu] = useState<string | null>(null)
  // Out of order takes a room off sale: the first tap asks, the second sets it
  const [confirmOoo, setConfirmOoo] = useState(false)
  useEffect(() => {
    setConfirmOoo(false)
    if (!roomMenu) return
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setRoomMenu(null) }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [roomMenu])
  // the room panel from the Rooms screen, opened over Today
  const [roomPanel, setRoomPanel] = useState<{ room: string; tab?: RoomTab } | null>(null)
  const [moving, setMoving] = useState<{ res: string; number: string } | null>(null)
  const [panelKey, setPanelKey] = useState(0)
  useEffect(() => {
    const asked = location.state as { checkin?: string; checkout?: string } | null
    if (asked?.checkin) {
      setCheckingIn(asked.checkin)
      navigate(".", { replace: true, state: null })
    }
    const res = asked?.checkout
    if (res) {
      setCheckingOut(res)
      // a reload must not reopen it
      navigate(".", { replace: true, state: null })
    }
  }, [location.state, navigate])

  async function act(key: string, fn: () => Promise<unknown>) {
    setBusy(key)
    try {
      await fn()
      await refresh()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(null)
    }
  }

  // occupied over sellable rooms (out of order left out), from the server;
  // the room snapshot until it answers
  const occNow = kpi?.occupancy_now
  const occupied = occNow
    ? Number(occNow.occupied)
    : snap?.rooms.filter((r) => r.occupancy_status === "Occupied").length
  const sellableN = occNow ? Number(occNow.sellable) : (snap?.rooms.length ?? 0)
  const occupancyPct = sellableN ? Math.round(((occupied ?? 0) / sellableN) * 100) : 0
  const arrivalsN = snap?.arrivals.length ?? 0
  const departuresN = snap?.departures.length ?? 0
  const inhouseN = snap?.in_house.length ?? 0
  const revenue = Number(kpi?.revenue_today ?? 0)
  // Today's RevPAR (room revenue / rooms). MTD lives on statistics.revpar.
  const revpar = Number(kpi?.revpar ?? kpi?.statistics?.revpar ?? 0)
  const roomRevenueToday = Number(kpi?.room_revenue_today ?? 0)
  const tasksN = Number(kpi?.housekeeping?.open_tasks ?? 0)
  const overdueN = Number(kpi?.housekeeping?.overdue_tasks ?? 0)
  const allRooms = snap?.rooms ?? []
  const floorOf = (r: RoomRow) => (r.floor || "").trim() || NO_FLOOR
  const floors = Array.from(new Set(allRooms.map(floorOf))).sort((a, b) =>
    a === NO_FLOOR ? 1 : b === NO_FLOOR ? -1 : a.localeCompare(b, undefined, { numeric: true }),
  )
  const shownFloors = floor === "All" ? floors : [floor]
  const renderRoom = (room: RoomRow) => {
    const occupied = room.occupancy_status === "Occupied"
    const stay = occupied
      ? (snap?.in_house ?? []).find((r) => r.room === room.name)
      : undefined
    // a guest due in today who already has this room: the tile checks them in
    const arriving = !occupied
      ? (snap?.arrivals ?? []).find((r) => r.room === room.name)
      : undefined
    // held out of service today (Room Blocks): shown as on the full board
    const blocked = !occupied && !!room.block
    const item = "flex w-full items-center px-3 py-2.5 text-start hover:bg-zinc-50"
    const openRoom = (tab?: RoomTab) => {
      setRoomMenu(null)
      setRoomPanel({ room: room.name, tab })
    }
    return (
      <div key={room.name} className="relative">
        <button
          title={
            (stay
              ? t("{guest} · check out or open registration", { guest: stay.guest_name })
              : arriving
                ? t("{guest} arrives today · check in", { guest: arriving.guest_name })
                : blocked
                  ? t("Out of service")
                  : t("Housekeeping: {status} · click to change", {
                    status: t(room.housekeeping_status),
                  }))
          }
          disabled={busy === room.name}
          aria-haspopup="menu"
          aria-expanded={roomMenu === room.name}
          // a click opens the menu, never changes a status by itself: one
          // stray tap used to mark a room Clean or Out of Order
          onClick={() => setRoomMenu((m) => (m === room.name ? null : room.name))}
          className={cn(
            "flex h-20 w-full cursor-pointer flex-col rounded-lg border px-2 py-2 text-start transition-[filter] duration-150 hover:brightness-95",
            "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600",
            occupied
              ? "border-brand-700 bg-brand-700 text-white"
              : blocked
                ? hkTone["Out of Order"]
                : hkTone[room.housekeeping_status],
          )}
        >
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-sm font-semibold tabular-nums">
              {/* the hole its key tag hangs by */}
              <span className="size-1.5 rounded-full border border-current bg-white" aria-hidden />
              {room.room_number}
            </span>
            {occupied && <BedDouble className="size-3.5" aria-hidden />}
            {arriving && <LogIn className="size-3.5" aria-hidden />}
            {blocked && !arriving && <Lock className="size-3.5" aria-hidden />}
          </div>
          {/* ponytail: glance balance; drawer still has full money */}
          {stay?.balance_due != null && Number(stay.balance_due) > 0 && (
            <div className="mt-1 truncate text-[11px] font-medium leading-4 tabular-nums">
              {cur()}
              {inr0(stay.balance_due)} {t("due")}
            </div>
          )}
          {/* room on the end side for the photo button, so it never covers the label */}
          <div className="mt-auto truncate pe-6 text-[11px] leading-4">
            {occupied
              ? t("Occupied")
              : arriving
                ? t("Arriving")
                : blocked
                  ? t("Out of service")
                  : t(room.housekeeping_status)}
          </div>
        </button>
        {(occupied || (!blocked && room.housekeeping_status === "Clean")) && (
          <RoomMediaButton room={room.name} />
        )}
        {roomMenu === room.name && (
          <>
            {/* a click anywhere outside closes it; dimmed on a phone */}
            <div className="fixed inset-0 z-30 bg-zinc-900/30 sm:z-10 sm:bg-transparent"
              aria-hidden onClick={() => setRoomMenu(null)} />
            <div
              role="menu"
              aria-label={t("Room {n}", { n: room.room_number })}
              className="fixed inset-x-4 bottom-4 z-40 overflow-hidden rounded-xl border border-zinc-200 bg-white text-base shadow-2xl sm:absolute sm:inset-x-auto sm:bottom-auto sm:start-0 sm:top-full sm:z-20 sm:mt-1 sm:w-64 sm:rounded-lg sm:text-sm sm:shadow-lg"
            >
              <div className="flex items-start gap-2 border-b border-zinc-100 px-3 py-2.5">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-zinc-900">{t("Room {n}", { n: room.room_number })}</span>
                    <span className={cn("rounded-md border px-2 py-0.5 text-xs font-medium",
                      occupied ? "border-brand-700 bg-brand-700 text-white"
                        : blocked ? hkTone["Out of Order"] : hkTone[room.housekeeping_status])}>
                      {occupied ? t("Occupied") : blocked ? t("Out of service") : t(room.housekeeping_status)}
                    </span>
                  </div>
                  {(stay ?? arriving) && (
                    <p className="mt-0.5 truncate text-xs text-zinc-500">{(stay ?? arriving)!.guest_name}</p>
                  )}
                </div>
                <button className="-me-1 rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
                  aria-label={t("Close")} onClick={() => setRoomMenu(null)}>
                  <X className="size-4" aria-hidden />
                </button>
              </div>
              {stay && (
                <div className="py-1">
                  <button role="menuitem" className={cn(item, "font-medium text-zinc-800")}
                    onClick={() => { setRoomMenu(null); setCheckingOut(stay.name) }}>
                    {t("Check out")}
                  </button>
                  <button role="menuitem" className={cn(item, "text-zinc-700")}
                    onClick={() => { setRoomMenu(null); navigate(`/reservations?open=${encodeURIComponent(stay.name)}`) }}>
                    {t("Extend stay")}
                  </button>
                  <button role="menuitem" className={cn(item, "text-zinc-700")} onClick={() => openRoom("billing")}>
                    {t("Folio and billing")}
                  </button>
                  <button role="menuitem" className={cn(item, "text-zinc-700")} onClick={() => openRoom("requests")}>
                    {t("Guest requests")}
                  </button>
                  <button role="menuitem" className={cn(item, "text-zinc-700")} onClick={() => navigate(`/grc/${stay.name}`)}>
                    {t("Registration card")}
                  </button>
                </div>
              )}
              {arriving && (
                <div className="py-1">
                  <button role="menuitem" className={cn(item, "font-medium text-zinc-800")}
                    onClick={() => { setRoomMenu(null); setCheckingIn(arriving.name) }}>
                    {t("Check in")}
                  </button>
                </div>
              )}
              {!occupied && (
                <div className={cn("px-3 pb-3 pt-2", arriving && "border-t border-zinc-100")}>
                  <p className="mb-2 text-xs font-medium text-zinc-500">
                    {t("Housekeeping status")}
                  </p>
                  <div className="grid grid-cols-2 gap-1.5">
                    {HK_CHOICES.map((c) => {
                      const current = c.status === room.housekeeping_status
                      const asking = c.status === "Out of Order" && confirmOoo
                      return (
                        <button key={c.status} role="menuitemradio" aria-checked={current}
                          disabled={current}
                          className={cn("flex min-h-10 items-center justify-center gap-1 rounded-lg border px-2 text-sm font-medium",
                            c.tone, current && "cursor-default ring-2 ring-zinc-900/70 ring-offset-1",
                            asking && "bg-rose-600 text-white hover:bg-rose-700")}
                          onClick={() => {
                            if (c.status === "Out of Order" && !confirmOoo) {
                              setConfirmOoo(true)
                              return
                            }
                            setRoomMenu(null)
                            void act(room.name, () => setHousekeepingStatus(room.name, c.status))
                          }}>
                          {current && <Check className="size-3.5" aria-hidden />}
                          {asking ? t("Tap again to confirm") : t(c.label)}
                        </button>
                      )
                    })}
                  </div>
                </div>
              )}
              <button role="menuitem" className={cn(item, "justify-between border-t border-zinc-100 text-zinc-700")}
                onClick={() => openRoom()}>
                {t("Room details")}
                <ChevronRight className="size-4 text-zinc-400 rtl:rotate-180" aria-hidden />
              </button>
            </div>
          </>
        )}
      </div>
    )
  }
  // the old Front Desk dashboard's money row, folded into Today
  const outstanding = Number(kpi?.finance?.outstanding ?? 0)
  const moneyTiles: { label: string; value: string; to: string; tone?: string }[] = [
    { label: t("Collected today"), value: `${cur()}${inr0(Number(kpi?.collections_today ?? 0))}`, to: "/cashier/board" },
    { label: t("Outstanding"), value: `${cur()}${inr0(outstanding)}`, to: "/ledgers", tone: outstanding ? "text-amber-800" : undefined },
    { label: t("Open folios"), value: String(kpi?.finance?.open_folios ?? 0), to: "/billing" },
    { label: t("ADR"), value: `${cur()}${inr0(Number(kpi?.statistics?.adr ?? 0))}`, to: "/dashboard" },
    { label: t("RevPAR"), value: `${cur()}${inr0(Number(kpi?.statistics?.revpar ?? 0))}`, to: "/dashboard" },
    { label: t("Occupancy"), value: `${kpi?.statistics?.mtd_occupancy_pct ?? 0}%`, to: "/reports/flash" },
  ]
  const hkRoom = kpi?.housekeeping?.room_status ?? {}
  const hkStats = [
    { label: t("Clean"), value: hkRoom.Clean ?? 0, dot: "bg-emerald-500" },
    { label: t("Dirty"), value: hkRoom.Dirty ?? 0, dot: "bg-amber-500" },
    { label: t("Inspected"), value: hkRoom.Inspected ?? 0, dot: "bg-sky-500" },
    {
      label: t("Out of Order"),
      value: hkRoom["Out of Order"] ?? 0,
      dot: "bg-rose-500",
    },
  ]
  const prettyDate = snap?.date
    ? new Date(snap.date + "T00:00:00").toLocaleDateString(uiDateLocale(undefined), {
        weekday: "long",
        day: "numeric",
        month: "long",
      })
    : t("Today")

  const headline: { label: string; value: React.ReactNode; sub?: string; to: string }[] = [
    { label: t("Arrivals"), value: arrivalsN, to: "/in-house?tab=arrivals" },
    { label: t("Departures"), value: departuresN, to: "/in-house?tab=departures" },
    { label: t("In-house"), value: inhouseN, to: "/in-house?tab=in-house" },
    { label: t("Occupancy"), value: `${occupancyPct}%`, to: "/room-board",
      sub: t("{occupied} of {total} rooms", { occupied: occupied ?? 0, total: sellableN }) },
    ...(figures ? [{
      label: t("Revenue"), value: <BigMoney n={revenue} />, to: "/dashboard",
      sub: roomRevenueToday > 0 || revpar > 0
        ? t("RevPAR {amount} · room {room}", {
            amount: `${cur()}${inr0(revpar)}`,
            room: `${cur()}${inr0(roomRevenueToday)}`,
            // keep "room ₹18,480" together if the line has to wrap
          }).replace(/ (\S+)$/, "\u00a0$1")
        : t("RevPAR {amount} · no room charges posted today", { amount: `${cur()}${inr0(revpar)}` }),
    }] : []),
    { label: t("Open tasks"), value: tasksN, to: "/housekeeping",
      sub: overdueN ? t("{n} overdue · Housekeeping", { n: overdueN }) : t("Housekeeping") },
  ]
  const bookings = kpi?.date ? [
    { label: t("New bookings"), value: Number(kpi.new_bookings ?? 0), sub: t("booked today"),
      to: `/reservations?on=creation:${kpi.date}` },
    { label: t("Cancellations"), value: Number(kpi.cancellations ?? 0), sub: t("cancelled today"),
      to: `/reservations?status=Cancelled&on=cancelled_on:${kpi.date}` },
    { label: t("No-shows"), value: Number(kpi.no_shows ?? 0), sub: t("due today"),
      to: `/reservations?status=${encodeURIComponent("No Show")}&from=${kpi.date}&to=${kpi.date}` },
  ] : []
  const cell = "bg-white focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-600"

  // Today is a set of widgets; each person picks which show and in what
  // order (Customize). The built-in layout is the classic Today.
  const widgets: Record<WidgetId, React.ReactNode> = {
    kpis: (
      <div className="mb-6 space-y-4">
      {/* one block: the desk's counts large, the rest as three short lists.
          Without money figures the bookings join the counts. */}
      <div className="space-y-px overflow-hidden rounded-xl border border-zinc-200 bg-zinc-200">
        <div className="flex flex-wrap gap-px">
          {(figures ? headline : [...headline, ...bookings]).map((m) => (
            <Link key={m.label} to={m.to} className={cn(cell, "flex-1 basis-32 px-5 py-3 transition-colors hover:bg-zinc-50")}>
              <div className="text-[13px] text-zinc-500">{m.label}</div>
              <div className="mt-1 text-2xl font-semibold tabular-nums text-zinc-900">{m.value}</div>
              {m.sub && <div className="mt-1 text-xs text-zinc-500">{m.sub}</div>}
            </Link>
          ))}
        </div>
        {kpi && figures && (
          <div className="grid gap-px sm:grid-cols-3">
            {[
              { name: t("Bookings"), rows: bookings },
              { name: t("Money"), rows: moneyTiles.slice(0, 3) },
              { name: t("Month to date"), rows: moneyTiles.slice(3) },
            ].map((g) => (
              <div key={g.name} className="bg-white px-3 py-3">
                <h2 className="px-2 pb-1 text-xs font-medium text-zinc-500">{g.name}</h2>
                {g.rows.map((m: { label: string; value: string | number; to: string; tone?: string }) => (
                  <Link key={m.label} to={m.to}
                    className={cn(cell, "flex h-7 items-center justify-between gap-3 rounded-md px-2 text-[13px] transition-colors hover:bg-zinc-50")}>
                    <span className="truncate text-zinc-600">{m.label}</span>
                    <span className={cn("shrink-0 font-medium tabular-nums", m.tone ?? "text-zinc-900")}>{m.value}</span>
                  </Link>
                ))}
              </div>
            ))}
          </div>
        )}
      </div>
      {kpi?.forecast?.length > 0 && <OccupancyForecast days={kpi.forecast} />}
      </div>
    ),
    booking_requests: <BookingRequests refreshKey={refreshKey} onChanged={refresh} />,
    arrivals: (
      <Card>
        <CardHeader>
          <CardTitle>{t("Arrivals")}</CardTitle>
          <Link to="/in-house?tab=arrivals" className="text-xs font-medium text-brand-700 hover:underline">{t("View all")}</Link>
        </CardHeader>
        <CardContent className="pt-1" data-list>
          <BulkStays
            rows={snap?.arrivals ?? []}
            empty={t("No arrivals expected today.")}
            onDone={() => void refresh()}
            actions={[
              { key: "check_in", label: t("Check in") },
              { key: "cancel", label: t("Cancel"), confirm: t("Cancel these bookings under the cancellation policy?") },
            ]}
            action={(row) => (
              <span className="flex items-center gap-1">
                {snap?.business_date && row.check_in_date <= snap.business_date && (
                  <Button
                    variant="ghost"
                    className="text-rose-700"
                    disabled={busy === row.name}
                    onClick={() => setMarkingNoShow(row.name)}
                  >
                    {t("No-show")}
                  </Button>
                )}
                <Button
                  disabled={busy === row.name}
                  onClick={() => setCheckingIn(row.name)}
                  data-key="checkin" data-row
                >
                  {t("Check in")}
                </Button>
              </span>
            )}
          />
        </CardContent>
      </Card>
    ),
    departures: (
      <Card>
        <CardHeader>
          <CardTitle>{t("Departures")}</CardTitle>
          <Link to="/in-house?tab=departures" className="text-xs font-medium text-brand-700 hover:underline">{t("View all")}</Link>
        </CardHeader>
        <CardContent className="pt-1" data-list>
          <BulkStays
            rows={snap?.departures ?? []}
            empty={t("No departures due today.")}
            onDone={() => void refresh()}
            actions={[{ key: "check_out", label: t("Check out") }]}
            action={(row) => (
              <Button
                variant="outline"
                disabled={busy === row.name}
                onClick={() => setCheckingOut(row.name)}
                data-key="checkout" data-row
              >
                {t("Check out")}
              </Button>
            )}
          />
        </CardContent>
      </Card>
    ),
    room_board: (
      <Card>
        <CardHeader>
          <CardTitle>{t("Room board")}</CardTitle>
          <span className="flex min-w-0 items-center gap-3">
            <span className="hidden truncate text-xs text-zinc-500 sm:inline">
              {t("Click a room to change its status or open it")}
            </span>
            <Link
              to="/room-board"
              className="shrink-0 text-xs font-medium text-brand-700 hover:underline"
            >
              {t("Open full view")}
            </Link>
          </span>
        </CardHeader>
        <CardContent>
          <div className="mb-3 flex gap-1 overflow-x-auto whitespace-nowrap border-b border-zinc-100">
            {["All", ...floors].map((f) => (
              <button
                key={f}
                onClick={() => setFloor(f)}
                className={cn(
                  "relative px-3 py-1.5 text-sm font-medium",
                  floor === f
                    ? "text-brand-700"
                    : "text-zinc-500 hover:text-zinc-700",
                )}
              >
                {f === "All" ? t("All Floors") : ordinalFloor(f, t, lang)}
                {floor === f && (
                  <span className="absolute inset-x-3 bottom-0 h-0.5 bg-brand-600" />
                )}
              </button>
            ))}
          </div>
          <div className="space-y-3">
            {shownFloors.map((fl) => (
              <div key={fl} className="flex flex-col gap-2 sm:flex-row sm:items-start sm:gap-3">
                <div className="shrink-0 text-xs sm:w-16 font-medium text-zinc-500">
                  {ordinalFloor(fl, t, lang)}
                </div>
                <div className="grid grid-cols-2 sm:flex-1 sm:grid-cols-[repeat(auto-fill,minmax(6.5rem,1fr))] gap-2 border-t-2 border-zinc-300 pt-2">
                  {allRooms
                    .filter((r) => floorOf(r) === fl)
                    .map((room) => renderRoom(room))}
                </div>
              </div>
            ))}
          </div>
          <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-xs text-zinc-500">
            {[...hkStats, { label: t("Occupied"), dot: "bg-brand-700" }].map((s) => (
              <span key={s.label} className="inline-flex items-center gap-1.5">
                <span className={cn("size-2 rounded-full", s.dot)} aria-hidden /> {translate(s.label)}
              </span>
            ))}
          </div>
        </CardContent>
      </Card>
    ),
    in_house: (
      <Card>
        <CardHeader>
          <CardTitle>{t("In-house guests")}</CardTitle>
          <Link to="/in-house?tab=in-house" className="text-xs font-medium text-brand-700 hover:underline">
            {t("{n} staying", { n: inhouseN })}
          </Link>
        </CardHeader>
        <CardContent className="pt-1">
          <InHouseTable rows={snap?.in_house ?? []} today={snap?.date} />
        </CardContent>
      </Card>
    ),
    housekeeping: (
      <Card>
        <CardHeader>
          <CardTitle>{t("Housekeeping")}</CardTitle>
          <span className="text-xs text-zinc-400">
            {t("{pct}% occupied · {occupied} of {total}", {
              pct: occupancyPct,
              occupied: occupied ?? 0,
              total: sellableN,
            })}
          </span>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {hkStats.map((s) => (
              <Link
                to="/housekeeping-board"
                key={s.label}
                className="flex items-center gap-2 rounded-lg border border-zinc-200 px-3 py-2 hover:border-brand-300"
              >
                <span className={cn("size-2 rounded-full", s.dot)} />
                <span className="text-lg font-semibold tabular-nums">
                  {s.value}
                </span>
                <span className="text-xs text-zinc-500">{translate(s.label)}</span>
              </Link>
            ))}
          </div>
        </CardContent>
      </Card>
    ),
    open_tasks: <OpenTasksCard refreshKey={refreshKey} />,
  }
  const activeLayout = layout ?? DEFAULT_TODAY_LAYOUT
  const visible = (ids?: WidgetId[]) => (ids ?? []).filter((id) => !activeLayout.hidden?.includes(id))
  const top = visible(activeLayout.top)
  const left = visible(activeLayout.left)
  const right = visible(activeLayout.right)

  return (
    <div data-keys="today">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-semibold text-zinc-900 sm:text-xl">{prettyDate}</h1>
          <Button
            variant="outline"
            disabled={!layoutInfo}
            onClick={() => setCustomizing(true)}
            title={t("Choose what Today shows")}
          >
            <SlidersHorizontal className="size-4" aria-hidden />
            {t("Customize")}
          </Button>
      </div>

      {error && (
        <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-700">
          {translate(error)}
        </div>
      )}

      {top.map((id) => (
        <div key={id}>{widgets[id]}</div>
      ))}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-5">
        {left.length > 0 && (
          <div className={cn("min-w-0 space-y-4", right.length ? "lg:col-span-2" : "lg:col-span-5")}>
            {left.map((id) => (
              <div key={id} className="min-w-0 empty:hidden">
                {widgets[id]}
              </div>
            ))}
          </div>
        )}
        {right.length > 0 && (
          <div className={cn("min-w-0 space-y-4", left.length ? "lg:col-span-3" : "lg:col-span-5")}>
            {right.map((id) => (
              <div key={id} className="min-w-0 empty:hidden">
                {widgets[id]}
              </div>
            ))}
          </div>
        )}
      </div>
      {customizing && layoutInfo && (
        <CustomizeToday
          info={layoutInfo}
          current={layout}
          onClose={() => setCustomizing(false)}
          onSaved={(info) => {
            setLayoutInfo(info)
            setLayout(info.layout)
          }}
        />
      )}
      {checkingOut && (
        <CheckOutDialog
          reservation={checkingOut}
          onClose={() => setCheckingOut(null)}
          onDone={() => {
            setCheckingOut(null)
            setPanelKey((k) => k + 1)
            void refresh()
          }}
          onOpenReservation={(name) => setCheckingOut(name)}
        />
      )}
      {roomPanel && !checkingOut && !checkingIn && !moving && (
        <RoomDrawer
          room={roomPanel.room}
          initialTab={roomPanel.tab}
          reloadKey={panelKey}
          onClose={() => setRoomPanel(null)}
          onChanged={() => void refresh()}
          onCheckOut={setCheckingOut}
          onCheckIn={setCheckingIn}
          onMove={(res, number) => setMoving({ res, number })}
        />
      )}
      {moving && (
        <RoomChangeDialog
          reservation={moving.res}
          currentRoomNumber={moving.number}
          onClose={() => setMoving(null)}
          onMoved={() => {
            setMoving(null)
            setPanelKey((k) => k + 1)
            void refresh()
          }}
        />
      )}
      {checkingIn && (
        <CheckInDialog
          reservation={checkingIn}
          onClose={() => setCheckingIn(null)}
          onDone={() => {
            setCheckingIn(null)
            setPanelKey((k) => k + 1)
            refresh()
          }}
        />
      )}
      {markingNoShow && (
        <NoShowDialog
          reservation={markingNoShow}
          onClose={() => setMarkingNoShow(null)}
          onDone={() => {
            setMarkingNoShow(null)
            setPanelKey((k) => k + 1)
            refresh()
          }}
        />
      )}
    </div>
  )
}
