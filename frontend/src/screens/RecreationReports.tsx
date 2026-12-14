/** Recreation reports (#877): attendance, utilisation, revenue by
 *  facility, treatment and therapist, membership sales, walk-in revenue,
 *  complimentary guest access, memberships expiring and one customer's
 *  visits. Each money line opens its receipt or the guest folio. */

import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { call, serverError } from "../lib/api"
import { fmtMoney } from "../lib/money"
import { todayPlus } from "../lib/stay"
import { useT } from "../lib/i18n"
import { DataTable, type Column } from "../components/ui/data-table"

type Row = Record<string, string | number | boolean | null>
interface Result { rows: Row[]; lines?: Row[]; totals: Record<string, number | null> }
interface Found { kind: string; customer?: string; label: string; detail: string | null }

const REPORTS = [
  "attendance", "utilisation", "revenue_facility", "revenue_treatment", "revenue_therapist",
  "memberships", "walk_in", "complimentary", "expiring", "history",
] as const
type Report = typeof REPORTS[number]

const inputCls = "rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm"

export default function RecreationReports({ property, facilities, onError, onReceipt }: {
  property: string
  facilities: { name: string; facility_name: string }[]
  onError: (e: string) => void
  onReceipt: (name: string) => void
}) {
  const { t } = useT()
  const today = todayPlus(0)
  const [report, setReport] = useState<Report>("attendance")
  const [from, setFrom] = useState(today.slice(0, 8) + "01")
  const [to, setTo] = useState(today)
  const [facility, setFacility] = useState("")
  const [customer, setCustomer] = useState<Found | null>(null)
  const [q, setQ] = useState("")
  const [found, setFound] = useState<Found[]>([])
  const [data, setData] = useState<Result | null>(null)

  useEffect(() => {
    setData(null)
    if (report === "history" && !customer) return
    let live = true  // a slower answer for the previous report must not land here
    call<Result>("kamra.recreation_reports.get_report", {
      property, report, from_date: from, to_date: to,
      facility: facility || undefined, customer: customer?.customer,
    }).then((d) => { if (live) setData(d) }).catch((e) => { if (live) onError(serverError(e)) })
    return () => { live = false }
  }, [property, report, from, to, facility, customer, onError])

  useEffect(() => {
    if (report !== "history" || q.trim().length < 2) { setFound([]); return }
    call<Found[]>("kamra.recreation.find", { property, q })
      .then((rows) => setFound(rows.filter((r) => r.kind === "customer"))).catch(() => setFound([]))
  }, [property, q, report])

  const titles: Record<Report, string> = {
    attendance: t("Daily attendance"),
    utilisation: t("Facility utilisation"),
    revenue_facility: t("Revenue by facility"),
    revenue_treatment: t("Revenue by treatment"),
    revenue_therapist: t("Revenue by therapist"),
    memberships: t("Membership sales and renewals"),
    walk_in: t("Walk-in revenue"),
    complimentary: t("Complimentary guest access"),
    expiring: t("Memberships expiring"),
    history: t("Customer visit history"),
  }
  const money = (key: string, label: string): Column<Row> => ({
    key, label, align: "right", value: (r) => Number(r[key] ?? 0), render: (r) => fmtMoney(r[key]),
  })
  const col = (key: string, label: string, align?: "right"): Column<Row> => ({ key, label, align })
  const yes = (key: string, label: string): Column<Row> => ({
    key, label, value: (r) => (r[key] ? t("Yes") : t("No")),
  })
  const mins = (key: string, label: string): Column<Row> => ({
    key, label, align: "right", value: (r) => (r[key] == null ? null : Number(r[key])),
  })
  // the record behind a money line: its receipt, or the guest folio
  const record: Column<Row> = {
    key: "record", label: t("Record"),
    value: (r) => String(r.receipt || r.folio || r.ref || ""),
    render: (r) => r.receipt ? (
      <button type="button" className="underline" onClick={() => onReceipt(String(r.receipt))}>
        {t("Receipt")} {String(r.receipt)}
      </button>
    ) : r.folio ? (
      <Link className="underline" to={`/billing/${encodeURIComponent(String(r.folio))}`}>
        {t("Folio")} {String(r.folio)}
      </Link>
    ) : String(r.ref ?? ""),
  }
  const lineCols: Column<Row>[] = [
    col("date", t("Date")), col("facility_name", t("Facility")),
    { key: "item", label: t("Treatment"), value: (r) => String(r.treatment || r.item || "") },
    col("therapist", t("Therapist")), col("who", t("Who")),
    { key: "mode", label: t("Payment"), value: (r) => t(String(r.paid_by || r.mode || "")) },
    money("amount", t("Amount")), record,
  ]
  const groupCols = (label: string): Column<Row>[] => [
    col("label", label), col("count", t("Count"), "right"),
    money("folio", t("Folio")), money("cash", t("Cash")), money("membership", t("Membership")),
    money("amount", t("Amount")),
  ]
  const columns: Record<Report, Column<Row>[]> = {
    attendance: [col("date", t("Date")), col("facility_name", t("Facility")),
      col("visits", t("Visits"), "right"), col("guests", t("Hotel guests"), "right"),
      col("external", t("Outside customers"), "right"), mins("avg_minutes", t("Average minutes"))],
    utilisation: [col("facility_name", t("Facility")), col("capacity", t("Capacity"), "right"),
      col("open_hours", t("Open hours a day"), "right"), col("visits", t("Visits"), "right"),
      col("not_checked_out", t("Not checked out"), "right"), mins("avg_minutes", t("Average minutes")),
      col("occupied_hours", t("Hours inside"), "right"), col("available_hours", t("Hours available"), "right"),
      { key: "utilisation", label: t("Utilisation"), align: "right", value: (r) => Number(r.utilisation),
        render: (r) => `${r.utilisation}%` }],
    revenue_facility: groupCols(t("Facility")),
    revenue_treatment: groupCols(t("Treatment")),
    revenue_therapist: groupCols(t("Therapist")),
    memberships: [col("starts_on", t("Starts")), col("ends_on", t("Ends")), col("sold_on", t("Sold on")),
      col("who", t("Who")), col("plan_name", t("Plan")),
      { key: "kind", label: t("Kind"), value: (r) => t(String(r.kind)) },
      { key: "status", label: t("Status"), value: (r) => t(String(r.status)) },
      money("amount", t("Amount")), yes("paid", t("Paid")), record],
    walk_in: lineCols,
    complimentary: [col("date", t("Date")), col("facility_name", t("Facility")), col("who", t("Who")),
      col("room", t("Room")), mins("minutes", t("Minutes")), money("list_price", t("Price not charged")),
      { ...record, value: (r) => String(r.folio || r.reservation || "") }],
    expiring: [col("ends_on", t("Ends")), col("who", t("Who")), col("plan_name", t("Plan")),
      { key: "status", label: t("Status"), value: (r) => t(String(r.status)) },
      mins("visits_left", t("Visits left")), yes("renewed", t("Renewed")), col("ref", t("Membership"))],
    history: [col("date", t("Date")), col("ended_at", t("Left at")), mins("minutes", t("Minutes")),
      col("facility_name", t("Facility")), col("treatment", t("Treatment")), col("therapist", t("Therapist")),
      { key: "mode", label: t("Payment"), value: (r) => t(String(r.mode)) },
      money("amount", t("Amount")), record],
  }
  const totals = data ? Object.entries(data.totals).filter(([, v]) => v != null) : []
  const totalLabel: Record<string, string> = {
    visits: t("Visits"), guests: t("Hotel guests"), external: t("Outside customers"),
    avg_minutes: t("Average minutes"), occupied_hours: t("Hours inside"),
    available_hours: t("Hours available"), count: t("Count"), folio: t("Folio"), cash: t("Cash"),
    membership: t("Membership"), amount: t("Total"), list_price: t("Price not charged"),
    new: t("New"), renewals: t("Renewals"), new_amount: t("New"), renewal_amount: t("Renewals"),
    unpaid: t("Unpaid"), renewed: t("Renewed"),
  }
  const isMoney = (k: string) => ["folio", "cash", "membership", "amount", "list_price",
    "new_amount", "renewal_amount"].includes(k)
  const slug = `recreation-${report}-${from}-${to}`

  return (
    <div className="space-y-3 rounded-2xl border border-zinc-200 bg-white p-4 text-sm">
      <div className="flex flex-wrap gap-2">
        <select className={inputCls} value={report} aria-label={t("Report")}
          onChange={(e) => setReport(e.target.value as Report)}>
          {REPORTS.map((r) => <option key={r} value={r}>{titles[r]}</option>)}
        </select>
        <input type="date" className={inputCls} value={from} onChange={(e) => setFrom(e.target.value)} aria-label={t("From")} />
        <input type="date" className={inputCls} value={to} onChange={(e) => setTo(e.target.value)} aria-label={t("To")} />
        <select className={inputCls} value={facility} aria-label={t("Facility")}
          onChange={(e) => setFacility(e.target.value)}>
          <option value="">{t("All facilities")}</option>
          {facilities.map((f) => <option key={f.name} value={f.name}>{f.facility_name}</option>)}
        </select>
      </div>
      {report === "history" && (
        <div className="space-y-1">
          {customer ? (
            <p>{customer.label} <button type="button" className="underline" onClick={() => setCustomer(null)}>{t("Change")}</button></p>
          ) : (
            <input className={inputCls + " w-full"} value={q} onChange={(e) => setQ(e.target.value)}
              placeholder={t("Search customer by name or phone")} aria-label={t("Customer")} />
          )}
          {!customer && found.map((f) => (
            <button key={f.customer} type="button" className="block underline"
              onClick={() => { setCustomer(f); setQ("") }}>
              {f.label}{f.detail ? ` (${f.detail})` : ""}
            </button>
          ))}
        </div>
      )}
      {data && (
        <>
          {totals.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {totals.map(([k, v]) => (
                <div key={k} className="rounded-lg border border-zinc-200 px-3 py-2">
                  <div className="text-xs text-zinc-400">{totalLabel[k] ?? k}</div>
                  <div className="font-semibold tabular-nums">{isMoney(k) ? fmtMoney(v) : v}</div>
                </div>
              ))}
            </div>
          )}
          <DataTable id={`recreation-${report}`} columns={columns[report]} rows={data.rows}
            rowKey={(r) => String(r.ref ?? r.label ?? r.facility ?? `${r.date}-${r.facility_name}`)}
            exportName={slug} empty={t("Nothing in this range.")} />
          {data.lines && (
            <>
              <h3 className="font-semibold text-zinc-900">{t("Where the money came from")}</h3>
              <DataTable id="recreation-money-lines" columns={lineCols} rows={data.lines}
                rowKey={(r) => String(r.ref)} exportName={`${slug}-lines`} />
            </>
          )}
        </>
      )}
    </div>
  )
}
