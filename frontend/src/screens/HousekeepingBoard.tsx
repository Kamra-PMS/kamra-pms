/*  Housekeeping Board for the housekeeping supervisor (#99): every room at a
    glance - status, who is in it, who is on it - inside the Housekeeping
    module, not just on the front desk's Today. Status changes go through
    set_housekeeping_status, which checks role, property and DocPerm; a
    selection of rooms goes in one hk_bulk_update call, room by room under
    the same rules. */

import { useCallback, useEffect, useState } from "react"
import { BedDouble, Boxes, CheckSquare, Lock, LogOut, RefreshCw, Square, User, UserPlus } from "lucide-react"
import { Link } from "react-router-dom"
import { call, getCurrentProperty, setHousekeepingStatus } from "../lib/api"
import { serverError } from "../lib/resource"
import { Button } from "../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card"
import { cn } from "../lib/utils"
import { sortFloors, type FloorOrder } from "../lib/floors"
import { useT, t as translate, uiDateLocale } from "../lib/i18n"
import { InspectionQuality, RoomStatusCases } from "../components/HkQuality"
import { subscribeRealtime } from "../lib/realtime"


// Ready: passed its inspection when the turnover profile requires one
type HkStatus = "Clean" | "Dirty" | "Inspected" | "Ready" | "Out of Order"

interface BoardRoom {
  name: string
  room_number: string
  room_type: string
  floor: string | null
  housekeeping_status: HkStatus
  occupancy_status: "Vacant" | "Occupied"
  guest_name: string | null
  due_out: boolean
  /** a same-day (hourly) stay - the room turns today, at etd */
  day_use?: boolean
  etd?: string | null
  /** held out of service today (a Room Block), as the Room Board shows it */
  block?: { reason: string | null; to_date: string } | null
  task: {
    name: string
    type: string
    status: string
    priority: string
    assignee: string | null
  } | null
}

const STATUSES: HkStatus[] = ["Dirty", "Clean", "Inspected", "Ready", "Out of Order"]
// an attendant marks rooms Clean / Dirty; passing or blocking a room is the
// supervisor's call - the server enforces the same rule
const ATTENDANT: HkStatus[] = ["Dirty", "Clean"]

const tone: Record<HkStatus, string> = {
  Clean: "border-emerald-300 bg-emerald-50 text-emerald-900",
  Inspected: "border-sky-300 bg-sky-50 text-sky-900",
  Ready: "border-teal-400 bg-teal-50 text-teal-900",
  Dirty: "border-amber-300 bg-amber-50 text-amber-900",
  "Out of Order": "border-rose-300 bg-rose-50 text-rose-900",
}
const dot: Record<HkStatus, string> = {
  Clean: "bg-emerald-500",
  Inspected: "bg-sky-500",
  Ready: "bg-teal-500",
  Dirty: "bg-amber-500",
  "Out of Order": "bg-rose-500",
}

type Filter = "All" | HkStatus | "Out of service" | "Due out" | "Has task"

// a live Room Block marks the room, occupied or not, as the Room Board does
const isBlocked = (r: BoardRoom) => !!r.block

// a block's to_date is exclusive: the room is back in service that day
const backOn = (iso: string) =>
  new Date(iso.slice(0, 10) + "T00:00:00").toLocaleDateString(uiDateLocale("en-GB"), {
    day: "numeric",
    month: "short",
  })

export default function HousekeepingBoard() {
  const { t } = useT()
  const [rooms, setRooms] = useState<BoardRoom[] | null>(null)
  const [canSupervise, setCanSupervise] = useState(false)
  const [inspect, setInspect] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [floor, setFloor] = useState("All")
  const [filter, setFilter] = useState<Filter>("All")
  const [floorOrder, setFloorOrder] = useState<FloorOrder[]>([])
  const [roomTypes, setRoomTypes] = useState<{ name: string; room_type_name: string }[]>([])
  const [type, setType] = useState("All")
  // housekeepers a supervisor can hand a task to (hk_assign_task)
  const [staff, setStaff] = useState<{ user: string; full_name: string }[]>([])
  // bulk actions: tap rooms to pick them, then act on all of them at once
  const [selecting, setSelecting] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [notice, setNotice] = useState<string | null>(null)
  const [failed, setFailed] = useState<{ room: string; error: string }[]>([])
  // Out of order takes a room off sale: the first tap asks, the second sets it
  const [confirmOoo, setConfirmOoo] = useState(false)
  useEffect(() => {
    setConfirmOoo(false)
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(null) }
    const onDown = (e: PointerEvent) => { if (!(e.target as Element).closest?.("[data-room]")) setOpen(null) }
    window.addEventListener("keydown", onKey)
    window.addEventListener("pointerdown", onDown)
    return () => {
      window.removeEventListener("keydown", onKey)
      window.removeEventListener("pointerdown", onDown)
    }
  }, [open, selecting, selected])

  const load = useCallback(() => {
    call<{
      rooms: BoardRoom[]
      can_supervise: boolean
      floors?: FloorOrder[]
      room_types?: { name: string; room_type_name: string }[]
      requires_inspection?: boolean
    }>("kamra.api.room_board", {
      property: getCurrentProperty(),
    })
      .then((d) => {
        setRooms(d.rooms)
        setCanSupervise(d.can_supervise)
        setInspect(!!d.requires_inspection)
        setFloorOrder(d.floors ?? [])
        setRoomTypes(d.room_types ?? [])
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [])

  useEffect(() => {
    load()
    // live: another board or phone changed a room or a task; 60s poll when
    // the socket is down
    return subscribeRealtime(load, {
      filter: (e) =>
        (e.doctype === "Room" || e.doctype === "Housekeeping Task") &&
        (!e.property || e.property === getCurrentProperty()),
      fallbackMs: 60_000,
    })
  }, [load])

  useEffect(() => {
    if (!canSupervise) return
    call<{ user: string; full_name: string }[]>("kamra.api.hk_staff", {
      property: getCurrentProperty(),
    })
      .then(setStaff)
      .catch(() => setStaff([]))
  }, [canSupervise])

  async function assign(room: string, task: string, user: string) {
    setBusy(room)
    setOpen(null)
    try {
      await call("kamra.api.hk_assign_task", { task, user })
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(null)
    }
  }

  async function setStatus(room: string, status: HkStatus) {
    setBusy(room)
    setOpen(null)
    try {
      await setHousekeepingStatus(room, status)
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(null)
    }
  }

  async function bulk(action: "status" | "assign" | "unassign", extra: { status?: string; user?: string } = {}) {
    setBusy("bulk")
    setNotice(null)
    setFailed([])
    try {
      const out = await call<{ done: string[]; failed: { room: string; error: string }[] }>(
        "kamra.api.hk_bulk_update",
        { rooms: JSON.stringify([...selected]), action, ...extra },
      )
      setNotice(t("{n} rooms updated.", { n: out.done.length }))
      setFailed(out.failed)
      // the refused rooms stay picked, to retry or deal with one by one
      setSelected(new Set(out.failed.map((f) => f.room)))
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(null)
    }
  }

  const pick = (names: string[], on: boolean) =>
    setSelected((prev) => {
      const next = new Set(prev)
      names.forEach((n) => (on ? next.add(n) : next.delete(n)))
      return next
    })

  if (error && !rooms)
    return (
      <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
        {translate(error)}
      </div>
    )
  if (!rooms) return <p className="py-10 text-center text-zinc-400">{t("Loading…")}</p>

  const floors = sortFloors(
    Array.from(new Set(rooms.map((r) => r.floor).filter(Boolean))) as string[],
    floorOrder,
  )
  const counts = Object.fromEntries(
    STATUSES.map((s) => [s, rooms.filter((r) => r.housekeeping_status === s).length]),
  ) as Record<HkStatus, number>
  const dueOut = rooms.filter((r) => r.due_out).length
  const withTask = rooms.filter((r) => r.task).length
  const outOfService = rooms.filter(isBlocked).length
  const shown = rooms.filter(
    (r) =>
      (floor === "All" || r.floor === floor) &&
      (type === "All" || r.room_type === type) &&
      (filter === "All" ||
        (filter === "Due out"
          ? r.due_out
          : filter === "Has task"
            ? !!r.task
            : filter === "Out of service"
              ? isBlocked(r)
              : r.housekeeping_status === filter)),
  )
  const groups = floor === "All" && floors.length ? floors : [floor === "All" ? "" : floor]
  // inspections on: passing one gives Ready, so Inspected is not offered
  const choices = (canSupervise ? STATUSES : ATTENDANT).filter(
    (s) => s !== "Inspected" || !inspect,
  )

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">{t("Housekeeping Board")}</h1>
          <p className="text-sm text-zinc-500">
            {canSupervise
              ? t("Every room at a glance. Tap a room to set its status.")
              : t("Every room at a glance. You can mark rooms Clean or Dirty.")}
          </p>
        </div>
        <div className="flex w-full flex-wrap gap-2 sm:w-auto [&>*]:flex-1 [&>*]:justify-center [&>*]:whitespace-nowrap sm:[&>*]:flex-none [&>*:last-child]:flex-none">
          <Button
            variant="outline"
            aria-pressed={selecting}
            onClick={() => {
              setSelecting(!selecting)
              setSelected(new Set())
              setOpen(null)
            }}
          >
            <CheckSquare className="size-4" aria-hidden />
            {selecting ? t("Done") : t("Select rooms")}
          </Button>
          <Link
            to="/hk-room-assets"
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm font-medium text-zinc-800 hover:bg-zinc-100"
          >
            <Boxes className="size-4" aria-hidden />
            {t("Room Assets")}
          </Link>
          <Button variant="outline" onClick={load}>
            <RefreshCw className="size-4" aria-hidden />
            <span className="sr-only sm:not-sr-only">{t("Refresh")}</span>
          </Button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-700">
          {translate(error)}
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-800"
        >
          {notice}
          {failed.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-rose-700">
              {failed.map((f) => (
                <li key={f.room}>
                  {t("Room {room}: {error}", {
                    room: rooms.find((r) => r.name === f.room)?.room_number ?? f.room,
                    error: f.error,
                  })}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {selecting && (
        <div
          role="toolbar"
          aria-label={t("Select rooms")}
          className="sticky top-0 z-20 flex flex-wrap items-center gap-2 rounded-lg border border-brand-200 bg-brand-50 px-3 py-2 text-sm"
        >
          <span className="font-medium text-brand-900">{t("{n} selected", { n: selected.size })}</span>
          <Button variant="outline" onClick={() => pick(shown.map((r) => r.name), true)}>
            {t("Select all")}
          </Button>
          <Button variant="outline" disabled={!selected.size} onClick={() => setSelected(new Set())}>
            {t("Clear selection")}
          </Button>
          <span className="mx-1 h-5 w-px bg-brand-100" aria-hidden />
          {choices.map((s) => (
            <Button
              key={s}
              variant="outline"
             
              disabled={!selected.size || busy === "bulk"}
              onClick={() => {
                if (s === "Out of Order" && !confirmOoo) return setConfirmOoo(true)
                setConfirmOoo(false)
                void bulk("status", { status: s })
              }}
            >
              <span className={cn("size-2 rounded-full", dot[s])} aria-hidden />
              {s === "Out of Order" && confirmOoo ? t("Tap again to confirm") : t("Mark {status}", { status: t(s) })}
            </Button>
          ))}
          {canSupervise && (
            <>
              <select
                aria-label={t("Assign open tasks to…")}
                className="rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm"
                value=""
                disabled={!selected.size || busy === "bulk"}
                onChange={(e) => e.target.value && bulk("assign", { user: e.target.value })}
              >
                <option value="">{t("Assign open tasks to…")}</option>
                {staff.map((u) => (
                  <option key={u.user} value={u.user}>
                    {u.full_name}
                  </option>
                ))}
              </select>
              <Button
                variant="outline"
               
                disabled={!selected.size || busy === "bulk"}
                onClick={() => bulk("unassign")}
              >
                {t("Clear assignment")}
              </Button>
            </>
          )}
        </div>
      )}

      <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap" role="toolbar" aria-label={t("Filter rooms")}>
        {(
          [
            ["All", rooms.length, "bg-zinc-400"],
            // Ready only exists where inspections are on - no empty chip otherwise
            // and Inspected only where inspections are off (or a room still is)
            ...STATUSES.filter(
              (s) =>
                (s !== "Ready" || counts.Ready > 0 || filter === "Ready") &&
                (s !== "Inspected" || !inspect || counts.Inspected > 0 || filter === "Inspected"),
            ).map(
              (s) => [s, counts[s], dot[s]],
            ),
            ...(outOfService > 0 || filter === "Out of service"
              ? [["Out of service", outOfService, "bg-rose-500"]]
              : []),
            ["Due out", dueOut, "bg-violet-500"],
            ["Has task", withTask, "bg-zinc-700"],
          ] as [Filter, number, string][]
        ).map(([f, n, d]) => (
          <button
            key={f}
            type="button"
            aria-pressed={filter === f}
            onClick={() => setFilter(f)}
            className={cn(
              "inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-sm",
              filter === f
                ? "border-brand-600 bg-brand-50 font-medium text-brand-700"
                : "border-zinc-200 bg-white text-zinc-600 hover:border-zinc-300",
            )}
          >
            <span className={cn("size-2 rounded-full", d)} aria-hidden />
            {t(f)}
            <span className="ms-auto tabular-nums text-zinc-500 sm:ms-0">{n}</span>
          </button>
        ))}
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{t("Rooms")}</CardTitle>
          <div className="flex flex-wrap items-center gap-2">
          {roomTypes.length > 1 && (
            <select
              value={type}
              onChange={(e) => setType(e.target.value)}
              aria-label={t("Room type")}
              className="rounded-lg border border-zinc-300 bg-white px-2 py-1 text-xs"
            >
              <option value="All">{t("All room types")}</option>
              {roomTypes.map((rt) => (
                <option key={rt.name} value={rt.name}>
                  {rt.room_type_name}
                </option>
              ))}
            </select>
          )}
          {floors.length > 1 && (
            <div className="flex flex-wrap gap-1">
              {["All", ...floors].map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setFloor(f)}
                  className={cn(
                    "rounded-md px-2.5 py-1 text-xs font-medium",
                    floor === f ? "bg-brand-50 text-brand-700" : "text-zinc-500 hover:bg-zinc-100",
                  )}
                >
                  {f === "All" ? t("All Floors") : t("Floor {f}", { f })}
                </button>
              ))}
            </div>
          )}
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {shown.length === 0 && (
            <p className="py-6 text-center text-sm text-zinc-400">{t("No rooms match.")}</p>
          )}
          {groups.map((g) => {
            const list = shown.filter((r) => !g || r.floor === g)
            if (!list.length) return null
            return (
              <div key={g || "all"}>
                {(g || selecting) && (
                  <div className="mb-2 flex items-center gap-2">
                    {g && (
                      <p className="text-xs font-medium text-zinc-500">
                        {t("Floor {f}", { f: g })}
                      </p>
                    )}
                    {selecting && (
                      <button
                        type="button"
                        onClick={() => pick(list.map((r) => r.name), true)}
                        className="rounded px-1.5 py-0.5 text-xs font-medium text-brand-700 hover:bg-brand-50"
                      >
                        {g ? t("Select floor") : t("Select all")}
                      </button>
                    )}
                  </div>
                )}
                <div className="grid grid-cols-2 gap-2 border-t-2 border-zinc-300 pt-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-6">
                  {list.map((r) => (
                    <div key={r.name} data-room className="relative">
                      <button
                        type="button"
                        disabled={busy === r.name || (selecting && busy === "bulk")}
                        aria-expanded={selecting ? undefined : open === r.name}
                        aria-pressed={selecting ? selected.has(r.name) : undefined}
                        onClick={() =>
                          selecting
                            ? pick([r.name], !selected.has(r.name))
                            : setOpen(open === r.name ? null : r.name)
                        }
                        className={cn(
                          // one height for every room, with or without a guest
                          "flex h-full min-h-[5.25rem] w-full flex-col rounded-lg border px-3 py-2.5 text-start transition-[filter] duration-150 hover:brightness-95",
                          "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600",
                          isBlocked(r) ? tone["Out of Order"] : tone[r.housekeeping_status],
                          busy === r.name && "opacity-60",
                          selecting && selected.has(r.name) && "ring-2 ring-brand-600 ring-offset-1",
                        )}
                      >
                        <div className="flex w-full items-center justify-between gap-2">
                          <span className="flex items-center gap-1.5 text-base font-semibold tabular-nums">
                            {selecting &&
                              (selected.has(r.name) ? (
                                <CheckSquare className="size-4 text-brand-700" aria-hidden />
                              ) : (
                                <Square className="size-4 opacity-50" aria-hidden />
                              ))}
                            {!selecting && <span className="size-1.5 rounded-full border border-current bg-white" aria-hidden />}
                            {r.room_number}
                          </span>
                          <span className="flex items-center gap-1">
                            {isBlocked(r) && <Lock className="size-3.5" aria-label={t("Out of service")} />}
                            {r.due_out && (
                              <LogOut className="size-3.5 text-violet-600 dark:text-violet-400" aria-label={t("Due out")} />
                            )}
                            {r.occupancy_status === "Occupied" && (
                              <BedDouble className="size-3.5" aria-label={t("Occupied")} />
                            )}
                          </span>
                        </div>
                        <div className="mt-0.5 text-xs font-medium">
                          {isBlocked(r) ? t("Out of service") : t(r.housekeeping_status)}
                        </div>
                        {isBlocked(r) && r.block?.reason && (
                          <div className="mt-1 w-full truncate text-xs opacity-80" title={t(r.block.reason)}>
                            {t(r.block.reason)}
                          </div>
                        )}
                        {isBlocked(r) && r.block?.to_date && (
                          <div className="mt-0.5 text-xs opacity-80">
                            {t("Back on {date}", { date: backOn(r.block.to_date) })}
                          </div>
                        )}
                        {r.guest_name && (
                          <div className="mt-1 w-full truncate text-xs opacity-80">{r.guest_name}</div>
                        )}
                        {r.day_use && (
                          <div className="mt-1 inline-flex items-center gap-1 self-start rounded bg-violet-100/80 px-1.5 py-0.5 text-[11px] font-medium text-violet-800">
                            {r.etd ? t("Day use · out {time}", { time: r.etd }) : t("Day use")}
                          </div>
                        )}
                        {r.task && (
                          <div className="mt-1.5 flex w-full items-center gap-1 truncate rounded bg-white/70 px-1.5 py-0.5 text-[11px] text-zinc-700">
                            <User className="size-3 shrink-0" aria-hidden />
                            <span className="truncate">
                              {t(r.task.type)} · {r.task.assignee ?? t("Unassigned")}
                            </span>
                          </div>
                        )}
                      </button>
                      {open === r.name && !selecting && (
                        <div
                          role="menu"
                          className="absolute inset-x-0 top-full z-10 mt-1 overflow-hidden rounded-lg border border-zinc-200 bg-white shadow-lg"
                        >
                          {choices
                            .filter((s) => s !== r.housekeeping_status)
                            .map((s) => (
                              <button
                                key={s}
                                type="button"
                                role="menuitem"
                                onClick={() => {
                                  if (s === "Out of Order" && !confirmOoo) return setConfirmOoo(true)
                                  void setStatus(r.name, s)
                                }}
                                className={cn("flex w-full items-center gap-2 px-3 py-2 text-start text-sm",
                                  s === "Out of Order" && confirmOoo ? "bg-rose-600 font-medium text-white hover:bg-rose-700" : "hover:bg-zinc-50")}
                              >
                                <span className={cn("size-2 rounded-full", dot[s])} aria-hidden />
                                {s === "Out of Order" && confirmOoo ? t("Tap again to confirm") : t("Mark {status}", { status: t(s) })}
                              </button>
                            ))}
                          {canSupervise && r.task && (
                            <div className="border-t border-zinc-100 px-3 py-2">
                              <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-500">
                                <UserPlus className="size-3.5" aria-hidden />
                                {t("Assign {task} to", { task: t(r.task.type) })}
                              </label>
                              <select
                                className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm"
                                value=""
                                onChange={(e) => e.target.value && assign(r.name, r.task!.name, e.target.value)}
                              >
                                <option value="">
                                  {staff.length ? t("Choose a housekeeper…") : t("No housekeeping staff")}
                                </option>
                                {staff.map((u) => (
                                  <option key={u.user} value={u.user}>
                                    {u.full_name}
                                  </option>
                                ))}
                              </select>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )
          })}
        </CardContent>
      </Card>

      <RoomStatusCases staff={staff} />
      {canSupervise && <InspectionQuality />}
    </div>
  )
}
