/*  Desk extras (#535): turnaways, house accounts, loyalty points and
    express check-out. Each shows only when the property turns it on
    (Settings > Front Desk > Desk extras); the server refuses otherwise. */

import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { call, getCurrentProperty } from "../lib/api"
import { serverError } from "../lib/resource"
import { useAuth } from "../lib/auth"
import { fmtMoney } from "../lib/money"
import { useT } from "../lib/i18n"
import { Button } from "./ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card"

export interface DeskFeatures {
  turnaways: boolean
  house_accounts: boolean
  express_checkout: boolean
  loyalty: boolean
  loyalty_point_value: number
}

const inputCls =
  "rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

/** The property's desk extras; null until the server answers (or for an
    older server, which has none). */
export function useDeskFeatures(property?: string): DeskFeatures | null {
  const prop = property || getCurrentProperty()
  const [f, setF] = useState<DeskFeatures | null>(null)
  useEffect(() => {
    if (!prop) return
    call<DeskFeatures>("kamra.desk_extras.desk_features", { property: prop })
      .then(setF).catch(() => setF(null))
  }, [prop])
  return f
}

// --- turnaways -----------------------------------------------------------

export const TURNAWAY_REASONS = [
  "Sold out", "Room type sold out", "Rate too high", "Stay restriction", "Booked elsewhere", "Other",
] as const
export const TURNAWAY_SOURCES = ["Phone", "Walk-in", "Email", "Website", "OTA", "AI Agent", "Other"] as const

/** Log a stay the hotel could not take, from what the booking form holds. */
export function TurnawayLogger(props: {
  stay: { arrival_date: string; nights: number; room_type?: string; adults: number; children: number; rooms?: number }
  soldOut?: boolean
  source?: string
}) {
  const { t } = useT()
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState<string>(props.soldOut ? "Sold out" : "Rate too high")
  const [source, setSource] = useState<string>(props.source ?? "Phone")
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  if (!open)
    return (
      <button type="button" className="text-xs text-brand-700 hover:underline"
        onClick={() => { setOpen(true); setMsg(null); setReason(props.soldOut ? "Sold out" : "Rate too high") }}>
        {msg ?? t("Could not book? Log a turnaway")}
      </button>
    )
  return (
    <div className="space-y-2 rounded-lg border border-zinc-200 p-2 text-sm">
      <div className="text-xs font-medium text-zinc-500">{t("Log a turnaway")}</div>
      <div className="flex flex-wrap gap-2">
        <select className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} aria-label={t("Reason")}>
          {TURNAWAY_REASONS.map((r) => <option key={r} value={r}>{t(r)}</option>)}
        </select>
        <select className={inputCls} value={source} onChange={(e) => setSource(e.target.value)} aria-label={t("Source")}>
          {TURNAWAY_SOURCES.map((s) => <option key={s} value={s}>{t(s)}</option>)}
        </select>
      </div>
      <div className="flex gap-2">
        <Button variant="outline" disabled={busy} onClick={() => setOpen(false)}>{t("Cancel")}</Button>
        <Button disabled={busy || !props.stay.arrival_date} onClick={async () => {
          setBusy(true)
          try {
            await call("kamra.desk_extras.log_turnaway", {
              property: getCurrentProperty(), reason, source,
              arrival_date: props.stay.arrival_date, nights: props.stay.nights,
              room_type: props.stay.room_type || undefined, rooms: props.stay.rooms ?? 1,
              adults: props.stay.adults, children: props.stay.children,
            })
            setMsg(t("Turnaway logged"))
            setOpen(false)
          } catch (e) {
            setMsg(serverError(e))
            setOpen(false)
          } finally {
            setBusy(false)
          }
        }}>{t("Log turnaway")}</Button>
      </div>
    </div>
  )
}

// --- house accounts ------------------------------------------------------

interface HouseAccount {
  name: string; guest_name: string; opened_on: string; grand_total: number; balance: number
}

export function HouseAccountsCard() {
  const { t } = useT()
  const navigate = useNavigate()
  const features = useDeskFeatures()
  const [rows, setRows] = useState<HouseAccount[]>([])
  const [name, setName] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const on = Boolean(features?.house_accounts)
  useEffect(() => {
    if (!on) return
    call<HouseAccount[]>("kamra.desk_extras.house_accounts", { property: getCurrentProperty() })
      .then(setRows).catch((e) => setError(serverError(e)))
  }, [on])
  if (!on) return null
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>{t("House accounts")}</CardTitle>
          <p className="mt-0.5 text-xs text-zinc-400">
            {t("Bills with no stay, for walk-in sales and internal charges. Close one when its balance is zero.")}
          </p>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <input className={`${inputCls} min-w-48 flex-1`} value={name} onChange={(e) => setName(e.target.value)}
            placeholder={t("Name, e.g. Staff meals or Walk-in: Asha")} aria-label={t("Account name")} />
          <Button disabled={busy || !name.trim()} onClick={async () => {
            setBusy(true)
            setError(null)
            try {
              const r = await call<{ folio: string }>("kamra.desk_extras.open_house_account", {
                property: getCurrentProperty(), account_name: name.trim(),
              })
              navigate(`/billing/${encodeURIComponent(r.folio)}`)
            } catch (e) {
              setError(serverError(e))
            } finally {
              setBusy(false)
            }
          }}>{t("Open house account")}</Button>
        </div>
        {error && <p className="text-xs text-rose-600">{error}</p>}
        {rows.length ? (
          <ul className="divide-y divide-zinc-100 text-sm">
            {rows.map((r) => (
              <li key={r.name}>
                <button type="button" className="flex w-full items-center justify-between gap-3 py-1.5 text-left hover:bg-zinc-50"
                  onClick={() => navigate(`/billing/${encodeURIComponent(r.name)}`)}>
                  <span className="font-medium">{r.guest_name}</span>
                  <span className="text-xs text-zinc-500">{t("Owed: {amt}", { amt: fmtMoney(r.balance) })}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-zinc-400">{t("No open house accounts.")}</p>
        )}
      </CardContent>
    </Card>
  )
}

// --- loyalty points ------------------------------------------------------

interface LoyaltyAccount {
  balance: number
  point_value: number
  history: { name: string; creation: string; kind: string; points: number; amount: number | null;
    reservation: string | null; allowance_serial: string | null; reason: string | null }[]
}

const MANAGERS = ["Finance", "Hotel Admin", "System Manager", "Administrator"]

/** A guest's points: balance and history, a manager's adjustment, and on an
    open bill (`folio`) spending them as a credit. */
export function LoyaltyPoints(props: {
  property: string
  guest: string | null | undefined
  folio?: string
  folioOpen?: boolean
  onChanged?: () => void
}) {
  const { t } = useT()
  const { roles } = useAuth()
  const features = useDeskFeatures(props.property)
  const [acc, setAcc] = useState<LoyaltyAccount | null>(null)
  const [redeem, setRedeem] = useState("")
  const [adjust, setAdjust] = useState({ points: "", reason: "" })
  const [showHistory, setShowHistory] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [tick, setTick] = useState(0)
  const on = Boolean(features?.loyalty && props.guest)
  useEffect(() => {
    if (!on || !props.guest) return
    call<LoyaltyAccount>("kamra.desk_extras.loyalty_account", { property: props.property, guest: props.guest })
      .then(setAcc).catch((e) => setError(serverError(e)))
  }, [on, props.property, props.guest, tick])
  if (!on) return null
  const isManager = roles.some((r) => MANAGERS.includes(r))

  async function run(fn: () => Promise<unknown>) {
    setBusy(true)
    setError(null)
    try {
      await fn()
      setTick((x) => x + 1)
      props.onChanged?.()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mt-1 w-full border-t border-zinc-100 pt-3 text-sm">
      <div className="mb-2 text-xs font-medium uppercase tracking-wider text-zinc-400">
        {t("Loyalty points")}
        {acc && (
          <span className="ml-1.5 normal-case tracking-normal text-zinc-600">
            {t("{n} points, worth {amt}", { n: acc.balance, amt: fmtMoney(acc.balance * acc.point_value) })}
          </span>
        )}
      </div>
      {props.folio && props.folioOpen && acc && acc.balance > 0 && (
        <div className="mb-2 flex flex-wrap items-end gap-2">
          <input className={`${inputCls} w-28`} type="number" min={1} max={acc.balance} value={redeem}
            onChange={(e) => setRedeem(e.target.value)} placeholder={t("Points")} aria-label={t("Points to redeem")} />
          <Button variant="outline" disabled={busy || !(Number(redeem) > 0)} onClick={() => run(async () => {
            await call("kamra.desk_extras.redeem_points", { folio: props.folio, points: Number(redeem) })
            setRedeem("")
          })}>
            {Number(redeem) > 0
              ? t("Redeem for {amt}", { amt: fmtMoney(Number(redeem) * acc.point_value) })
              : t("Redeem")}
          </Button>
        </div>
      )}
      {isManager && (
        <div className="mb-2 flex flex-wrap items-end gap-2">
          <input className={`${inputCls} w-28`} type="number" value={adjust.points}
            onChange={(e) => setAdjust({ ...adjust, points: e.target.value })}
            placeholder={t("+/- points")} aria-label={t("Points to add or take away")} />
          <input className={`${inputCls} min-w-40 flex-1`} value={adjust.reason}
            onChange={(e) => setAdjust({ ...adjust, reason: e.target.value })}
            placeholder={t("Reason (required)")} aria-label={t("Reason")} />
          <Button variant="outline" disabled={busy || !Number(adjust.points) || !adjust.reason.trim()}
            onClick={() => run(async () => {
              await call("kamra.desk_extras.adjust_points", {
                property: props.property, guest: props.guest,
                points: Number(adjust.points), reason: adjust.reason.trim(),
              })
              setAdjust({ points: "", reason: "" })
            })}>{t("Adjust points")}</Button>
        </div>
      )}
      {error && <p className="mb-2 text-xs text-rose-600">{error}</p>}
      {acc && acc.history.length > 0 && (
        <button type="button" className="text-xs text-brand-700 hover:underline"
          onClick={() => setShowHistory((s) => !s)}>
          {showHistory ? t("Hide points history") : t("Points history")}
        </button>
      )}
      {showHistory && acc && (
        <ul className="mt-1 divide-y divide-zinc-100 text-xs">
          {acc.history.map((h) => (
            <li key={h.name} className="flex flex-wrap justify-between gap-2 py-1">
              <span className="text-zinc-500">{String(h.creation).slice(0, 10)}</span>
              <span className="flex-1">
                {t(h.kind)}
                {h.reason ? ` · ${h.reason}` : ""}
                {h.allowance_serial ? ` · ${h.allowance_serial}` : ""}
              </span>
              <span className={h.points < 0 ? "text-rose-600" : "text-emerald-700"}>
                {h.points > 0 ? `+${h.points}` : h.points}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

// --- express check-out ---------------------------------------------------

/** One step for a guest whose bill is paid: check out, issue the invoice
    and send it. Shown by the check-out sheet when the bill is settled. */
export function ExpressCheckout(props: {
  reservation: string
  onDone: (invoices: string[]) => void
}) {
  const { t } = useT()
  const [via, setVia] = useState<"email" | "whatsapp" | "none">("email")
  const [email, setEmail] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <div className="space-y-2 rounded-lg border border-emerald-200 bg-emerald-50/50 p-3 text-sm">
      <div className="font-medium">{t("Express check-out")}</div>
      <p className="text-xs text-zinc-600">
        {t("The bill is paid. Check out, issue the invoice and send it in one step.")}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <select className={inputCls} value={via} aria-label={t("Send the invoice by")}
          onChange={(e) => setVia(e.target.value as typeof via)}>
          <option value="email">{t("Email")}</option>
          <option value="whatsapp">{t("WhatsApp")}</option>
          <option value="none">{t("Do not send")}</option>
        </select>
        {via === "email" && (
          <input className={`${inputCls} min-w-48 flex-1`} type="email" value={email}
            onChange={(e) => setEmail(e.target.value)} placeholder={t("Email (blank: the guest's own)")} aria-label={t("Guest email")} />
        )}
        <Button disabled={busy} onClick={async () => {
          setBusy(true)
          setError(null)
          try {
            const r = await call<{ invoices: string[] }>("kamra.desk_extras.express_check_out", {
              reservation: props.reservation, send_via: via, email: via === "email" ? email.trim() || undefined : undefined,
            })
            props.onDone(r.invoices)
          } catch (e) {
            setError(serverError(e))
          } finally {
            setBusy(false)
          }
        }}>{busy ? t("Checking out…") : t("Express check-out")}</Button>
      </div>
      {error && <p className="text-xs text-rose-600">{error}</p>}
    </div>
  )
}
