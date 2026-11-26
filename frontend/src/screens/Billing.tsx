
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { MoonStar, Plus } from "lucide-react"
import { useNavigate } from "react-router-dom"
import { call, getCurrentProperty, newIdempotencyKey } from "../lib/api"
import { useAuth } from "../lib/auth"
import { COUNTER_BILL_ROLES, counterIncomeCategories, counterIncomeIssue, counterIncomeKey, createCounterBill, emptyCounterIncome, type CounterIncomeCategories } from "../lib/counterIncome"
import { listResource, serverError, type Row } from "../lib/resource"
import { auditHistory, type RunRow } from "../lib/eod"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import { cur, fmtMoney, moneyLocale, fmtAmount } from "../lib/money"
import { DataTable } from "../components/ui/data-table"
import { useT, uiDateLocale } from "../lib/i18n"
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "../components/ui/card"

const inr = (n: unknown) =>
  fmtAmount(n ?? 0)

const fmtDate = (d: unknown) =>
  d
    ? new Date(String(d) + "T00:00:00").toLocaleDateString(uiDateLocale(moneyLocale()), {
        day: "2-digit",
        month: "short",
        year: "numeric",
      })
    : "-"
const fmtWhen = (d: unknown) =>
  d
    ? new Date(String(d).replace(" ", "T").slice(0, 19)).toLocaleString(
        uiDateLocale(moneyLocale()),
        { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" },
      )
    : ""

type GuestOwing = {
  folio: string; guest_name: string; balance: number; reservation: string
  status: string; check_in_date: string; check_out_date: string
}

export default function Billing() {
  const { t, tn } = useT()
  const [folios, setFolios] = useState<Row[]>([])
  const [auditRuns, setAuditRuns] = useState<RunRow[]>([])
  const [owing, setOwing] = useState<GuestOwing[]>([])
  const navigate = useNavigate()
  const property = getCurrentProperty()
  const { allowed } = useAuth()
  const canCounterBill = allowed("Folio", "bill", COUNTER_BILL_ROLES)
  const [showCounter, setShowCounter] = useState(false)
  const [counterDraft, setCounterDraft] = useState(emptyCounterIncome)
  const [counterOptions, setCounterOptions] = useState<CounterIncomeCategories | null>(null)
  const [counterLoading, setCounterLoading] = useState(false)
  const [counterBusy, setCounterBusy] = useState(false)
  const [counterError, setCounterError] = useState("")
  const counterKeys = useRef(new Map<string, string>())
  const counterScope = useRef(0)
  const counterMounted = useRef(true)
  useEffect(() => { counterMounted.current = true; return () => { counterMounted.current = false } }, [])
  useEffect(() => {
    ++counterScope.current
    setShowCounter(false)
    setCounterDraft(emptyCounterIncome())
    setCounterOptions(null)
    setCounterLoading(false)
    setCounterBusy(false)
    setCounterError("")
    counterKeys.current.clear()
  }, [property, canCounterBill])
  useEffect(() => {
    let current = true
    if (!showCounter || !canCounterBill) return
    setCounterLoading(true)
    setCounterOptions(null)
    setCounterError("")
    counterIncomeCategories(property)
      .then((options) => { if (current && property === getCurrentProperty()) setCounterOptions(options) })
      .catch((error) => { if (current && property === getCurrentProperty()) setCounterError(serverError(error)) })
      .finally(() => { if (current) setCounterLoading(false) })
    return () => { current = false }
  }, [property, showCounter, canCounterBill])

  async function submitCounter(event: FormEvent) {
    event.preventDefault()
    if (counterBusy || counterLoading || !canCounterBill) return
    const issue = counterIncomeIssue(counterDraft)
    if (issue) return setCounterError(t(issue))
    const scope = counterScope.current
    const draftKey = counterIncomeKey(property, counterDraft)
    let requestKey = counterKeys.current.get(draftKey)
    if (!requestKey) { requestKey = newIdempotencyKey(); counterKeys.current.set(draftKey, requestKey) }
    setCounterBusy(true)
    setCounterError("")
    try {
      const result = await createCounterBill(property, counterDraft, requestKey)
      if (!counterMounted.current || scope !== counterScope.current || property !== getCurrentProperty()) return
      counterKeys.current.delete(draftKey)
      navigate(`/billing/${encodeURIComponent(result.folio)}`)
    } catch (error) {
      if (counterMounted.current && scope === counterScope.current && property === getCurrentProperty()) setCounterError(serverError(error))
    } finally {
      if (counterMounted.current && scope === counterScope.current && property === getCurrentProperty()) setCounterBusy(false)
    }
  }
  const selectedCounterCategory = counterOptions?.rows.find((row) => row.name === counterDraft.income_category)
  const counterField = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50"

  const load = useCallback(() => {
    listResource("Folio", {
      fields: [
        "name", "guest_name", "reservation", "status", "invoice_number",
        "grand_total", "payments_total", "balance",
      ],
      filters: [["property", "=", getCurrentProperty()]],
      orderBy: "modified desc",
    }).then(setFolios)
    // departed guests who still owe: the desk chases these, not credit control
    call<GuestOwing[]>("kamra.receivables.guests_owing", { property: getCurrentProperty() })
      .then(setOwing).catch(() => setOwing([]))
    auditHistory(getCurrentProperty(), 8)
      .then(setAuditRuns)
      .catch(() => setAuditRuns([]))
  }, [])

  useEffect(load, [load])

  return (
    <div className="space-y-4">
      {canCounterBill && <Card>
        <CardHeader>
          <div><CardTitle>{t("Counter income")}</CardTitle><p className="mt-1 text-sm text-zinc-500">{t("Create a standalone bill for laundry, parking or other incidental income. Record money received separately after checking the actual receipt.")}</p></div>
          <Button variant={showCounter ? "outline" : "primary"} disabled={counterBusy} onClick={() => setShowCounter((value) => !value)}><Plus className="size-4" />{t(showCounter ? "Hide counter form" : "New counter bill")}</Button>
        </CardHeader>
        {showCounter && <CardContent>
          <form onSubmit={(event) => void submitCounter(event)} className="space-y-4">
            <p className="rounded-lg border border-sky-200 bg-sky-50 p-3 text-sm text-sky-950">{t("Creating this bill records a charge only. It does not mark the bill paid or move money.")}</p>
            {counterError && <p role="alert" className="text-sm text-rose-700">{t(counterError)}</p>}
            {counterLoading && <p role="status" className="text-sm text-zinc-500">{t("Loading income categories…")}</p>}
            <fieldset disabled={counterBusy || counterLoading} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <label className="space-y-1 text-sm"><span className="font-medium">{t("Income description")}</span><input required maxLength={140} aria-label={t("Income description")} className={counterField} value={counterDraft.description} placeholder={t("For example, laundry service or parking fee")} onChange={(event) => setCounterDraft({ ...counterDraft, description: event.target.value })} /></label>
              <label className="space-y-1 text-sm"><span className="font-medium">{t("Amount before tax")} {counterOptions?.currency}</span><input required inputMode="decimal" pattern="\d+(\.\d{1,2})?" aria-label={t("Amount before tax")} className={counterField} value={counterDraft.amount} onChange={(event) => setCounterDraft({ ...counterDraft, amount: event.target.value })} /></label>
              <label className="space-y-1 text-sm"><span className="font-medium">{t("Income category")}</span><select required aria-label={t("Income category")} className={counterField} value={counterDraft.income_category} onChange={(event) => setCounterDraft({ ...counterDraft, income_category: event.target.value, tax_rate: "" })}><option value="">{t("Choose an existing income category")}</option>{counterOptions?.rows.map((row) => <option key={row.name} value={row.name}>{row.description} · {row.name}{row.revenue_group ? ` · ${row.revenue_group}` : ""}</option>)}</select></label>
              <label className="space-y-1 text-sm"><span className="font-medium">{t("Buyer name (optional)")}</span><input maxLength={140} aria-label={t("Buyer name (optional)")} className={counterField} value={counterDraft.bill_to_name} onChange={(event) => setCounterDraft({ ...counterDraft, bill_to_name: event.target.value })} /></label>
              <label className="space-y-1 text-sm"><span className="font-medium">{t("Tax rate")}</span><select aria-label={t("Counter income tax rate")} className={counterField} value={counterDraft.tax_rate} onChange={(event) => setCounterDraft({ ...counterDraft, tax_rate: event.target.value })}><option value="">{t("Use category default")}{selectedCounterCategory ? ` (${selectedCounterCategory.default_tax_rate}%)` : ""}</option>{counterOptions?.tax_rates.map((rate) => <option key={rate} value={rate}>{rate}%</option>)}</select></label>
            </fieldset>
            {counterOptions && !counterOptions.rows.length && <p className="text-sm text-amber-800">{t("No income categories are available. Configure an enabled revenue transaction code for this property first.")}</p>}
            <p className="text-xs text-zinc-500">{t("The selected category and the property's existing tax rules determine the final tax and total. The next screen shows the unpaid bill and the existing Record a payment action.")}</p>
            <Button type="submit" disabled={counterBusy || counterLoading || !counterOptions?.rows.length}>{t(counterBusy ? "Creating bill…" : "Create unpaid counter bill")}</Button>
          </form>
        </CardContent>}
      </Card>}
      <Card>
        <CardHeader>
          <div>
            <CardTitle>{t("Night Audit")}</CardTitle>
            <p className="mt-0.5 text-xs text-zinc-400">
              {t("Clear what is open, post room and tax, roll the business date and print the audit pack. Runs automatically every night at the time set in Settings.")}
            </p>
          </div>
          <Button onClick={() => navigate(`/end-of-day/${encodeURIComponent(getCurrentProperty())}`)}>
            <MoonStar className="size-4" aria-hidden />
            {t("Open Night Audit")}
          </Button>
        </CardHeader>
        {auditRuns.length > 0 && (
          <CardContent className="pt-0">
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-xs font-medium uppercase tracking-wider text-zinc-400">
                {t("Recent runs")}
              </span>
              <button type="button" className="text-xs text-brand-700 hover:underline" onClick={() => navigate("/end-of-day")}>
                {t("All audits")}
              </button>
            </div>
            <ul className="divide-y divide-zinc-100 text-sm">
              {auditRuns.map((r) => (
                <li
                  key={r.name}
                  className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 py-1.5"
                >
                  <span className="w-28 font-medium">
                    {fmtDate(r.business_date)}
                  </span>
                  <span className="flex-1 text-zinc-500">
                    {tn(Number(r.room_charges_posted) || 0, "{n} night", "{n} nights")}
                    {` · ${cur()}${inr(r.amount_posted)} · `}
                    {tn(Number(r.folios_opened) || 0, "{n} folio", "{n} folios")}
                    {" · "}
                    {tn(Number(r.no_shows_flagged) || 0, "{n} no-show", "{n} no-shows")}
                    {Number(r.late_arrivals_held) > 0 &&
                      ` · ${t("{n} late arrival(s) held", { n: Number(r.late_arrivals_held) })}`}
                    {Number(r.exceptions) > 0 &&
                      ` · ${t("{n} exception(s)", { n: Number(r.exceptions) })}`}
                  </span>
                  <span className="text-xs text-zinc-400">
                    {t("ran {when}", { when: fmtWhen(r.creation) })}
                  </span>
                  {r.has_pack ? (
                    <button
                      type="button"
                      className="text-xs text-brand-700 hover:underline"
                      onClick={() => navigate(`/end-of-day/pack/${encodeURIComponent(r.name)}`)}
                    >
                      {t("View audit pack")}
                    </button>
                  ) : (
                    <span className="text-xs text-zinc-300">{t("No pack")}</span>
                  )}
                </li>
              ))}
            </ul>
          </CardContent>
        )}
      </Card>

      <Card>
        <CardHeader>
          <div>
            <CardTitle>{t("Cashier till")}</CardTitle>
            <p className="mt-0.5 text-xs text-zinc-400">
              {t("Open your till, reconcile cash and close the session under Finance → Cashier. Collections live there now.")}
            </p>
          </div>
          <Button variant="outline" onClick={() => navigate("/cashier")}>
            {t("Open My Till")}
          </Button>
        </CardHeader>
      </Card>

      {owing.length ? (
        <Card>
          <CardHeader>
            <div>
              <CardTitle>{t("Guests left owing")}</CardTitle>
              <p className="mt-0.5 text-xs text-zinc-400">{t("Departed stays with a balance. Open the folio to take the payment or move it to a company.")}</p>
            </div>
          </CardHeader>
          <CardContent>
            <DataTable<GuestOwing>
              id="billing.guests_owing" exportName="guests-left-owing" rows={owing} rowKey={(g) => g.folio}
              onRowClick={(g) => navigate(`/billing/${encodeURIComponent(g.folio)}`)}
              columns={[
                { key: "guest_name", label: t("Guest"), render: (g) => <span className="font-medium">{g.guest_name}</span> },
                { key: "reservation", label: t("Booking"), render: (g) => <span className="font-mono text-xs">{g.reservation}</span> },
                { key: "check_in_date", label: t("Stay"), render: (g) => <span className="text-xs text-zinc-500">{g.check_in_date} → {g.check_out_date}</span> },
                { key: "status", label: t("Status"), render: (g) => <span className="text-xs">{t(g.status)}</span> },
                { key: "balance", label: t("Owed"), align: "right", render: (g) => <span className="font-medium">{fmtMoney(g.balance)}</span> },
              ]}
            />
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>{t("Folios")}</CardTitle>
          <span className="text-xs text-zinc-400">
            {t("Click a folio to post charges, settle and print the GST invoice")}
          </span>
        </CardHeader>
        <CardContent>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-zinc-200 text-left text-xs font-medium uppercase tracking-wider text-zinc-500">
                  <th className="py-2 pr-4">{t("Folio")}</th>
                  <th className="py-2 pr-4">{t("Guest")}</th>
                  <th className="py-2 pr-4">{t("Status")}</th>
                  <th className="py-2 pr-4">{t("Invoice")}</th>
                  <th className="py-2 pr-4">{t("Total {cur}", { cur: cur() })}</th>
                  <th className="py-2 pr-4">{t("Paid {cur}", { cur: cur() })}</th>
                  <th className="py-2 pr-4">{t("Balance {cur}", { cur: cur() })}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {folios.map((f) => (
                  <tr
                    key={f.name}
                    className="cursor-pointer hover:bg-zinc-50"
                    onClick={() => navigate(`/billing/${encodeURIComponent(f.name)}`)}
                  >
                    <td className="py-2.5 pr-4 font-medium">{f.name}</td>
                    <td className="py-2.5 pr-4">{String(f.guest_name ?? "-")}</td>
                    <td className="py-2.5 pr-4">
                      <Badge tone={f.status === "Open" ? "amber" : "green"}>
                        {t(String(f.status))}
                      </Badge>
                    </td>
                    <td className="py-2.5 pr-4 text-zinc-500">
                      {String(f.invoice_number ?? "-")}
                    </td>
                    <td className="py-2.5 pr-4">{cur()}{inr(f.grand_total)}</td>
                    <td className="py-2.5 pr-4">{cur()}{inr(f.payments_total)}</td>
                    <td className="py-2.5 pr-4 font-medium">
                      {Number(f.balance) > 0 ? (
                        <span className="text-amber-600">{cur()}{inr(f.balance)}</span>
                      ) : (
                        <span className="text-emerald-600">{cur()}0</span>
                      )}
                    </td>
                  </tr>
                ))}
                {folios.length === 0 && (
                  <tr>
                    <td colSpan={7} className="py-6 text-center text-zinc-400">
                      {t("No folios yet - they open automatically at check-in.")}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
