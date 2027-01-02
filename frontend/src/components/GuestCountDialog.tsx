/*  How many sleep in the room, on a saved booking (kamra.extra_bed): adults,
    children, whether the ones above what the room price covers need an extra
    bed, and how many of them the meal plan is for. The room type's extra adult / child price is charged as on a new
    booking; the server prices the change first, so the desk sees the new total. */

import { useEffect, useState } from "react"
import { X } from "lucide-react"
import { call, type GuestCount } from "../lib/api"
import { serverError } from "../lib/resource"
import { useT } from "../lib/i18n"
import { cur, fmtAmount } from "../lib/money"
import { mealsToSend } from "../lib/occupancy"
import { CountInput } from "./CountInput"
import { MealCount, useMealWords } from "./MealCount"
import { cn } from "../lib/utils"
import { Button } from "./ui/button"

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

export type { GuestCount }

type Preview = {
  current_amount: number
  new_amount: number
  difference: number
  kept_nights: number
}

function GuestCountDialog(props: {
  reservation: string
  now: GuestCount
  tellsNow: boolean
  onClose: () => void
  onDone: () => void
}) {
  const { t } = useT()
  const { now } = props
  const [adults, setAdults] = useState(now.adults)
  const [children, setChildren] = useState(now.children)
  const [bed, setBed] = useState(now.beds > 0)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const above = (a: number, c: number) => a + c - now.infants > now.included
  const offersBed = above(adults, children)
  const beds = bed && (offersBed || now.beds > 0) ? now.beds || 1 : 0
  const sleeping = adults + children - now.infants
  const full = now.max_total > 0 && sleeping >= now.max_total
  const tooMany = now.max_total > 0 && sleeping > now.max_total
  // everyone eats: a guest added here eats too, until the desk counts them
  const plans = now.meal_plans ?? []
  const party = adults + children
  const wereAll = !!now.meals && now.meals >= now.adults + now.children
  const [counted, setCounted] = useState<number | "all">(wereAll ? "all" : now.meals ?? 0)
  const meals = counted === "all" ? party : Math.min(counted, party)
  const [planName, setPlanName] = useState(
    plans.some((p) => p.name === now.meal_plan) ? now.meal_plan! : plans[0]?.name ?? "")
  const plan = plans.find((p) => p.name === planName)
  const mealsChanged = !!plan && (meals !== (now.meals ?? 0) || (meals > 0 && planName !== now.meal_plan))
  const changed = adults !== now.adults || children !== now.children || beds !== now.beds || mealsChanged
  const mealArgs = plan ? mealsToSend(meals, planName, now.meal_plan) : {}
  const mealKey = JSON.stringify(mealArgs)

  const pick = (a: number, c: number) => {
    // when the party first goes above what the price covers: ticked by itself
    // or left to the desk, as the hotel set it
    if (above(a, c) !== offersBed) setBed(above(a, c) && now.ticked !== 0)
    setAdults(a)
    setChildren(c)
  }

  useEffect(() => {
    let live = true
    setPreview(null)
    setError(null)
    if (tooMany) return
    const timer = setTimeout(() => {
      call<Preview>("kamra.extra_bed.guests_preview", {
        reservation: props.reservation, adults, children, ...JSON.parse(mealKey),
      })
        .then((p) => live && setPreview(p))
        .catch((e) => live && setError(serverError(e)))
    }, 300)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [props.reservation, adults, children, mealKey, tooMany])

  const save = async () => {
    if (!preview) return
    setBusy(true)
    setError(null)
    try {
      await call("kamra.extra_bed.set_guests", {
        reservation: props.reservation, adults, children, beds, expected_total: preview.new_amount, ...mealArgs,
      })
      props.onDone()
    } catch (e) {
      setError(serverError(e))
      setBusy(false)
    }
  }

  const money = (n: number) => `${cur()}${fmtAmount(n)}`

  return (
    <div className="fixed inset-0 z-[60] flex items-end justify-center sm:items-center" role="dialog" aria-modal="true" aria-label={t("Change guests")}>
      <div className="absolute inset-0 bg-black/40" onClick={props.onClose} aria-hidden />
      <div className="relative w-full max-w-md rounded-t-2xl bg-white shadow-2xl sm:rounded-2xl">
        <header className="flex items-start justify-between gap-3 border-b border-zinc-200 px-5 py-4">
          <h2 className="text-lg font-semibold text-zinc-900">{t("Change guests")}</h2>
          <Button variant="ghost" onClick={props.onClose} aria-label={t("Close")}>
            <X className="size-5" />
          </Button>
        </header>
        <div className="space-y-3 px-5 py-4 text-sm">
          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="text-xs font-medium text-zinc-500">{t("Adults")}</span>
              <CountInput min={1} max={Math.max(now.max_adults, now.max_adults && now.adults)} full={full} inputClassName={inputCls} value={adults} onChange={(n) => pick(n, children)} />
            </label>
            <label className="block space-y-1">
              <span className="text-xs font-medium text-zinc-500">{t("Children")}</span>
              <CountInput min={0} max={Math.max(now.max_children, now.max_children && now.children)} full={full} inputClassName={inputCls} value={children} onChange={(n) => pick(adults, n)} />
            </label>
          </div>
          {tooMany && <TooManyGuests most={now.max_total} />}
          {(offersBed || now.beds > 0) && (
            <ExtraBedChoice checked={bed} tellsNow={props.tellsNow} onChange={setBed} />
          )}
          {plan && (
            <div className="rounded-lg border border-zinc-200 px-3 py-2">
              {plans.length > 1 && (
                <select className={cn(inputCls, "mb-2")} aria-label={t("Meal plan")} value={planName} onChange={(e) => setPlanName(e.target.value)}>
                  {plans.map((p) => <option key={p.name} value={p.name}>{t(p.label)}</option>)}
                </select>
              )}
              <MealCount plan={plan} value={meals} party={party} inputClassName={inputCls}
                onChange={(n) => setCounted(n > 0 && n >= party ? "all" : n)} />
            </div>
          )}
          {preview && (
            <div role="status" className="rounded-lg bg-zinc-50 px-3 py-2 text-zinc-700">
              <p className="font-medium">
                {preview.difference === 0
                  ? t("Total stays {total}", { total: money(preview.current_amount) })
                  : t("Total {old} → {new}", { old: money(preview.current_amount), new: money(preview.new_amount) })}
                {preview.difference !== 0 && (
                  <span className="ms-1.5 font-normal text-zinc-500">
                    ({preview.difference > 0 ? "+" : "−"}{money(Math.abs(preview.difference))})
                  </span>
                )}
              </p>
              {preview.difference !== 0 && preview.kept_nights > 0 && (
                <p className="mt-0.5 text-xs text-zinc-500">
                  {t("Nights already on the bill stay as they are.")}
                </p>
              )}
            </div>
          )}
          {error && <p role="alert" className="rounded-lg bg-rose-50 px-3 py-2 text-rose-700">{error}</p>}
        </div>
        <footer className="flex justify-end gap-2 border-t border-zinc-100 px-5 py-3">
          <Button variant="outline" disabled={busy} onClick={props.onClose}>{t("Cancel")}</Button>
          <Button disabled={busy || !changed || !preview} onClick={() => void save()}>
            {busy ? t("Saving…") : t("Save")}
          </Button>
        </footer>
      </div>
    </div>
  )
}

export function TooManyGuests({ most }: { most: number }) {
  const { t } = useT()
  return <p role="alert" className="text-xs text-rose-600">{t("This room takes at most {n} guests in all.", { n: most })}</p>
}

/** Extra bed, or no bed: the desk's choice, on a new and on a saved booking. */
export function ExtraBedChoice(props: { checked: boolean; tellsNow?: boolean; onChange: (on: boolean) => void }) {
  const { t } = useT()
  return (
    <label className="flex items-start gap-2 rounded-lg border border-zinc-200 px-3 py-2 text-sm">
      <input
        type="checkbox"
        className="mt-0.5 size-4 accent-brand-600"
        checked={props.checked}
        onChange={(e) => props.onChange(e.target.checked)}
      />
      <span>
        <span className="font-medium text-zinc-800">{t("Request an extra bed")}</span>
        <span className="block text-xs text-zinc-500">
          {!props.checked
            ? t("No bed: Housekeeping is not told.")
            : props.tellsNow
              ? t("Housekeeping is told now.")
              : t("Housekeeping is told on the arrival day.")}
        </span>
      </span>
    </label>
  )
}

/** The party in one line, with the button that changes it: on the booking page
    and on the last step of check-in. */
export function GuestCountRow(props: {
  reservation: string
  guests?: GuestCount
  tellsNow: boolean
  canChange: boolean
  className?: string
  onDone: () => void
}) {
  const { t, tn } = useT()
  const words = useMealWords()
  const [open, setOpen] = useState(false)
  const x = props.guests
  if (!x || (!props.canChange && !x.beds)) return null
  const parts = [
    tn(x.adults, "{n} adult", "{n} adults"),
    x.children > 0 && tn(x.children, "{n} child", "{n} children"),
    x.beds > 0 && tn(x.beds, "{n} extra bed", "{n} extra beds"),
    !!x.meals && words.count(x.meals, x.meal_plans?.find((p) => p.name === x.meal_plan)?.code),
  ]
  return (
    <div className={cn("flex flex-wrap items-center justify-between gap-2 text-sm", props.className)}>
      <span className="text-zinc-700">{parts.filter(Boolean).join(" · ")}</span>
      {props.canChange && (
        <button type="button" className="text-xs font-medium text-brand-700 hover:underline" onClick={() => setOpen(true)}>
          {t("Change guests")}
        </button>
      )}
      {open && (
        <GuestCountDialog
          reservation={props.reservation}
          now={x}
          tellsNow={props.tellsNow}
          onClose={() => setOpen(false)}
          onDone={() => {
            setOpen(false)
            props.onDone()
          }}
        />
      )}
    </div>
  )
}
