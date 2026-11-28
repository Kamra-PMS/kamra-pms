import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"

import { call } from "../lib/api"
import { t, useUILanguage } from "../lib/i18n"
import { Button } from "./ui/button"

type Scope = "Legacy Room Type" | "Explicit Daily Rooms"
type Allocation = { room_type: string; room: string }
type Candidate = {
  name: string
  room_number: string
  room_type: string
  rental_mode: string
  eligible: boolean
  reason: string
}
type Config = {
  connection: string
  property: string
  scope: Scope
  revision: string
  can_manage: boolean
  editable: boolean
  blocked_reasons: string[]
  candidates: Candidate[]
  allocations: Allocation[]
}

const isObject = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === "object" && !Array.isArray(value)
const isText = (value: unknown): value is string => typeof value === "string"

/** Keep only this editor's non-sensitive contract and reject a crossed response. */
function readConfig(value: unknown, connection: string, property: string): Config {
  if (!isObject(value) || value.connection !== connection || value.property !== property
    || !["Legacy Room Type", "Explicit Daily Rooms"].includes(String(value.scope))
    || !isText(value.revision) || !value.revision.trim()
    || !Array.isArray(value.candidates) || !Array.isArray(value.allocations)
    || !Array.isArray(value.blocked_reasons) || !value.blocked_reasons.every(isText))
    throw new Error("Invalid allocation configuration")
  const candidates = value.candidates.map((row): Candidate => {
    if (!isObject(row) || !isText(row.name) || !row.name || !isText(row.room_number)
      || !isText(row.room_type) || !row.room_type
      || (row.rental_mode != null && !isText(row.rental_mode))
      || !isText(row.reason)) throw new Error("Invalid allocation candidate")
    return {
      name: row.name, room_number: row.room_number, room_type: row.room_type,
      rental_mode: isText(row.rental_mode) ? row.rental_mode : "Unspecified",
      eligible: row.eligible === true, reason: row.reason,
    }
  })
  if (new Set(candidates.map((row) => row.name)).size !== candidates.length)
    throw new Error("Duplicate allocation candidate")
  const allocations = value.allocations.map((row): Allocation => {
    if (!isObject(row) || !isText(row.room) || !row.room || !isText(row.room_type)
      || !row.room_type) throw new Error("Invalid allocation")
    return { room_type: row.room_type, room: row.room }
  })
  return {
    connection, property, scope: value.scope as Scope, revision: value.revision,
    can_manage: value.can_manage === true, editable: value.editable === true,
    blocked_reasons: [...value.blocked_reasons], candidates, allocations,
  }
}

const effectiveRows = (scope: Scope, rows: Allocation[]) =>
  scope === "Explicit Daily Rooms" ? rows : []
const rowsKey = (rows: Allocation[]) => JSON.stringify(
  rows.map((row) => [row.room_type, row.room]).sort((a, b) =>
    a[0].localeCompare(b[0]) || a[1].localeCompare(b[1])),
)

export default function DailyRoomAllocationEditor({ connection, property, disabled = false, onSaved }: {
  connection: string
  property: string
  disabled?: boolean
  onSaved?: () => void
}) {
  useUILanguage()
  const generation = useRef(0)
  const [config, setConfig] = useState<Config | null>(null)
  const [scope, setScope] = useState<Scope>("Legacy Room Type")
  const [draft, setDraft] = useState<Allocation[]>([])
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)
  const [needsReload, setNeedsReload] = useState(false)
  const [error, setError] = useState<"load" | "save" | null>(null)
  const [notice, setNotice] = useState(false)

  // Invalidate old saves at commit, before passive effects load a new scope.
  useLayoutEffect(() => () => { generation.current++ }, [connection, property])

  useEffect(() => {
    const request = ++generation.current
    setConfig(null); setDraft([]); setScope("Legacy Room Type")
    setLoading(true); setSaving(false); setNeedsReload(false); setError(null); setNotice(false)
    if (!connection || !property) {
      setLoading(false)
      return () => { generation.current++ }
    }
    call<unknown>("kamra.channel_room_pool_config.get_config", { connection })
      .then((value) => {
        if (request !== generation.current) return
        const next = readConfig(value, connection, property)
        setConfig(next); setScope(next.scope); setDraft(next.allocations)
      })
      .catch(() => {
        if (request === generation.current)
          setError("load")
      })
      .finally(() => { if (request === generation.current) setLoading(false) })
    return () => { generation.current++ }
  }, [connection, property, reloadKey])

  const current = config?.connection === connection && config.property === property ? config : null
  const selected = useMemo(() => new Set(draft.map((row) => row.room)), [draft])
  const unavailable = useMemo(() => draft.filter((row) => {
    const candidate = current?.candidates.find((room) => room.name === row.room)
    return !candidate || candidate.room_type !== row.room_type
      || !candidate.eligible || candidate.rental_mode !== "Daily"
  }), [current, draft])
  const duplicate = selected.size !== draft.length
  const dirty = !!current && (scope !== current.scope
    || rowsKey(effectiveRows(scope, draft)) !== rowsKey(effectiveRows(current.scope, current.allocations)))
  const canEdit = !!current && current.can_manage && current.editable
    && current.blocked_reasons.length === 0 && !loading && !saving && !needsReload && !disabled
  const invalid = scope === "Explicit Daily Rooms" && (!draft.length || duplicate || unavailable.length > 0)
  const counts = useMemo(() => {
    const groups = new Map<string, Set<string>>()
    for (const row of draft) {
      const rooms = groups.get(row.room_type) ?? new Set<string>()
      rooms.add(row.room); groups.set(row.room_type, rooms)
    }
    return [...groups].map(([room_type, rooms]) => ({ room_type, count: rooms.size }))
  }, [draft])

  async function save() {
    if (!current || !canEdit || !dirty || invalid) return
    const request = generation.current
    setSaving(true); setError(null); setNotice(false)
    try {
      const value = await call<unknown>("kamra.channel_room_pool_config.save_config", {
        connection,
        scope,
        allocations: effectiveRows(scope, draft).map((row) => ({ room_type: row.room_type, room: row.room })),
        expected_revision: current.revision,
      })
      if (request !== generation.current) return
      const next = readConfig(value, connection, property)
      setConfig(next); setScope(next.scope); setDraft(next.allocations); setNotice(true)
      onSaved?.()
    } catch {
      if (request === generation.current) {
        setNeedsReload(true)
        setError("save")
      }
    } finally {
      if (request === generation.current) setSaving(false)
    }
  }

  return (
    <section aria-label={t("Daily room allocation")} className="space-y-3 rounded-lg border border-zinc-200 p-3">
      <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-500">{t("Daily room allocation")}</h3>
      <p className="text-xs leading-relaxed text-zinc-500">
        {t("Choose the physical Daily rooms this connection may sell. All mapped prices for a room type share the same allocation.")}
      </p>
      {loading && <p role="status" className="text-sm text-zinc-500">{t("Loading…")}</p>}
      {error && <p role="alert" className="text-sm text-rose-700">{error === "load"
        ? t("Room allocation is unavailable. Reload the configuration or check your connection permissions.")
        : t("Room allocation could not be saved. Your draft is kept. Reload the configuration before trying again.")}</p>}
      {current && <>
        <label className="block text-sm font-medium text-zinc-700">
          {t("Inventory scope")}
          <select aria-label={t("Inventory scope")} value={scope} disabled={!canEdit}
            onChange={(event) => { setScope(event.target.value as Scope); setNotice(false) }}
            className="mt-1 block w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50">
            <option value="Legacy Room Type">{t("Legacy Room Type")}</option>
            <option value="Explicit Daily Rooms">{t("Explicit Daily Rooms")}</option>
          </select>
        </label>
        {!current.can_manage && <p className="text-xs text-zinc-500">{t("You can view this allocation. Changes require connection management permission.")}</p>}
        {current.blocked_reasons.length > 0 && <ul role="status" className="space-y-1 text-xs text-amber-800">
          {current.blocked_reasons.map((reason, index) => <li key={index}>{t(reason)}</li>)}
        </ul>}
        {!current.editable && current.blocked_reasons.length === 0 && <p className="text-xs text-amber-800">{t("This connection's allocation cannot be changed right now.")}</p>}
        {scope === "Legacy Room Type" ? (
          <p className="text-xs text-zinc-500">{t("Legacy mode uses the existing room-type inventory rules. No rooms are selected automatically when you choose Explicit Daily Rooms.")}</p>
        ) : <>
          <p className="text-sm font-medium text-zinc-800">{t("Selected physical rooms: {count}", { count: selected.size })}</p>
          <p className="text-xs leading-relaxed text-zinc-500">
            {t("This is physical capacity, not today's free rooms. Bookings, room blocks and out-of-order rooms reduce availability for their dates. The selected count for each mapped room type must match its Beds24 quantity.")}
          </p>
          {counts.length > 0 && <ul aria-label={t("Selected capacity by room type")} className="space-y-1 text-xs text-zinc-600">
            {counts.map((group) => <li key={group.room_type}>{group.room_type}: {group.count}</li>)}
          </ul>}
          {!draft.length && <p className="text-xs text-amber-800">{t("Select at least one eligible Daily room before saving.")}</p>}
          {duplicate && <p role="alert" className="text-xs text-rose-700">{t("A room is selected more than once. Remove the duplicate selection before saving.")}</p>}
          {unavailable.length > 0 && <div role="alert" className="space-y-2 text-xs text-rose-700">
            <p>{t("Some saved selections are no longer eligible. They are kept here for review and must be removed before saving.")}</p>
            {unavailable.map((row, index) => <div key={`${row.room}:${index}`} className="flex flex-wrap items-center gap-2">
              <span>{row.room} · {row.room_type}</span>
              {canEdit && <button type="button" className="underline" onClick={() => setDraft((rows) => rows.filter((item) => item.room !== row.room))}>
                {t("Remove unavailable room")}
              </button>}
            </div>)}
          </div>}
          <div className="max-h-72 space-y-2 overflow-y-auto rounded-lg border border-zinc-200 p-2">
            {current.candidates.map((room) => {
              const eligible = room.eligible && room.rental_mode === "Daily"
              return <label key={room.name} className="flex items-start gap-2 rounded px-1 py-1 text-sm">
                <input type="checkbox" className="mt-1 size-4 accent-brand-600"
                  aria-label={t("Allocate room {room}", { room: room.room_number })}
                  checked={selected.has(room.name)} disabled={!canEdit || !eligible}
                  onChange={(event) => {
                    const checked = event.target.checked
                    setDraft((rows) => checked
                      ? [...rows, { room_type: room.room_type, room: room.name }]
                      : rows.filter((row) => row.room !== room.name))
                    setNotice(false)
                  }} />
                <span className="min-w-0">
                  <span className="block font-medium text-zinc-800">{room.room_number}</span>
                  <span className="block break-words text-xs text-zinc-500">{room.room_type} · {t(room.rental_mode || "Unspecified")}</span>
                  {!eligible && <span className="block text-xs text-amber-800">{room.reason
                    ? t(room.reason) : t("Not eligible for daily allocation.")}</span>}
                </span>
              </label>
            })}
            {!current.candidates.length && <p className="p-1 text-xs text-zinc-500">{t("No room candidates are available for this connection.")}</p>}
          </div>
        </>}
      </>}
      <div className="flex flex-wrap gap-2">
        {current?.can_manage && <Button type="button" disabled={!canEdit || !dirty || invalid} onClick={() => { void save() }}>
          {saving ? t("Saving…") : t("Save room allocation")}
        </Button>}
        <Button type="button" variant="outline" disabled={loading || saving || disabled}
          onClick={() => setReloadKey((value) => value + 1)}>
          {dirty || needsReload ? t("Reload and discard draft") : t("Reload configuration")}
        </Button>
      </div>
      {notice && current && <p role="status" className="text-xs text-emerald-700">{t("Room allocation saved. Review the connection checks before enabling synchronization.")}</p>}
    </section>
  )
}
