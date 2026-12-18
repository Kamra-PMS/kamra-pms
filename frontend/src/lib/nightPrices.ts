/** Nightly prices the desk types on New booking (#634). Pure helpers, no
 *  imports, so the arithmetic is checked by scripts/night-prices-check.mjs. */

/** One night priced by hand, as get_quote / create_booking take it. */
export interface NightPrice {
  date: string
  price: number
}

/** The server accepts at most 2 decimals per typed night. */
export const maxPriceDigits = (currencyDigits: number) => Math.min(Math.max(currencyDigits, 0), 2)

const toUnits = (n: number, digits: number) => Math.round(Number((n * 10 ** digits).toFixed(6)))

/** A typed price: a number above zero with no more than `digits` decimals,
 *  else null. Nothing is rounded for the typist - a bad figure stays bad. */
export function parsePrice(text: string, digits: number): number | null {
  const s = text.trim()
  if (!/^\d+(\.\d+)?$/.test(s)) return null
  const dot = s.indexOf(".")
  if (dot >= 0 && s.length - dot - 1 > digits) return null
  const n = Number(s)
  return Number.isFinite(n) && n > 0 ? n : null
}

/** A room total spread over `nights` so the nights add up to it exactly in
 *  the currency's smallest unit; the first nights take any odd unit. */
export function splitRoomTotal(total: number, nights: number, digits: number): number[] {
  if (nights < 1 || !(total > 0)) return []
  const units = toUnits(total, digits)
  const base = Math.floor(units / nights)
  const extra = units - base * nights
  return Array.from({ length: nights }, (_, i) => (base + (i < extra ? 1 : 0)) / 10 ** digits)
}

/** The typed nights still inside the stay (check-in .. day before
 *  check-out), oldest first - what is sent as `night_prices`. A night that
 *  fell out of the stay on a date change is dropped, never sent. */
export function typedNights(
  typed: Record<string, number>,
  dates: string[],
): NightPrice[] {
  return dates
    .filter((d) => typed[d] > 0)
    .map((d) => ({ date: d, price: typed[d] }))
}

/** What a saved booking's nights are made of, as the reservation panel holds it. */
export interface StayFacts {
  status: string
  check_in_date: string
  check_out_date: string
  room_type: string | null
  meal_plan: string | null
  rate_plan: string | null
  adults: number
  children: number
  amount_after_tax: number
  night_rates?: { date: string; rate: number }[]
}

/** A token for the nights of a saved booking: it changes when the booking's
 *  nights, their prices or the rate card's hint beside each one can have
 *  changed (dates, status, room type, plans, guests, confirmed rates, total),
 *  and for nothing else. The nightly price box reloads when it changes, so it
 *  follows an extend or a shorten without a page reload, and a payment or a
 *  note never wipes what the desk is typing in it. */
export const stayRatesVersion = (d: StayFacts): string =>
  JSON.stringify([
    d.status, d.check_in_date, d.check_out_date, d.room_type, d.meal_plan, d.rate_plan,
    d.adults, d.children, d.amount_after_tax, (d.night_rates ?? []).map((n) => [n.date, n.rate]),
  ])

/** A price typed equal to what Kamra would charge is not an override. */
export const isOverride = (price: number | undefined, rate: number, digits: number) =>
  price !== undefined && toUnits(price, digits) !== toUnits(rate, digits)

/** A night as the desk reads it: weekday, day and month ("Thu 11 Sep"), in the
 *  reader's locale. The date is read as written ("YYYY-MM-DD"), never shifted
 *  by the browser's time zone. */
export function nightLabel(date: string, locale?: string | string[]): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(date)
  if (!m) return date
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])).toLocaleDateString(locale, {
    weekday: "short",
    day: "numeric",
    month: "short",
  })
}

/** The night a server message is about: the first of `dates` it names. */
export function nightInMessage(message: string, dates: string[]): string | null {
  return dates.find((d) => message.includes(d)) ?? null
}

/** Every night in `dates` at one price (the desk's "same price every night");
 *  a night already at that price is not an override. */
export function samePrice(
  price: number,
  nights: { date: string; price: number }[],
  digits: number,
): Record<string, number> {
  return Object.fromEntries(nights.filter((n) => isOverride(price, n.price, digits)).map((n) => [n.date, price]))
}

/** A percentage typed to raise (or, with a minus, lower) prices: "10",
 *  "+10%", "-7.5". Null for zero, -100 or less, over 1000 or not a number. */
export function parsePercent(text: string): number | null {
  const m = /^([+-]?\d+(?:\.\d+)?)\s*%?$/.exec(text.trim())
  if (!m) return null
  const n = Number(m[1])
  return n !== 0 && n > -100 && n <= 1000 ? n : null
}

/** What a night sells for with a Percent season on its BAR: nothing rounded,
 *  and the busy-house rule on top where one applies (its premium, then its
 *  minimum). The screen formats it like any other price. */
export function raisedPrice(bar: number, percent: number, busy?: { premium_pct: number; min_rate: number } | null) {
  const season = (bar * (100 + percent)) / 100
  return busy ? Math.max((season * (100 + busy.premium_pct)) / 100, busy.min_rate) : season
}

export interface Cell {
  row: number
  col: number
}

/** Every cell of the block between two cells of a grid, row by row. */
export function cellsBetween(a: Cell, b: Cell): Cell[] {
  const out: Cell[] = []
  for (let row = Math.min(a.row, b.row); row <= Math.max(a.row, b.row); row++)
    for (let col = Math.min(a.col, b.col); col <= Math.max(a.col, b.col); col++) out.push({ row, col })
  return out
}

/** What a tap (or a key press) on a night leaves picked: with `several` it adds
 *  or takes that night; otherwise that night alone, or nothing if it already
 *  was the only one. */
export function tapped(sel: string[], key: string, several: boolean): string[] {
  if (several) return sel.includes(key) ? sel.filter((k) => k !== key) : [...sel, key]
  return sel.length === 1 && sel[0] === key ? [] : [key]
}
