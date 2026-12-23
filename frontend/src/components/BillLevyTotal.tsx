import { cur, fmtAmount, moneyDigits, taxLabel } from "../lib/money"
import { useT, t as translate } from "../lib/i18n"
import { Switch } from "./ui/switch"

/** The levy added up, for the switch on a bill that carries one. */
export interface LevyTotals {
  /** the levy lines: left out of the item list while the switch is on */
  rows: string[]
  totals: {
    label: string
    /** null where the lines don't share one percentage */
    percent: number | null
    amount: number
    on: { kind: "room" | "item" | "banquet"; name?: string; count?: number; nights?: number }[]
  }[]
  subtotal: number
}

type Levy = LevyTotals["totals"][number]

const money = (n: number) => `${cur()}${fmtAmount(n)}`
const levyName = (levy: Levy) =>
  levy.percent == null ? translate(levy.label) : `${translate(levy.label)} ${levy.percent}%`

/** The switch above the bill: one levy total, or a line under each night and charge. */
export function LevySwitch({
  levy, on, onToggle,
}: {
  levy: LevyTotals
  on: boolean
  onToggle: () => void
}) {
  const { t } = useT()
  const label = levy.totals.length === 1
    ? t("{levy} as one total", { levy: translate(levy.totals[0].label) })
    : t("One total per levy")
  return (
    <div className="inline-flex items-center gap-2 rounded-full border border-zinc-200 bg-white py-1 ps-3 pe-1">
      <label htmlFor="levy-switch" className="cursor-pointer text-sm text-zinc-600">{label}</label>
      <Switch id="levy-switch" on={on} onToggle={onToggle} />
    </div>
  )
}

/** The bill's rounding, under its totals in either view. */
export function RoundingLine({ rounding }: { rounding: number }) {
  const { t } = useT()
  // a leftover too small to print would read as "-0"
  if (Math.abs(rounding) < 0.5 / 10 ** moneyDigits()) return null
  return (
    <p className="text-zinc-500">
      {t("Rounding")}: <span className="text-zinc-900">{money(rounding)}</span>
    </p>
  )
}

/** Subtotal, one line per levy and the tax, in place of "Charges" and "Tax". */
export function LevyTotalLines({
  levy, charges, taxTotal,
}: {
  levy: LevyTotals
  charges: { gst_rate: number; gst_amount: number }[]
  taxTotal: number
}) {
  const { t } = useT()
  // name the rate beside the tax only where every taxed line shares it
  const rates = [...new Set(charges.filter((c) => Number(c.gst_amount)).map((c) => Number(c.gst_rate)))]
  const line = (label: string, amount: number) => (
    <p key={label} className="text-zinc-500">
      {label}: <span className="text-zinc-900">{money(amount)}</span>
    </p>
  )
  return (
    <div className="space-y-1.5">
      {line(t("Subtotal"), levy.subtotal)}
      {levy.totals.map((x) => line(levyName(x), x.amount))}
      {rates.length > 0 && line(rates.length === 1 ? `${taxLabel()} ${rates[0]}%` : taxLabel(), taxTotal)}
    </div>
  )
}

/** What each levy was charged on, beside the totals of the bill. */
export function LevyNote({ levy }: { levy: LevyTotals }) {
  const { t, tn } = useT()
  const what = (on: Levy["on"][number]) => {
    if (on.kind === "room") return tn(on.nights ?? 0, "Room ({n} night)", "Room ({n} nights)")
    const name = on.kind === "banquet" ? t("Banquet {name}", { name: on.name ?? "" }) : on.name
    return (on.count ?? 1) > 1 ? `${name} × ${on.count}` : name
  }
  return (
    <div className="mt-4 break-inside-avoid text-xs text-zinc-500">
      {levy.totals.filter((x) => x.on.length > 0).map((x) => (
        <p key={x.label}>
          {t("{levy} is charged on: {items}.", { levy: levyName(x), items: x.on.map(what).join(", ") })}
        </p>
      ))}
    </div>
  )
}
