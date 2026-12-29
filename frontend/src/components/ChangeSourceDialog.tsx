/*  The booking was keyed in under the wrong site, or as direct when it came
    through one (change_booking_source). Used from the reservation page, before
    check-in. Only where it came from changes: the price, the bill and who pays
    stay, so a booking billed to a company gets a reminder to check that. */

import { useEffect, useState } from "react"
import { CheckCircle2, X } from "lucide-react"
import { call } from "../lib/api"
import { serverError } from "../lib/resource"
import { useT } from "../lib/i18n"
import { Button } from "./ui/button"

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

type Result = { channel: string | null; company: string | null; other_rooms: number }

export default function ChangeSourceDialog(props: {
  reservation: string
  property: string
  /** what the booking says now */
  source?: string | null
  directSource?: string | null
  channel?: string | null
  otaRef?: string | null
  onClose: () => void
  onDone: () => void
}) {
  const { t, tn } = useT()
  // an assistant's own booking carries a channel too ("Chat"): not a booking site
  const current = props.source === "OTA" ? (props.channel ?? "") : (props.directSource ?? "")
  const [sites, setSites] = useState<string[]>([])
  const [directs, setDirects] = useState<string[]>([])
  const [via, setVia] = useState(current)
  const [ref, setRef] = useState(props.otaRef ?? "")
  const [reason, setReason] = useState("")
  const [done, setDone] = useState<Result | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    call<{ direct_sources?: string[]; ota_channels?: string[] }>("kamra.api.booking_options", { property: props.property })
      .then((o) => {
        if (!live) return
        setDirects(o.direct_sources ?? [])
        setSites(o.ota_channels ?? [])
      })
      .catch((e) => live && setError(serverError(e)))
    return () => {
      live = false
    }
  }, [props.property])

  // a source hidden since stays selectable on the booking that has it
  const keep = (list: string[], own: boolean) => (own && current && !list.includes(current) ? [...list, current] : list)
  const directList = keep(directs, props.source !== "OTA")
  const siteList = keep(sites, props.source === "OTA")
  const isSite = siteList.includes(via)
  const ready = via !== current || (isSite && ref.trim() !== (props.otaRef ?? ""))

  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      setDone(await call<Result>("kamra.api.change_booking_source", {
        reservation: props.reservation,
        booked_via: via,
        ota_ref: isSite ? ref.trim() : "",
        reason: reason.trim(),
      }))
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  const close = done ? props.onDone : props.onClose

  return (
    <div className="fixed inset-0 z-[60] flex items-end justify-center sm:items-center" role="dialog" aria-modal="true" aria-label={t("Change source")}>
      <div className="absolute inset-0 bg-black/40" onClick={close} aria-hidden />
      <div className="relative w-full max-w-md rounded-t-2xl bg-white shadow-2xl sm:rounded-2xl">
        <header className="flex items-start justify-between gap-3 border-b border-zinc-200 px-5 py-4">
          <h2 className="text-lg font-semibold text-zinc-900">{t("Change source")}</h2>
          <Button variant="ghost" onClick={close} aria-label={t("Close")}>
            <X className="size-5" />
          </Button>
        </header>

        {done ? (
          <>
            <div className="space-y-2 px-5 py-4 text-sm">
              <p role="status" className="flex items-start gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-emerald-800">
                <CheckCircle2 className="mt-0.5 size-4 shrink-0" />
                {t("Booking source changed. The price and the bill are the same.")}
              </p>
              {done.company && (
                <p className="rounded-lg bg-amber-50 px-3 py-2 text-amber-800">
                  {t("This booking is billed to a company. Check who pays.")}
                </p>
              )}
              {done.other_rooms > 0 && (
                <p className="rounded-lg bg-amber-50 px-3 py-2 text-amber-800">
                  {tn(done.other_rooms,
                    "The other room in this group keeps its own source.",
                    "The other {n} rooms in this group keep their own source.")}
                </p>
              )}
            </div>
            <footer className="flex justify-end border-t border-zinc-100 px-5 py-3">
              <Button onClick={props.onDone}>{t("Done")}</Button>
            </footer>
          </>
        ) : (
          <>
            <div className="space-y-3 px-5 py-4 text-sm">
              <label className="block space-y-1">
                <span className="text-xs font-medium text-zinc-500">{t("Booked via")}</span>
                <select className={inputCls} value={via} onChange={(e) => setVia(e.target.value)}>
                  <option value="">{t("Direct")}</option>
                  {directList.map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                  {siteList.length > 0 && (
                    <optgroup label={t("Booking sites")}>
                      {siteList.map((c) => (
                        <option key={c} value={c}>{c}</option>
                      ))}
                    </optgroup>
                  )}
                </select>
              </label>
              {isSite && (
                <label className="block space-y-1">
                  <span className="text-xs font-medium text-zinc-500">{t("OTA booking ref")}</span>
                  <input className={inputCls} value={ref} onChange={(e) => setRef(e.target.value)} />
                </label>
              )}
              <label className="block space-y-1">
                <span className="text-xs font-medium text-zinc-500">{t("Reason")}</span>
                <input className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} />
              </label>
              <p className="text-xs text-zinc-500">{t("The price, the bill and who pays stay the same.")}</p>
              {error && <p role="alert" className="rounded-lg bg-rose-50 px-3 py-2 text-rose-700">{error}</p>}
            </div>
            <footer className="flex justify-end gap-2 border-t border-zinc-100 px-5 py-3">
              <Button variant="outline" disabled={busy} onClick={props.onClose}>
                {t("Cancel")}
              </Button>
              <Button disabled={busy || !ready} onClick={() => void submit()}>
                {busy ? t("Saving…") : t("Save")}
              </Button>
            </footer>
          </>
        )}
      </div>
    </div>
  )
}
