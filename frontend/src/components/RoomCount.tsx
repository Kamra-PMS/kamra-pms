import { useEffect, useState } from "react"
import { Check } from "lucide-react"

import { CountInput } from "./CountInput"
import { useT } from "../lib/i18n"
import { serverError } from "../lib/api"
import { cn } from "../lib/utils"
import { groupItems, recordRoomCount, roomAssetList, type RoomList } from "../lib/roomAssets"

/** Housekeeping checks a room once its guest has checked in: the list is
 * what the admin set up for this room. Tick an item when all of it is there,
 * or set how many are there - fewer than the room holds shows red as
 * missing. Nothing here changes the admin's list.
 * Used by the phone app and the desk. */
export function RoomCount({
  room,
  task,
  big = false,
  onDone,
  onCancel,
}: {
  room: string
  task?: string
  /** the phone: bigger rows and buttons */
  big?: boolean
  onDone: (missing: string[]) => void
  onCancel: () => void
}) {
  const { t, tn } = useT()
  const [list, setList] = useState<RoomList | null>(null)
  // item -> how many are there; an item not in here is not checked yet
  const [found, setFound] = useState<Record<string, number>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    roomAssetList(room)
      .then(setList)
      .catch((e) => setError(serverError(e)))
  }, [room])

  if (error && !list) return <p role="alert" className="rounded-xl bg-rose-50 px-3 py-2.5 text-sm text-rose-800">{error}</p>
  if (!list) return <p className="py-6 text-center text-zinc-400">{t("Loading…")}</p>

  const held = list.items.filter((i) => i.expected > 0)
  if (!held.length)
    return (
      <div className="space-y-3">
        <p className="rounded-xl bg-zinc-50 px-3 py-3 text-sm text-zinc-600">
          {list.on_sheet
            ? t("No items are listed for room {num} yet. An admin adds them on the Room Assets screen.", { num: list.room_number })
            : t("Room {num} is not on the Room Assets sheet. An admin adds it there.", { num: list.room_number })}
        </p>
        <button className="w-full rounded-xl border border-zinc-300 py-2.5 font-semibold text-zinc-600" onClick={onCancel}>
          {t("Close")}
        </button>
      </div>
    )

  // no guest has checked in: the admin's list, to look at only
  if (!list.stay)
    return (
      <div className="space-y-3">
        <p className="rounded-xl bg-zinc-50 px-3 py-2.5 text-sm text-zinc-600">
          {t("No guest has checked in to room {num}. You can see its items here; you tick them once a guest has checked in.", { num: list.room_number })}
        </p>
        {groupItems(held).map((g) => (
          <section key={g.group || "-"}>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-zinc-500">
              {g.group || t("Other items")}
            </h3>
            <ul className="divide-y divide-zinc-100 rounded-xl border border-zinc-200 bg-white">
              {g.items.map((i) => (
                <li key={i.name} className={cn("flex items-center justify-between px-3", big ? "py-2.5" : "py-1.5")}>
                  <span className={cn("font-medium", big ? "text-base" : "text-sm")}>{i.item_name}</span>
                  <span className="tabular-nums text-zinc-600">{i.expected}</span>
                </li>
              ))}
            </ul>
          </section>
        ))}
        <button className={cn("w-full rounded-xl border border-zinc-300 font-semibold text-zinc-600", big ? "py-3" : "py-2")} onClick={onCancel}>
          {t("Close")}
        </button>
      </div>
    )

  const unchecked = held.filter((i) => !(i.name in found)).length
  const missing = held.filter((i) => i.name in found && found[i.name] < i.expected)

  function toggle(item: string, expected: number) {
    setFound((s) => {
      const next = { ...s }
      if (next[item] === expected) delete next[item]
      else next[item] = expected
      return next
    })
  }

  async function save() {
    setBusy(true)
    setError(null)
    try {
      const out = await recordRoomCount(room, found, task)
      onDone(out.missing)
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex items-start gap-2">
        <p className="flex-1 text-sm text-zinc-500">
          {t("Tick each item when all of it is there. If some are missing, set how many are there.")}
        </p>
        <button
          className="shrink-0 rounded-lg border border-zinc-300 px-2.5 py-1 text-sm font-medium text-zinc-700"
          onClick={() => setFound((s) => ({ ...Object.fromEntries(held.map((i) => [i.name, i.expected])), ...s }))}
        >
          {t("Tick all")}
        </button>
      </div>
      {groupItems(held).map((g) => (
        <section key={g.group || "-"}>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-zinc-500">
            {g.group || t("Other items")}
          </h3>
          <ul className="divide-y divide-zinc-100 rounded-xl border border-zinc-200 bg-white">
            {g.items.map((i) => {
              const checked = i.name in found
              const have = found[i.name] ?? i.expected
              const all = checked && have >= i.expected
              const short = checked && have < i.expected
              return (
                <li key={i.name} className={cn("flex items-center gap-2 px-3", big ? "py-2.5" : "py-1.5", short && "bg-rose-50")}>
                  <button
                    role="checkbox"
                    aria-checked={all}
                    aria-label={i.item_name}
                    onClick={() => toggle(i.name, i.expected)}
                    className={cn(
                      "flex shrink-0 items-center justify-center rounded-md border-2",
                      big ? "h-8 w-8" : "h-6 w-6",
                      all ? "border-emerald-600 bg-emerald-600 text-white"
                        : short ? "border-rose-400 bg-white"
                        : "border-zinc-300 bg-white",
                    )}
                  >
                    {all && <Check className={big ? "h-5 w-5" : "h-4 w-4"} />}
                  </button>
                  <button className="min-w-0 flex-1 text-left" onClick={() => toggle(i.name, i.expected)}>
                    <p className={cn("truncate font-medium", big ? "text-base" : "text-sm", short && "text-rose-700")}>
                      {i.item_name}
                    </p>
                    <p className={cn("text-xs", short ? "text-rose-600" : all ? "text-emerald-700" : "text-zinc-400")}>
                      {short
                        ? t("should be {n} - {m} missing", { n: i.expected, m: i.expected - have })
                        : t("should be {n}", { n: i.expected })}
                    </p>
                  </button>
                  <CountInput
                    value={have}
                    min={0}
                    max={i.expected}
                    onChange={(n) => setFound((s) => ({ ...s, [i.name]: n }))}
                    aria-label={t("How many are there now?")}
                    className={cn("shrink-0", big ? "!w-36" : "!w-32")}
                    inputClassName={cn(
                      "rounded-lg border px-2 tabular-nums",
                      big ? "py-2 text-lg" : "py-1",
                      short ? "border-rose-400 text-rose-700" : checked ? "border-emerald-400" : "border-zinc-300 text-zinc-400",
                    )}
                  />
                </li>
              )
            })}
          </ul>
        </section>
      ))}
      {missing.length > 0 && (
        <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm font-medium text-rose-800">
          {tn(missing.length, "{n} item is missing. The front desk will see it at checkout.",
            "{n} items are missing. The front desk will see them at checkout.")}
        </p>
      )}
      {unchecked > 0 && (
        <p className="text-sm text-zinc-500">
          {tn(unchecked, "{n} item not checked yet", "{n} items not checked yet")}
        </p>
      )}
      {error && <p role="alert" className="rounded-xl bg-rose-50 px-3 py-2.5 text-sm text-rose-800">{error}</p>}
      <div className="flex gap-2">
        <button
          className={cn("flex-1 rounded-xl border border-zinc-300 font-semibold text-zinc-600", big ? "py-3" : "py-2")}
          onClick={onCancel}
        >
          {t("Cancel")}
        </button>
        <button
          disabled={busy || unchecked > 0}
          className={cn("flex-1 rounded-xl bg-brand-600 font-semibold text-white disabled:opacity-50", big ? "py-3" : "py-2")}
          onClick={save}
        >
          {t("Save")}
        </button>
      </div>
    </div>
  )
}
