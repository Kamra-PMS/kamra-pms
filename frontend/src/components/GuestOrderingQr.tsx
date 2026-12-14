/*  Guest QR ordering for one outlet (Outlets drawer): turn it on or off and
    print the QR codes - one for the outlet, one per table. The codes are
    drawn on the server (kamra.guest_ordering.guest_ordering_sheet). */

import { useEffect, useState } from "react"
import { Printer } from "lucide-react"
import { call } from "../lib/api"
import { serverError, updateResource, type Row } from "../lib/resource"
import { t, useUILanguage } from "../lib/i18n"
import { Button } from "./ui/button"
import { Switch } from "./ui/switch"

interface Sheet {
  enabled: boolean
  room_needs_stay_link?: number
  outlet_name?: string
  url?: string
  qr?: string
  tables: { table: string; url: string; qr: string }[]
}

export default function GuestOrderingQr({ row }: { row: Row }) {
  useUILanguage()
  const outlet = String(row.name)
  const [sheet, setSheet] = useState<Sheet | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    call<Sheet>("kamra.guest_ordering.guest_ordering_sheet", { outlet })
      .then(setSheet).catch((e) => setError(serverError(e)))
  }, [outlet])

  async function toggle() {
    if (sheet?.enabled && !window.confirm(t("Turn off QR ordering? The QR codes printed for this outlet stop working.")))
      return
    try {
      setSheet(await call<Sheet>("kamra.guest_ordering.set_guest_ordering", { outlet, enable: sheet?.enabled ? 0 : 1 }))
    } catch (e) {
      setError(serverError(e))
    }
  }

  async function toggleStayLink() {
    if (!sheet) return
    const next = sheet.room_needs_stay_link ? 0 : 1
    try {
      await updateResource("POS Outlet", outlet, { qr_room_needs_stay_link: next })
      setSheet({ ...sheet, room_needs_stay_link: next })
    } catch (e) {
      setError(serverError(e))
    }
  }

  function print() {
    if (!sheet?.enabled) return
    const codes = [{ label: t("Menu"), qr: sheet.qr ?? "" },
      ...sheet.tables.map((x) => ({ label: t("Table {table}", { table: x.table }), qr: x.qr }))]
    const w = window.open("", "_blank")
    if (!w) return
    const esc = (s: string) => s.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`)
    w.document.write(`<!doctype html><title>${esc(sheet.outlet_name ?? "")}</title>
      <style>body{font-family:sans-serif;display:flex;flex-wrap:wrap;gap:24px}
      figure{width:200px;text-align:center;break-inside:avoid;margin:0}img{width:200px}</style>
      ${codes.map((c) => `<figure><img src="${c.qr}" alt=""><figcaption><b>${esc(sheet.outlet_name ?? "")}</b><br>${esc(c.label)}<br>${esc(t("Scan to order"))}</figcaption></figure>`).join("")}`)
    w.document.close()
    w.onload = () => w.print()
  }

  return (
    <div className="space-y-2 border-t border-zinc-200 pt-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="text-sm font-medium text-zinc-800">{t("Guest QR ordering")}</div>
          <p className="mt-0.5 max-w-2xl text-xs leading-relaxed text-zinc-500">
            {t("Guests scan a QR code, see this outlet's menu and send an order. It waits in the POS until staff accept it, then goes to the kitchen like any KOT. Room orders need a checked-in guest's room number and last name. Guests do not pay on the page.")}
          </p>
        </div>
        {sheet && <Switch on={sheet.enabled} label={t("Guest QR ordering")} onToggle={toggle} />}
      </div>
      {sheet?.enabled && (
        <div className="flex flex-wrap items-center gap-3">
          {sheet.qr && <img src={sheet.qr} alt={t("QR code for this outlet's menu")} className="size-24" />}
          <div className="min-w-0 space-y-1 text-xs">
            <a href={sheet.url} target="_blank" rel="noreferrer" className="break-all text-brand-700 underline">{sheet.url}</a>
            <p className="text-zinc-500">{sheet.tables.length
              ? t("{n} table codes, from the outlet's table list.", { n: sheet.tables.length })
              : t("Add tables to the outlet to print a code per table.")}</p>
            <Button variant="outline" onClick={print}><Printer className="size-4" />{t("Print QR codes")}</Button>
          </div>
        </div>
      )}
      {sheet?.enabled && (
        <div className="flex items-start justify-between gap-4 pt-2">
          <div className="min-w-0">
            <label htmlFor="qr-room-stay-link" className="text-sm font-medium text-zinc-800">{t("Room charge needs the guest's stay link")}</label>
            <p className="mt-0.5 max-w-2xl text-xs leading-relaxed text-zinc-500">
              {t("Off: a guest can also order to their room with the room number and last name. The POS marks those orders as not verified, so staff call the room before charging them. On: room orders come only from the guest's stay link.")}
            </p>
          </div>
          <Switch id="qr-room-stay-link" on={!!sheet.room_needs_stay_link} onToggle={toggleStayLink} />
        </div>
      )}
      {error && <p className="text-xs text-rose-600">{error}</p>}
    </div>
  )
}
