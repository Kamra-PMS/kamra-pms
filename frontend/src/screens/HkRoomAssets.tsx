/*  Room Assets for housekeeping: every room on the admin's sheet. A room
    with a guest checked in (or who left in the last day) opens the tick list
    - tick what is there, mark what is missing, and the desk sees it at
    checkout. Any other room opens its list to look at only. Nobody here
    changes the list itself; that is the admin's Room Assets page. */

import { useCallback, useEffect, useState } from "react"
import { Check, RefreshCw } from "lucide-react"

import { getCurrentProperty, serverError } from "../lib/api"
import { useT, t as translate } from "../lib/i18n"
import { cn } from "../lib/utils"
import { assetSheet, type AssetSheet } from "../lib/roomAssets"
import { Button } from "../components/ui/button"
import { Sheet } from "../components/ui/sheet"
import { RoomCount } from "../components/RoomCount"

export default function HkRoomAssets() {
  const { t, tn } = useT()
  const [data, setData] = useState<AssetSheet | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [open, setOpen] = useState<{ room: string; number: string; check: boolean } | null>(null)

  const load = useCallback(() => {
    assetSheet(getCurrentProperty())
      .then((d) => {
        setData(d)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [])

  useEffect(load, [load])

  if (!data)
    return error ? (
      <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-700">{error}</div>
    ) : (
      <p className="py-10 text-center text-zinc-400">{t("Loading…")}</p>
    )

  const itemCount = (room: string) =>
    Object.values(data.quantities[room] ?? {}).filter((n) => n > 0).length

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">{t("Room Assets")}</h1>
          <p className="text-sm text-zinc-500">
            {t("Tap a room to see its items. Once a guest has checked in, you tick what is there and mark what is missing.")}
          </p>
        </div>
        <Button variant="outline" onClick={load}>
          <RefreshCw className="size-4" aria-hidden />
          {t("Refresh")}
        </Button>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-700">{error}</div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-800">{notice}</div>
      )}

      {!data.rooms.length ? (
        <div className="rounded-xl border border-dashed border-zinc-300 p-8 text-center text-sm text-zinc-500">
          {t("No room items are listed yet. An admin adds them on the Room Assets page in Admin.")}
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-6">
          {data.rooms.map((r) => {
            const stay = data.stays[r.name]
            const short = Object.keys(data.last_count[r.name]?.short ?? {}).length > 0
            return (
              <button
                key={r.name}
                onClick={() => setOpen({ room: r.name, number: r.room_number, check: !!stay })}
                className={cn(
                  "rounded-xl border bg-white p-3 text-left hover:bg-zinc-50",
                  !stay ? "border-zinc-200"
                    : stay.counted ? "border-emerald-300"
                    : "border-violet-300 ring-1 ring-violet-200",
                )}
              >
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-lg font-semibold tabular-nums">{r.room_number}</span>
                  <span className="text-xs text-zinc-400">{tn(itemCount(r.name), "{n} item", "{n} items")}</span>
                </div>
                {stay && stay.guest_name && <p className="truncate text-xs text-zinc-500">{stay.guest_name}</p>}
                <p
                  className={cn(
                    "mt-1 text-xs font-medium",
                    !stay ? "text-zinc-400"
                      : stay.counted ? (short ? "text-rose-700" : "text-emerald-700")
                      : "text-violet-700",
                  )}
                >
                  {!stay ? (
                    t("No guest - view only")
                  ) : stay.counted ? (
                    <span className="inline-flex items-center gap-1">
                      <Check className="size-3" aria-hidden />
                      {short ? t("checked - items missing") : t("checked")}
                    </span>
                  ) : stay.left ? (
                    t("left - check now")
                  ) : (
                    t("guest in - tick items")
                  )}
                </p>
              </button>
            )
          })}
        </div>
      )}

      {open && (
        <Sheet
          title={open.check
            ? translate("Check room {num}", { num: open.number })
            : translate("Room {num} items", { num: open.number })}
          onClose={() => setOpen(null)}
        >
          <RoomCount
            room={open.room}
            onCancel={() => setOpen(null)}
            onDone={(missing) => {
              setOpen(null)
              setNotice(
                missing.length
                  ? t("Room {num}: missing {items}.", { num: open.number, items: missing.join(", ") })
                  : t("Room {num}: all items there.", { num: open.number }),
              )
              load()
            }}
          />
        </Sheet>
      )}
    </div>
  )
}
