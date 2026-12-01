import { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"
import {
  ArrowDownToLine,
  Banknote,
  BookOpen,
  CheckCircle2,
  History,
  Lock,
  Unlock,
  Wallet,
} from "lucide-react"
import { call, getCurrentProperty } from "../lib/api"
import { serverError } from "../lib/resource"
import { useAuth } from "../lib/auth"
import { useCashierAuth } from "../lib/cashierAuth"
import { Button } from "../components/ui/button"
import { Badge } from "../components/ui/badge"
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "../components/ui/card"
import { useLocale, fmtAmount } from "../lib/money"
import { useT, t as translate } from "../lib/i18n"
import { formatVarianceLabel, terminalDisplayName } from "../lib/cashierVariance"

const inr = (n: unknown) => fmtAmount(n ?? 0)
const WRITE_ROLES = ["Finance", "Hotel Admin", "System Manager", "Administrator"]

type Terminal = {
  name: string
  terminal_name: string
  property_name?: string
  kind: string
  default_float: number
  open_session: {
    name?: string
    user: string
    user_full_name?: string
    opened_at?: string
    expected_cash?: number
  } | null
}

type Session = {
  open?: boolean
  name?: string
  property_name?: string
  terminal?: string
  cashier_terminal?: string | null
  open_tills?: { name: string; cashier_terminal: string | null; terminal: string }[]
  business_date?: string
  cashier_id?: string
  user?: string
  user_full_name?: string
  opened_at?: string
  status?: string
  opening_float?: number
  system_cash?: number
  system_card?: number
  system_upi?: number
  system_other?: number
  paid_outs?: number
  drops?: number
  petty_cash?: number
  expected_cash?: number
  counted_cash?: number | null
  variance?: number | null
  denominations?: number[]
  totals?: Record<string, number>
  transactions?: {
    name: string
    kind: string
    mode: string
    amount: number
    folio?: string
    pos_order?: string
    reference?: string
    posted_at?: string
  }[]
}

export default function CashierTill() {
  const { t } = useT()
  const { allowed } = useAuth()
  const { ensureUnlocked, withPin } = useCashierAuth()
  const canConfigure = allowed("Cashier Session", "manage_cash_office", WRITE_ROLES)
  // the country's instant modes (system_upi bucket), "" where it has none
  const instant = useLocale().instant_payment_modes.join(" / ")
  const [session, setSession] = useState<Session | null>(null)
  const [floatAmt, setFloatAmt] = useState("2000")
  const [counted, setCounted] = useState("")
  // optional count by note and coin: denomination -> count
  const [notes, setNotes] = useState<Record<string, string>>({})
  const counts = Object.entries(notes).filter(([, n]) => Number(n) > 0)
  const noteTotal = counts.length
    ? Math.round(counts.reduce((sum, [v, n]) => sum + Number(v) * Number(n), 0) * 100) / 100
    : null
  const drawer = noteTotal !== null ? String(noteTotal) : counted
  const [paidOutAmt, setPaidOutAmt] = useState("")
  const [paidOutReason, setPaidOutReason] = useState("")
  const [dropAmt, setDropAmt] = useState("")
  const [terminals, setTerminals] = useState<Terminal[]>([])
  const [terminalSel, setTerminalSel] = useState("")
  const [dropTo, setDropTo] = useState("")
  const [viewTerminal, setViewTerminal] = useState<string | undefined>(undefined)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      const property = getCurrentProperty()
      const [s, tl] = await Promise.all([
        call<Session>("kamra.cashier.current_session", {
          property,
          cashier_terminal: viewTerminal,
        }),
        call<Terminal[]>("kamra.cashier.terminals", { property }),
      ])
      setSession(s)
      setTerminals(tl)
      const usable = tl.filter((x) => x.kind !== "Cash Office")
      const free = usable.filter((x) => !x.open_session)
      setTerminalSel((prev) => {
        if (prev && free.some((x) => x.name === prev)) return prev
        if (free.length === 1) {
          if (free[0].default_float) setFloatAmt(String(free[0].default_float))
          return free[0].name
        }
        return ""
      })
    } catch (e) {
      setErr(serverError(e))
    }
  }, [viewTerminal])

  useEffect(() => {
    void load()
  }, [load])

  const act = async (fn: () => Promise<void>, refreshOnError = false) => {
    setBusy(true)
    setErr(null)
    try {
      await fn()
      await load()
    } catch (e) {
      setErr(serverError(e))
      if (refreshOnError) await load()
    } finally {
      setBusy(false)
    }
  }

  const open = () => {
    if (!terminalSel) {
      setErr(t("Select a counter before opening your shift."))
      return
    }
    void act(async () => {
      await ensureUnlocked()
      const s = await call<Session>("kamra.cashier.open_session", {
        property: getCurrentProperty(),
        ...(floatAmt !== "" ? { opening_float: Number(floatAmt) } : {}),
        cashier_terminal: terminalSel,
      })
      setViewTerminal(terminalSel)
      setSession({ open: true, ...s })
    }, true)
  }

  const close = () =>
    act(async () => {
      if (!session?.name) return
      await withPin(async (pin) => {
        await call("kamra.cashier.close_session", {
          session: session.name,
          counted_cash: Number(drawer || 0),
          ...(noteTotal !== null
            ? {
                cash_count: Object.entries(notes)
                  .filter(([, n]) => Number(n) > 0)
                  .map(([value, n]) => ({ value: Number(value), count: Number(n) })),
              }
            : {}),
          pin,
        })
        setNotes({})
        setCounted("")
        setViewTerminal(undefined)
      })
    })

  const paidOut = () =>
    act(async () => {
      if (!session?.name) return
      await withPin(async (pin) => {
        await call("kamra.cashier.post_paid_out", {
          property: getCurrentProperty(),
          session: session.name,
          amount: Number(paidOutAmt || 0),
          reason: paidOutReason,
          pin,
        })
        setPaidOutAmt("")
        setPaidOutReason("")
      })
    })

  const drop = () =>
    act(async () => {
      if (!session?.name) return
      await withPin(async (pin) => {
        await call("kamra.cashier.cash_drop", {
          property: getCurrentProperty(),
          session: session.name,
          amount: Number(dropAmt || 0),
          ...(dropTo ? { to_terminal: dropTo } : {}),
          pin,
        })
        setDropAmt("")
      })
    })

  const openTill = session?.open || session?.status === "Open"
  const cashOffices = terminals.filter((x) => x.kind === "Cash Office")
  const usableTerminals = terminals.filter((x) => x.kind !== "Cash Office")
  const freeTerminals = usableTerminals.filter((x) => !x.open_session)
  const selectedTerminal = usableTerminals.find((x) => x.name === terminalSel) ?? null
  const propertyName =
    session?.property_name || terminals[0]?.property_name || getCurrentProperty()
  const activeTerminalLabel = terminalDisplayName(
    session?.terminal,
    !session?.cashier_terminal,
    t,
  )
  const txns = session?.transactions || []
  const liveVariance =
    drawer !== "" && !Number.isNaN(Number(drawer))
      ? formatVarianceLabel(Number(drawer) - Number(session?.expected_cash || 0), t)
      : null

  return (
    <div className="min-w-0 w-full max-w-none space-y-4 pb-16">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-400">
            {t("Cashier")}
          </p>
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">
            {t("My Till")}
          </h1>
          <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm text-zinc-500">
            <span className="break-words font-medium text-zinc-700">{propertyName}</span>
            <span>·</span>
            <span>
              {t("Business date")}{" "}
              <span className="font-medium text-zinc-700">
                {session?.business_date ?? "-"}
              </span>
            </span>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link
            to="/cashier/board"
            className="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-600 hover:bg-zinc-50"
          >
            {t("Cashier overview")}
          </Link>
          <Link
            to="/cashier/sessions"
            className="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-600 hover:bg-zinc-50"
          >
            {t("All sessions")}
          </Link>
          <Link
            to="/cashier/shift-report"
            className="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-600 hover:bg-zinc-50"
          >
            {t("Shift report")}
          </Link>
          <Link
            to="/folio-history"
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-600 hover:bg-zinc-50"
          >
            <History className="size-3.5" aria-hidden />
            {t("Folios")}
          </Link>
          <Link
            to="/ledgers"
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-600 hover:bg-zinc-50"
          >
            <BookOpen className="size-3.5" aria-hidden />
            {t("Ledgers")}
          </Link>
        </div>
      </div>

      {err ? (
        <div
          role="alert"
          data-cashier-error
          className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700 break-words"
        >
          {translate(err)}
        </div>
      ) : null}

      {(session?.open_tills?.length ?? 0) > 1 ? (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-zinc-500">{t("Your open tills")}</span>
          {session!.open_tills!.map((x) => (
            <button
              key={x.name}
              type="button"
              onClick={() => setViewTerminal(x.cashier_terminal ?? "")}
              className={
                "rounded-full border px-3 py-1 text-left break-words " +
                (x.name === session?.name
                  ? "border-brand-600 bg-brand-50 font-medium text-brand-700"
                  : "border-zinc-200 text-zinc-600 hover:bg-zinc-50")
              }
            >
              {terminalDisplayName(x.terminal, !x.cashier_terminal, t)}
            </button>
          ))}
        </div>
      ) : null}

      {!openTill ? (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="flex items-center gap-2 text-base">
              <Lock className="size-4 shrink-0" /> {t("Open till")}
            </CardTitle>
            <p className="text-sm font-normal text-zinc-500">
              {t(
                "Choose an available counter at this branch, enter the opening float, and open your shift. Only one open shift is allowed per counter.",
              )}
            </p>
          </CardHeader>
          <CardContent className="space-y-4">
            {usableTerminals.length === 0 ? (
              <div
                data-no-terminals-notice
                className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950"
              >
                <p className="font-medium">
                  {t("No counters are configured for this branch yet.")}
                </p>
                <p className="mt-1 text-amber-900">
                  {t(
                    "Ask an admin to configure counters (e.g. Front 1, Front 2) or grant counter access before opening a shift.",
                  )}
                </p>
                {canConfigure ? (
                  <Link
                    to="/cashier/board"
                    className="mt-3 inline-flex rounded-lg bg-amber-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-950"
                  >
                    {t("Configure counters")}
                  </Link>
                ) : null}
              </div>
            ) : (
              <>
                <div className="space-y-2">
                  <p className="text-xs font-medium uppercase tracking-wide text-zinc-500">
                    {t("Select counter")} · {propertyName}
                  </p>
                  <div
                    role="radiogroup"
                    aria-label={t("Select counter")}
                    className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3"
                  >
                    {usableTerminals.map((tm) => {
                      const isOpen = !!tm.open_session
                      const selected = terminalSel === tm.name
                      return (
                        <button
                          key={tm.name}
                          type="button"
                          role="radio"
                          aria-checked={selected}
                          disabled={isOpen}
                          data-terminal-card={tm.name}
                          onClick={() => {
                            setTerminalSel(tm.name)
                            if (tm.default_float) setFloatAmt(String(tm.default_float))
                          }}
                          className={
                            "flex w-full min-w-0 max-w-full flex-col gap-1.5 overflow-hidden rounded-xl border p-3 text-left transition-colors " +
                            (isOpen
                              ? "cursor-not-allowed border-zinc-200 bg-zinc-50/90 opacity-75"
                              : selected
                                ? "border-brand-600 bg-brand-50/70 ring-1 ring-brand-600"
                                : "border-zinc-200 bg-white hover:border-zinc-300 hover:bg-zinc-50/50")
                          }
                        >
                          <div className="flex w-full min-w-0 flex-wrap items-start justify-between gap-2">
                            <span className="min-w-0 flex-1 [overflow-wrap:anywhere] font-semibold text-zinc-900">
                              {tm.terminal_name}
                            </span>
                            <Badge tone={isOpen ? "amber" : "green"}>
                              {isOpen ? t("Shift open") : t("Available")}
                            </Badge>
                          </div>
                          <p className="break-words text-xs text-zinc-500">
                            {translate(tm.kind)} · {tm.property_name || propertyName}
                          </p>
                          {isOpen && tm.open_session ? (
                            <p className="break-words text-xs text-amber-800">
                              {t("Opened by {name}", {
                                name: tm.open_session.user_full_name || tm.open_session.user,
                              })}
                            </p>
                          ) : selected ? (
                            <p className="inline-flex items-center gap-1 text-xs font-medium text-brand-700">
                              <CheckCircle2 className="size-3.5 shrink-0" />
                              {t("Selected for this shift")}
                            </p>
                          ) : null}
                        </button>
                      )
                    })}
                  </div>
                </div>

                {freeTerminals.length === 0 ? (
                  <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                    {t(
                      "All counters at this branch currently have an open shift. Wait for a counter to close or ask an admin.",
                    )}
                  </p>
                ) : (
                  <div className="flex flex-wrap items-end gap-3 border-t border-zinc-100 pt-3">
                    <label className="block min-w-0 flex-1 sm:flex-none text-sm">
                      <span className="mb-1 block text-zinc-600">{t("Opening float")}</span>
                      <input
                        data-opening-float
                        className="w-full sm:w-40 rounded-lg border border-zinc-300 px-3 py-2 text-sm tabular-nums"
                        inputMode="decimal"
                        value={floatAmt}
                        onChange={(e) => setFloatAmt(e.target.value)}
                      />
                    </label>
                    <Button
                      data-open-till-btn
                      className="h-auto w-full max-w-full [overflow-wrap:anywhere] text-center sm:w-auto"
                      style={{ whiteSpace: "normal" }}
                      disabled={busy || !selectedTerminal}
                      onClick={open}
                    >
                      <Unlock className="mr-1.5 size-4 shrink-0" />
                      {selectedTerminal
                        ? t("Open shift at {counter}", { counter: selectedTerminal.terminal_name })
                        : t("Open session")}
                    </Button>
                  </div>
                )}
              </>
            )}
          </CardContent>
        </Card>
      ) : (
        <>
          <div
            data-active-till-banner
            className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 text-sm"
          >
            <div className="min-w-0 space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="green">{t("Shift open")}</Badge>
                <span className="break-words font-semibold text-zinc-900">
                  {t("Active counter")}: {activeTerminalLabel}
                </span>
              </div>
              <p className="break-words text-xs text-zinc-600">
                {propertyName}
                {session?.user_full_name || session?.cashier_id
                  ? ` · ${session.user_full_name || session.cashier_id}`
                  : ""}
                {session?.opened_at
                  ? ` · ${t("Opened at")} ${String(session.opened_at).replace(" ", "T").slice(11, 16)}`
                  : ""}
              </p>
            </div>
            <div className="text-right">
              <p className="text-[11px] uppercase tracking-wide text-zinc-500">
                {t("Expected cash")}
              </p>
              <p className="text-lg font-semibold tabular-nums text-zinc-900">
                {inr(session?.expected_cash)}
              </p>
            </div>
          </div>

          <div className="grid gap-2 grid-cols-2 sm:grid-cols-4 xl:grid-cols-8">
            {[
              [t("Float"), session?.opening_float],
              [t("Cash in"), session?.system_cash ?? session?.totals?.cash],
              [t("Card"), session?.system_card ?? session?.totals?.card],
              ...(instant ? [[t(instant), session?.system_upi ?? session?.totals?.upi]] : []),
              ...(Number(session?.totals?.foreign_cash)
                ? [[t("Foreign cash"), session?.totals?.foreign_cash]]
                : []),
              [t("Paid outs"), session?.paid_outs],
              [t("Drops"), session?.drops],
              [t("Petty cash"), session?.petty_cash],
              [t("Expected cash"), session?.expected_cash],
            ].map(([label, val]) => (
              <div
                key={String(label)}
                className="min-w-0 rounded-xl border border-zinc-200 bg-white px-3 py-2.5"
              >
                <p className="truncate text-[10px] font-medium uppercase tracking-wide text-zinc-400">
                  {translate(label)}
                </p>
                <p className="mt-0.5 text-base sm:text-lg font-semibold tabular-nums text-zinc-900">
                  {inr(val)}
                </p>
              </div>
            ))}
          </div>

          <div className="grid gap-3 lg:grid-cols-3">
            <Card className="min-w-0">
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-sm">
                  <Banknote className="size-4 shrink-0" /> {t("Paid out")}
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                <input
                  className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
                  inputMode="decimal"
                  placeholder={t("Amount")}
                  value={paidOutAmt}
                  onChange={(e) => setPaidOutAmt(e.target.value)}
                />
                <input
                  className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
                  placeholder={t("Reason")}
                  value={paidOutReason}
                  onChange={(e) => setPaidOutReason(e.target.value)}
                />
                <Button
                  className="w-full"
                  variant="outline"
                  disabled={busy || !paidOutAmt || !paidOutReason}
                  onClick={paidOut}
                >
                  {t("Post")}
                </Button>
              </CardContent>
            </Card>

            <Card className="min-w-0">
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-sm">
                  <ArrowDownToLine className="size-4 shrink-0" /> {t("Cash drop")}
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                <input
                  className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
                  inputMode="decimal"
                  placeholder={t("Amount")}
                  value={dropAmt}
                  onChange={(e) => setDropAmt(e.target.value)}
                />
                {cashOffices.length ? (
                  <select
                    className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
                    value={dropTo}
                    onChange={(e) => setDropTo(e.target.value)}
                  >
                    <option value="">{t("Safe (no receipt)")}</option>
                    {cashOffices.map((x) => (
                      <option key={x.name} value={x.name}>
                        {x.terminal_name}
                      </option>
                    ))}
                  </select>
                ) : null}
                <Button
                  className="w-full"
                  variant="outline"
                  disabled={busy || !dropAmt}
                  onClick={drop}
                >
                  {dropTo ? t("Send to cash office") : t("Drop to safe")}
                </Button>
                <Link
                  to="/cashier/petty-cash"
                  className="block text-center text-sm text-brand-700 hover:underline"
                >
                  {t("Petty cash →")}
                </Link>
              </CardContent>
            </Card>

            <Card className="min-w-0">
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-sm">
                  <Wallet className="size-4 shrink-0" /> {t("Close till")} ·{" "}
                  <span className="truncate font-normal text-zinc-500">
                    {activeTerminalLabel}
                  </span>
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2.5">
                <label className="block text-sm">
                  <span className="mb-1 block text-zinc-600">
                    {t("Counted cash (expected {amount})", {
                      amount: inr(session?.expected_cash),
                    })}
                  </span>
                  <input
                    data-counted-cash-input
                    className="w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm tabular-nums"
                    inputMode="decimal"
                    value={noteTotal !== null ? String(noteTotal) : counted}
                    readOnly={noteTotal !== null}
                    onChange={(e) => setCounted(e.target.value)}
                  />
                </label>
                {session?.denominations?.length ? (
                  <details className="rounded-lg border border-zinc-200 px-3 py-2 text-sm">
                    <summary className="cursor-pointer text-zinc-600">
                      {t("Count by note and coin")}
                    </summary>
                    <div className="mt-2 grid grid-cols-2 gap-2">
                      {session.denominations.map((d) => (
                        <label key={d} className="flex items-center gap-2">
                          <span className="w-14 text-right tabular-nums text-zinc-600">{d}</span>
                          <span className="text-zinc-400">×</span>
                          <input
                            className="w-full rounded-md border border-zinc-300 px-2 py-1 text-sm"
                            inputMode="numeric"
                            value={notes[String(d)] ?? ""}
                            onChange={(e) =>
                              setNotes({
                                ...notes,
                                [String(d)]: e.target.value.replace(/\D/g, ""),
                              })
                            }
                          />
                        </label>
                      ))}
                    </div>
                  </details>
                ) : null}
                {liveVariance ? (
                  <div
                    data-close-variance
                    className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-sm font-medium ${liveVariance.toneClass}`}
                  >
                    <span>{t("Variance")}</span>
                    <span className="tabular-nums">{liveVariance.text}</span>
                  </div>
                ) : null}
                <Button
                  data-close-till-btn
                  className="w-full"
                  disabled={busy || drawer === "" || Number(drawer) < 0}
                  onClick={close}
                >
                  {t("Close session")}
                </Button>
              </CardContent>
            </Card>
          </div>

          <Card className="min-w-0">
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3 pb-2">
              <CardTitle className="text-base">{t("Recent transactions")}</CardTitle>
              <p className="text-xs font-normal text-zinc-400">
                {t("{n} this session", { n: txns.length })}
              </p>
            </CardHeader>
            <CardContent className="overflow-x-auto pt-0">
              {txns.length ? (
                <table className="w-full min-w-[26rem] text-left text-sm">
                  <thead className="text-xs uppercase tracking-wide text-zinc-400">
                    <tr>
                      <th className="py-2 pr-3">{t("Kind")}</th>
                      <th className="py-2 pr-3">{t("Mode")}</th>
                      <th className="py-2 pr-3">{t("Amount")}</th>
                      <th className="py-2 pr-3">{t("Ref")}</th>
                      <th className="py-2">{t("When")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {txns.map((tx) => (
                      <tr key={tx.name} className="border-t border-zinc-100">
                        <td className="py-2 pr-3">{translate(tx.kind)}</td>
                        <td className="py-2 pr-3">{translate(tx.mode)}</td>
                        <td className="py-2 pr-3 tabular-nums">{inr(tx.amount)}</td>
                        <td className="max-w-[12rem] truncate py-2 pr-3 text-zinc-500">
                          {tx.reference || tx.folio || tx.pos_order || "-"}
                        </td>
                        <td className="py-2 text-zinc-500">
                          {tx.posted_at
                            ? String(tx.posted_at).replace(" ", "T").slice(11, 16)
                            : ""}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <div className="rounded-lg border border-dashed border-zinc-200 bg-zinc-50/50 px-4 py-8 text-center">
                  <p className="text-sm text-zinc-600">{t("No till transactions yet.")}</p>
                  <p className="mt-1 text-xs text-zinc-400">
                    {t(
                      "Collect a payment on Front Desk (Today / reservation) or close a restaurant bill - they appear here while the till is open.",
                    )}
                  </p>
                </div>
              )}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  )
}
