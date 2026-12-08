/*  All properties (#713): today's arrivals, departures and in-house guests,
    and a searchable reservation list, across every property the signed-in
    admin may access, optionally for one unit owner. Read only: a row opens
    the booking at its own property. */

import { useEffect, useState } from "react"
import { call, setCurrentProperty } from "../lib/api"
import { toFullPath } from "../lib/routing"
import { serverError } from "../lib/resource"
import { useT, uiDateLocale } from "../lib/i18n"
import { cn } from "../lib/utils"

interface Row {
  name: string
  property: string
  property_name: string
  guest_name: string | null
  room_number: string | null
  status: string
  check_in_date: string
  check_out_date: string
}
interface Board {
  arrivals: Row[]
  departures: Row[]
  in_house: Row[]
}

const inputCls = "rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm"

const short = (d: string) =>
  new Date(d + "T00:00:00").toLocaleDateString(uiDateLocale(undefined), {
    day: "numeric",
    month: "short",
  })

function open(row: Row) {
  setCurrentProperty(row.property)
  window.location.assign(toFullPath(`/reservations?open=${encodeURIComponent(row.name)}`))
}

function Rows({ rows }: { rows: Row[] }) {
  const { t } = useT()
  if (!rows.length) return <p className="px-3 py-3 text-sm text-zinc-500">{t("Nothing to show.")}</p>
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-xs text-zinc-500">
          <tr>
            {[t("Property"), t("Guest"), t("Room"), t("Dates"), t("Status")].map((h) => (
              <th key={h} className="px-3 py-2 text-start font-medium">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name} className="border-t border-zinc-100">
              <td className="px-3 py-2">{r.property_name}</td>
              <td className="px-3 py-2">
                <button type="button" className="text-start font-medium text-brand-700 hover:underline"
                  onClick={() => open(r)}>
                  {r.guest_name || r.name}
                </button>
              </td>
              <td className="px-3 py-2">{r.room_number || "-"}</td>
              <td className="whitespace-nowrap px-3 py-2">{short(r.check_in_date)} - {short(r.check_out_date)}</td>
              <td className="whitespace-nowrap px-3 py-2">{t(r.status)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function AllProperties() {
  const { t } = useT()
  const [tab, setTab] = useState<"today" | "reservations">("today")
  const [owners, setOwners] = useState<string[]>([])
  const [owner, setOwner] = useState("")
  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("")
  const [board, setBoard] = useState<Board | null>(null)
  const [list, setList] = useState<Row[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    call<string[]>("kamra.portfolio.owners").then(setOwners).catch((e) => setError(serverError(e)))
  }, [])

  useEffect(() => {
    // a late answer for an earlier filter must not overwrite the current one
    let live = true
    setError(null)
    setBoard(null)
    setList(null)
    const fail = (e: unknown) => live && setError(serverError(e))
    const timer = setTimeout(() => {
      if (tab === "today") {
        call<Board>("kamra.portfolio.today", { owner })
          .then((b) => live && setBoard(b))
          .catch(fail)
      } else {
        call<Row[]>("kamra.portfolio.reservations", { owner, query, status })
          .then((r) => live && setList(r))
          .catch(fail)
      }
    }, 250)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [tab, owner, query, status])

  const sections: [string, Row[]][] = board
    ? [[t("Arrivals"), board.arrivals], [t("In house"), board.in_house], [t("Departures"), board.departures]]
    : []

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-zinc-900">{t("All properties")}</h1>
        <p className="text-xs text-zinc-500">{t("Every property you have access to, in one list.")}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {(["today", "reservations"] as const).map((id) => (
          <button key={id} type="button" aria-pressed={tab === id} onClick={() => setTab(id)}
            className={cn(inputCls, tab === id && "border-brand-600 font-semibold text-brand-700")}>
            {id === "today" ? t("Today") : t("Reservations")}
          </button>
        ))}
        <select aria-label={t("Owner")} className={inputCls} value={owner}
          onChange={(e) => setOwner(e.target.value)}>
          <option value="">{t("All owners")}</option>
          {owners.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
        {tab === "reservations" && (
          <>
            <input type="search" className={inputCls} value={query} aria-label={t("Search")}
              placeholder={t("Guest, room or reference")} onChange={(e) => setQuery(e.target.value)} />
            <select aria-label={t("Status")} className={inputCls} value={status}
              onChange={(e) => setStatus(e.target.value)}>
              <option value="">{t("All statuses")}</option>
              {["Confirmed", "Checked In", "Checked Out", "Cancelled", "No Show"].map((s) => (
                <option key={s} value={s}>{t(s)}</option>
              ))}
            </select>
          </>
        )}
      </div>
      {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
      {!error && (tab === "today" ? !board : !list) && <p className="text-sm text-zinc-500">{t("Loading…")}</p>}
      {tab === "today" && sections.map(([title, rows]) => (
        <section key={title} className="rounded-lg border border-zinc-200 bg-white">
          <h2 className="px-3 pt-3 text-sm font-semibold text-zinc-900">{title} ({rows.length})</h2>
          <Rows rows={rows} />
        </section>
      ))}
      {tab === "reservations" && list && (
        <section className="rounded-lg border border-zinc-200 bg-white">
          <Rows rows={list} />
          {list.length >= 200 && (
            <p className="px-3 py-2 text-xs text-zinc-500">{t("Showing the first 200. Search to narrow the list.")}</p>
          )}
        </section>
      )}
    </div>
  )
}
