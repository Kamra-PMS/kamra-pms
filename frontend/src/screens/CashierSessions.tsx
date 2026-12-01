import { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { call, getCurrentProperty } from "../lib/api"
import { serverError } from "../lib/resource"
import { Badge } from "../components/ui/badge"
import { fmtAmount } from "../lib/money"
import { t as translate, useT } from "../lib/i18n"
import { formatVarianceLabel, terminalDisplayName } from "../lib/cashierVariance"

const inr = (n: unknown) => fmtAmount(n ?? 0)

type Row = {
  name: string
  cashier_id?: string
  user: string
  user_full_name?: string
  terminal?: string
  cashier_terminal?: string | null
  business_date: string
  status: string
  opening_float: number
  system_cash: number
  expected_cash: number
  counted_cash: number | null
  variance: number | null
  opened_at: string
  closed_at?: string
}

export default function CashierSessions() {
  const { t } = useT()
  const [rows, setRows] = useState<Row[]>([])
  const [date, setDate] = useState("")
  const [err, setErr] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const out = await call<{ sessions: Row[]; business_date: string }>(
        "kamra.cashier.list_sessions",
        {
          property: getCurrentProperty(),
          business_date: date || undefined,
        },
      )
      setRows(out.sessions)
      if (!date) setDate(out.business_date)
    } catch (e) {
      setErr(serverError(e))
    }
  }, [date])

  useEffect(() => {
    void load()
  }, [load])

  return (
    <div className="min-w-0 w-full max-w-none space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-400">
            {t("Cashier")}
          </p>
          <h1 className="text-2xl font-semibold">{t("Sessions")}</h1>
          <p className="mt-1 max-w-2xl text-sm text-zinc-500">
            {t("Open and close tills on")}{" "}
            <Link to="/cashier" className="font-medium text-brand-700 hover:underline">
              {t("My Till")}
            </Link>
            .
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/cashier"
            className="rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700"
          >
            {t("Open / close till")}
          </Link>
          <label className="text-sm">
            <span className="mr-2 text-zinc-500">{t("Business date")}</span>
            <input
              type="date"
              className="rounded-lg border border-zinc-300 px-2 py-1.5"
              value={date}
              onChange={(e) => setDate(e.target.value)}
            />
          </label>
        </div>
      </div>
      {err ? <p className="text-sm text-rose-600">{translate(err)}</p> : null}
      <div className="overflow-x-auto rounded-xl border border-zinc-200 bg-white">
        <table className="w-full min-w-[44rem] text-left text-sm">
          <thead className="border-b border-zinc-100 text-xs uppercase tracking-wide text-zinc-400">
            <tr>
              <th className="px-3 py-2">{t("Counter")}</th>
              <th className="px-3 py-2">{t("Cashier")}</th>
              <th className="px-3 py-2">{t("Status")}</th>
              <th className="px-3 py-2">{t("Float")}</th>
              <th className="px-3 py-2">{t("Cash")}</th>
              <th className="px-3 py-2">{t("Expected")}</th>
              <th className="px-3 py-2">{t("Counted")}</th>
              <th className="px-3 py-2">{t("Variance")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const isClosed = r.status === "Closed"
              const vInfo = isClosed ? formatVarianceLabel(r.variance, t) : null
              return (
                <tr key={r.name} className="border-t border-zinc-50">
                  <td className="px-3 py-2 font-medium text-zinc-800">
                    {terminalDisplayName(r.terminal, !r.cashier_terminal, t)}
                  </td>
                  <td className="px-3 py-2">
                    <Link
                      to={`/cashier/shift-report?session=${encodeURIComponent(r.name)}`}
                      className="font-medium text-brand-700 hover:underline"
                    >
                      {r.user_full_name || r.cashier_id || r.user}
                    </Link>
                    <div className="text-xs text-zinc-400">{r.user}</div>
                  </td>
                  <td className="px-3 py-2">
                    <Badge tone={r.status === "Open" ? "green" : "zinc"}>
                      {translate(r.status)}
                    </Badge>
                  </td>
                  <td className="px-3 py-2 tabular-nums">{inr(r.opening_float)}</td>
                  <td className="px-3 py-2 tabular-nums">{inr(r.system_cash)}</td>
                  <td className="px-3 py-2 tabular-nums">{inr(r.expected_cash)}</td>
                  <td className="px-3 py-2 tabular-nums">
                    {isClosed && r.counted_cash !== null && r.counted_cash !== undefined
                      ? inr(r.counted_cash)
                      : t("Not closed yet")}
                  </td>
                  <td className="px-3 py-2 tabular-nums">
                    {vInfo ? (
                      <span
                        className={`inline-block rounded border px-1.5 py-0.5 text-xs ${vInfo.toneClass}`}
                      >
                        {vInfo.text}
                      </span>
                    ) : (
                      <span className="text-zinc-400">{t("Not closed yet")}</span>
                    )}
                  </td>
                </tr>
              )
            })}
            {!rows.length ? (
              <tr>
                <td colSpan={8} className="px-3 py-10 text-center text-zinc-400">
                  {t("No sessions for this date.")}{" "}
                  <Link to="/cashier" className="text-brand-700 hover:underline">
                    {t("Open a till")}
                  </Link>{" "}
                  {t("to start.")}
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </div>
  )
}
