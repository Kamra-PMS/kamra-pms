/*  Forecast: occupancy and room revenue for the next nights
    (kamra.forecast.occupancy_forecast). Without an OpenRouter key the server sends a
    baseline from the property's own history and this screen nudges towards the AI
    forecast; with a key a Mistral model makes it. The server checks every figure. */

import { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { call, getCurrentProperty } from "../lib/api"
import { serverError } from "../lib/resource"
import { cur, moneyLocale, useLocale } from "../lib/money"
import { useT } from "../lib/i18n"

interface Night {
  date: string
  booked: number
  on_books_pct: number
  occupancy_pct: number
  occupancy_low: number
  occupancy_high: number
  room_revenue: number
}

interface Result {
  source: "model" | "baseline"
  reason?: "no_key" | "model_failed"
  model?: string
  total_rooms?: number
  history_nights?: number
  generated?: string
  summary?: string
  days?: Night[]
}

const money = (n: number) => cur() + Number(n ?? 0).toLocaleString(moneyLocale(), { maximumFractionDigits: 0 })

export default function Forecast() {
  const { t } = useT()
  useLocale()
  const [days, setDays] = useState(30)
  const [data, setData] = useState<Result | null>(null)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)

  const load = useCallback((refresh = 0) => {
    setBusy(true); setError("")
    call<Result>("kamra.forecast.occupancy_forecast", { property: getCurrentProperty(), days, refresh })
      .then(setData, (e) => setError(serverError(e)))
      .finally(() => setBusy(false))
  }, [days])
  useEffect(() => { load() }, [load])

  const nights = data?.days ?? []
  const totalRev = nights.reduce((s, n) => s + n.room_revenue, 0)
  const avgOcc = nights.length ? nights.reduce((s, n) => s + n.occupancy_pct, 0) / nights.length : 0

  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-semibold text-zinc-900">{t("Forecast")}</h1>
        <div className="flex items-center gap-2">
          <select className="rounded border border-zinc-300 px-2 py-1 text-sm" value={days}
            onChange={(e) => setDays(Number(e.target.value))} aria-label={t("Nights ahead")}>
            {[14, 30, 60, 90].map((n) => <option key={n} value={n}>{t("Next {n} nights", { n })}</option>)}
          </select>
          <button type="button" className="rounded border border-zinc-300 px-3 py-1 text-sm" disabled={busy}
            onClick={() => load(1)}>{busy ? t("Forecasting…") : t("Refresh")}</button>
        </div>
      </div>

      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}

      {data?.reason === "no_key" && (
        <p className="rounded bg-amber-50 p-3 text-sm text-amber-900">
          {t("This is a baseline from your own history. The AI time-series forecast is also available: turn it on with Kamra Cloud, or add an OpenRouter key under")}{" "}
          <Link className="underline" to="/settings/ai">{t("Settings → AI assistant")}</Link>
          {" "}{t("with OpenRouter as the provider.")}
        </p>
      )}
      {data?.reason === "model_failed" && (
        <p className="rounded bg-amber-50 p-3 text-sm text-amber-900">
          {t("The AI forecast could not be reached, so this is a baseline from your own history. Try Refresh later.")}
        </p>
      )}

      {nights.length > 0 && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <Stat label={t("Average occupancy")} value={`${avgOcc.toFixed(1)}%`} />
            <Stat label={t("Room revenue")} value={money(totalRev)} />
            <Stat label={t("Nights of history used")} value={String(data?.history_nights ?? 0)} />
          </div>
          {data?.summary && <p className="text-sm text-zinc-700">{data.summary}</p>}
          <table className="w-full text-sm">
            <thead><tr className="text-left text-zinc-500">
              <th className="py-1">{t("Night")}</th>
              <th>{t("Booked")}</th>
              <th>{t("Forecast occupancy")}</th>
              <th className="text-right">{t("Room revenue")}</th>
            </tr></thead>
            <tbody>
              {nights.map((n) => (
                <tr key={n.date} className="border-t border-zinc-100">
                  <td className="py-1">{new Date(n.date + "T00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}</td>
                  <td>{n.booked} ({n.on_books_pct}%)</td>
                  <td>
                    <div className="flex items-center gap-2">
                      <div className="relative h-2 w-32 rounded bg-zinc-100" aria-hidden>
                        <div className="absolute h-2 rounded bg-zinc-300" style={{ left: `${n.occupancy_low}%`, width: `${n.occupancy_high - n.occupancy_low}%` }} />
                        <div className="absolute h-2 rounded bg-emerald-600" style={{ width: `${n.on_books_pct}%` }} />
                        <div className="absolute h-2 w-0.5 bg-zinc-900" style={{ left: `${n.occupancy_pct}%` }} />
                      </div>
                      <span>{n.occupancy_pct}%</span>
                      <span className="text-xs text-zinc-500">{n.occupancy_low}–{n.occupancy_high}%</span>
                    </div>
                  </td>
                  <td className="text-right">{money(n.room_revenue)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-xs text-zinc-500">
            {data?.source === "model"
              ? t("Green is already booked; the grey band is the likely range. An AI estimate from your own history ({model}), not a promise. Only daily totals are sent, never guest details.", { model: data?.model ?? "" })
              : t("Green is already booked; the grey band is the likely range. A baseline from the same weekday in recent weeks and the same night last year, not a promise.")}
          </p>
        </>
      )}
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded border border-zinc-200 p-3">
      <div className="text-xs text-zinc-500">{label}</div>
      <div className="text-lg font-semibold text-zinc-900">{value}</div>
    </div>
  )
}
