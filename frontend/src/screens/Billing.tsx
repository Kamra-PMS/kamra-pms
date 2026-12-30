
import { useCallback, useEffect, useState } from "react"
import { MoonStar } from "lucide-react"
import { useNavigate } from "react-router-dom"
import { call, getCurrentProperty } from "../lib/api"
import { listResource, type Row } from "../lib/resource"
import { auditHistory, type RunRow } from "../lib/eod"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import { cur, fmtMoney, moneyLocale, fmtAmount } from "../lib/money"
import { DataTable } from "../components/ui/data-table"
import { useT, uiDateLocale } from "../lib/i18n"
import { HouseAccountsCard } from "../components/DeskExtras"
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
      <h1 className="text-xl font-semibold text-zinc-900">{t("Billing")}</h1>

      {owing.length ? (
        <Card>
          <CardHeader>
            <div>
              <CardTitle>{t("Guests left owing")}</CardTitle>
              <p className="mt-0.5 text-xs text-zinc-500">{t("Departed stays with a balance. Open the folio to take the payment or move it to a company.")}</p>
            </div>
          </CardHeader>
          <CardContent>
            <DataTable<GuestOwing>
              id="billing.guests_owing" exportName="guests-left-owing" rows={owing} rowKey={(g) => g.folio}
              onRowClick={(g) => navigate(`/billing/${encodeURIComponent(g.folio)}`)}
              columns={[
                { key: "guest_name", label: t("Guest"), render: (g) => <span className="whitespace-nowrap font-medium">{g.guest_name}</span> },
                { key: "reservation", label: t("Booking"), render: (g) => <span className="whitespace-nowrap font-mono text-xs">{g.reservation}</span> },
                { key: "check_in_date", label: t("Stay"), render: (g) => <span className="whitespace-nowrap text-xs text-zinc-500">{fmtDate(g.check_in_date)} – {fmtDate(g.check_out_date)}</span> },
                { key: "status", label: t("Status"), render: (g) => <span className="text-xs">{t(g.status)}</span> },
                { key: "balance", label: t("Owed"), align: "right", render: (g) => <span className="font-medium">{fmtMoney(g.balance)}</span> },
              ]}
            />
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardHeader>
          <div>
            <CardTitle>{t("Folios")}</CardTitle>
            <p className="mt-0.5 text-xs text-zinc-500">
              {t("Click a folio to post charges, settle and print the GST invoice")}
            </p>
          </div>
        </CardHeader>
        <CardContent>
          <DataTable<Row>
            id="billing.folios" exportName="folios" rows={folios} rowKey={(f) => f.name}
            onRowClick={(f) => navigate(`/billing/${encodeURIComponent(f.name)}`)}
            empty={t("No folios yet - they open automatically at check-in.")}
            columns={[
              { key: "name", label: t("Folio"), render: (f) => <span className="whitespace-nowrap font-medium">{f.name}</span> },
              { key: "guest_name", label: t("Guest"), render: (f) => String(f.guest_name ?? "-") },
              { key: "status", label: t("Status"), render: (f) => (
                <Badge tone={f.status === "Open" ? "amber" : "green"}>{t(String(f.status))}</Badge>
              ) },
              { key: "invoice_number", label: t("Invoice"), render: (f) => <span className="whitespace-nowrap text-zinc-500">{String(f.invoice_number ?? "-")}</span> },
              { key: "grand_total", label: t("Total {cur}", { cur: cur() }), align: "right", value: (f) => Number(f.grand_total) || 0, render: (f) => inr(f.grand_total) },
              { key: "payments_total", label: t("Paid {cur}", { cur: cur() }), align: "right", value: (f) => Number(f.payments_total) || 0, render: (f) => inr(f.payments_total) },
              { key: "balance", label: t("Balance {cur}", { cur: cur() }), align: "right", value: (f) => Number(f.balance) || 0, render: (f) => (
                <span className={Number(f.balance) > 0 ? "font-medium text-amber-800" : "text-zinc-500"}>{inr(f.balance)}</span>
              ) },
            ]}
          />
        </CardContent>
      </Card>

      <HouseAccountsCard />

      <Card>
        <CardHeader className="pb-5">
          <div>
            <CardTitle>{t("Cashier till")}</CardTitle>
            <p className="mt-0.5 text-xs text-zinc-500">
              {t("Open your till, reconcile cash and close the session under Finance → Cashier. Collections live there now.")}
            </p>
          </div>
          <Button variant="outline" onClick={() => navigate("/cashier")}>
            {t("Open My Till")}
          </Button>
        </CardHeader>
      </Card>

      <Card>
        <CardHeader>
          <div>
            <CardTitle>{t("Night Audit")}</CardTitle>
            <p className="mt-0.5 text-xs text-zinc-500">
              {t("Clear what is open, post room and tax, roll the business date and print the audit pack. Runs automatically every night at the time set in Settings.")}
            </p>
          </div>
          <Button onClick={() => navigate(`/end-of-day/${encodeURIComponent(getCurrentProperty())}`)}>
            <MoonStar className="size-4" aria-hidden />
            {t("Open Night Audit")}
          </Button>
        </CardHeader>
        {auditRuns.length > 0 && (
          <CardContent>
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-xs font-medium text-zinc-500">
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
                  <span className="w-full font-medium sm:w-28">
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
                  <span className="text-xs text-zinc-500">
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
                    <span className="text-xs text-zinc-500">{t("No pack")}</span>
                  )}
                </li>
              ))}
            </ul>
          </CardContent>
        )}
      </Card>
    </div>
  )
}
