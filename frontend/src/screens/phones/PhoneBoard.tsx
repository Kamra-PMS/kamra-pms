/*  Phone board: every room phone at a glance - who is in the room, what its
    phone may do, do not disturb, the next wake-up call, a message waiting, a
    call charge waiting and whether the phone system took the room. Tap a room
    for its panel. Backend: kamra.phones.board; live on Phone Extension,
    Wake-up Call and Phone Call. */

import { useCallback, useEffect, useMemo, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { AlarmClock, AlertTriangle, BellOff, Mail, Phone, PhoneCall, Receipt, RefreshCw, Search } from "lucide-react"

import { Button } from "../../components/ui/button"
import { useT } from "../../lib/i18n"
import { usePhonePerms } from "../../lib/phonePerms"
import { serverError } from "../../lib/resource"
import { cn } from "../../lib/utils"
import { settingsSchema } from "../settings/api"
import RoomPhonePanel from "./RoomPhonePanel"
import {
  ErrorNote, Notice, PageHeader, phones, say, useLive, useMoment, usePhoneLabels,
} from "./shared"

export interface BoardRoom {
  name: string
  extension: string
  room: string
  enabled: number
  reservation: string | null
  guest_name: string | null
  call_permission: string | null
  dnd: number
  message_waiting: number
  apply_ok: number
  apply_message: string | null
  last_applied_at: string | null
  room_number: string
  room_type: string | null
  occupied: boolean
  next_wakeup: string | null
  wakeup_alert: boolean
  call_waiting: boolean
  /** null when the phone system cannot say */
  online: boolean | null
  in_call: boolean | null
}

interface Board {
  rooms: BoardRoom[]
  system: { adapter: string; connected: boolean; last_sync_at: string | null; last_sync_ok: boolean | null }
  rooms_without_phone: number
}

type Filter = "all" | "occupied" | "vacant" | "dnd" | "wakeups" | "unapplied"

const LIVE = ["Phone Extension", "Wake-up Call", "Phone Call"]

// a room whose phone the phone system did not take (never sent, or it refused)
const unapplied = (r: BoardRoom) => !!r.enabled && !r.apply_ok

function matches(r: BoardRoom, f: Filter) {
  switch (f) {
    case "occupied": return r.occupied
    case "vacant": return !r.occupied
    case "dnd": return !!r.dnd
    case "wakeups": return r.wakeup_alert
    case "unapplied": return unapplied(r)
    default: return true
  }
}

export default function PhoneBoard() {
  const { t } = useT()
  const perms = usePhonePerms()
  const [params, setParams] = useSearchParams()
  const open = params.get("room")
  const [board, setBoard] = useState<Board | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ text: string; tone?: "amber" } | null>(null)
  const [q, setQ] = useState("")
  const [filter, setFilter] = useState<Filter>("all")
  const [busy, setBusy] = useState(false)
  const [noEmergencyNumbers, setNoEmergencyNumbers] = useState(false)
  const moment = useMoment()

  const load = useCallback(() => {
    phones<Board>("board")
      .then((b) => {
        setBoard(b)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [])
  useLive(load, LIVE)

  // the numbers live in Settings, which only the people who manage phones can read
  useEffect(() => {
    if (!perms.manage) return
    settingsSchema()
      .then((s) => {
        const mod = s.modules.find((m) => m.id === "phones")
        if (mod) setNoEmergencyNumbers(!String(mod.values.phone_emergency_numbers ?? "").trim())
      })
      .catch(() => undefined)
  }, [perms.manage])

  const setRoom = (room: string | null) =>
    setParams(
      (p) => {
        const next = new URLSearchParams(p)
        if (room) next.set("room", room)
        else next.delete("room")
        return next
      },
      { replace: !room },
    )

  async function resync() {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const out = await phones<{ applied: number; failed: string[] }>("resync")
      setNotice(
        out.failed.length
          ? { text: t("Sent again, but the phone system did not take: {list}.", { list: out.failed.join(", ") }), tone: "amber" }
          : { text: t("Everything was sent to the phone system again.") },
      )
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  const rooms = useMemo(
    () => [...(board?.rooms ?? [])].sort((a, b) => a.room_number.localeCompare(b.room_number, undefined, { numeric: true })),
    [board],
  )
  const needle = q.trim().toLowerCase()
  const shown = rooms.filter(
    (r) =>
      matches(r, filter) &&
      (!needle || r.room_number.toLowerCase().includes(needle) || (r.guest_name ?? "").toLowerCase().includes(needle)),
  )
  const chips: { id: Filter; label: string }[] = [
    { id: "all", label: t("All") },
    { id: "occupied", label: t("Occupied") },
    { id: "vacant", label: t("Vacant") },
    { id: "dnd", label: t("Do not disturb") },
    { id: "wakeups", label: t("Wake-up problems") },
    { id: "unapplied", label: t("Not applied") },
  ]
  const system = board?.system
  const live = !!system?.connected && system.adapter !== "none"

  return (
    <div className="min-w-0 space-y-4">
      <PageHeader title={t("Phone board")} description={t("Every room phone at a glance. Tap a room to change what its phone may do.")}>
        {perms.manage && (
          <Button variant="outline" disabled={busy || !live} onClick={resync} title={live ? undefined : t("Connect a phone system first")}>
            <RefreshCw className={cn("size-4", busy && "animate-spin")} aria-hidden />
            {busy ? t("Sending…") : t("Resync")}
          </Button>
        )}
        <Button variant="outline" onClick={load} aria-label={t("Refresh")}>
          <RefreshCw className="size-4" aria-hidden />
        </Button>
      </PageHeader>

      <ErrorNote error={error} />
      {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
      {noEmergencyNumbers && (
        <Notice tone="amber">
          {t("No emergency numbers are set, so no alert reaches the desk when a guest dials one.")}{" "}
          <Link to="/settings/phones" className="font-medium underline underline-offset-2">
            {t("Set them in Settings")}
          </Link>
        </Notice>
      )}
      {!!board?.rooms_without_phone && (
        <Notice tone="amber">
          {t("{n} rooms have no phone extension yet.", { n: board.rooms_without_phone })}{" "}
          {perms.manage && (
            <Link to="/phones/extensions" className="font-medium underline underline-offset-2">
              {t("Make room extensions")}
            </Link>
          )}
        </Notice>
      )}

      {system && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-zinc-200 bg-white px-4 py-2.5 text-sm text-zinc-600">
          <span className="inline-flex items-center gap-2 font-medium text-zinc-800">
            <span className={cn("size-2 rounded-full", live ? "bg-emerald-500" : "bg-zinc-300")} aria-hidden />
            {live ? t("Phone system connected") : t("No phone system connected")}
          </span>
          {live && (
            <span>
              {system.last_sync_at
                ? t("Last resync {when}", { when: moment(system.last_sync_at) })
                : t("Not resynced yet")}
            </span>
          )}
          {live && system.last_sync_ok === false && (
            <span className="inline-flex items-center gap-1 text-rose-700">
              <AlertTriangle className="size-3.5" aria-hidden />
              {t("The last resync had errors.")}
              {perms.manage && (
                <Link to="/phones/system" className="font-medium underline underline-offset-2">
                  {t("See what failed")}
                </Link>
              )}
            </span>
          )}
          {!live && (
            <span>
              {t("Kamra keeps the room records but sends nothing to a phone.")}{" "}
              {perms.manage && (
                <Link to="/phones/system" className="font-medium text-brand-700 underline underline-offset-2">
                  {t("Phone system")}
                </Link>
              )}
            </span>
          )}
        </div>
      )}

      <div className="space-y-3">
        <label className="relative block max-w-md">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-zinc-400" aria-hidden />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder={t("Room number or guest")}
            aria-label={t("Room number or guest")}
            className="min-h-11 w-full rounded-lg border border-zinc-300 bg-white ps-9 pe-3 text-base"
          />
        </label>
        <div className="flex flex-wrap gap-1.5" role="toolbar" aria-label={t("Filter rooms")}>
          {chips.map((c) => (
            <button
              key={c.id}
              type="button"
              aria-pressed={filter === c.id}
              onClick={() => setFilter(c.id)}
              className={cn(
                "min-h-10 rounded-full border px-3 text-sm font-medium",
                filter === c.id
                  ? "border-brand-600 bg-brand-600 text-white"
                  : "border-zinc-200 bg-white text-zinc-700 hover:border-zinc-400",
              )}
            >
              {c.label}
              <span className="ms-1.5 tabular-nums opacity-75">{rooms.filter((r) => matches(r, c.id)).length}</span>
            </button>
          ))}
        </div>
      </div>

      {!board ? (
        !error && <p className="py-10 text-center text-zinc-400">{t("Loading…")}</p>
      ) : rooms.length === 0 ? (
        <p className="rounded-xl border border-dashed border-zinc-300 p-8 text-center text-sm text-zinc-500">
          {t("No room has a phone extension yet.")}
        </p>
      ) : shown.length === 0 ? (
        <p className="rounded-xl border border-dashed border-zinc-300 p-8 text-center text-sm text-zinc-500">
          {t("No room matches these filters.")}
        </p>
      ) : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(10.5rem,1fr))] gap-2.5">
          {shown.map((r) => (
            <PhoneTile key={r.name} r={r} onOpen={() => setRoom(r.room)} />
          ))}
        </div>
      )}

      {open && (
        <RoomPhonePanel
          room={open}
          onClose={() => setRoom(null)}
          onChanged={load}
        />
      )}
    </div>
  )
}

function Chip(props: { icon?: React.ReactNode; tone?: "rose" | "amber" | "emerald" | "sky"; children: React.ReactNode; title?: string }) {
  return (
    <span
      title={props.title}
      className={cn(
        "inline-flex max-w-full items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium",
        props.tone === "rose" && "bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-600/30",
        props.tone === "amber" && "bg-amber-50 text-amber-800 ring-1 ring-inset ring-amber-600/30",
        props.tone === "emerald" && "bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-600/30",
        props.tone === "sky" && "bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-600/30",
        !props.tone && "bg-zinc-100 text-zinc-600",
      )}
    >
      {props.icon}
      <span className="truncate">{props.children}</span>
    </span>
  )
}

function PhoneTile({ r, onOpen }: { r: BoardRoom; onOpen: () => void }) {
  const { t } = useT()
  const L = usePhoneLabels()
  const moment = useMoment()
  const failed = unapplied(r) && !!r.last_applied_at
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={r.guest_name ? t("Room {n}, {guest}", { n: r.room_number, guest: r.guest_name }) : t("Room {n}", { n: r.room_number })}
      className={cn(
        "flex min-h-[7rem] w-full min-w-0 flex-col rounded-xl border-2 p-2.5 text-start transition-transform",
        "hover:-translate-y-0.5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600",
        r.wakeup_alert
          ? "border-rose-500 bg-rose-50 text-rose-900"
          : failed
            ? "border-amber-500 bg-amber-50 text-amber-900"
            : r.occupied
              ? "border-brand-600 bg-brand-50 text-brand-900"
              : "border-zinc-200 bg-white text-zinc-600",
        !r.enabled && "opacity-60",
      )}
    >
      <div className="flex w-full items-start justify-between gap-1">
        <span className="text-xl font-bold leading-none tabular-nums">{r.room_number}</span>
        {r.online !== null && r.online !== undefined && (
          <span
            className={cn("mt-0.5 size-2.5 shrink-0 rounded-full", r.online ? "bg-emerald-500" : "bg-zinc-300")}
            title={r.online ? t("Phone online") : t("Phone offline")}
            role="img"
            aria-label={r.online ? t("Phone online") : t("Phone offline")}
          />
        )}
      </div>
      <div className="mt-1 w-full truncate text-sm font-medium">
        {r.guest_name || <span className="font-normal opacity-70">{t("Vacant")}</span>}
      </div>
      <div className="mt-auto flex flex-wrap gap-1 pt-2">
        {r.occupied && r.call_permission && (
          <Chip icon={<Phone className="size-3 shrink-0" aria-hidden />}>{say(L.level, r.call_permission)}</Chip>
        )}
        {!!r.dnd && (
          <Chip tone="rose" icon={<BellOff className="size-3 shrink-0" aria-hidden />}>{t("Do not disturb")}</Chip>
        )}
        {r.wakeup_alert && (
          <Chip tone="rose" icon={<AlarmClock className="size-3 shrink-0" aria-hidden />}>{t("Wake-up missed")}</Chip>
        )}
        {r.next_wakeup && (
          <Chip tone="sky" icon={<AlarmClock className="size-3 shrink-0" aria-hidden />} title={t("Next wake-up call")}>
            {moment(r.next_wakeup, true)}
          </Chip>
        )}
        {!!r.message_waiting && (
          <Chip icon={<Mail className="size-3 shrink-0" aria-hidden />}>{t("Message")}</Chip>
        )}
        {r.call_waiting && (
          <Chip tone="amber" icon={<Receipt className="size-3 shrink-0" aria-hidden />}>{t("Charge waiting")}</Chip>
        )}
        {r.in_call && (
          <Chip tone="emerald" icon={<PhoneCall className="size-3 shrink-0" aria-hidden />}>{t("On a call")}</Chip>
        )}
        {failed && (
          <Chip tone="amber" icon={<AlertTriangle className="size-3 shrink-0" aria-hidden />} title={r.apply_message ?? undefined}>
            {t("Not applied")}
          </Chip>
        )}
        {!r.enabled && <Chip>{t("Switched off")}</Chip>}
      </div>
    </button>
  )
}
