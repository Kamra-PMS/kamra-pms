import { useCallback, useEffect, useState } from "react"
import { useNavigate, useOutletContext } from "react-router-dom"
import { BedDouble, CalendarDays, Receipt, ShieldCheck } from "lucide-react"

import { call, reservationDetail, type ReservationDetail } from "../lib/api"
import { cur, moneyLocale } from "../lib/money"
import { useT, t as translate, uiDateLocale } from "../lib/i18n"
import { serverError } from "../lib/resource"
import { Badge } from "./ui/badge"
import { Button } from "./ui/button"
import CheckInDialog from "./CheckInDialog"
import CheckOutDialog from "./CheckOutDialog"
import type { ShellContext } from "../AppShell"

/** What a Kamra Agent turn hands the chat (kamra.assistant._turn_cards). */
export type AgentCard =
  | { type: "stay"; reservation: string }
  | {
      type: "quote"
      room_type?: string
      check_in_date?: string
      check_out_date?: string
      adults?: number
      children?: number
      nights?: number
      total?: number
      deposit?: number
    }
  /** A money or booking change the agent proposed (kamra.assistant.CONFIRM_TOOLS):
   *  nothing runs until the user presses Confirm. */
  | {
      type: "confirm"
      token: string
      tool: string
      args: Record<string, unknown>
      /** saved with the conversation, so a reload shows it instead of the button */
      outcome?: "done" | "cancelled"
      result?: string
    }

export type ConfirmOutcome = { token: string; outcome: "done" | "cancelled"; result?: string }

/** One line a person (and the model, in later turns) can read from a tool result. */
export function resultText(result: unknown): string {
  if (!result || typeof result !== "object") return String(result ?? "")
  const r = result as Record<string, unknown>
  const keys = ["message", "reservation", "name", "folio", "status", "amount_text", "amount",
    "balance_due_text", "balance_due"]
  const parts = keys.filter((k) => r[k] != null && typeof r[k] !== "object").map((k) => `${k}: ${r[k]}`)
  return (parts.length ? parts.join(", ") : JSON.stringify(result)).slice(0, 300)
}

const money = (n: number) =>
  `${cur()}${Number(n || 0).toLocaleString(moneyLocale(), { maximumFractionDigits: 0 })}`

const day = (d?: string | null) =>
  d
    ? new Date(d + "T00:00:00").toLocaleDateString(uiDateLocale(undefined), {
        day: "numeric",
        month: "short",
      })
    : ""

const STATUS_TONE: Record<string, "green" | "sky" | "zinc" | "amber" | "rose"> = {
  Confirmed: "sky",
  "Checked In": "green",
  "Checked Out": "zinc",
  Cancelled: "rose",
  "No Show": "rose",
  Held: "amber",
  "Pending Payment": "amber",
}

/** A stay the agent touched, with the desk's own actions on it. Every button
 *  opens the same sheet or endpoint the rest of Kamra uses, as this user. */
function StayCard({ reservation }: { reservation: string }) {
  const { t } = useT()
  const navigate = useNavigate()
  const [stay, setStay] = useState<ReservationDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sheet, setSheet] = useState<"in" | "out" | null>(null)
  const [waiving, setWaiving] = useState(false)
  const [reason, setReason] = useState("")
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    reservationDetail(reservation)
      .then((d) => {
        setStay(d)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [reservation])
  useEffect(load, [load])

  if (error)
    return (
      <div className="rounded-xl border border-zinc-200 bg-zinc-50 px-3 py-2 text-xs text-zinc-500">
        {reservation} · {translate(error)}
      </div>
    )
  if (!stay)
    return <div className="h-24 animate-pulse rounded-xl border border-zinc-100 bg-zinc-50" />

  const due = Number(stay.money?.due || 0)
  const dep = stay.security_deposit
  const depositOpen = !!dep && dep.status === "Required" && dep.can_waive

  async function waive() {
    if (!reason.trim()) return
    setBusy(true)
    try {
      await call("kamra.api.waive_security_deposit", { reservation, reason: reason.trim() })
      setWaiving(false)
      setReason("")
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-xl border border-zinc-200 bg-white p-3 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="truncate text-sm font-semibold text-zinc-900">{stay.guest?.full_name}</div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-zinc-500">
            <span className="inline-flex items-center gap-1">
              <BedDouble className="size-3.5" aria-hidden />
              {stay.room_number ? t("Room {n}", { n: stay.room_number }) : stay.room_type_name || t("No room yet")}
            </span>
            <span className="inline-flex items-center gap-1">
              <CalendarDays className="size-3.5" aria-hidden />
              {day(stay.check_in_date)} - {day(stay.check_out_date)}
            </span>
            <span className="font-mono text-[11px] text-zinc-400">{stay.name}</span>
          </div>
        </div>
        <Badge tone={STATUS_TONE[stay.status] ?? "zinc"}>{t(stay.status)}</Badge>
      </div>

      <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
        <span className={due > 0 ? "font-medium text-amber-700" : "text-zinc-500"}>
          {due > 0 ? t("{amount} due", { amount: money(due) }) : t("Nothing due")}
        </span>
        {dep && dep.status !== "None" && (
          <span className="inline-flex items-center gap-1 text-zinc-500">
            <ShieldCheck className="size-3.5" aria-hidden />
            {t("Security deposit: {status}", { status: t(dep.status) })}
          </span>
        )}
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {stay.actions?.can_check_in && (
          <Button className="px-2.5 py-1 text-xs" onClick={() => setSheet("in")}>{t("Check in")}</Button>
        )}
        {stay.actions?.can_check_out && (
          <Button className="px-2.5 py-1 text-xs" onClick={() => setSheet("out")}>{t("Check out")}</Button>
        )}
        {stay.folio_name && due > 0 && (
          <Button
            variant="outline"
            className="px-2.5 py-1 text-xs"
            onClick={() => navigate(`/billing/${encodeURIComponent(stay.folio_name!)}`)}
          >
            {t("Collect {amount}", { amount: money(due) })}
          </Button>
        )}
        {stay.folio_name && (
          <Button
            variant="outline"
            className="px-2.5 py-1 text-xs"
            onClick={() => navigate(`/billing/${encodeURIComponent(stay.folio_name!)}`)}
          >
            <Receipt className="size-3.5" aria-hidden />
            {t("Open folio")}
          </Button>
        )}
        {depositOpen && !waiving && (
          <Button variant="outline" className="px-2.5 py-1 text-xs" onClick={() => setWaiving(true)}>
            {t("Waive deposit")}
          </Button>
        )}
        <Button
          variant="ghost"
          className="px-2.5 py-1 text-xs"
          onClick={() => navigate(`/grc/${encodeURIComponent(stay.name)}`)}
        >
          {t("Open stay")}
        </Button>
      </div>

      {waiving && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input
            autoFocus
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={t("Reason (goes on the record)")}
            className="min-w-0 flex-1 rounded-lg border border-zinc-200 px-2.5 py-1 text-xs outline-none focus:border-brand-400"
          />
          <Button className="px-2.5 py-1 text-xs" disabled={busy || !reason.trim()} onClick={waive}>
            {t("Waive")}
          </Button>
          <Button variant="ghost" className="px-2.5 py-1 text-xs" onClick={() => setWaiving(false)}>
            {t("Cancel")}
          </Button>
        </div>
      )}

      {sheet === "in" && (
        <CheckInDialog
          reservation={stay.name}
          onClose={() => setSheet(null)}
          onDone={() => {
            setSheet(null)
            load()
          }}
        />
      )}
      {sheet === "out" && (
        <CheckOutDialog
          reservation={stay.name}
          onClose={() => setSheet(null)}
          onDone={() => {
            setSheet(null)
            load()
          }}
        />
      )}
    </div>
  )
}

/** A quote the agent priced; Book opens the normal booking dialog with it. */
function QuoteCard({ card }: { card: Extract<AgentCard, { type: "quote" }> }) {
  const { t } = useT()
  const shell = useOutletContext<ShellContext | undefined>()
  return (
    <div className="rounded-xl border border-zinc-200 bg-white p-3 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-sm font-semibold text-zinc-900">{card.room_type}</div>
          <div className="mt-0.5 text-xs text-zinc-500">
            {day(card.check_in_date)} - {day(card.check_out_date)}
            {card.nights ? ` · ${t("{n} nights", { n: card.nights })}` : ""}
            {card.adults ? ` · ${t("{n} adults", { n: card.adults })}` : ""}
            {card.children ? ` · ${t("{n} children", { n: card.children })}` : ""}
          </div>
        </div>
        <div className="text-right">
          <div className="text-sm font-semibold tabular-nums text-zinc-900">{money(card.total ?? 0)}</div>
          {!!card.deposit && (
            <div className="text-[11px] text-zinc-500">
              {t("+ {amount} refundable deposit", { amount: money(card.deposit) })}
            </div>
          )}
        </div>
      </div>
      {shell?.canBook && (
        <div className="mt-3">
          <Button
            className="px-2.5 py-1 text-xs"
            onClick={() =>
              shell.openBooking({
                room_type: card.room_type,
                date: card.check_in_date,
                stays: card.nights,
                adults: card.adults,
                children: card.children,
              })
            }
          >
            {t("Book")}
          </Button>
        </div>
      )}
    </div>
  )
}

/** The agent's proposed action, shown as it will run. Confirm sends only the
 *  server's one-time token; the tool and arguments were fixed when it was issued. */
function ConfirmCard({ card, onOutcome }: {
  card: Extract<AgentCard, { type: "confirm" }>
  onOutcome?: (o: ConfirmOutcome) => void
}) {
  const { t } = useT()
  const [state, setState] = useState<"ready" | "busy" | "done" | "cancelled">(card.outcome ?? "ready")
  const [result, setResult] = useState(card.result ?? "")
  const [error, setError] = useState<string | null>(null)

  async function confirm() {
    setState("busy")
    setError(null)
    try {
      const res = await call<{ result: unknown; already_done?: boolean }>(
        "kamra.assistant.confirm_action", { token: card.token })
      const text = (res.already_done ? translate("Already done earlier") + " - " : "") + resultText(res.result)
      setResult(text)
      setState("done")
      onOutcome?.({ token: card.token, outcome: "done", result: text })
    } catch (e) {
      setError(serverError(e))
      setState("ready")
    }
  }

  function cancel() {
    setState("cancelled")
    onOutcome?.({ token: card.token, outcome: "cancelled" })
  }

  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 shadow-sm">
      <div className="text-sm font-semibold text-zinc-900">{card.tool.replace(/_/g, " ")}</div>
      <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs text-zinc-600">
        {Object.entries(card.args || {}).map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-zinc-500">{k.replace(/_/g, " ")}</dt>
            <dd className="break-words font-medium text-zinc-800">
              {typeof v === "object" ? JSON.stringify(v) : String(v)}
            </dd>
          </div>
        ))}
      </dl>
      {error && <p className="mt-2 text-xs text-rose-700">{translate(error)}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        {state === "done" ? (
          <span className="text-xs font-medium text-emerald-700">
            {t("Done")}{result ? `: ${result}` : ""}
          </span>
        ) : state === "cancelled" ? (
          <span className="text-xs text-zinc-500">{t("Not done")}</span>
        ) : (
          <>
            <Button className="px-2.5 py-1 text-xs" disabled={state === "busy"} onClick={confirm}>
              {t("Confirm")}
            </Button>
            <Button variant="ghost" className="px-2.5 py-1 text-xs" disabled={state === "busy"} onClick={cancel}>
              {t("Cancel")}
            </Button>
          </>
        )}
      </div>
    </div>
  )
}

export default function AgentCards({ cards, onOutcome }: {
  cards: AgentCard[]
  onOutcome?: (o: ConfirmOutcome) => void
}) {
  if (!cards.length) return null
  return (
    <div className="grid gap-2">
      {cards.map((c, i) =>
        c.type === "stay" ? (
          <StayCard key={c.reservation} reservation={c.reservation} />
        ) : c.type === "confirm" ? (
          <ConfirmCard key={c.token} card={c} onOutcome={onOutcome} />
        ) : (
          <QuoteCard key={`q${i}`} card={c} />
        ),
      )}
    </div>
  )
}
