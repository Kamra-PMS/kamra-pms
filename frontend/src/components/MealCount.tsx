/*  How many of the guests the meal plan is for: on a new booking, on each room
    of it, and on a saved one. */

import { useT } from "../lib/i18n"
import { cur, fmtAmount } from "../lib/money"
import { CountInput } from "./CountInput"

export type PaidMealPlan = {
  name: string
  code: string
  label: string
  price_per_adult: number
  price_per_child?: number
}

/** A plan guests pay for, not "Room only" at 0. */
export const paysMeals = (p?: PaidMealPlan | null) =>
  !!p && (p.price_per_adult > 0 || (p.price_per_child ?? 0) > 0)

/** What one guest's share of the plan is called: CP is breakfast only. */
export function useMealWords() {
  const { t, tn } = useT()
  return {
    title: (code?: string) => (code === "CP" ? t("Breakfasts") : t("Guests with meals")),
    count: (n: number, code?: string) =>
      code === "CP" ? tn(n, "{n} breakfast", "{n} breakfasts") : tn(n, "{n} guest with meals", "{n} guests with meals"),
  }
}

/** `counted` guests out of a party: 0 or more than the party means everyone. */
export const eating = (counted: number, party: number) => (counted > 0 && counted < party ? counted : party)

export function MealCount(props: {
  plan: PaidMealPlan
  value: number
  /** everyone staying in the room */
  party: number
  min?: number
  inputClassName?: string
  titleClassName?: string
  onChange: (n: number) => void
}) {
  const { t } = useT()
  const words = useMealWords()
  const { plan, value, party } = props
  const money = (n: number) => `${cur()}${fmtAmount(n)}`
  const child = plan.price_per_child ?? 0
  return (
    // not a <label>: a click on its text would press the first button, minus
    <div className="min-w-0 space-y-1">
      <span className={props.titleClassName ?? "block text-xs font-medium text-zinc-500"}>{words.title(plan.code)}</span>
      <CountInput
        min={props.min ?? 0}
        max={party}
        aria-label={words.title(plan.code)}
        inputClassName={props.inputClassName}
        value={value}
        onChange={props.onChange}
      />
      <span className="block text-xs text-zinc-500">
        {child === plan.price_per_adult
          ? t("{price} per guest a night", { price: money(plan.price_per_adult) })
          : t("{adult} per adult, {child} per child a night", { adult: money(plan.price_per_adult), child: money(child) })}
        {" · "}
        {value >= party ? t("everyone in the room") : t("{n} of {m} guests", { n: value, m: party })}
      </span>
    </div>
  )
}
