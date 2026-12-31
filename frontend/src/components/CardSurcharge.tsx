/** "Card issued overseas" on a card payment: shows the property's surcharge
    and what to put through the card machine. The server works the surcharge
    out again when the payment is recorded; this is only what the desk sees
    first. Hidden when the property has no card surcharge. */
import { useEffect, useRef, useState } from "react"
import { call } from "../lib/api"
import { useT } from "../lib/i18n"
import { fmtMoney } from "../lib/money"

export interface SurchargeQuote {
  enabled: boolean
  percent: number
  tax_rate: number
  amount: number
  surcharge: number
  tax: number
  total: number
}

interface Props {
  folio: string
  amount: number
  checked: boolean
  onChange: (checked: boolean) => void
  /** the latest quote, for a screen that repeats the total */
  onQuote?: (q: SurchargeQuote) => void
}

export function CardSurcharge({ folio, amount, checked, onChange, onQuote }: Props) {
  const { t } = useT()
  const [q, setQ] = useState<SurchargeQuote | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const tell = useRef(onQuote)
  useEffect(() => { tell.current = onQuote })
  useEffect(() => {
    let live = true
    const timer = setTimeout(() => {
      call<SurchargeQuote>("kamra.card_surcharge.payment_quote", { folio, amount: amount > 0 ? amount : 0 })
        .then((r) => { if (live) { setQ(r); setFailed(false); tell.current?.(r) } })
        .catch(() => { if (live) { setQ(null); setFailed(true) } })
    }, 250)
    return () => { live = false; clearTimeout(timer) }
  }, [folio, amount, attempt])

  if (failed) {
    return (
      <p className="text-xs text-amber-800">
        {t("Card surcharge unavailable.")}{" "}
        <button type="button" className="underline" onClick={() => setAttempt((n) => n + 1)}>{t("Retry")}</button>
      </p>
    )
  }
  if (!q?.enabled) return null
  const money = (v: number) => fmtMoney(v)
  return (
    <div className="space-y-1">
      <label className="inline-flex items-center gap-2 text-sm text-zinc-700">
        <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
        {t("Card issued overseas (+{pct}% surcharge)", { pct: String(q.percent) })}
      </label>
      {checked && amount > 0 && q.surcharge > 0 && (
        <p className="text-xs text-amber-800">
          {q.tax > 0
            ? t("Bill gets {base}. Surcharge {s} + tax {x}. Key {total} into the card machine.", {
                base: money(q.amount), s: money(q.surcharge), x: money(q.tax), total: money(q.total) })
            : t("Bill gets {base}. Surcharge {s}. Key {total} into the card machine.", {
                base: money(q.amount), s: money(q.surcharge), total: money(q.total) })}
        </p>
      )}
    </div>
  )
}
