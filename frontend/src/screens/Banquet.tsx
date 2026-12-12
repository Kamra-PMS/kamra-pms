/*  Banquets - the sales desk.

    Three things a banquet manager does before lunch: chase what's gone
    quiet, look at where the month is landing, and open a new enquiry. So
    this screen is the reminder list, the month-by-month board and the
    pipeline, with the enquiry form one click away. Each function opens on
    its own sheet at /banquet/:name. */

import { useCallback, useEffect, useMemo, useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import {
  AlertTriangle,
  CalendarDays,
  PartyPopper,
  Plus,
  Search,
  TrendingUp,
} from "lucide-react"

import {
  banquet,
  type AvailabilityVenue,
  type EquipmentCalendar,
  type BanquetPipeline,
  type BanquetTemplate,
  type FunctionStatus,
  type ReminderRow,
} from "../lib/api"
import { listResource, serverError, type Row } from "../lib/resource"
import { Button } from "../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card"
import { Sheet } from "../components/ui/sheet"
import {
  Empty,
  ErrorNote,
  EVENT_TYPES,
  Field,
  inputCls,
  inr,
  monthName,
  Select,
  SESSION_HOURS,
  SESSIONS,
  SOURCES,
  Stat,
  StatusPill,
  STATUSES,
  today,
} from "./banquet/shared"
import { useT, t as translate } from "../lib/i18n"


type Tab = "today" | "pipeline" | "functions" | "equipment"

interface FunctionRow extends Row {
  customer_name: string
  venue: string
  event_type: string
  status: FunctionStatus
  event_date: string
  end_date: string | null
  attendees: number
  pax_guaranteed: number
  grand_total: number
  balance_due: number
  follow_up_date: string | null
  company: string | null
  sales_owner: string | null
  quote_sent_on: string | null
  quote_emailed_on: string | null
  customer_confirm_outcome: string | null
  contract_signed_on: string | null
}

/** A quote has gone out and the guest hasn't answered yet. */
const awaiting = (r: FunctionRow) =>
  (r.status === "Enquiry" || r.status === "Tentative") &&
  !!(r.quote_emailed_on || r.quote_sent_on) && !r.customer_confirm_outcome

export default function Banquet() {
  const { t } = useT()
  const navigate = useNavigate()
  const [tab, setTab] = useState<Tab>("today")
  const [error, setError] = useState<string | null>(null)
  const [reminders, setReminders] = useState<ReminderRow[] | null>(null)
  const [pipeline, setPipeline] = useState<BanquetPipeline | null>(null)
  // "" = the next six months from the 1st
  const [fromDate, setFromDate] = useState("")
  const [toDate, setToDate] = useState("")
  const [rows, setRows] = useState<FunctionRow[] | null>(null)
  const [query, setQuery] = useState("")
  const [statusFilter, setStatusFilter] = useState("")
  const [enquiry, setEnquiry] = useState(false)
  // the diary and the month grid send an open slot here as query params;
  // without this the click was a dead end
  const [params, setParams] = useSearchParams()
  const slot = params.get("venue")
    ? {
        venue: params.get("venue") ?? "",
        date: params.get("date") ?? today(),
        session: params.get("session") ?? "Evening",
      }
    : null
  useEffect(() => {
    if (slot) setEnquiry(true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params])

  const load = useCallback(() => {
    banquet
      .reminders(60)
      .then((r) => setReminders(r.functions))
      .catch((e) => setError(serverError(e)))
    listResource("Venue Booking", {
      fields: [
        "name",
        "customer_name",
        "venue",
        "event_type",
        "status",
        "event_date",
        "end_date",
        "attendees",
        "pax_guaranteed",
        "grand_total",
        "balance_due",
        "follow_up_date",
        "company",
        "sales_owner",
        "quote_sent_on",
        "quote_emailed_on",
        "customer_confirm_outcome",
        "contract_signed_on",
      ],
      orderBy: "event_date asc",
      limit: 300,
    })
      .then((r) => setRows(r as unknown as FunctionRow[]))
      .catch((e) => setError(serverError(e)))
  }, [])
  useEffect(load, [load])
  useEffect(() => {
    banquet
      .pipeline(fromDate && toDate ? { from_date: fromDate, to_date: toDate } : { months: 6 })
      .then(setPipeline)
      .catch((e) => setError(serverError(e)))
  }, [fromDate, toDate])

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (rows ?? []).filter(
      (r) =>
        (!statusFilter || (statusFilter === "awaiting" ? awaiting(r) : r.status === statusFilter)) &&
        (!q ||
          r.customer_name?.toLowerCase().includes(q) ||
          r.name.toLowerCase().includes(q) ||
          r.venue?.toLowerCase().includes(q) ||
          (r.company ?? "").toLowerCase().includes(q)),
    )
  }, [rows, query, statusFilter])

  const urgent = (reminders ?? []).filter((f) =>
    f.alerts.some((a) => a.urgency === "high"),
  )

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-semibold">
            <PartyPopper className="size-5 text-violet-600" />
            {t("Banquets")}
          </h1>
          <p className="mt-0.5 text-sm text-zinc-400">
            {t("Function prospecting through to the event order - enquiry, quotation, contract, and the day itself.")}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" onClick={() => navigate("/banquet-diary")}>
            <CalendarDays className="size-4" />
            {t("Diary")}
          </Button>
          <Button onClick={() => setEnquiry(true)}>
            <Plus className="size-4" />
            {t("New enquiry")}
          </Button>
        </div>
      </div>

      <ErrorNote error={error} />

      {pipeline && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Stat
            label={t("Confirmed, 6 months")}
            value={inr(pipeline.totals.confirmed_value)}
            sub={t("{n} functions on the books", { n: pipeline.totals.functions })}
          />
          <Stat
            label={t("Still in play")}
            value={inr(pipeline.totals.pipeline_value)}
            sub={pipeline.totals.weighted_value != null
              ? t("Enquiries and tentative holds · {v} weighted", { v: inr(pipeline.totals.weighted_value) })
              : t("Enquiries and tentative holds")}
            tone="text-amber-700"
          />
          <Stat
            label={t("Outstanding")}
            value={inr(pipeline.totals.outstanding)}
            sub={t("Confirmed but unpaid")}
            tone={pipeline.totals.outstanding ? "text-rose-700" : ""}
          />
          <Stat
            label={t("Conversion")}
            value={
              pipeline.totals.conversion_rate === null
                ? "-"
                : `${pipeline.totals.conversion_rate}%`
            }
            sub={t("Of everything decided")}
          />
        </div>
      )}

      <div className="flex gap-1 border-b border-zinc-200">
        {(
          [
            ["today", t("Needs chasing{urgent}", { urgent: urgent.length ? ` (${urgent.length})` : "" })],
            ["pipeline", t("Month by month")],
            ["functions", t("All functions")],
            ["equipment", t("Equipment")],
          ] as [Tab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={
              "-mb-px border-b-2 px-3 py-2 text-sm font-medium transition-colors " +
              (tab === id
                ? "border-brand-600 text-brand-700"
                : "border-transparent text-zinc-500 hover:text-zinc-800")
            }
          >
            {translate(label)}
          </button>
        ))}
      </div>

      {tab === "today" && (
        <RemindersBoard
          rows={reminders}
          onOpen={(fn) => navigate(`/banquet/${encodeURIComponent(fn)}`)}
        />
      )}

      {tab === "pipeline" && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="date"
              aria-label={t("From")}
              className="rounded-lg border border-zinc-300 px-2 py-1.5 text-sm"
              value={fromDate}
              onChange={(e) => setFromDate(e.target.value)}
            />
            <span className="text-sm text-zinc-400">→</span>
            <input
              type="date"
              aria-label={t("To")}
              className="rounded-lg border border-zinc-300 px-2 py-1.5 text-sm"
              value={toDate}
              min={fromDate || undefined}
              onChange={(e) => setToDate(e.target.value)}
            />
          </div>
          <PipelineBoard data={pipeline} />
        </>
      )}

      {tab === "functions" && (
        <Card>
          <CardHeader>
            <CardTitle>{t("All functions")}</CardTitle>
            <div className="flex flex-wrap items-center gap-1.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-zinc-400" />
                <input
                  className={inputCls + " !w-52 pl-8"}
                  placeholder={t("Customer, company, hall…")}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </div>
              <select
                className={inputCls + " !w-auto"}
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="">{t("All statuses")}</option>
                <option value="awaiting">{t("Awaiting guest response")}</option>
                {STATUSES.map((s) => (
                  <option key={s} value={s}>{translate(s)}</option>
                ))}
              </select>
            </div>
          </CardHeader>
          <CardContent>
            {visible.length === 0 ? (
              <Empty>
                {rows === null
                  ? t("Loading…")
                  : t("Nothing here yet - start with a new enquiry.")}
              </Empty>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-zinc-200 text-left text-xs uppercase tracking-wider text-zinc-400">
                      <th className="py-2 pr-3 font-medium">{t("Date")}</th>
                      <th className="py-2 pr-3 font-medium">{t("Customer")}</th>
                      <th className="py-2 pr-3 font-medium">{t("Hall")}</th>
                      <th className="py-2 pr-3 font-medium">{t("Type")}</th>
                      <th className="py-2 pr-3 text-right font-medium">{t("Pax")}</th>
                      <th className="py-2 pr-3 text-right font-medium">{t("Value")}</th>
                      <th className="py-2 pr-3 text-right font-medium">{t("Due")}</th>
                      <th className="py-2 pr-3 font-medium">{t("Status")}</th>
                      <th className="py-2 pr-3 font-medium">{t("Guest response")}</th>
                      <th className="py-2 font-medium">{t("Contract")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((r) => (
                      <tr
                        key={r.name}
                        onClick={() =>
                          navigate(`/banquet/${encodeURIComponent(r.name)}`)
                        }
                        className="cursor-pointer border-b border-zinc-100 hover:bg-zinc-50"
                      >
                        <td className="py-2 pr-3 whitespace-nowrap tabular-nums">
                          {r.event_date}
                          {r.end_date && r.end_date !== r.event_date && (
                            <span className="text-zinc-400"> → {r.end_date}</span>
                          )}
                        </td>
                        <td className="py-2 pr-3">
                          <div className="font-medium">{r.customer_name}</div>
                          {r.company && (
                            <div className="text-xs text-zinc-400">
                              {r.company}
                            </div>
                          )}
                        </td>
                        <td className="py-2 pr-3 text-zinc-600">{r.venue}</td>
                        <td className="py-2 pr-3 text-zinc-600">
                          {translate(r.event_type)}
                        </td>
                        <td className="py-2 pr-3 text-right tabular-nums">
                          {r.pax_guaranteed || r.attendees || "-"}
                        </td>
                        <td className="py-2 pr-3 text-right tabular-nums">
                          {inr(r.grand_total)}
                        </td>
                        <td
                          className={
                            "py-2 pr-3 text-right tabular-nums " +
                            (r.balance_due > 0 ? "text-rose-700" : "text-zinc-400")
                          }
                        >
                          {inr(r.balance_due)}
                        </td>
                        <td className="py-2 pr-3">
                          <StatusPill status={r.status} />
                        </td>
                        <td className="py-2 pr-3 text-xs">
                          {awaiting(r) ? (
                            <span className="rounded bg-amber-50 px-1.5 py-0.5 font-medium text-amber-800">{t("Awaiting response")}</span>
                          ) : r.customer_confirm_outcome ? (
                            <span className="text-zinc-500">{translate(r.customer_confirm_outcome)}</span>
                          ) : null}
                        </td>
                        <td className="py-2 text-xs whitespace-nowrap">
                          {r.contract_signed_on ? (
                            <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-medium text-emerald-800">
                              {t("Signed {date}", { date: r.contract_signed_on })}
                            </span>
                          ) : r.status === "Confirmed" ? (
                            <span className="text-amber-700">{t("Not signed")}</span>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {tab === "equipment" && <EquipmentBoard onOpen={(fn) => navigate(`/banquet/${encodeURIComponent(fn)}`)} />}

      {enquiry && (
        <EnquirySheet
          slot={slot}
          onClose={() => {
            setEnquiry(false)
            if (slot) setParams({}, { replace: true })
          }}
          onCreated={(fn) => {
            setEnquiry(false)
            navigate(`/banquet/${encodeURIComponent(fn)}`)
          }}
        />
      )}
    </div>
  )
}

/* ── what needs chasing ───────────────────────────────────────────────── */

function RemindersBoard({
  rows,
  onOpen,
}: {
  rows: ReminderRow[] | null
  onOpen: (fn: string) => void
}) {
  const { t } = useT()
  if (rows === null) return <Empty>{t("Loading…")}</Empty>
  if (rows.length === 0)
    return (
      <Card>
        <CardContent>
          <Empty>
            {t("Nothing is waiting on you - every follow-up, hold and payment is current.")}
          </Empty>
        </CardContent>
      </Card>
    )
  return (
    <div className="space-y-2">
      {rows.map((f) => {
        const high = f.alerts.some((a) => a.urgency === "high")
        return (
          <button
            key={f.function}
            onClick={() => onOpen(f.function)}
            className={
              "flex w-full items-start gap-3 rounded-xl border bg-white px-4 py-3 text-left " +
              "transition-colors hover:bg-zinc-50 " +
              (high ? "border-amber-300" : "border-zinc-200")
            }
          >
            <AlertTriangle
              className={
                "mt-0.5 size-4 shrink-0 " +
                (high ? "text-amber-600" : "text-zinc-300")
              }
            />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{f.customer_name}</span>
                <StatusPill status={f.status} />
                <span className="text-xs text-zinc-400">
                  {f.venue} · {f.event_date}
                </span>
              </div>
              <ul className="mt-1 space-y-0.5">
                {f.alerts.map((a, i) => (
                  <li
                    key={i}
                    className={
                      "text-sm " +
                      (a.urgency === "high" ? "text-amber-800" : "text-zinc-500")
                    }
                  >
                    {translate(a.message)}
                  </li>
                ))}
              </ul>
            </div>
            <div className="shrink-0 text-right text-sm tabular-nums">
              <div>{inr(f.grand_total)}</div>
              {f.balance_due > 0 && (
                <div className="text-xs text-rose-700">
                  {inr(f.balance_due)} {t("due")}
                </div>
              )}
            </div>
          </button>
        )
      })}
    </div>
  )
}

/* ── month by month ───────────────────────────────────────────────────── */

function PipelineBoard({ data }: { data: BanquetPipeline | null }) {
  const { t, tn } = useT()
  if (!data) return <Empty>{t("Loading…")}</Empty>
  const peak = Math.max(
    1,
    ...data.months.map((m) => m.confirmed_value + m.pipeline_value),
  )
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>
            <span className="inline-flex items-center gap-1.5">
              <TrendingUp className="size-4" />
              {t("Where the months are landing")}
            </span>
          </CardTitle>
          <span className="text-xs text-zinc-400">
            {data.from} → {data.to}, {t("by event date")}
          </span>
        </CardHeader>
        <CardContent>
          {data.months.length === 0 ? (
            <Empty>{t("No functions in this window.")}</Empty>
          ) : (
            <div className="space-y-3">
              {data.months.map((m) => (
                <div key={m.month}>
                  <div className="flex items-baseline justify-between text-sm">
                    <span className="font-medium">{monthName(m.month)}</span>
                    <span className="tabular-nums text-zinc-500">
                      {inr(m.confirmed_value)} {t("confirmed")}
                      {m.pipeline_value > 0 && (
                        <span className="text-amber-700">
                          {" "}
                          + {inr(m.pipeline_value)} {t("in play")}
                        </span>
                      )}
                      <span className="text-zinc-400">
                        {" "}
                        · {tn(m.count, "{n} function", "{n} functions")} · {t("{pax} pax", { pax: m.pax })}
                      </span>
                    </span>
                  </div>
                  <div className="mt-1 flex h-2.5 overflow-hidden rounded-full bg-zinc-100">
                    <div
                      className="bg-emerald-500"
                      style={{
                        width: `${(m.confirmed_value / peak) * 100}%`,
                      }}
                    />
                    <div
                      className="bg-amber-400"
                      style={{ width: `${(m.pipeline_value / peak) * 100}%` }}
                    />
                  </div>
                  {m.outstanding > 0 && (
                    <p className="mt-0.5 text-xs text-rose-700">
                      {t("{amount} still to collect", { amount: inr(m.outstanding) })}
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">
        <BreakdownCard title={t("By status")} rows={data.by_status} />
        <BreakdownCard title={t("By event type")} rows={data.by_event_type} />
        <BreakdownCard title={t("By hall")} rows={data.by_venue} />
      </div>

      {data.lost_reasons.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>{t("Why business went away")}</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="space-y-1 text-sm">
              {data.lost_reasons.map((r) => (
                <li key={r.reason} className="flex justify-between gap-3">
                  <span className="text-zinc-600">{r.reason}</span>
                  <span className="tabular-nums text-zinc-400">{r.count}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
    </div>
  )
}

function BreakdownCard({
  title,
  rows,
}: {
  title: string
  rows: BanquetPipeline["by_status"]
}) {
  const { t } = useT()
  const peak = Math.max(1, ...rows.map((r) => r.value))
  return (
    <Card>
      <CardHeader>
        <CardTitle>{translate(title)}</CardTitle>
      </CardHeader>
      <CardContent>
        {rows.length === 0 ? (
          <Empty>{t("Nothing yet.")}</Empty>
        ) : (
          <ul className="space-y-2">
            {rows.map((r) => (
              <li key={r.key}>
                <div className="flex justify-between text-sm">
                  <span className="truncate text-zinc-600">{r.key}</span>
                  <span className="shrink-0 tabular-nums">
                    {inr(r.value)}{" "}
                    <span className="text-zinc-400">({r.count})</span>
                  </span>
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-zinc-100">
                  <div
                    className="h-full bg-brand-600"
                    style={{ width: `${(r.value / peak) * 100}%` }}
                  />
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}

/* ── the new enquiry ──────────────────────────────────────────────────── */

function EnquirySheet({
  slot,
  onClose,
  onCreated,
}: {
  /** A hall, day and session picked straight off the diary. */
  slot: { venue: string; date: string; session: string } | null
  onClose: () => void
  onCreated: (fn: string) => void
}) {
  const { t } = useT()
  const [form, setForm] = useState({
    customer_name: "",
    customer_phone: "",
    customer_email: "",
    company: "",
    event_type: "Wedding",
    event_date: slot?.date ?? today(),
    end_date: "",
    session: slot?.session ?? "Evening",
    start_time: "19:00",
    end_time: "23:00",
    attendees: "",
    venue: slot?.venue ?? "",
    source: "Phone",
    requirements: "",
  })
  const [avail, setAvail] = useState<AvailabilityVenue[] | null>(null)
  const [companies, setCompanies] = useState<Row[]>([])
  const [templates, setTemplates] = useState<BanquetTemplate[]>([])
  const [template, setTemplate] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const set = (k: keyof typeof form, v: string) =>
    setForm((f) => ({ ...f, [k]: v }))

  const custom = form.session === "Custom Hours"
  // the window an availability check should ask about, and the times the
  // enquiry is saved with - the session owns both unless it's custom
  const [from, to] = custom
    ? [form.start_time, form.end_time]
    : (SESSION_HOURS[form.session] ?? ["", ""])

  useEffect(() => {
    listResource("Corporate Account", { fields: ["name", "company_name"], limit: 200 })
      .then(setCompanies)
      .catch(() => {})
    banquet.catalogue().then((c) => setTemplates(c.templates ?? [])).catch(() => {})
  }, [])

  // a template fills the form; anything typed afterwards still wins
  function pickTemplate(name: string) {
    setTemplate(name)
    const tpl = templates.find((x) => x.name === name)
    if (!tpl) return
    const s = tpl.setup
    setForm((f) => ({
      ...f,
      event_type: tpl.event_type || f.event_type,
      session: String(s.session || f.session),
      start_time: s.start_time ? String(s.start_time).slice(0, 5) : f.start_time,
      end_time: s.end_time ? String(s.end_time).slice(0, 5) : f.end_time,
      attendees: s.attendees ? String(s.attendees) : f.attendees,
      requirements: f.requirements || String(s.requirements ?? ""),
      venue: tpl.venue || f.venue,
    }))
  }

  // the halls free for these dates re-check themselves as the date, hours
  // and pax move - picking a booked hall shouldn't be possible by accident
  useEffect(() => {
    if (!form.event_date) return
    let live = true
    banquet
      .availability({
        event_date: form.event_date,
        end_date: form.end_date || null,
        start_time: from || null,
        end_time: to || null,
        pax: Number(form.attendees) || 0,
      })
      .then((r) => {
        if (!live) return
        setAvail(r.venues)
        setForm((f) =>
          f.venue && r.venues.some((v) => v.name === f.venue)
            ? f
            : {
                ...f,
                venue:
                  r.venues.find((v) => v.available && v.fits)?.name ?? "",
              },
        )
      })
      .catch((e) => live && setError(serverError(e)))
    return () => {
      live = false
    }
  }, [form.event_date, form.end_date, from, to, form.attendees])

  async function submit() {
    if (!form.customer_name.trim()) return setError(t("Whose function is this?"))
    if (!form.venue) return setError(t("Pick a hall."))
    setBusy(true)
    setError(null)
    try {
      const r = await banquet.createEnquiry({
        venue: form.venue,
        event_date: form.event_date,
        end_date: form.end_date || null,
        session: form.session,
        start_time: from || null,
        end_time: to || null,
        customer_name: form.customer_name,
        customer_phone: form.customer_phone || null,
        customer_email: form.customer_email || null,
        company: form.company || null,
        event_type: form.event_type,
        attendees: Number(form.attendees) || 0,
        source: form.source,
        requirements: form.requirements || null,
        template: template || null,
      })
      onCreated(r.function)
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  const chosen = avail?.find((v) => v.name === form.venue)

  return (
    <Sheet
      title={t("New function enquiry")}
      description={t("The hall's rack rental goes on as the first line - the number the conversation starts from.")}
      onClose={onClose}
      wide
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            {t("Cancel")}
          </Button>
          <Button disabled={busy} onClick={submit}>
            {t("Open the enquiry")}
          </Button>
        </div>
      }
    >
      <ErrorNote error={error} />
      <div className="space-y-4">
        {templates.length > 0 && (
          <Field
            label={t("Start from a template")}
            hint={t("Copies its lines, setup, notes and checklist tasks onto the new function.")}
          >
            <select
              className={inputCls}
              value={template}
              onChange={(e) => pickTemplate(e.target.value)}
            >
              <option value="">{t("No template")}</option>
              {templates.map((x) => (
                <option key={x.name} value={x.name}>
                  {x.template_name}
                </option>
              ))}
            </select>
          </Field>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("Customer name")}>
            <input
              className={inputCls}
              value={form.customer_name}
              onChange={(e) => set("customer_name", e.target.value)}
            />
          </Field>
          <Field label={t("Phone")}>
            <input
              className={inputCls}
              value={form.customer_phone}
              onChange={(e) => set("customer_phone", e.target.value)}
            />
          </Field>
          <Field label={t("Email")}>
            <input
              className={inputCls}
              value={form.customer_email}
              onChange={(e) => set("customer_email", e.target.value)}
            />
          </Field>
          <Field
            label={t("Company")}
            hint={t("Set for corporate business - it also decides which folio the bill lands on.")}
          >
            <select
              className={inputCls}
              value={form.company}
              onChange={(e) => set("company", e.target.value)}
            >
              <option value="">{t("Not a corporate booking")}</option>
              {companies.map((c) => (
                <option key={c.name} value={c.name}>
                  {String(c.company_name ?? c.name)}
                </option>
              ))}
            </select>
          </Field>
        </div>

        <div className="grid gap-3 sm:grid-cols-4">
          <Field label={t("Event type")}>
            <Select
              value={form.event_type}
              onChange={(v) => set("event_type", v)}
              options={EVENT_TYPES}
            />
          </Field>
          <Field label={t("Date")}>
            <input
              type="date"
              className={inputCls}
              min={today()}
              value={form.event_date}
              onChange={(e) => set("event_date", e.target.value)}
            />
          </Field>
          <Field label={t("Ends")} hint={t("Blank for a single day")}>
            <input
              type="date"
              className={inputCls}
              min={form.event_date || today()}
              value={form.end_date}
              onChange={(e) => set("end_date", e.target.value)}
            />
          </Field>
          <Field label={t("Expected pax")}>
            <input
              type="number"
              className={inputCls}
              value={form.attendees}
              onChange={(e) => set("attendees", e.target.value)}
            />
          </Field>
          <Field
            label={t("Session")}
            hint={translate(custom ? undefined : `${from}-${to}`)}
          >
            <Select
              value={form.session}
              onChange={(v) => set("session", v)}
              options={SESSIONS}
            />
          </Field>
          {custom && (
            <>
              <Field label={t("From")}>
                <input
                  type="time"
                  className={inputCls}
                  value={form.start_time}
                  onChange={(e) => set("start_time", e.target.value)}
                />
              </Field>
              <Field label={t("To")}>
                <input
                  type="time"
                  className={inputCls}
                  value={form.end_time}
                  onChange={(e) => set("end_time", e.target.value)}
                />
              </Field>
            </>
          )}
          <Field label={t("Came from")}>
            <Select
              value={form.source}
              onChange={(v) => set("source", v)}
              options={SOURCES}
            />
          </Field>
        </div>

        <div>
          <p className="mb-2 text-xs font-medium text-zinc-500">
            {t("Which hall - free for these dates and hours")}
          </p>
          {avail === null ? (
            <p className="text-sm text-zinc-400">{t("Checking…")}</p>
          ) : avail.length === 0 ? (
            <p className="text-sm text-zinc-500">
              {t("No halls set up for this property yet - add one under Halls & Venues.")}
            </p>
          ) : (
            <div className="grid gap-2 sm:grid-cols-2">
              {avail.map((v) => {
                const blocked = !v.available
                const tooSmall = !v.fits
                return (
                  <button
                    key={v.name}
                    disabled={blocked}
                    onClick={() => set("venue", v.name)}
                    className={
                      "rounded-lg border px-3 py-2 text-left text-sm transition-colors " +
                      (form.venue === v.name
                        ? "border-brand-600 bg-brand-50"
                        : blocked
                          ? "border-zinc-200 bg-zinc-50 opacity-60"
                          : "border-zinc-200 hover:bg-zinc-50")
                    }
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium">{v.venue_name}</span>
                      <span className="tabular-nums text-zinc-500">
                        {inr(v.base_price)}
                      </span>
                    </div>
                    <div className="mt-0.5 text-xs text-zinc-400">
                      {translate(v.venue_type)} · {t("seats {n}", { n: v.capacity })}
                      {v.hourly_rate ? translate(" · {v0}/hr", { v0: String(inr(v.hourly_rate)) }) : ""}
                    </div>
                    {blocked && (
                      <div className="mt-1 text-xs text-rose-700">
                        {t("Taken")}: {v.conflicts[0]?.customer_name}
                      </div>
                    )}
                    {!blocked && tooSmall && (
                      <div className="mt-1 text-xs text-amber-700">
                        {t("Smaller than the pax count")}
                      </div>
                    )}
                    {!blocked &&
                      v.conflicts.some((c) => c.kind === "tentative") && (
                        <div className="mt-1 text-xs text-amber-700">
                          {t("Soft hold you can sell over")}
                        </div>
                      )}
                  </button>
                )
              })}
            </div>
          )}
          {chosen && chosen.under_minimum && (
            <p className="mt-2 text-xs text-amber-700">
              {t("{name} usually takes {min}+ - check the minimum spend applies.", {
                name: chosen.venue_name,
                min: chosen.min_capacity,
              })}
            </p>
          )}
        </div>

        <Field label={t("What they asked for")}>
          <textarea
            rows={3}
            className={inputCls}
            placeholder={t("300 pax sangeet, veg buffet, DJ till 1am, green room for the bride…")}
            value={form.requirements}
            onChange={(e) => set("requirements", e.target.value)}
          />
        </Field>
      </div>
    </Sheet>
  )
}

/* ── equipment calendar (#67) ─────────────────────────────────────────── */

/** Each item the hotel counts (units owned set in the catalogue), day by
 *  day: what confirmed and tentative functions have on it. A confirmed
 *  function can't take more than the hotel owns. */
function EquipmentBoard({ onOpen }: { onOpen: (fn: string) => void }) {
  const { t } = useT()
  const [start, setStart] = useState(today())
  const [data, setData] = useState<EquipmentCalendar | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    banquet.equipmentCalendar(start, 14).then(setData).catch((e) => setError(serverError(e)))
  }, [start])
  if (error) return <ErrorNote error={error} />
  if (!data) return <Empty>{t("Loading…")}</Empty>
  const days = data.items[0]?.days.map((d) => d.date) ?? []
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("Equipment calendar")}</CardTitle>
        <input type="date" aria-label={t("From")} className={inputCls + " !w-auto"}
          value={start} onChange={(e) => setStart(e.target.value || today())} />
      </CardHeader>
      <CardContent>
        {!data.items.length ? (
          <Empty>{t("No equipment is counted yet - set Units owned on a service in Menus & services.")}</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-zinc-200 text-left text-zinc-400">
                  <th className="py-2 pr-3 font-medium">{t("Item")}</th>
                  {days.map((d) => <th key={d} className="px-1 py-2 text-center font-medium tabular-nums">{d.slice(5)}</th>)}
                </tr>
              </thead>
              <tbody>
                {data.items.map((it) => (
                  <tr key={it.item} className="border-b border-zinc-100">
                    <td className="py-2 pr-3">
                      <div className="font-medium">{it.item_name}</div>
                      <div className="text-zinc-400">{t("{n} owned", { n: it.stock_qty })}</div>
                    </td>
                    {it.days.map((d) => {
                      const used = d.confirmed + d.tentative
                      return (
                        <td key={d.date} className="px-1 py-2 text-center">
                          {used ? (
                            <button
                              title={d.functions.map((f) => `${f.customer_name} (${translate(f.status)}) ×${f.qty}`).join("\n")}
                              onClick={() => d.functions[0] && onOpen(d.functions[0].function)}
                              className={"rounded px-1.5 py-0.5 tabular-nums " + (d.over
                                ? "bg-rose-100 text-rose-800"
                                : used > it.stock_qty ? "bg-amber-100 text-amber-800" : "bg-emerald-50 text-emerald-800")}
                            >{d.confirmed}{d.tentative ? `+${d.tentative}` : ""}</button>
                          ) : <span className="text-zinc-300">·</span>}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-xs text-zinc-400">{t("Confirmed + tentative units booked each day. Amber: tentative holds would need more than you own.")}</p>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
