import { useCallback, useEffect, useState } from "react"
import { Loader2, Wallet } from "lucide-react"
import { call, getCurrentProperty } from "../lib/api"
import { useCashierAuth } from "../lib/cashierAuth"
import { serverError } from "../lib/resource"
import { useT, t as translate } from "../lib/i18n"
import { terminalDisplayName } from "../lib/cashierVariance"
import { Button } from "./ui/button"

/** The caller's till at a property (kamra.cashier.till_state). */
export interface TillState {
  property: string
  property_name?: string
  /** does this property take money through tills at all */
  required: boolean
  /** open, or not needed here: money can move */
  open: boolean
  session: string | null
  cashier_terminal?: string | null
  terminal_name?: string | null
  can_open: boolean
  who_can_open: string[]
  business_date: string
}

type TerminalOption = {
  name: string
  terminal_name: string
  kind: string
  default_float: number
  open_session: { user: string; user_full_name?: string } | null
}

/** Load the caller's till; `refresh` after opening it. */
export function useTill(property?: string, enabled = true) {
  const [till, setTill] = useState<TillState | null>(null)
  const refresh = useCallback(async () => {
    try {
      setTill(
        await call<TillState>("kamra.cashier.my_till", {
          property: property || getCurrentProperty(),
        }),
      )
    } catch {
      setTill(null)
    }
  }, [property])
  useEffect(() => {
    if (enabled) void refresh()
  }, [enabled, refresh])
  return { till, refresh }
}

/** Compact indicator on payment screens showing which counter/shift receives the money. */
export function ActiveTillBadge(props: { till: TillState | null }) {
  const { t } = useT()
  const till = props.till
  if (!till || !till.open || !till.session) return null
  const label = terminalDisplayName(till.terminal_name, !till.cashier_terminal, t)
  return (
    <div
      data-active-till-indicator
      className="flex flex-wrap items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50/70 px-2.5 py-1.5 text-xs text-emerald-900"
    >
      <Wallet className="size-3.5 shrink-0 text-emerald-700" aria-hidden />
      <span className="font-medium">
        {t("Receiving into counter: {counter}", { counter: label })}
      </span>
    </div>
  )
}

/* Shown where a sheet is about to take or give back money and the
   operator's till is closed: open it right here (kamra.cashier.open_session,
   the same call as Finance > Cashier) instead of leaving the guest at the
   desk. A role that may not open a till is told who can. */
export default function TillCard(props: {
  till: TillState | null
  /** called once the till is open: reload whatever the sheet shows */
  onOpened: () => void
  /** what the money is for, e.g. "to take the deposit" */
  purpose?: string
}) {
  const { t } = useT()
  const { ensureUnlocked, status: pinStatus } = useCashierAuth()
  const [float, setFloat] = useState("")
  const [terminals, setTerminals] = useState<TerminalOption[]>([])
  const [terminalSel, setTerminalSel] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const till = props.till

  const loadTerminals = useCallback(async () => {
    if (!till || till.open) return
    try {
      const rows = await call<TerminalOption[]>("kamra.cashier.terminals", {
        property: till.property,
      })
      const usable = rows.filter((x) => x.kind !== "Cash Office")
      setTerminals(usable)
      const free = usable.filter((x) => !x.open_session)
      setTerminalSel((prev) => {
        if (prev && free.some((x) => x.name === prev)) return prev
        if (free.length === 1) {
          if (free[0].default_float && !float) setFloat(String(free[0].default_float))
          return free[0].name
        }
        return ""
      })
    } catch {
      setTerminals([])
    }
  }, [till, float])

  useEffect(() => {
    void loadTerminals()
  }, [loadTerminals])

  if (!till || till.open) return null

  const freeTerminals = terminals.filter((x) => !x.open_session)

  async function open() {
    if (!till) return
    if (terminals.length > 0 && !terminalSel) {
      setError(t("Select a counter before opening your shift."))
      return
    }
    setBusy(true)
    setError(null)
    try {
      if (pinStatus?.required) await ensureUnlocked()
      await call("kamra.cashier.open_session", {
        property: till.property,
        opening_float: Number(float || 0),
        ...(terminalSel ? { cashier_terminal: terminalSel } : {}),
      })
      props.onOpened()
    } catch (e) {
      setError(serverError(e))
      await loadTerminals()
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      data-testid="till-card"
      className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950 sm:p-4"
    >
      <h3 className="flex items-center gap-2 font-semibold">
        <Wallet className="size-4 shrink-0 text-amber-700" aria-hidden />
        {t("Your till is closed")}
      </h3>
      {till.can_open ? (
        terminals.length === 0 ? (
          <p className="mt-1 text-amber-900">
            {t(
              "No counters are configured for this branch yet. Ask an admin to configure counters before opening a shift.",
            )}
          </p>
        ) : freeTerminals.length === 0 ? (
          <p className="mt-1 text-amber-900">
            {t(
              "All counters at this branch currently have an open shift. Wait for a counter to close or ask an admin.",
            )}
          </p>
        ) : (
          <>
            <p className="mt-1 text-amber-900">
              {props.purpose
                ? t(
                    "Select a counter and open your till {purpose}. Count the cash in the drawer and enter it as the opening float (0 if it is empty).",
                    { purpose: props.purpose },
                  )
                : t(
                    "Select a counter and open your till to take or give back money. Count the cash in the drawer and enter it as the opening float (0 if it is empty).",
                  )}
            </p>
            <div className="mt-3 flex flex-wrap items-end gap-2">
              <label className="block min-w-0 flex-1 sm:flex-none text-xs">
                <span className="mb-1 block text-amber-800">{t("Counter")}</span>
                <select
                  className="w-full sm:w-48 rounded-lg border border-amber-300 bg-white px-3 py-2 text-sm"
                  value={terminalSel}
                  onChange={(e) => {
                    setTerminalSel(e.target.value)
                    const tm = freeTerminals.find((x) => x.name === e.target.value)
                    if (tm && tm.default_float) setFloat(String(tm.default_float))
                  }}
                >
                  <option value="">{t("Select counter")}</option>
                  {freeTerminals.map((tm) => (
                    <option key={tm.name} value={tm.name}>
                      {tm.terminal_name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block text-xs">
                <span className="mb-1 block text-amber-800">{t("Opening float")}</span>
                <input
                  className="w-32 rounded-lg border border-amber-300 bg-white px-3 py-2 text-sm tabular-nums"
                  type="number"
                  min="0"
                  inputMode="decimal"
                  placeholder="0"
                  value={float}
                  onChange={(e) => setFloat(e.target.value)}
                />
              </label>
              <Button disabled={busy || !terminalSel} onClick={() => void open()}>
                {busy ? <Loader2 className="size-4 animate-spin" aria-hidden /> : null}
                {t("Open my till")}
              </Button>
            </div>
            <p className="mt-2 text-xs text-amber-800">
              {t("You close it at the end of your shift with a cash count (Finance, Cashier).")}
            </p>
          </>
        )
      ) : (
        <p className="mt-1 text-amber-900">
          {t("Your role can't open a till. Ask {who} to take the money.", {
            who: till.who_can_open.map((r) => t(r)).join(", "),
          })}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-2 text-rose-700 break-words">
          {translate(error)}
        </p>
      )}
    </section>
  )
}
