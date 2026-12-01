import { AlertTriangle } from "lucide-react"
import { computeCashChange } from "../lib/cashChange"
import { fmtAmount } from "../lib/money"
import { useT } from "../lib/i18n"
import { cn } from "../lib/utils"

export default function CashChangeFields(props: {
  amount: string | number
  tendered: string
  onTenderedChange: (v: string) => void
  currency?: string | null
  symbol: string
  idPrefix: string
  className?: string
}) {
  const { t } = useT()
  const res = computeCashChange(props.amount, props.tendered, props.currency)
  const amountNum = Number(props.amount) || 0
  const showChange = res.tenderedMinor !== null && !res.insufficient && amountNum > 0

  return (
    <div
      data-cash-change={props.idPrefix}
      className={cn(
        "space-y-2.5 rounded-xl border border-zinc-200 bg-zinc-50/70 p-3",
        props.className,
      )}
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="min-w-0">
          <span className="block text-xs font-medium text-zinc-500">
            {t("Amount to pay")}
          </span>
          <p
            data-cash-payable
            className="mt-1 min-h-11 rounded-lg border border-zinc-200 bg-white px-3 py-2.5 font-mono text-base font-semibold text-zinc-900 tabular-nums"
          >
            {props.symbol}
            {fmtAmount(amountNum)}
          </p>
        </div>

        <label className="block min-w-0" htmlFor={`${props.idPrefix}-cash-tendered`}>
          <span className="block text-xs font-medium text-zinc-700">
            {t("Cash tendered")}
          </span>
          <input
            id={`${props.idPrefix}-cash-tendered`}
            data-cash-tendered
            type="number"
            min={0}
            step={res.decimals === 0 ? "1" : "0.01"}
            inputMode="decimal"
            placeholder={amountNum > 0 ? String(amountNum) : "0"}
            value={props.tendered}
            onChange={(e) => props.onTenderedChange(e.target.value)}
            aria-invalid={res.insufficient || undefined}
            className={cn(
              "mt-1 block min-h-11 w-full rounded-lg border bg-white px-3 py-2 text-base tabular-nums focus:outline-2 focus:outline-offset-1 focus:outline-brand-600",
              res.insufficient ? "border-rose-400 text-rose-900" : "border-zinc-300 text-zinc-900",
            )}
          />
        </label>

        <div className="min-w-0">
          <span className="block text-xs font-medium text-zinc-500">
            {t("Change due")}
          </span>
          <p
            data-cash-change-due
            aria-live="polite"
            className={cn(
              "mt-1 min-h-11 rounded-lg border px-3 py-2.5 font-mono text-base font-semibold tabular-nums",
              res.insufficient
                ? "border-rose-200 bg-rose-50 text-rose-700"
                : showChange && res.change > 0
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                  : "border-zinc-200 bg-white text-zinc-700",
            )}
          >
            {res.insufficient
              ? "—"
              : `${props.symbol}${fmtAmount(showChange ? res.change : 0)}`}
          </p>
        </div>
      </div>

      {amountNum > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => props.onTenderedChange(String(amountNum))}
            className="min-h-11 rounded-lg border border-zinc-200 bg-white px-3 text-xs font-medium text-zinc-700 hover:border-zinc-400"
          >
            {t("Exact")} ({props.symbol}
            {fmtAmount(amountNum)})
          </button>
          {[100, 500, 1000]
            .filter((bill) => bill >= amountNum)
            .map((bill) => (
              <button
                key={bill}
                type="button"
                onClick={() => props.onTenderedChange(String(bill))}
                className="min-h-11 rounded-lg border border-zinc-200 bg-white px-3 text-xs font-medium text-zinc-700 hover:border-zinc-400"
              >
                {props.symbol}
                {fmtAmount(bill)}
              </button>
            ))}
        </div>
      )}

      {res.insufficient && (
        <div
          role="alert"
          data-cash-insufficient
          className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-800"
        >
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-rose-600" aria-hidden />
          <span>
            {t(
              "Cash tendered is less than the payment amount. For a partial payment, update the payment amount first.",
            )}
          </span>
        </div>
      )}
    </div>
  )
}
