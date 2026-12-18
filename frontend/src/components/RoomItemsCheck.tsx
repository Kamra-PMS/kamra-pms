import { useCallback, useEffect, useState } from "react"
import { Boxes, Check } from "lucide-react"

import { serverError } from "../lib/api"
import { useT, uiDateLocale } from "../lib/i18n"
import { cur, fmtMoney, moneyDigits, moneyLocale } from "../lib/money"
import { typedAmount } from "../lib/typedAmount"
import { cn } from "../lib/utils"
import { requestRoomCheck, settleMissingItem, stayAssetCheck, type MissingItem, type StayAssetCheck } from "../lib/roomAssets"
import { Button } from "./ui/button"

/** Check-out: what housekeeping's count of the room found. An item counted
 * fewer than before shows red; the desk calls the guest, ticks that it is
 * really missing and types an amount to charge it, or decides not to charge.
 * Charges post as "Stolen / Damaged Items" (kamra.room_assets). Nothing shows
 * when the hotel lists no room items. */
export function RoomItemsCheck({ reservation, onCharged, skipReason, onSkipReason, onWaiting }: {
  reservation: string
  onCharged: () => void
  /** null: not skipping the room check */
  skipReason: string | null
  onSkipReason: (reason: string | null) => void
  /** check-out has to wait for housekeeping */
  onWaiting: (waiting: boolean) => void
}) {
  const { t } = useT()
  const [data, setData] = useState<StayAssetCheck | null>(null)
  const [confirmed, setConfirmed] = useState<Record<string, boolean>>({})
  const [amounts, setAmounts] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    stayAssetCheck(reservation)
      .then(setData)
      .catch(() => setData(null))
  }, [reservation])
  useEffect(load, [load])

  const waiting = !!data?.required && !data.count
  useEffect(() => {
    if (data) onWaiting(waiting)
  }, [data, waiting, onWaiting])
  // the desk watches the box while the phone counts
  useEffect(() => {
    if (!waiting) return
    const timer = setInterval(load, 5000)
    return () => clearInterval(timer)
  }, [waiting, load])

  async function ask() {
    setError(null)
    try {
      await requestRoomCheck(reservation)
      load()
    } catch (e) {
      setError(serverError(e))
    }
  }

  const settings = (
    <a className="text-xs underline opacity-70" href="/kamra/settings/housekeeping" target="_blank" rel="noreferrer">
      {t("Room check settings")}
    </a>
  )

  if (!data?.enabled) return null
  const count = data.count
  if (!count && data.required)
    return (
      <section className="space-y-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
        <div className="flex flex-wrap items-center gap-2">
          <Boxes className="size-4 shrink-0" aria-hidden />
          <span className="font-medium">
            {!data.request
              ? t("Room {num} must be checked before check-out.", { num: data.room_number ?? "" })
              : data.request.status === "Taken"
                ? t("{who} is checking room {num}…", { who: data.request.by ?? "", num: data.room_number ?? "" })
                : t("Waiting for housekeeping to take room {num}…", { num: data.room_number ?? "" })}
          </span>
          <span className="ml-auto">
            {data.request
              ? <button className="font-medium underline" onClick={load}>{t("Refresh")}</button>
              : <Button onClick={ask}>{t("Request room check")}</Button>}
          </span>
        </div>
        {data.request?.alerts && (
          <p>
            {data.request.alerts.unanswered
              ? t("Nobody has answered {of} phone alerts. Please call housekeeping.", { of: data.request.alerts.of })
              : data.request.alerts.phones === 0
                ? t("No housekeeping phone has alerts on. Please call housekeeping.")
                : data.request.alerts.sent === 0
                  ? t("Ringing housekeeping phones…")
                  : t("Phone alert {sent} of {of} sent.", { sent: data.request.alerts.sent, of: data.request.alerts.of })}
            {data.request.alerts.unanswered && (
              <button className="ml-2 font-medium underline" onClick={ask}>{t("Alert again")}</button>
            )}
          </p>
        )}
        {data.can_skip && (skipReason === null ? (
          <button className="underline" onClick={() => onSkipReason("")}>
            {t("Check out without a room check")}
          </button>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <input
              className="min-w-48 flex-1 rounded-lg border border-amber-300 bg-white px-2 py-1.5"
              placeholder={t("Why is the room not being checked?")}
              value={skipReason}
              onChange={(e) => onSkipReason(e.target.value)}
            />
            <button className="underline" onClick={() => onSkipReason(null)}>{t("Cancel")}</button>
          </div>
        ))}
        <div>{settings}</div>
        {error && <p role="alert" className="text-rose-800">{error}</p>}
      </section>
    )
  if (!count)
    return (
      <section className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/60 p-3 text-sm text-amber-900">
        <Boxes className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span>
          {data.room_number
            ? t("Room items: housekeeping has not counted room {num} for this stay yet.", { num: data.room_number })
            : t("Room items: housekeeping has not counted the room for this stay yet.")}
        </span>
        <button className="ml-auto shrink-0 font-medium underline" onClick={load}>
          {t("Refresh")}
        </button>
        {settings}
      </section>
    )

  const when = new Date(count.counted_on.replace(" ", "T")).toLocaleTimeString(uiDateLocale(), {
    hour: "numeric",
    minute: "2-digit",
  })

  async function decide(m: MissingItem, charge: boolean) {
    if (!count) return
    const amount = charge ? typedAmount(amounts[m.line] ?? "", moneyLocale(), Math.min(moneyDigits(), 3)) : null
    setBusy(m.line)
    setError(null)
    try {
      await settleMissingItem(count.name, m.line, charge, !!confirmed[m.line], amount)
      load()
      if (charge) onCharged()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(null)
    }
  }

  if (!count.missing.length)
    return (
      <section className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50/60 p-3 text-sm text-emerald-900">
        <Check className="size-4 shrink-0" aria-hidden />
        {t("Room items: all {n} items there (counted by {who}, {when}).", {
          n: count.items,
          who: count.counted_by,
          when,
        })}
      </section>
    )

  return (
    <section className="rounded-xl border border-rose-200 bg-rose-50/50 p-3 sm:p-4">
      <h3 className="mb-1 flex items-center gap-2 text-sm font-semibold text-rose-800">
        <Boxes className="size-4" aria-hidden />
        {t("Room items missing")}
      </h3>
      <p className="mb-3 text-xs text-zinc-500">
        {t("Counted by {who}, {when}. Call the guest before you charge.", { who: count.counted_by, when })}
      </p>
      <ul className="space-y-2">
        {count.missing.map((m) => {
          const typed = amounts[m.line] ?? ""
          const amount = typedAmount(typed, moneyLocale(), Math.min(moneyDigits(), 3))
          return (
            <li key={m.line} className="rounded-lg border border-rose-200 bg-white p-3 text-sm">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="font-semibold text-rose-700">{m.item_name}</span>
                <span className="tabular-nums text-zinc-600">
                  {t("before {before}, now {now}", { before: m.expected, now: m.counted })}{" "}
                  <span className="font-semibold text-rose-700">{t("{n} missing", { n: m.short })}</span>
                </span>
              </div>
              {m.decision ? (
                <p className={cn("mt-1 text-sm", m.decision === "Charged" ? "text-rose-800" : "text-zinc-500")}>
                  {m.decision === "Charged"
                    ? t("Charged {amount} on the bill.", { amount: fmtMoney(m.amount) })
                    : t("Not charged.")}
                </p>
              ) : (
                <div className="mt-2 space-y-2">
                  <label className="flex items-start gap-2">
                    <input
                      type="checkbox"
                      className="mt-0.5 size-4"
                      checked={!!confirmed[m.line]}
                      onChange={(e) => setConfirmed((c) => ({ ...c, [m.line]: e.target.checked }))}
                    />
                    <span>{t("I called the guest and it is really missing")}</span>
                  </label>
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      className="w-32 rounded-lg border border-zinc-300 px-2 py-1.5 tabular-nums"
                      placeholder={t("Amount {cur}", { cur: cur() })}
                      inputMode={moneyDigits() > 0 ? "decimal" : "numeric"}
                      value={typed}
                      onChange={(e) => setAmounts((a) => ({ ...a, [m.line]: e.target.value }))}
                    />
                    <Button
                      disabled={busy === m.line || !confirmed[m.line] || amount === null}
                      title={!confirmed[m.line] ? t("Tick that you called the guest first.") : undefined}
                      onClick={() => decide(m, true)}
                    >
                      {amount === null ? t("Charge guest") : t("Charge {amount}", { amount: fmtMoney(amount) })}
                    </Button>
                    <Button variant="outline" disabled={busy === m.line} onClick={() => decide(m, false)}>
                      {t("Don't charge")}
                    </Button>
                  </div>
                  {typed.trim() !== "" && amount === null && (
                    <p className="text-xs text-rose-700">{t("Check the amount.")}</p>
                  )}
                </div>
              )}
            </li>
          )
        })}
      </ul>
      {error && <p role="alert" className="mt-2 text-sm text-rose-800">{error}</p>}
    </section>
  )
}
