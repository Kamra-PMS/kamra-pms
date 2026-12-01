/** Cashier overview: per-branch, per-counter shifts (open & closed by business date),
 *  cash office transfers, variance review, and terminal configuration. */
import { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { ArrowUpRight, Landmark, Lock, Plus, Unlock } from "lucide-react"
import { call, getCurrentProperty } from "../lib/api"
import { serverError } from "../lib/resource"
import { useAuth } from "../lib/auth"
import { useCashierAuth } from "../lib/cashierAuth"
import { Button } from "../components/ui/button"
import { Badge } from "../components/ui/badge"
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card"
import { fmtAmount } from "../lib/money"
import { useT, t as translate } from "../lib/i18n"
import { formatVarianceLabel, terminalDisplayName } from "../lib/cashierVariance"

const inr = (n: unknown) => fmtAmount(n ?? 0)

const WRITE_ROLES = ["Finance", "Hotel Admin", "System Manager", "Administrator"]
const KINDS = ["Front Desk", "Restaurant", "Bar", "Spa", "Cash Office", "Other"]

type BoardSession = {
  name: string
  user: string
  user_full_name?: string
  cashier_id?: string
  status?: string
  opened_at: string
  closed_at?: string | null
  closed_by?: string | null
  closed_by_name?: string | null
  opening_float?: number
  expected_cash: number
  counted_cash?: number | null
  variance?: number | null
  business_date?: string
}

type Till = {
  name: string | null
  terminal_name: string
  kind: string
  outlet: string | null
  bill_printer: string | null
  is_default: boolean
  sessions: BoardSession[]
  day_sessions?: BoardSession[]
  safe?: { balance: number; in_transit: number }
}

type Board = {
  business_date: string
  selected_date?: string
  property_name?: string
  is_manager?: boolean
  tills: Till[]
  pending_transfers: {
    name: string
    amount: number
    from_terminal: string | null
    to_terminal: string
    requested_by: string
  }[]
  variance_review: {
    name: string
    user: string
    terminal?: string
    variance: number
    business_date: string
  }[]
}

type TerminalRow = {
  name: string
  terminal_name: string
  kind: string
  outlet: string | null
  bill_printer: string | null
  default_float: number
  disabled: 0 | 1
}

type Draft = Omit<TerminalRow, "name" | "disabled"> & { name?: string; disabled?: 0 | 1 }
type Printer = { name: string; printer_name: string; prints_bills: 0 | 1 }
type Outlet = { name: string; outlet_name: string }

const blank = (): Draft => ({
  terminal_name: "",
  kind: "Front Desk",
  outlet: null,
  bill_printer: null,
  default_float: 0,
})

function fmtTime(dt?: string | null): string {
  if (!dt) return ""
  return String(dt).replace(" ", "T").slice(11, 16)
}

export default function CashierBoard() {
  const { t } = useT()
  const { allowed } = useAuth()
  const { withPin } = useCashierAuth()
  const canEdit = allowed("Cashier Session", "manage_cash_office", WRITE_ROLES)
  const property = getCurrentProperty()
  const [date, setDate] = useState("")
  const [board, setBoard] = useState<Board | null>(null)
  const [terminals, setTerminals] = useState<TerminalRow[]>([])
  const [printers, setPrinters] = useState<Printer[]>([])
  const [outlets, setOutlets] = useState<Outlet[]>([])
  const [form, setForm] = useState<Draft | null>(null)
  const [bankAmt, setBankAmt] = useState<Record<string, string>>({})
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const termName = (id: string | null) =>
    id ? (terminals.find((x) => x.name === id)?.terminal_name ?? id) : t("Unspecified terminal")

  const load = useCallback(async () => {
    try {
      const [b, tl, pr, ol] = await Promise.all([
        call<Board>("kamra.cashier.tills_board", {
          property,
          business_date: date || undefined,
        }),
        call<TerminalRow[]>("kamra.cashier.terminals", { property, include_disabled: 1 }),
        allowed("Kitchen Printer", "print_tickets")
          ? call<Printer[]>("kamra.printing.printers", { property })
          : [],
        allowed("POS Order", "take_orders")
          ? call<Outlet[]>("kamra.pos.outlets", { property })
          : [],
      ])
      setBoard(b)
      if (!date && b.business_date) setDate(b.business_date)
      setTerminals(tl)
      setPrinters(pr)
      setOutlets(ol)
    } catch (e) {
      setErr(serverError(e))
    }
  }, [property, date, allowed])

  useEffect(() => {
    void load()
  }, [load])

  const act = async (fn: () => Promise<void>) => {
    setBusy(true)
    setErr(null)
    try {
      await fn()
      await load()
    } catch (e) {
      setErr(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  const receive = (transfer: string) =>
    act(() =>
      withPin(async (pin) => {
        await call("kamra.cashier.receive_transfer", { transfer, pin })
      }),
    )
  const approve = (session: string) =>
    act(async () => {
      await call("kamra.cashier.approve_variance", { session })
    })
  const bank = (office: string) =>
    act(() =>
      withPin(async (pin) => {
        await call("kamra.cashier.bank_deposit", {
          cash_office: office,
          amount: Number(bankAmt[office] || 0),
          pin,
        })
        setBankAmt({ ...bankAmt, [office]: "" })
      }),
    )
  const save = () =>
    act(async () => {
      if (!form) return
      await call("kamra.cashier.save_terminal", {
        property,
        name: form.name || undefined,
        terminal_name: form.terminal_name,
        kind: form.kind,
        outlet: form.outlet || undefined,
        bill_printer: form.bill_printer || undefined,
        default_float: Number(form.default_float || 0),
        disabled: form.disabled ?? 0,
      })
      setForm(null)
    })

  const billPrinters = printers.filter((p) => p.prints_bills)
  const configuredCount = (board?.tills ?? []).filter((x) => !x.is_default).length
  const visibleTills = (board?.tills ?? []).filter((tl) => {
    if (!tl.is_default) return true
    const list = tl.day_sessions ?? tl.sessions
    // Show "Unspecified terminal" only if legacy sessions exist or no terminals are configured yet
    return list.length > 0 || tl.sessions.length > 0 || configuredCount === 0
  })

  return (
    <div className="min-w-0 w-full max-w-none space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-400">
            {t("Cashier")}
          </p>
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">
            {t("Cashier overview")}
          </h1>
          <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm text-zinc-500">
            <span className="break-words font-medium text-zinc-700">
              {board?.property_name || property}
            </span>
            <span>·</span>
            <span>
              {t("Business date")}{" "}
              <span className="font-medium text-zinc-700">
                {board?.selected_date || board?.business_date || "-"}
              </span>
            </span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 text-sm">
            <span className="sr-only">{t("Business date")}</span>
            <input
              type="date"
              data-board-date
              aria-label={t("Business date")}
              className="rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-sm"
              value={date}
              onChange={(e) => setDate(e.target.value)}
            />
          </label>
          <Link
            to="/cashier"
            className="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-600 hover:bg-zinc-50"
          >
            {t("My till")}
          </Link>
        </div>
      </div>

      {err ? (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-700 break-words"
        >
          {translate(err)}
        </div>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {visibleTills.map((tl) => {
          const dayList = tl.day_sessions ?? tl.sessions
          const isOpenNow = tl.sessions.length > 0
          const label = terminalDisplayName(tl.terminal_name, tl.is_default, t)
          return (
            <Card
              key={tl.name ?? "unspecified"}
              data-board-till={tl.name ?? "unspecified"}
              className="min-w-0"
            >
              <CardHeader className="pb-2">
                <CardTitle className="flex flex-wrap items-start justify-between gap-2 text-base">
                  <span className="flex min-w-0 flex-1 items-center gap-2 [overflow-wrap:anywhere]">
                    {tl.kind === "Cash Office" ? (
                      <Landmark className="size-4 shrink-0" />
                    ) : null}
                    <span className="min-w-0 [overflow-wrap:anywhere]">{label}</span>
                  </span>
                  <Badge tone={isOpenNow ? "green" : "zinc"}>
                    {isOpenNow ? (
                      <Unlock className="mr-1 inline size-3" />
                    ) : (
                      <Lock className="mr-1 inline size-3" />
                    )}
                    {isOpenNow ? t("Shift open") : t("Available")}
                  </Badge>
                </CardTitle>
                <p className="break-words text-xs text-zinc-400">
                  {tl.is_default
                    ? t("Legacy shifts opened without selecting a counter")
                    : translate(tl.kind)}
                  {tl.outlet
                    ? ` · ${outlets.find((o) => o.name === tl.outlet)?.outlet_name ?? tl.outlet}`
                    : ""}
                </p>
              </CardHeader>
              <CardContent className="space-y-2.5 pt-0 text-sm">
                {dayList.length === 0 && tl.kind !== "Cash Office" ? (
                  isOpenNow && tl.sessions[0] ? (
                    <div className="rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-900">
                      <p className="font-medium">
                        {t("Open shift carried over from {date}", {
                          date: tl.sessions[0].business_date || "-",
                        })}
                      </p>
                      <p className="mt-0.5 break-words text-amber-800">
                        {tl.sessions[0].user_full_name ||
                          tl.sessions[0].cashier_id ||
                          tl.sessions[0].user}{" "}
                        · {inr(tl.sessions[0].expected_cash)}
                      </p>
                    </div>
                  ) : (
                    <p className="rounded-lg border border-dashed border-zinc-200 px-3 py-3 text-center text-xs text-zinc-400">
                      {t("No shifts on this business date.")}
                    </p>
                  )
                ) : (
                  dayList.map((s) => {
                    const isClosed = s.status === "Closed"
                    const varianceInfo = isClosed
                      ? formatVarianceLabel(s.variance, t)
                      : null
                    return (
                      <div
                        key={s.name}
                        data-board-session={s.name}
                        className="space-y-1.5 rounded-lg border border-zinc-200/80 bg-zinc-50/50 p-2.5"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-1.5">
                          <div className="min-w-0">
                            <p className="break-words font-medium text-zinc-900">
                              {s.user_full_name || s.cashier_id || s.user}
                            </p>
                            <p className="text-xs text-zinc-500">
                              {t("Opened at")} {fmtTime(s.opened_at)}
                              {isClosed && s.closed_at
                                ? ` · ${t("Closed at")} ${fmtTime(s.closed_at)}`
                                : ""}
                            </p>
                          </div>
                          <Badge tone={isClosed ? "zinc" : "green"}>
                            {isClosed ? t("Closed") : t("Open")}
                          </Badge>
                        </div>

                        <dl className="grid grid-cols-3 gap-1.5 border-t border-zinc-200/70 pt-2 text-xs">
                          <div className="min-w-0">
                            <dt className="text-zinc-500">{t("Expected cash")}</dt>
                            <dd
                              data-session-expected
                              className="mt-0.5 font-semibold tabular-nums text-zinc-900"
                            >
                              {inr(s.expected_cash)}
                            </dd>
                          </div>
                          <div className="min-w-0">
                            <dt className="text-zinc-500">{t("Counted cash")}</dt>
                            <dd
                              data-session-counted
                              className="mt-0.5 font-semibold tabular-nums text-zinc-900"
                            >
                              {isClosed && s.counted_cash !== null && s.counted_cash !== undefined
                                ? inr(s.counted_cash)
                                : t("Not closed yet")}
                            </dd>
                          </div>
                          <div className="min-w-0">
                            <dt className="text-zinc-500">{t("Variance")}</dt>
                            <dd
                              data-session-variance
                              className="mt-0.5 font-semibold tabular-nums"
                            >
                              {varianceInfo ? (
                                <span
                                  className={`inline-block rounded border px-1.5 py-0.5 text-[11px] ${varianceInfo.toneClass}`}
                                >
                                  {varianceInfo.text}
                                </span>
                              ) : (
                                <span className="text-zinc-500">{t("Not closed yet")}</span>
                              )}
                            </dd>
                          </div>
                        </dl>

                        <div className="flex justify-end pt-0.5">
                          <Link
                            to={`/cashier/shift-report?session=${encodeURIComponent(s.name)}`}
                            className="inline-flex items-center gap-1 text-xs font-medium text-brand-700 hover:underline"
                          >
                            {t("View shift transactions")}
                            <ArrowUpRight className="size-3.5" aria-hidden />
                          </Link>
                        </div>
                      </div>
                    )
                  })
                )}

                {tl.safe ? (
                  <div className="space-y-2 border-t border-zinc-100 pt-2">
                    <div className="flex justify-between gap-2">
                      <span className="text-zinc-500">{t("In the safe")}</span>
                      <span className="font-semibold tabular-nums">{inr(tl.safe.balance)}</span>
                    </div>
                    {tl.safe.in_transit ? (
                      <div className="flex justify-between gap-2 text-xs text-amber-700">
                        <span>{t("On its way")}</span>
                        <span className="tabular-nums">{inr(tl.safe.in_transit)}</span>
                      </div>
                    ) : null}
                    {canEdit && tl.name ? (
                      <div className="flex flex-wrap gap-2">
                        <input
                          className="min-w-0 flex-1 rounded-lg border border-zinc-300 px-3 py-1.5 text-sm"
                          placeholder={t("Amount to bank")}
                          inputMode="decimal"
                          value={bankAmt[tl.name] ?? ""}
                          onChange={(e) =>
                            setBankAmt({ ...bankAmt, [tl.name!]: e.target.value })
                          }
                        />
                        <Button
                          variant="outline"
                          disabled={busy || !bankAmt[tl.name]}
                          onClick={() => bank(tl.name!)}
                        >
                          {t("Bank it")}
                        </Button>
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </CardContent>
            </Card>
          )
        })}
      </div>

      {board?.pending_transfers.length ? (
        <Card className="min-w-0">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">{t("Cash on its way to the cash office")}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 pt-0">
            {board.pending_transfers.map((x) => (
              <div
                key={x.name}
                className="flex flex-wrap items-center justify-between gap-3 text-sm"
              >
                <span className="min-w-0 break-words text-zinc-600">
                  {termName(x.from_terminal)} → {termName(x.to_terminal)} · {x.requested_by}
                </span>
                <span className="flex items-center gap-3">
                  <span className="font-semibold tabular-nums">{inr(x.amount)}</span>
                  <Button variant="outline" disabled={busy} onClick={() => receive(x.name)}>
                    {t("Received")}
                  </Button>
                </span>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      {board?.variance_review.length ? (
        <Card className="min-w-0">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">{t("Tills to review")}</CardTitle>
            <p className="text-sm font-normal text-zinc-500">
              {t("Closed over or short by more than the allowed variance.")}
            </p>
          </CardHeader>
          <CardContent className="space-y-2 pt-0">
            {board.variance_review.map((v) => {
              const vInfo = formatVarianceLabel(v.variance, t)
              return (
                <div
                  key={v.name}
                  className="flex flex-wrap items-center justify-between gap-3 text-sm"
                >
                  <span className="min-w-0 break-words text-zinc-600">
                    {v.terminal ? `${v.terminal} · ` : ""}
                    {v.user} · {v.business_date}
                  </span>
                  <span className="flex items-center gap-3">
                    <span className="font-semibold tabular-nums text-rose-700">
                      {vInfo ? vInfo.text : inr(v.variance)}
                    </span>
                    {canEdit ? (
                      <Button variant="outline" disabled={busy} onClick={() => approve(v.name)}>
                        {t("Approve")}
                      </Button>
                    ) : null}
                  </span>
                </div>
              )
            })}
          </CardContent>
        </Card>
      ) : null}

      <Card className="min-w-0">
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3 pb-2">
          <div className="min-w-0">
            <CardTitle className="text-base">{t("Terminals")}</CardTitle>
            <p className="text-sm font-normal text-zinc-500">
              {t(
                "Configure counters for this branch (e.g. Front 1, Front 2), tie to an outlet, and choose the bill printer.",
              )}
            </p>
          </div>
          {canEdit ? (
            <Button data-add-terminal-btn onClick={() => setForm(blank())}>
              <Plus className="mr-1.5 size-4" />
              {t("Add terminal")}
            </Button>
          ) : null}
        </CardHeader>
        <CardContent className="pt-0">
          {terminals.length ? (
            <div className="overflow-x-auto overscroll-x-contain">
              <table className="w-full min-w-[30rem] text-left text-sm">
                <thead className="text-xs uppercase tracking-wide text-zinc-400">
                  <tr>
                    <th className="py-2 pr-3">{t("Name")}</th>
                    <th className="py-2 pr-3">{t("Kind")}</th>
                    <th className="py-2 pr-3">{t("Outlet")}</th>
                    <th className="py-2 pr-3">{t("Bill printer")}</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {terminals.map((x) => (
                    <tr key={x.name} className="border-t border-zinc-100">
                      <td className="py-2 pr-3">
                        {x.terminal_name}
                        {x.disabled ? (
                          <span className="ml-2 text-xs text-zinc-400">{t("Disabled")}</span>
                        ) : null}
                      </td>
                      <td className="py-2 pr-3">{translate(x.kind)}</td>
                      <td className="py-2 pr-3 text-zinc-500">
                        {outlets.find((o) => o.name === x.outlet)?.outlet_name ?? "-"}
                      </td>
                      <td className="py-2 pr-3 text-zinc-500">
                        {printers.find((p) => p.name === x.bill_printer)?.printer_name ??
                          t("This device")}
                      </td>
                      <td className="py-2 text-right">
                        {canEdit ? (
                          <Button variant="ghost" onClick={() => setForm({ ...x })}>
                            {t("Edit")}
                          </Button>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="rounded-lg border border-dashed border-zinc-200 px-4 py-6 text-center text-sm text-zinc-500">
              {t("No counters configured yet. Add counters such as Front 1 and Front 2.")}
            </p>
          )}

          {form ? (
            <div className="mt-4 space-y-3 rounded-xl border border-zinc-200 bg-zinc-50/60 p-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-sm">
                  <span className="mb-1 block text-zinc-600">{t("Name")}</span>
                  <input
                    className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
                    value={form.terminal_name}
                    onChange={(e) => setForm({ ...form, terminal_name: e.target.value })}
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block text-zinc-600">{t("Kind")}</span>
                  <select
                    className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
                    value={form.kind}
                    onChange={(e) => setForm({ ...form, kind: e.target.value })}
                  >
                    {KINDS.map((k) => (
                      <option key={k} value={k}>
                        {translate(k)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block text-zinc-600">{t("Outlet")}</span>
                  <select
                    className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
                    value={form.outlet || ""}
                    onChange={(e) => setForm({ ...form, outlet: e.target.value || null })}
                  >
                    <option value="">{t("None")}</option>
                    {outlets.map((o) => (
                      <option key={o.name} value={o.name}>
                        {o.outlet_name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block text-zinc-600">{t("Bill printer")}</span>
                  <select
                    className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
                    value={form.bill_printer || ""}
                    onChange={(e) => setForm({ ...form, bill_printer: e.target.value || null })}
                  >
                    <option value="">{t("This device prints it")}</option>
                    {billPrinters.map((p) => (
                      <option key={p.name} value={p.name}>
                        {p.printer_name}
                      </option>
                    ))}
                  </select>
                  <span className="mt-1 block text-xs text-zinc-400">
                    {t(
                      "Only printers set to print bills are listed. KOTs are set on each printer's routes, not here.",
                    )}{" "}
                    <Link to="/printers" className="text-brand-700 hover:underline">
                      {t("Printers")}
                    </Link>
                  </span>
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block text-zinc-600">{t("Default opening float")}</span>
                  <input
                    className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
                    inputMode="decimal"
                    value={form.default_float}
                    onChange={(e) => setForm({ ...form, default_float: Number(e.target.value) })}
                  />
                </label>
                {form.name ? (
                  <label className="flex items-center gap-2 self-end pb-2 text-sm">
                    <input
                      type="checkbox"
                      checked={!!form.disabled}
                      onChange={(e) =>
                        setForm({ ...form, disabled: e.target.checked ? 1 : 0 })
                      }
                    />
                    {t("Disabled")}
                  </label>
                ) : null}
              </div>
              <div className="flex flex-wrap gap-2">
                <Button disabled={busy || !form.terminal_name.trim()} onClick={save}>
                  {t("Save")}
                </Button>
                <Button variant="ghost" onClick={() => setForm(null)}>
                  {t("Cancel")}
                </Button>
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  )
}
