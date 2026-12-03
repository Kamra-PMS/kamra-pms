import { useT } from "../lib/i18n"
import { apartmentInclusiveEnd, type ApartmentPeriod } from "../lib/apartment"

export default function ApartmentScheduleTable({
  rows, total, money,
}: {
  rows: ApartmentPeriod[]
  total: string
  money: (value: string) => string
}) {
  const { t } = useT()
  return <div><h3 className="mb-2 font-medium">{t("Estimated billing schedule")}</h3><div className="max-h-80 overflow-auto"><table className="w-full text-left text-sm"><thead className="sticky top-0 bg-zinc-50 text-xs text-zinc-500"><tr>{["Period start", "Period end", "Due date", "Estimated rent"].map((label) => <th key={label} className="px-2 py-2 font-medium">{t(label)}</th>)}</tr></thead><tbody>{rows.map((row) => <tr key={row.period_start} className="border-b border-zinc-100"><td className="whitespace-nowrap px-2 py-2">{row.period_start}</td><td className="whitespace-nowrap px-2 py-2">{apartmentInclusiveEnd(row.period_end)}</td><td className="whitespace-nowrap px-2 py-2">{row.due_date}</td><td className="whitespace-nowrap px-2 py-2">{money(row.amount)}</td></tr>)}</tbody><tfoot><tr><th className="px-2 pt-3" colSpan={3}>{t("Estimated total")}</th><td className="px-2 pt-3 font-semibold">{money(total)}</td></tr></tfoot></table></div></div>
}
