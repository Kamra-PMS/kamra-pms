import { useCallback, useEffect, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { call, getCurrentProperty } from "../lib/api"
import { serverError } from "../lib/resource"
import { Badge } from "../components/ui/badge"
import { useLocale, fmtAmount } from "../lib/money"
import { useT, t as translate } from "../lib/i18n"
import { formatVarianceLabel, terminalDisplayName } from "../lib/cashierVariance"

const inr = (n: unknown) => fmtAmount(n ?? 0)

type SessionRow = Record<string, unknown> & {
  name: string
  cashier_id?: string
  user?: string
  user_full_name?: string
  terminal?: string
  cashier_terminal?: string | null
  status?: string
  counted_cash?: number | null
  variance?: number | null
}

type Totals = {
  cash?: number
  card?: number
  upi?: number
  other?: number
  paid_outs?: number
  drops?: number
  petty_cash?: number
  opening_float?: number
  expected_cash?: number
}

export default function CashierShiftReport() {
  const { t } = useT()
  const instant = useLocale().instant_payment_modes.join(" / ")
  const [params, setParams] = useSearchParams()
  const [date, setDate] = useState("")
  const [toDate, setToDate] = useState("")
  const [report, setReport] = useState<{
    business_date: string
    sessions: SessionRow[]
    journal: { kind: string; mode: string; txns: number; total: number }[]
  } | null>(null)
  const [sessionDetail, setSessionDetail] = useState<{
    name?: string
    cashier_id?: string
    user?: string
    user_full_name?: string
    terminal?: string
    cashier_terminal?: string | null
    status?: string
    totals?: Totals
    expected_cash?: number
    counted_cash?: number | null
    variance?: number | null
  } | null>(null)
  const [err, setErr] = useState<string | null>(null)

  const selected = params.get("session")

  const load = useCallback(async () => {
    try {
      const out = await call<{
        business_date: string
        sessions: SessionRow[]
        journal: { kind: string; mode: string; txns: number; total: number }[]
      }>("kamra.cashier.shift_report", {
        property: getCurrentProperty(),
        business_date: date || undefined,
        to_date: toDate || undefined,
      })
      setReport(out)
      if (!date) setDate(out.business_date)
      const pick =
        selected ||
        out.sessions?.find((s) => s.status === "Open")?.name ||
        out.sessions?.[0]?.name
      if (pick && !selected) {
        setParams({ session: String(pick) }, { replace: true })
        return
      }
      if (pick) {
        const d = await call<NonNullable<typeof sessionDetail>>(
          "kamra.cashier.session_report",
          { session: pick },
        )
        setSessionDetail(d)
      } else {
        setSessionDetail(null)
      }
    } catch (e) {
      setErr(serverError(e))
    }
  }, [date, toDate, selected, setParams])

  useEffect(() => {
    void load()
  }, [load])

  const pickSession = (name: string) => {
    const next = new URLSearchParams(params)
    next.set("session", name)
    setParams(next)
  }

  const totals = sessionDetail?.totals
  const detailClosed = sessionDetail?.status === "Closed"
  const detailVariance = detailClosed
    ? formatVarianceLabel(sessionDetail?.variance, t)
    : null

  return (
    <div className="min-w-0 w-full max-w-none space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-400">
            {t("Cashier")}
          </p>
          <h1 className="text-2xl font-semibold tracking-tight">{t("Shift Report")}</h1>
          <p className="mt-1 max-w-2xl text-sm text-zinc-500">
            {t(
              "Day totals by counter and cashier. Click a row for that shift's breakdown.",
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/cashier/board"
            className="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-600 hover:bg-zinc-50"
          >
            {t("Cashier overview")}
          </Link>
          <Link
            to="/cashier"
            className="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-600 hover:bg-zinc-50"
          >
            {t("My Till")}
          </Link>
          <input
            type="date"
            aria-label={t("Business date")}
            className="rounded-lg border border-zinc-300 px-2 py-1.5 text-sm"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
          <span className="text-sm text-zinc-400">→</span>
          <input
            type="date"
            aria-label={t("To")}
            className="rounded-lg border border-zinc-300 px-2 py-1.5 text-sm"
            value={toDate || date}
            min={date}
            onChange={(e) => setToDate(e.target.value === date ? "" : e.target.value)}
          />
        </div>
      </div>
      {err ? <p className="text-sm text-rose-600">{translate(err)}</p> : null}

      <div className="overflow-x-auto rounded-xl border border-zinc-200 bg-white">
        <table className="w-full min-w-[40rem] text-left text-sm">
          <thead className="border-b text-xs uppercase text-zinc-400">
            <tr>
              <th className="px-3 py-2">{t("Counter")}</th>
              <th className="px-3 py-2">{t("Cashier")}</th>
              <th className="px-3 py-2">{t("Status")}</th>
              <th className="px-3 py-2">{t("Cash")}</th>
              <th className="px-3 py-2">{t("Card")}</th>
              {instant ? <th className="px-3 py-2">{t(instant)}</th> : null}
              <th className="px-3 py-2">{t("Variance")}</th>
            </tr>
          </thead>
          <tbody>
            {(report?.sessions || []).map((s) => {
              const active = selected === s.name
              const isClosed = s.status === "Closed"
              const vInfo = isClosed ? formatVarianceLabel(s.variance, t) : null
              return (
                <tr
                  key={String(s.name)}
                  className={
                    "cursor-pointer border-t hover:bg-zinc-50" +
                    (active ? " bg-brand-50/50" : "")
                  }
                  onClick={() => pickSession(String(s.name))}
                >
                  <td className="px-3 py-2.5 font-medium text-zinc-900">
                    {terminalDisplayName(s.terminal, !s.cashier_terminal, t)}
                  </td>
                  <td className="px-3 py-2.5 text-zinc-700">
                    {String(s.user_full_name || s.cashier_id || s.user)}
                  </td>
                  <td className="px-3 py-2.5">
                    <Badge tone={s.status === "Open" ? "green" : "zinc"}>
                      {translate(String(s.status))}
                    </Badge>
                  </td>
                  <td className="px-3 py-2.5 tabular-nums">{inr(s.system_cash)}</td>
                  <td className="px-3 py-2.5 tabular-nums">{inr(s.system_card)}</td>
                  {instant ? (
                    <td className="px-3 py-2.5 tabular-nums">{inr(s.system_upi)}</td>
                  ) : null}
                  <td className="px-3 py-2.5 tabular-nums">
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
            {!report?.sessions?.length ? (
              <tr>
                <td colSpan={instant ? 7 : 6} className="px-3 py-10 text-center text-zinc-400">
                  {t("No sessions on this date. Open a till on My Till to start a shift.")}
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      {sessionDetail && totals ? (
        <div className="space-y-2">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-sm font-semibold text-zinc-800">
              {t("Till detail")} ·{" "}
              <span className="font-medium text-zinc-900">
                {terminalDisplayName(
                  sessionDetail.terminal,
                  !sessionDetail.cashier_terminal,
                  t,
                )}
              </span>{" "}
              ·{" "}
              <span className="font-normal text-zinc-600">
                {sessionDetail.user_full_name || sessionDetail.cashier_id || selected}
              </span>
            </h2>
            <Badge tone={sessionDetail.status === "Open" ? "green" : "zinc"}>
              {translate(String(sessionDetail.status || ""))}
            </Badge>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
            {(
              [
                [t("Float"), inr(totals.opening_float)],
                [t("Cash"), inr(totals.cash)],
                [t("Card"), inr(totals.card)],
                ...(instant ? [[t(instant), inr(totals.upi)]] : []),
                [t("Paid outs"), inr(totals.paid_outs)],
                [t("Drops"), inr(totals.drops)],
                [t("Petty cash"), inr(totals.petty_cash)],
                [t("Expected"), inr(totals.expected_cash ?? sessionDetail.expected_cash)],
                [
                  t("Counted"),
                  detailClosed &&
                  sessionDetail.counted_cash !== null &&
                  sessionDetail.counted_cash !== undefined
                    ? inr(sessionDetail.counted_cash)
                    : t("Not closed yet"),
                ],
                [
                  t("Variance"),
                  detailVariance ? detailVariance.text : t("Not closed yet"),
                ],
              ] as [string, string][]
            ).map(([label, val]) => (
              <div
                key={label}
                className="min-w-0 rounded-xl border border-zinc-200 bg-white px-3 py-2.5"
              >
                <p className="truncate text-[10px] font-medium uppercase tracking-wide text-zinc-400">
                  {translate(label)}
                </p>
                <p className="mt-0.5 text-base font-semibold tabular-nums">{val}</p>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      <div>
        <h2 className="mb-2 text-sm font-semibold text-zinc-700">
          {t("Journal by kind / mode")}
        </h2>
        <div className="overflow-x-auto rounded-xl border border-zinc-200 bg-white">
          <table className="w-full min-w-[28rem] text-left text-sm">
            <thead className="border-b text-xs uppercase text-zinc-400">
              <tr>
                <th className="px-3 py-2">{t("Kind")}</th>
                <th className="px-3 py-2">{t("Mode")}</th>
                <th className="px-3 py-2">{t("Txns")}</th>
                <th className="px-3 py-2">{t("Total")}</th>
              </tr>
            </thead>
            <tbody>
              {(report?.journal || []).map((j, i) => (
                <tr key={i} className="border-t">
                  <td className="px-3 py-2">{translate(j.kind)}</td>
                  <td className="px-3 py-2">{translate(j.mode)}</td>
                  <td className="px-3 py-2 tabular-nums">{j.txns}</td>
                  <td className="px-3 py-2 tabular-nums">{inr(j.total)}</td>
                </tr>
              ))}
              {!report?.journal?.length ? (
                <tr>
                  <td colSpan={4} className="px-3 py-8 text-center text-zinc-400">
                    {t("No journal lines for this date.")}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
