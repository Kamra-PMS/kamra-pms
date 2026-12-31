/*  Night Audit: one card per property the user can reach, with the
    business date, the property's clock and what is still open, then the
    history of past audits (a date range, exportable) with their packs. */

import { useCallback, useEffect, useState } from "react"
import { CheckCircle2, Download, FileText, MoonStar, TriangleAlert } from "lucide-react"
import { Link, useNavigate } from "react-router-dom"
import { getCurrentProperty } from "../lib/api"
import {
  auditHistory,
  eodOverview,
  rebuildAuditPack,
  recoverStuckBusinessDate,
  type OverviewRow,
  type RunRow,
} from "../lib/eod"
import { serverError } from "../lib/resource"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card"
import { cur, fmtAmount } from "../lib/money"
import { useT, t as translate } from "../lib/i18n"
import { fmtDay } from "./AuditPack"
import { downloadCsv } from "../lib/csv"


const amount = (n: unknown) =>
  fmtAmount(n ?? 0)

function Count({ label, n, warn }: { label: string; n: number; warn?: boolean }) {
  const { t } = useT()
  return (
    <div className="flex flex-col justify-between rounded-lg border border-zinc-200 px-3 py-2">
      <div className="text-xs text-zinc-500">{t(label)}</div>
      <div className={`mt-0.5 text-lg font-semibold tabular-nums ${n && warn ? "text-rose-600" : "text-zinc-900"}`}>
        {n}
      </div>
    </div>
  )
}

export default function EndOfDay() {
  const { t } = useT()
  const navigate = useNavigate()
  const [rows, setRows] = useState<OverviewRow[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [histProp, setHistProp] = useState(getCurrentProperty())
  const [history, setHistory] = useState<RunRow[]>([])
  const [from, setFrom] = useState("")
  const [to, setTo] = useState("")
  const [busy, setBusy] = useState<string | null>(null)

  const loadOverview = useCallback(() => {
    eodOverview()
      .then((r) => {
        setRows(r)
        if (r.length && !r.some((x) => x.property === histProp)) setHistProp(r[0].property)
      })
      .catch((e) => setErr(serverError(e)))
  }, [histProp])

  useEffect(() => {
    loadOverview()
  }, [loadOverview])

  const limit = from || to ? 400 : 60
  const loadHistory = useCallback(() => {
    if (!histProp) return
    let stale = false
    auditHistory(histProp, limit, from, to)
      .then((r) => { if (!stale) setHistory(r) })
      .catch(() => { if (!stale) setHistory([]) })
    return () => { stale = true }
  }, [histProp, from, to, limit])
  useEffect(loadHistory, [loadHistory])

  async function recover(property: string) {
    setBusy(property)
    setErr(null)
    try {
      await recoverStuckBusinessDate(property)
      loadOverview()
    } catch (e) {
      setErr(serverError(e))
    } finally {
      setBusy(null)
    }
  }

  async function rebuild(audit: string) {
    setBusy(audit)
    setErr(null)
    try {
      await rebuildAuditPack(audit)
      loadHistory()
      loadOverview()
      navigate(`/end-of-day/pack/${encodeURIComponent(audit)}`)
    } catch (e) {
      setErr(serverError(e))
    } finally {
      setBusy(null)
    }
  }


  const exportHistory = () =>
    downloadCsv(
      `night-audits-${histProp}${from ? `-from-${from}` : ""}${to ? `-to-${to}` : ""}`,
      [t("Business date"), t("Status"), t("Trigger"), t("Room nights"), t("Posted {cur}", { cur: cur() }), t("No-shows"), t("Exceptions")],
      history.map((r) => [r.business_date, r.status, r.run_trigger || "Manual", r.room_charges_posted,
        r.amount_posted, r.no_shows_flagged, r.exceptions || 0]),
    )

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-zinc-900">{t("Night Audit")}</h1>
        <p className="text-sm text-zinc-500">
          {t("Close each property's business date. The automatic audit does the same at the time set in Settings, Front Desk.")}
        </p>
      </div>
      {err && <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{translate(err)}</p>}
      {!rows && !err && <p className="text-sm text-zinc-400">{t("Loading…")}</p>}
      <div className="grid gap-4 lg:grid-cols-2">
        {(rows ?? []).map((r) => (
          <Card key={r.property} className="flex flex-col">
            <CardHeader>
              <div className="min-w-0 flex-1">
                <CardTitle>{r.property_name}</CardTitle>
              </div>
              <span className="shrink-0">
              {r.stuck_date ? (
                <Badge tone="rose">
                  <TriangleAlert className="me-1 size-3" aria-hidden />
                  {t("Date stuck")}
                </Badge>
              ) : r.held ? (
                <Badge tone="amber">
                  <TriangleAlert className="me-1 size-3" aria-hidden />
                  {t("Audit held")}
                </Badge>
              ) : r.blockers ? (
                <Badge tone="rose">
                  <TriangleAlert className="me-1 size-3" aria-hidden />
                  {t("{n} blocker(s)", { n: r.blockers })}
                </Badge>
              ) : (
                <Badge tone="green">
                  <CheckCircle2 className="me-1 size-3" aria-hidden />
                  {t("Ready")}
                </Badge>
              )}
              </span>
              <div className="-mt-1 basis-full">
                <p className="text-xs text-zinc-500">
                  {t("Business date {bd} · property time {now}", {
                    bd: fmtDay(r.business_date),
                    now: r.property_now.slice(11, 16),
                  })}
                </p>
                <p className="text-xs text-zinc-500 first-letter:uppercase">
                  {r.next_auto_run
                    ? t("next automatic audit {at}", { at: `${fmtDay(r.next_auto_run.slice(0, 10))} ${r.next_auto_run.slice(11, 16)}` })
                    : t("automatic audit off")}
                </p>
              </div>
            </CardHeader>
            <CardContent className="flex flex-1 flex-col">
              {r.stuck_date && (
                <p className="mb-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                  {t("The night audit already closed {d}, but the business date did not move. Advance it without posting again.", {
                    d: fmtDay(r.stuck_date.business_date),
                  })}
                </p>
              )}
              {r.held && !r.stuck_date && (
                <p className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                  {t("The scheduled audit held the date. Clear the blockers, then close the day.")}
                </p>
              )}
              {/* counts and buttons sit at the foot, level with the card beside it */}
              <div className="mt-auto grid grid-cols-2 gap-2 sm:grid-cols-4">
                <Count label={translate("Arrivals pending")} n={r.arrivals_pending} />
                <Count label={translate("Departures pending")} n={r.departures_pending} warn />
                <Count label={translate("Open cashiers")} n={r.open_cashiers} warn />
                <Count label={translate("Open POS bills")} n={r.open_pos_bills} warn />
              </div>
              <div className="mt-3 flex min-h-[34px] flex-wrap items-center justify-between gap-2">
                <span className="text-xs text-zinc-500">
                  {r.last_run
                    ? t("Last closed {d}", { d: fmtDay(r.last_run.business_date) })
                    : t("No audit run yet")}
                  {r.last_run?.run_trigger ? ` · ${t(r.last_run.run_trigger)}` : ""}
                </span>
                <div className="flex w-full flex-wrap gap-2 sm:w-auto [&>*]:flex-1 [&>*]:justify-center [&>*]:whitespace-nowrap sm:[&>*]:flex-none">
                  {r.stuck_date && (
                    <Button
                      variant="outline"
                      disabled={busy === r.property}
                      onClick={() => recover(r.property)}
                    >
                      {busy === r.property ? t("Saving…") : t("Advance date")}
                    </Button>
                  )}
                  {r.last_run?.has_pack && (
                    <Button
                      variant="outline"
                      onClick={() => navigate(`/end-of-day/pack/${encodeURIComponent(r.last_run!.audit)}`)}
                    >
                      <FileText className="size-4" aria-hidden />
                      {t("Print pack")}
                    </Button>
                  )}
                  <Button onClick={() => navigate(`/end-of-day/${encodeURIComponent(r.property)}`)}>
                    <MoonStar className="size-4" aria-hidden />
                    {r.blockers || r.held ? t("Review and close") : t("Close the day")}
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader className="flex-wrap gap-2">
          <CardTitle>{t("Audit history")}</CardTitle>
          <div className="grid w-full grid-cols-2 items-end gap-2 sm:flex sm:w-auto sm:flex-wrap sm:items-center">
            {(rows?.length ?? 0) > 1 && (
              <select
                className="col-span-2 rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm"
                value={histProp}
                onChange={(e) => setHistProp(e.target.value)}
                aria-label={t("Property")}
              >
                {rows!.map((r) => (
                  <option key={r.property} value={r.property}>{r.property_name}</option>
                ))}
              </select>
            )}
            <label className="flex min-w-0 flex-col gap-1 text-sm text-zinc-500 sm:flex-row sm:items-center">
              {t("From")}
              <input type="date" value={from} onChange={(e) => setFrom(e.target.value)}
                className="w-full min-w-0 rounded-lg border border-zinc-300 bg-white px-2 py-1 text-sm sm:w-auto" />
            </label>
            <label className="flex min-w-0 flex-col gap-1 text-sm text-zinc-500 sm:flex-row sm:items-center">
              {t("To")}
              <input type="date" value={to} onChange={(e) => setTo(e.target.value)}
                className="w-full min-w-0 rounded-lg border border-zinc-300 bg-white px-2 py-1 text-sm sm:w-auto" />
            </label>
            <Button variant="outline" className="col-span-2 justify-center" disabled={!history.length} onClick={exportHistory}>
              <Download className="size-4" aria-hidden />
              {t("Export CSV")}
            </Button>
          </div>
        </CardHeader>
        <CardContent className="pt-2">
          <div className="overflow-x-auto">
            <table className="w-full whitespace-nowrap text-sm">
              <thead>
                <tr className="border-b border-zinc-200 text-start text-xs text-zinc-500 [&_th]:font-medium">
                  <th className="py-2 pe-3 text-start">{t("Business date")}</th>
                  <th className="py-2 pe-3 text-start">{t("Status")}</th>
                  <th className="py-2 pe-3 text-start">{t("Trigger")}</th>
                  <th className="py-2 pe-3 text-end">{t("Room nights")}</th>
                  <th className="py-2 pe-3 text-end">{t("Posted {cur}", { cur: cur() })}</th>
                  <th className="py-2 pe-3 text-end">{t("No-shows")}</th>
                  <th className="py-2 pe-3 text-end">{t("Exceptions")}</th>
                  <th className="py-2 text-end">{t("Audit pack")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {history.map((r) => (
                  <tr key={r.name}>
                    <td className="py-2 pe-3 font-medium">{fmtDay(r.business_date)}</td>
                    <td className="py-2 pe-3">
                      <Badge tone={r.status === "Completed" ? "green" : "amber"}>{t(r.status)}</Badge>
                    </td>
                    <td className="py-2 pe-3 text-zinc-500">{t(r.run_trigger || "Manual")}</td>
                    <td className="py-2 pe-3 text-end tabular-nums">{r.room_charges_posted}</td>
                    <td className="py-2 pe-3 text-end tabular-nums">{amount(r.amount_posted)}</td>
                    <td className="py-2 pe-3 text-end tabular-nums">{r.no_shows_flagged}</td>
                    <td className="py-2 pe-3 text-end tabular-nums">{r.exceptions || 0}</td>
                    <td className="py-2 text-end">
                      {r.has_pack ? (
                        <Link
                          to={`/end-of-day/pack/${encodeURIComponent(r.name)}`}
                          className="inline-flex items-center gap-1 align-middle text-brand-700 hover:underline"
                        >
                          <FileText className="size-4" aria-hidden />
                          {t("Print")}
                        </Link>
                      ) : (
                        <Button
                          variant="ghost"
                          className="h-8 px-2 text-xs"
                          disabled={busy === r.name}
                          onClick={() => rebuild(r.name)}
                        >
                          {busy === r.name ? t("Building…") : t("Rebuild pack")}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
                {history.length === 0 && (
                  <tr>
                    <td colSpan={8} className="py-6 text-center text-zinc-400">
                      {t("No audits found.")}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {history.length >= limit && (
            <p className="mt-2 text-xs text-zinc-500">
              {t("Showing the latest {n}. Pick From and To dates to see others.", { n: limit })}
            </p>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
