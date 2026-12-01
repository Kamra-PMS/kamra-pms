import { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { AlertTriangle, BookOpen, ExternalLink, RefreshCw } from "lucide-react"
import { call, getCurrentProperty, serverError } from "../lib/api"
import { useAuth } from "../lib/auth"
import { cur, fmtAmount } from "../lib/money"
import { useT } from "../lib/i18n"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card"

interface ModeSummary {
  mode: string
  receipts: number
  security_deposits: number
  refunds: number
  net: number
  count: number
}

interface DrawerSession {
  name: string
  cashier_id: string | null
  user: string | null
  status: string
  business_date: string
  opened_at: string | null
  closed_at: string | null
  opening_cash: number
  expected_cash: number
  counted_cash: number | null
  variance: number | null
}

interface CashDrawer {
  has_data: boolean
  opening_cash: number | null
  expected_cash?: number | null
  closing_expected_cash?: number | null
  counted_cash?: number | null
  closing_counted_cash?: number | null
  variance?: number | null
  closing_variance?: number | null
  all_closed: boolean
  open_sessions: number
  closed_sessions: number
  sessions?: DrawerSession[]
}

interface CashbookEntry {
  source?: string
  source_ref: string
  mode: string
  kind: string
  amount: number
  description?: string
  reference?: string | null
  folio?: string | null
  reservation?: string | null
  session?: string | null
}

interface CashbookDay {
  business_date: string
  receipts_total: number
  security_deposits_total: number
  refunds_total: number
  paid_outs_total: number
  petty_cash_total: number
  drops_total: number
  outflows_total: number
  net_flow: number
  by_mode: ModeSummary[]
  receipts: CashbookEntry[]
  security_deposits: CashbookEntry[]
  refunds: CashbookEntry[]
  outflows: CashbookEntry[]
  cash_drawer: CashDrawer
}

interface DailyCashbookResponse {
  property: string
  property_business_date: string
  from_date: string
  to_date: string
  days: CashbookDay[]
  period_totals: {
    receipts_total: number
    security_deposits_total: number
    refunds_total: number
    paid_outs_total: number
    petty_cash_total: number
    drops_total: number
    outflows_total: number
    net_flow: number
    by_mode: ModeSummary[]
    cash_drawer: CashDrawer
  }
}

const READ_ROLES = [
  "Front Desk",
  "Finance",
  "Night Auditor",
  "Hotel Admin",
  "System Manager",
  "Administrator",
]

const money = (n: number | null | undefined) => `${cur()}${fmtAmount(n ?? 0)}`

export default function DailyCashbook() {
  const { t } = useT()
  const { allowed } = useAuth()
  const property = getCurrentProperty()
  const canRead = allowed("Cashier Session", "view_cash_summary", READ_ROLES)

  const [fromDate, setFromDate] = useState("")
  const [toDate, setToDate] = useState("")
  const [data, setData] = useState<DailyCashbookResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(
    async (f?: string, to?: string) => {
      if (!canRead) {
        setLoading(false)
        return
      }
      setLoading(true)
      setError(null)
      try {
        const res = await call<DailyCashbookResponse>("kamra.daily_cashbook.daily_cashbook", {
          property,
          from_date: f || undefined,
          to_date: to || undefined,
        })
        setData(res)
        if (!f && res.from_date) setFromDate(res.from_date)
        if (!to && res.to_date) setToDate(res.to_date)
      } catch (e) {
        setError(serverError(e))
      } finally {
        setLoading(false)
      }
    },
    [canRead, property],
  )

  useEffect(() => {
    void load(fromDate || undefined, toDate || undefined)
  }, [load, fromDate, toDate])

  if (!canRead) {
    return (
      <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
        {t("You do not have permission to view the daily cashbook for this property.")}
      </div>
    )
  }

  const multiDay = (data?.days.length ?? 0) > 1

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h1 className="flex items-center gap-2 text-xl font-semibold text-zinc-900">
            <BookOpen className="size-5 shrink-0 text-brand-700" aria-hidden />
            <span className="break-words">{t("Daily cashbook & closing")}</span>
          </h1>
          <p className="mt-0.5 text-xs text-zinc-500">
            {property}
            {data?.property_business_date && (
              <>
                {" · "}
                {t("Property business date")}:{" "}
                <strong data-property-business-date>{data.property_business_date}</strong>
              </>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-end gap-2">
          <label className="block text-xs font-medium text-zinc-600">
            {t("From")}
            <input
              type="date"
              value={fromDate}
              onChange={(e) => {
                const v = e.target.value
                setFromDate(v)
                if (toDate && v > toDate) setToDate(v)
              }}
              className="mt-1 block min-h-11 rounded-lg border border-zinc-300 bg-white px-3 text-sm"
            />
          </label>
          <label className="block text-xs font-medium text-zinc-600">
            {t("To")}
            <input
              type="date"
              value={toDate}
              min={fromDate || undefined}
              onChange={(e) => setToDate(e.target.value)}
              className="mt-1 block min-h-11 rounded-lg border border-zinc-300 bg-white px-3 text-sm"
            />
          </label>
          {data?.property_business_date && (
            <Button
              type="button"
              variant="outline"
              className="min-h-11 px-3"
              onClick={() => {
                setFromDate(data.property_business_date)
                setToDate(data.property_business_date)
              }}
            >
              {t("Today (business date)")}
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            className="min-h-11 px-3"
            onClick={() => void load(fromDate || undefined, toDate || undefined)}
            disabled={loading}
          >
            <RefreshCw className="size-4" aria-hidden />
            {t("Refresh")}
          </Button>
          <Link
            to="/daily-receipts"
            className="inline-flex min-h-11 items-center rounded-lg border border-zinc-200 bg-white px-3 text-sm font-medium text-brand-700 hover:bg-zinc-50"
          >
            {t("Daily receipts")}
          </Link>
        </div>
      </div>

      {error && (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>{error}</span>
        </div>
      )}

      {loading && !data ? (
        <p className="py-10 text-center text-sm text-zinc-400">{t("Loading…")}</p>
      ) : data ? (
        <>
          {/* Period totals (highlighted when multi-day) */}
          {multiDay && (
            <Card className="border-brand-200 bg-brand-50/30">
              <CardHeader className="pb-2">
                <CardTitle>
                  {t("Period summary")} ({data.from_date} – {data.to_date})
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <div className="rounded-lg border border-zinc-200 bg-white p-3">
                    <span className="text-xs text-zinc-500">{t("Actual receipts")}</span>
                    <p className="mt-0.5 font-mono text-lg font-semibold text-zinc-900 tabular-nums">
                      {money(data.period_totals.receipts_total)}
                    </p>
                  </div>
                  <div className="rounded-lg border border-zinc-200 bg-white p-3">
                    <span className="text-xs text-zinc-500">{t("Security deposits")}</span>
                    <p className="mt-0.5 font-mono text-lg font-semibold text-sky-800 tabular-nums">
                      {money(data.period_totals.security_deposits_total)}
                    </p>
                  </div>
                  <div className="rounded-lg border border-zinc-200 bg-white p-3">
                    <span className="text-xs text-zinc-500">{t("Actual payouts & refunds")}</span>
                    <p className="mt-0.5 font-mono text-lg font-semibold text-rose-700 tabular-nums">
                      {money(data.period_totals.outflows_total)}
                    </p>
                  </div>
                  <div className="rounded-lg border border-zinc-200 bg-white p-3">
                    <span className="text-xs text-zinc-500">{t("Net movement")}</span>
                    <p className="mt-0.5 font-mono text-lg font-semibold text-emerald-800 tabular-nums">
                      {money(data.period_totals.net_flow)}
                    </p>
                  </div>
                </div>

                <div className="rounded-lg border border-zinc-200 bg-white p-3 text-sm">
                  <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-zinc-500">
                    {t("Cash drawer (cash only — period opening & closing)")}
                  </p>
                  {!data.period_totals.cash_drawer.has_data ? (
                    <p className="text-xs text-zinc-500">{t("No cashier shift data in this period.")}</p>
                  ) : (
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-4">
                      <div>
                        <span className="block text-xs text-zinc-500">{t("Opening cash (first shift)")}</span>
                        <span className="font-mono font-semibold tabular-nums">
                          {money(data.period_totals.cash_drawer.opening_cash)}
                        </span>
                      </div>
                      <div>
                        <span className="block text-xs text-zinc-500">{t("Expected closing cash")}</span>
                        <span className="font-mono font-semibold tabular-nums">
                          {money(data.period_totals.cash_drawer.closing_expected_cash)}
                        </span>
                      </div>
                      <div>
                        <span className="block text-xs text-zinc-500">{t("Actual counted cash")}</span>
                        <span className="font-mono font-semibold tabular-nums">
                          {data.period_totals.cash_drawer.closing_counted_cash !== null &&
                          data.period_totals.cash_drawer.closing_counted_cash !== undefined
                            ? money(data.period_totals.cash_drawer.closing_counted_cash)
                            : t("Not counted yet (shift open)")}
                        </span>
                      </div>
                      <div>
                        <span className="block text-xs text-zinc-500">{t("Variance")}</span>
                        <span className="font-mono font-semibold tabular-nums">
                          {data.period_totals.cash_drawer.closing_variance !== null &&
                          data.period_totals.cash_drawer.closing_variance !== undefined
                            ? money(data.period_totals.cash_drawer.closing_variance)
                            : "—"}
                        </span>
                      </div>
                    </div>
                  )}
                </div>
              </CardContent>
            </Card>
          )}

          {/* Per-day cards */}
          <div className="space-y-4">
            {data.days.map((day) => {
              const drawer = day.cash_drawer
              const nonCashModes = day.by_mode.filter((m) => m.mode !== "Cash")
              return (
                <Card key={day.business_date} data-cashbook-day={day.business_date}>
                  <CardHeader className="pb-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <CardTitle className="text-base">{day.business_date}</CardTitle>
                      <div className="flex flex-wrap gap-1.5">
                        {day.business_date === data.property_business_date && (
                          <Badge tone="brand">{t("Current business date")}</Badge>
                        )}
                        {drawer.has_data && drawer.open_sessions > 0 && (
                          <Badge tone="amber">{t("{n} shift open", { n: drawer.open_sessions })}</Badge>
                        )}
                        {drawer.has_data && drawer.all_closed && (
                          <Badge tone="green">{t("All shifts closed")}</Badge>
                        )}
                      </div>
                    </div>
                  </CardHeader>

                  <CardContent className="space-y-4">
                    {/* Money in / Money out */}
                    <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                      <div className="rounded-lg border border-zinc-200 p-3">
                        <span className="block text-xs text-zinc-500">{t("Actual receipts")}</span>
                        <span className="font-mono text-lg font-semibold text-zinc-900 tabular-nums">
                          {money(day.receipts_total)}
                        </span>
                      </div>
                      <div className="rounded-lg border border-zinc-200 p-3">
                        <span className="block text-xs text-zinc-500">{t("Security deposits")}</span>
                        <span className="font-mono text-lg font-semibold text-sky-800 tabular-nums">
                          {money(day.security_deposits_total)}
                        </span>
                      </div>
                      <div className="rounded-lg border border-zinc-200 p-3">
                        <span className="block text-xs text-zinc-500">{t("Actual payouts & refunds")}</span>
                        <span className="font-mono text-lg font-semibold text-rose-700 tabular-nums">
                          {money(day.outflows_total)}
                        </span>
                      </div>
                      <div className="rounded-lg border border-zinc-200 p-3">
                        <span className="block text-xs text-zinc-500">{t("Net movement")}</span>
                        <span className="font-mono text-lg font-semibold text-emerald-800 tabular-nums">
                          {money(day.net_flow)}
                        </span>
                      </div>
                    </div>

                    {/* Cash drawer reconciliation (Cash ONLY) */}
                    <div className="rounded-xl border border-zinc-200 bg-zinc-50/70 p-3.5">
                      <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-zinc-600">
                        {t("Cash drawer reconciliation (cash only)")}
                      </p>
                      {!drawer.has_data ? (
                        <p data-no-drawer-data className="text-sm text-zinc-500">
                          {t("No cashier shift data for this business date.")}
                        </p>
                      ) : (
                        <div className="space-y-3">
                          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-4">
                            <div className="rounded-lg border border-zinc-200 bg-white p-2.5">
                              <span className="block text-xs text-zinc-500">{t("Opening cash")}</span>
                              <span className="font-mono text-base font-semibold tabular-nums">
                                {money(drawer.opening_cash)}
                              </span>
                            </div>
                            <div className="rounded-lg border border-zinc-200 bg-white p-2.5">
                              <span className="block text-xs text-zinc-500">{t("Expected cash")}</span>
                              <span className="font-mono text-base font-semibold tabular-nums">
                                {money(drawer.expected_cash)}
                              </span>
                            </div>
                            <div className="rounded-lg border border-zinc-200 bg-white p-2.5">
                              <span className="block text-xs text-zinc-500">{t("Counted cash")}</span>
                              <span data-counted-cash className="font-mono text-base font-semibold tabular-nums">
                                {drawer.counted_cash !== null && drawer.counted_cash !== undefined
                                  ? money(drawer.counted_cash)
                                  : t("Not counted yet (shift open)")}
                              </span>
                            </div>
                            <div className="rounded-lg border border-zinc-200 bg-white p-2.5">
                              <span className="block text-xs text-zinc-500">{t("Variance")}</span>
                              <span
                                className={
                                  "font-mono text-base font-semibold tabular-nums " +
                                  (drawer.variance !== null && drawer.variance !== undefined && drawer.variance !== 0
                                    ? "text-rose-700"
                                    : "text-zinc-900")
                                }
                              >
                                {drawer.variance !== null && drawer.variance !== undefined
                                  ? money(drawer.variance)
                                  : "—"}
                              </span>
                            </div>
                          </div>

                          {(drawer.sessions?.length ?? 0) > 0 && (
                            <ul className="space-y-1.5 text-xs">
                              {drawer.sessions!.map((s) => (
                                <li
                                  key={s.name}
                                  className="flex flex-col gap-1.5 rounded-lg border border-zinc-200 bg-white px-3 py-2 sm:flex-row sm:items-center sm:justify-between"
                                >
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span className="font-semibold text-zinc-900">{s.cashier_id || s.name}</span>
                                    <Badge tone={s.status === "Closed" ? "green" : "amber"}>
                                      {t(s.status)}
                                    </Badge>
                                    <span className="text-zinc-500">
                                      {t("Opening")}: {money(s.opening_cash)} · {t("Expected")}: {money(s.expected_cash)}
                                      {s.counted_cash !== null
                                        ? ` · ${t("Counted")}: ${money(s.counted_cash)}`
                                        : ` · ${t("Not counted yet")}`}
                                    </span>
                                  </div>
                                  <Link
                                    to={`/cashier/shift-report?session=${encodeURIComponent(s.name)}`}
                                    className="inline-flex min-h-9 items-center gap-1 font-medium text-brand-700 hover:underline"
                                  >
                                    {t("Shift report")}
                                    <ExternalLink className="size-3.5" aria-hidden />
                                  </Link>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      )}
                    </div>

                    {/* Non-cash modes kept separate from cash drawer */}
                    {nonCashModes.length > 0 && (
                      <div>
                        <p className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-500">
                          {t("Non-cash methods (separate from cash drawer)")}
                        </p>
                        <div className="flex flex-wrap gap-2">
                          {nonCashModes.map((m) => (
                            <div
                              key={m.mode}
                              className="rounded-lg border border-zinc-200 bg-white px-3 py-2 text-xs"
                            >
                              <span className="font-medium text-zinc-700">{t(m.mode)}</span>
                              <span className="ms-2 font-mono font-semibold text-zinc-900 tabular-nums">
                                {money(m.net)}
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Source transactions */}
                    {(day.receipts.length > 0 ||
                      day.security_deposits.length > 0 ||
                      day.refunds.length > 0 ||
                      day.outflows.length > 0) && (
                      <div className="border-t border-zinc-100 pt-3">
                        <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-zinc-500">
                          {t("Transactions")}
                        </p>
                        <ul className="divide-y divide-zinc-100 text-sm">
                          {[...day.receipts, ...day.security_deposits, ...day.refunds, ...day.outflows].map(
                            (tx, idx) => (
                              <li
                                key={`${tx.source_ref}-${idx}`}
                                className="flex flex-col gap-1.5 py-2 sm:flex-row sm:items-center sm:justify-between"
                              >
                                <div className="min-w-0">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <Badge tone={tx.amount < 0 ? "rose" : tx.kind === "Security Deposit" ? "sky" : "zinc"}>
                                      {t(tx.kind)}
                                    </Badge>
                                    <span className="text-xs text-zinc-500">{t(tx.mode)}</span>
                                    <span className="break-words text-zinc-800">
                                      {tx.description || tx.reference || tx.source_ref}
                                    </span>
                                  </div>
                                </div>
                                <div className="flex items-center justify-between gap-3 sm:justify-end">
                                  <span
                                    className={
                                      "font-mono font-semibold tabular-nums " +
                                      (tx.amount < 0 ? "text-rose-700" : "text-zinc-900")
                                    }
                                  >
                                    {money(tx.amount)}
                                  </span>
                                  {tx.folio && (
                                    <Link
                                      to={`/billing/${encodeURIComponent(tx.folio)}`}
                                      className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-zinc-200 px-2.5 text-xs font-medium text-brand-700 hover:bg-zinc-50"
                                    >
                                      {t("Open bill")}
                                      <ExternalLink className="size-3" aria-hidden />
                                    </Link>
                                  )}
                                  {!tx.folio && tx.session && (
                                    <Link
                                      to={`/cashier/shift-report?session=${encodeURIComponent(tx.session)}`}
                                      className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-zinc-200 px-2.5 text-xs font-medium text-brand-700 hover:bg-zinc-50"
                                    >
                                      {t("Shift")}
                                      <ExternalLink className="size-3" aria-hidden />
                                    </Link>
                                  )}
                                </div>
                              </li>
                            ),
                          )}
                        </ul>
                      </div>
                    )}
                  </CardContent>
                </Card>
              )
            })}
          </div>
        </>
      ) : null}
    </div>
  )
}
