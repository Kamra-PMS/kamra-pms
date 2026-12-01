import { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { AlertTriangle, ExternalLink, RefreshCw, Wallet } from "lucide-react"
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

interface ReceiptItem {
  source: string
  source_ref: string
  business_date: string
  mode: string
  kind: string
  amount: number
  payer_name: string
  description: string
  folio: string | null
  reservation: string | null
  pos_order: string | null
  reference: string | null
  posted_by: string | null
  posted_at: string | null
  bill_total: number | null
  bill_balance: number | null
}

interface DailyReceiptsResponse {
  property: string
  business_date: string
  property_business_date: string
  summary: {
    receipts_total: number
    security_deposits_total: number
    refunds_total: number
    net_operating_receipts: number
    total_money_in_net: number
    excluded_noncash_total: number
  }
  by_mode: ModeSummary[]
  items: ReceiptItem[]
  security_deposits: ReceiptItem[]
  refunds: ReceiptItem[]
  excluded_noncash: ReceiptItem[]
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

export default function DailyReceipts() {
  const { t } = useT()
  const { allowed } = useAuth()
  const property = getCurrentProperty()
  const canRead = allowed("Cashier Session", "view_cash_summary", READ_ROLES)

  const [date, setDate] = useState("")
  const [modeFilter, setModeFilter] = useState("")
  const [data, setData] = useState<DailyReceiptsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(
    async (targetDate?: string) => {
      if (!canRead) {
        setLoading(false)
        return
      }
      setLoading(true)
      setError(null)
      try {
        const res = await call<DailyReceiptsResponse>("kamra.daily_cashbook.daily_receipts", {
          property,
          business_date: targetDate || undefined,
        })
        setData(res)
        if (!targetDate && res.business_date) {
          setDate(res.business_date)
        }
      } catch (e) {
        setError(serverError(e))
      } finally {
        setLoading(false)
      }
    },
    [canRead, property],
  )

  useEffect(() => {
    void load(date || undefined)
  }, [load, date])

  if (!canRead) {
    return (
      <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
        {t("You do not have permission to view daily receipts for this property.")}
      </div>
    )
  }

  const filteredItems = (data?.items ?? []).filter(
    (item) => !modeFilter || item.mode === modeFilter,
  )

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h1 className="flex items-center gap-2 text-xl font-semibold text-zinc-900">
            <Wallet className="size-5 shrink-0 text-brand-700" aria-hidden />
            <span className="break-words">{t("Daily receipts")}</span>
          </h1>
          <p className="mt-0.5 text-xs text-zinc-500">
            {property}
            {data?.property_business_date && (
              <>
                {" · "}
                {t("Property business date")}: {data.property_business_date}
              </>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-end gap-2">
          <label className="block text-xs font-medium text-zinc-600">
            {t("Business date")}
            <input
              type="date"
              value={date}
              onChange={(e) => setDate(e.target.value)}
              className="mt-1 block min-h-11 rounded-lg border border-zinc-300 bg-white px-3 text-sm"
            />
          </label>
          <Button
            type="button"
            variant="outline"
            className="min-h-11 px-3"
            onClick={() => void load(date || undefined)}
            disabled={loading}
          >
            <RefreshCw className="size-4" aria-hidden />
            {t("Refresh")}
          </Button>
          <Link
            to="/daily-cashbook"
            className="inline-flex min-h-11 items-center rounded-lg border border-zinc-200 bg-white px-3 text-sm font-medium text-brand-700 hover:bg-zinc-50"
          >
            {t("Daily cashbook")}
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
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Card>
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-500">{t("Operating receipts")}</p>
                <p data-receipts-total className="mt-1 font-mono text-xl font-semibold text-zinc-900 tabular-nums">
                  {money(data.summary.receipts_total)}
                </p>
                <p className="mt-0.5 text-xs text-zinc-500">
                  {t("Actual money received (excludes unpaid balances & OTA pending)")}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-500">{t("Security deposits (separate)")}</p>
                <p data-deposits-total className="mt-1 font-mono text-xl font-semibold text-sky-800 tabular-nums">
                  {money(data.summary.security_deposits_total)}
                </p>
                <p className="mt-0.5 text-xs text-zinc-500">{t("Held refundable deposits, not revenue")}</p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-500">{t("Refunds (separate)")}</p>
                <p data-refunds-total className="mt-1 font-mono text-xl font-semibold text-rose-700 tabular-nums">
                  {money(data.summary.refunds_total)}
                </p>
                <p className="mt-0.5 text-xs text-zinc-500">{t("Money returned to guests")}</p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-500">{t("Net operating receipts")}</p>
                <p data-net-receipts className="mt-1 font-mono text-xl font-semibold text-emerald-800 tabular-nums">
                  {money(data.summary.net_operating_receipts)}
                </p>
                <p className="mt-0.5 text-xs text-zinc-500">{t("Operating receipts minus refunds")}</p>
              </CardContent>
            </Card>
          </div>

          {/* By payment method */}
          <Card>
            <CardHeader className="pb-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle>{t("By payment method")}</CardTitle>
                {modeFilter && (
                  <Button
                    type="button"
                    variant="ghost"
                    className="min-h-9"
                    onClick={() => setModeFilter("")}
                  >
                    {t("Show all methods")}
                  </Button>
                )}
              </div>
            </CardHeader>
            <CardContent>
              {data.by_mode.length === 0 ? (
                <p className="py-4 text-sm text-zinc-500">{t("No receipts recorded for this business date.")}</p>
              ) : (
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                  {data.by_mode.map((m) => (
                    <button
                      key={m.mode}
                      type="button"
                      onClick={() => setModeFilter((curMode) => (curMode === m.mode ? "" : m.mode))}
                      aria-pressed={modeFilter === m.mode}
                      className={
                        "min-h-11 rounded-xl border p-3 text-left transition-colors " +
                        (modeFilter === m.mode
                          ? "border-brand-600 bg-brand-50/70"
                          : "border-zinc-200 bg-white hover:border-zinc-400")
                      }
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-zinc-900">{t(m.mode)}</span>
                        <Badge tone="zinc">{m.count}</Badge>
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-zinc-600">
                        <span>{t("Receipts")}: <strong className="font-mono text-zinc-900">{money(m.receipts)}</strong></span>
                        {m.security_deposits > 0 && (
                          <span>{t("Deposits")}: <strong className="font-mono text-sky-800">{money(m.security_deposits)}</strong></span>
                        )}
                        {m.refunds > 0 && (
                          <span>{t("Refunds")}: <strong className="font-mono text-rose-700">-{money(m.refunds)}</strong></span>
                        )}
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Receipt items */}
          <Card>
            <CardHeader className="pb-2">
              <CardTitle>
                {t("Receipt entries")} ({filteredItems.length})
              </CardTitle>
            </CardHeader>
            <CardContent>
              {filteredItems.length === 0 ? (
                <p className="py-4 text-sm text-zinc-500">{t("No matching receipt entries.")}</p>
              ) : (
                <ul className="divide-y divide-zinc-100">
                  {filteredItems.map((item) => (
                    <li
                      key={`${item.source}-${item.source_ref}`}
                      className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="break-words font-semibold text-zinc-900">
                            {item.payer_name || t("Walk-in / Counter")}
                          </span>
                          <Badge tone="zinc">{t(item.mode)}</Badge>
                          {item.kind !== "Payment" && <Badge tone="sky">{t(item.kind)}</Badge>}
                        </div>
                        <p className="break-words text-xs text-zinc-600">
                          {item.description}
                          {item.reference ? ` · ${item.reference}` : ""}
                        </p>
                        {item.bill_total !== null && item.bill_balance !== null && item.bill_balance > 0 && (
                          <p className="text-xs text-amber-800">
                            {t("Bill total {total} · Remaining balance {bal} (not included in receipts)", {
                              total: money(item.bill_total),
                              bal: money(item.bill_balance),
                            })}
                          </p>
                        )}
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-3 sm:justify-end">
                        <span className="font-mono text-base font-semibold text-zinc-900 tabular-nums">
                          {money(item.amount)}
                        </span>
                        <div className="flex flex-wrap gap-1.5">
                          {item.folio && (
                            <Link
                              to={`/billing/${encodeURIComponent(item.folio)}`}
                              className="inline-flex min-h-11 items-center gap-1 rounded-lg border border-zinc-200 px-3 text-xs font-medium text-brand-700 hover:bg-zinc-50"
                            >
                              {t("Open bill")}
                              <ExternalLink className="size-3.5" aria-hidden />
                            </Link>
                          )}
                          {item.reservation && (
                            <Link
                              to={`/reservations?q=${encodeURIComponent(item.reservation)}`}
                              className="inline-flex min-h-11 items-center gap-1 rounded-lg border border-zinc-200 px-3 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
                            >
                              {item.reservation}
                            </Link>
                          )}
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          {/* Security deposits */}
          {data.security_deposits.length > 0 && (
            <Card>
              <CardHeader className="pb-2">
                <CardTitle>{t("Security deposits (held separately)")}</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="divide-y divide-zinc-100">
                  {data.security_deposits.map((item) => (
                    <li
                      key={`${item.source}-${item.source_ref}`}
                      className="flex flex-col gap-2 py-2.5 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0">
                        <span className="font-medium text-zinc-900">{item.payer_name || "-"}</span>
                        <span className="ms-2 text-xs text-zinc-500">{t(item.mode)} · {item.description}</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-semibold text-sky-800 tabular-nums">
                          {money(item.amount)}
                        </span>
                        {item.folio && (
                          <Link
                            to={`/billing/${encodeURIComponent(item.folio)}`}
                            className="inline-flex min-h-11 items-center rounded-lg border border-zinc-200 px-3 text-xs font-medium text-brand-700"
                          >
                            {t("Open bill")}
                          </Link>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}

          {/* Refunds */}
          {data.refunds.length > 0 && (
            <Card>
              <CardHeader className="pb-2">
                <CardTitle>{t("Refunds")}</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="divide-y divide-zinc-100">
                  {data.refunds.map((item) => (
                    <li
                      key={`${item.source}-${item.source_ref}`}
                      className="flex flex-col gap-2 py-2.5 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0">
                        <span className="font-medium text-zinc-900">{item.payer_name || "-"}</span>
                        <span className="ms-2 text-xs text-zinc-500">{t(item.mode)} · {item.description}</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-semibold text-rose-700 tabular-nums">
                          {money(item.amount)}
                        </span>
                        {item.folio && (
                          <Link
                            to={`/billing/${encodeURIComponent(item.folio)}`}
                            className="inline-flex min-h-11 items-center rounded-lg border border-zinc-200 px-3 text-xs font-medium text-brand-700"
                          >
                            {t("Open bill")}
                          </Link>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}

          {/* Excluded OTA / Company Credit */}
          {data.excluded_noncash.length > 0 && (
            <Card>
              <CardHeader className="pb-2">
                <CardTitle>{t("Excluded from receipts (OTA / Company Credit not yet settled)")}</CardTitle>
              </CardHeader>
              <CardContent>
                <p className="mb-2 text-xs text-zinc-500">
                  {t("These items are tracked separately and are not counted as cash or bank receipts.")}
                </p>
                <ul className="divide-y divide-zinc-100 text-sm">
                  {data.excluded_noncash.map((item) => (
                    <li
                      key={`${item.source}-${item.source_ref}`}
                      className="flex flex-wrap items-center justify-between gap-2 py-2"
                    >
                      <span>
                        {item.payer_name || "-"} · <Badge tone="zinc">{t(item.mode)}</Badge>
                      </span>
                      <span className="font-mono text-zinc-600 tabular-nums">{money(item.amount)}</span>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}
        </>
      ) : null}
    </div>
  )
}
