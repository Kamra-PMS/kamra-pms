import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Gauge, RefreshCw, Save } from "lucide-react"
import { Button } from "../components/ui/button"
import { call, getCurrentProperty, myProperties, serverError, type PropertyRow } from "../lib/api"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import { APARTMENT_MANAGE_ROLES, APARTMENT_READ_ROLES, isApartmentDate } from "../lib/apartment"

interface BuildingMeterRoom {
  room: string
  room_number: string
  floor: string
  lease: string | null
  kind: "initial" | "period" | "final" | null
  water: string | null
  electricity: string | null
  reading_name: string | null
  previous_water: string | null
  previous_electricity: string | null
  previous_date: string | null
}

interface BuildingMetersResponse {
  property: string
  reading_date: string
  can_manage: boolean
  rooms: BuildingMeterRoom[]
}

interface BuildingMeterSaveResult {
  room: string | null
  lease?: string | null
  status: "saved" | "skipped" | "error"
  water?: string
  electricity?: string
  reading_name?: string | null
  error?: string
}

interface BuildingMetersSaveResponse {
  property: string
  reading_date: string
  saved_count: number
  skipped_count: number
  error_count: number
  results: BuildingMeterSaveResult[]
}

interface RowDraft {
  water: string
  electricity: string
}

const field = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50"
const panel = "rounded-xl border border-zinc-200 bg-white p-4 sm:p-5"

function today() {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`
}

function isBlank(value: string) {
  return value.trim() === ""
}

function isValidMeterNumber(value: string) {
  return /^(0|[1-9]\d{0,11})(\.\d{1,3})?$/.test(value.trim())
}

export default function UtilityMeters() {
  const { t } = useT()
  const { allowed } = useAuth()
  const canRead = allowed("Apartment Lease", "read", APARTMENT_READ_ROLES)
  const canWrite = allowed("Apartment Lease", "write", APARTMENT_MANAGE_ROLES)

  const [properties, setProperties] = useState<PropertyRow[]>([])
  const [property, setProperty] = useState(() => getCurrentProperty())
  const [readingDate, setReadingDate] = useState(today)
  const [data, setData] = useState<BuildingMetersResponse | null>(null)
  const [initialDrafts, setInitialDrafts] = useState<Record<string, RowDraft>>({})
  const [drafts, setDrafts] = useState<Record<string, RowDraft>>({})
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({})
  const [rowSaved, setRowSaved] = useState<Record<string, boolean>>({})
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")

  const mounted = useRef(true)
  const requestSeq = useRef(0)
  const attempts = useRef<Record<string, { sig: string; key: string }>>({})

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    if (!canRead) return
    myProperties()
      .then((rows) => {
        if (!mounted.current) return
        setProperties(rows)
        if (!property && rows.length > 0) setProperty(rows[0].name)
      })
      .catch(() => {})
  }, [canRead])

  const load = useCallback(async () => {
    const seq = ++requestSeq.current
    if (!canRead || !property || !isApartmentDate(readingDate)) {
      setData(null)
      setInitialDrafts({})
      setDrafts({})
      setRowErrors({})
      setRowSaved({})
      attempts.current = {}
      setLoading(false)
      return
    }
    setLoading(true)
    setError("")
    setNotice("")
    try {
      const res = await call<BuildingMetersResponse>("kamra.apartment_meters.list_building_meters", {
        property,
        reading_date: readingDate,
      })
      if (!mounted.current || seq !== requestSeq.current) return
      setData(res)
      const nextInitial: Record<string, RowDraft> = {}
      const nextDrafts: Record<string, RowDraft> = {}
      for (const room of res.rooms) {
        const row: RowDraft = {
          water: room.water ?? "",
          electricity: room.electricity ?? "",
        }
        nextInitial[room.room] = row
        nextDrafts[room.room] = { ...row }
      }
      setInitialDrafts(nextInitial)
      setDrafts(nextDrafts)
      setRowErrors({})
      setRowSaved({})
      attempts.current = {}
    } catch (e) {
      if (mounted.current && seq === requestSeq.current) setError(serverError(e))
    } finally {
      if (mounted.current && seq === requestSeq.current) setLoading(false)
    }
  }, [canRead, property, readingDate])

  useEffect(() => { void load() }, [load])

  const manage = canWrite && data?.can_manage === true

  const dirtyRooms = useMemo(() => {
    if (!data) return []
    return data.rooms.filter((room) => {
      if (!room.lease || room.reading_name) return false
      const init = initialDrafts[room.room] ?? { water: "", electricity: "" }
      const curr = drafts[room.room] ?? { water: "", electricity: "" }
      const changed = curr.water.trim() !== init.water.trim() || curr.electricity.trim() !== init.electricity.trim()
      if (!changed) return false
      if (isBlank(curr.water) && isBlank(curr.electricity)) return false
      return true
    })
  }, [data, initialDrafts, drafts])

  function confirmDiscard(): boolean {
    if (dirtyRooms.length === 0) return true
    return window.confirm(
      t("You have {n} unsaved room readings. Discard your changes?", { n: dirtyRooms.length }),
    )
  }

  function updateCell(room: string, key: keyof RowDraft, value: string) {
    setDrafts((prev) => ({
      ...prev,
      [room]: { ...(prev[room] ?? { water: "", electricity: "" }), [key]: value },
    }))
    setRowErrors((prev) => {
      if (!prev[room]) return prev
      const next = { ...prev }
      delete next[room]
      return next
    })
    setRowSaved((prev) => {
      if (!prev[room]) return prev
      const next = { ...prev }
      delete next[room]
      return next
    })
  }

  async function saveChanges() {
    if (!manage || !data || saving || loading) return
    if (dirtyRooms.length === 0) {
      setNotice(t("No changes to save."))
      return
    }

    const clientErrors: Record<string, string> = {}
    const entries: Array<{
      room: string
      water: string
      electricity: string
      kind?: string | null
      idempotency_key: string
    }> = []

    for (const room of dirtyRooms) {
      const curr = drafts[room.room] ?? { water: "", electricity: "" }
      const w = curr.water.trim()
      const e = curr.electricity.trim()
      if (isBlank(w) && isBlank(e)) continue
      if (isBlank(w) || isBlank(e)) {
        clientErrors[room.room] = t("Enter both water and electricity meter readings.")
        continue
      }
      if (!isValidMeterNumber(w) || !isValidMeterNumber(e)) {
        clientErrors[room.room] = t("Meter reading must be a non-negative number with at most three decimals.")
        continue
      }
      const sig = JSON.stringify({ room: room.room, readingDate, w, e })
      if (attempts.current[room.room]?.sig !== sig) {
        attempts.current[room.room] = { sig, key: crypto.randomUUID() }
      }
      entries.push({
        room: room.room,
        water: w,
        electricity: e,
        kind: room.kind,
        idempotency_key: attempts.current[room.room].key,
      })
    }

    if (entries.length === 0) {
      setRowErrors(clientErrors)
      setError(t("Fix the highlighted rows before saving."))
      return
    }

    setSaving(true)
    setError("")
    setNotice("")
    try {
      const res = await call<BuildingMetersSaveResponse>("kamra.apartment_meters.record_building_readings", {
        property,
        reading_date: readingDate,
        entries,
      })
      if (!mounted.current) return
      const nextErrors: Record<string, string> = { ...clientErrors }
      const nextSaved: Record<string, boolean> = {}
      const nextInitial: Record<string, RowDraft> = { ...initialDrafts }
      const nextDrafts: Record<string, RowDraft> = { ...drafts }

      const savedByRoom = new Map<string, { water: string; electricity: string; reading_name: string }>()

      for (const item of res.results) {
        if (!item.room) continue
        if (item.status === "saved") {
          const savedRow: RowDraft = {
            water: item.water ?? nextDrafts[item.room]?.water ?? "",
            electricity: item.electricity ?? nextDrafts[item.room]?.electricity ?? "",
          }
          nextInitial[item.room] = savedRow
          nextDrafts[item.room] = { ...savedRow }
          nextSaved[item.room] = true
          savedByRoom.set(item.room, {
            water: savedRow.water,
            electricity: savedRow.electricity,
            reading_name: item.reading_name || "saved",
          })
          delete nextErrors[item.room]
          delete attempts.current[item.room]
        } else if (item.status === "error") {
          nextErrors[item.room] = item.error || t("Could not save meter reading.")
        }
      }

      if (savedByRoom.size > 0) {
        setData((prev) =>
          prev
            ? {
                ...prev,
                rooms: prev.rooms.map((room) => {
                  const saved = savedByRoom.get(room.room)
                  return saved
                    ? { ...room, water: saved.water, electricity: saved.electricity, reading_name: saved.reading_name }
                    : room
                }),
              }
            : prev,
        )
      }
      setInitialDrafts(nextInitial)
      setDrafts(nextDrafts)
      setRowErrors(nextErrors)
      setRowSaved(nextSaved)

      const totalErrors = Object.keys(nextErrors).length
      if (totalErrors > 0) {
        setError(t("Saved {saved} rooms; {errors} rooms need attention.", { saved: res.saved_count, errors: totalErrors }))
      } else {
        setNotice(t("Saved meter readings for {saved} rooms.", { saved: res.saved_count }))
      }
    } catch (e) {
      if (mounted.current) setError(serverError(e))
    } finally {
      if (mounted.current) setSaving(false)
    }
  }

  if (!canRead) {
    return (
      <div className="mx-auto max-w-5xl p-4 sm:p-6">
        <p role="alert" className="text-sm text-zinc-600">
          {t("You do not have permission to view utility meter readings.")}
        </p>
      </div>
    )
  }

  const rooms = data?.rooms ?? []

  return (
    <div className="mx-auto max-w-5xl space-y-5 p-4 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold text-zinc-900">
            <Gauge className="h-6 w-6 text-zinc-600" />
            {t("Utility meters")}
          </h1>
          <p className="mt-1 text-sm text-zinc-500">
            {t("Record room-by-room water and electricity meter readings for a building on one screen.")}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" disabled={loading || saving} onClick={() => { if (confirmDiscard()) void load() }}>
            <RefreshCw className={`mr-1.5 h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            {t("Refresh")}
          </Button>
          {manage && (
            <Button disabled={loading || saving || dirtyRooms.length === 0} onClick={() => void saveChanges()}>
              <Save className="mr-1.5 h-4 w-4" />
              {saving ? t("Saving…") : t("Save changes ({n})", { n: dirtyRooms.length })}
            </Button>
          )}
        </div>
      </div>

      <section className={panel}>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="space-y-1 text-sm">
            <span className="font-medium text-zinc-700">{t("Building")}</span>
            <select
              aria-label={t("Building")}
              className={field}
              value={property}
              disabled={loading || saving}
              onChange={(e) => {
                if (confirmDiscard()) setProperty(e.target.value)
              }}
            >
              {properties.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.property_name || p.name}
                </option>
              ))}
              {!properties.some((p) => p.name === property) && property && (
                <option value={property}>{property}</option>
              )}
            </select>
          </label>
          <label className="space-y-1 text-sm">
            <span className="font-medium text-zinc-700">{t("Reading date")}</span>
            <input
              type="date"
              aria-label={t("Reading date")}
              className={field}
              max={today()}
              value={readingDate}
              disabled={loading || saving}
              onChange={(e) => {
                if (confirmDiscard()) setReadingDate(e.target.value)
              }}
            />
          </label>
        </div>
      </section>

      {error && (
        <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">
          {notice}
        </p>
      )}

      <section className={`${panel} overflow-hidden p-0 sm:p-0`}>
        <div className="flex items-center justify-between border-b border-zinc-200 px-4 py-3 text-xs text-zinc-500">
          <span>{t("{n} rooms", { n: rooms.length })}</span>
          <span>{t("Blank cells are skipped. Enter 0 explicitly for zero readings.")}</span>
        </div>

        {loading && rooms.length === 0 ? (
          <p role="status" className="p-6 text-center text-sm text-zinc-500">
            {t("Loading rooms…")}
          </p>
        ) : rooms.length === 0 ? (
          <p className="p-6 text-center text-sm text-zinc-500">
            {t("No rooms found for this building.")}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-zinc-50 text-xs uppercase text-zinc-500">
                <tr>
                  <th className="px-4 py-3 font-medium">{t("Room number")}</th>
                  <th className="px-4 py-3 font-medium">{t("Water meter")}</th>
                  <th className="px-4 py-3 font-medium">{t("Electricity meter")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {rooms.map((room) => {
                  const curr = drafts[room.room] ?? { water: "", electricity: "" }
                  const rowError = rowErrors[room.room]
                  const isSaved = rowSaved[room.room]
                  const vacant = !room.lease
                  const recorded = !!room.reading_name
                  const disabled = !manage || saving || loading || vacant || recorded
                  return (
                    <tr
                      key={room.room}
                      className={
                        rowError
                          ? "bg-rose-50/40"
                          : isSaved
                            ? "bg-emerald-50/30"
                            : vacant
                              ? "bg-zinc-50/60 text-zinc-400"
                              : ""
                      }
                    >
                      <td className="whitespace-nowrap px-4 py-2.5 align-top font-medium text-zinc-900">
                        <div className="flex items-center gap-2">
                          <span>{room.room_number}</span>
                          {vacant && (
                            <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[11px] font-normal text-zinc-500">
                              {t("Vacant")}
                            </span>
                          )}
                          {recorded && (
                            <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[11px] font-normal text-emerald-800">
                              {t("Recorded")}
                            </span>
                          )}
                        </div>
                        {room.previous_date && (
                          <div className="mt-0.5 text-xs font-normal text-zinc-400">
                            {t("Prev")} {room.previous_date}: {room.previous_water ?? "—"} / {room.previous_electricity ?? "—"}
                          </div>
                        )}
                        {rowError && (
                          <p role="alert" className="mt-1 whitespace-normal text-xs font-normal text-rose-700">
                            {rowError}
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-2 align-top">
                        <input
                          type="text"
                          inputMode="decimal"
                          aria-label={`${t("Water meter")} ${room.room_number}`}
                          className={field}
                          placeholder="—"
                          value={curr.water}
                          disabled={disabled}
                          onChange={(e) => updateCell(room.room, "water", e.target.value)}
                        />
                      </td>
                      <td className="px-4 py-2 align-top">
                        <input
                          type="text"
                          inputMode="decimal"
                          aria-label={`${t("Electricity meter")} ${room.room_number}`}
                          className={field}
                          placeholder="—"
                          value={curr.electricity}
                          disabled={disabled}
                          onChange={(e) => updateCell(room.room, "electricity", e.target.value)}
                        />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
