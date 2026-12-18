/** Rate calendar: what every room type costs, date by date, and what moved
 *  it. BAR (the base price) is the starting point; seasons and busy-house
 *  rules move it. This screen explains the rate; the quote is what charges.
 *  Whoever may set room rates can also price nights here, one or many (drag,
 *  Ctrl / Cmd and click, or "Pick several" on a touch screen). Each is kept as
 *  a one-night season: a typed price is final, and a percentage is an ordinary
 *  Percent season on the BAR. */
import { useCallback, useEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"
import { ChevronLeft, ChevronRight, X } from "lucide-react"
import { call, getCurrentProperty } from "../lib/api"
import { serverError } from "../lib/resource"
import { Button } from "../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card"
import { InfoTip } from "../components/InfoTip"
import { cur, fmtAmount, moneyDigits } from "../lib/money"
import {
  cellsBetween, maxPriceDigits, nightLabel, parsePercent, parsePrice,
  raisedPrice, tapped, type Cell,
} from "../lib/nightPrices"
import { useT, t as translate, uiDateLocale } from "../lib/i18n"
import { cn } from "../lib/utils"
import type { NightRate, Restriction } from "../components/RateOptions"
import RateSheet from "../components/RateSheet"

/** "Min 2 · No arrival" - what one Rate Restriction asks, in short. */
function restrictionText(r: Restriction, t: typeof translate) {
  return [
    r.stop_sell && t("Stop-sell"),
    r.closed_to_arrival && t("No arrival"),
    r.closed_to_departure && t("No departure"),
    r.min_nights > 0 && t("Min {n} nights", { n: r.min_nights }),
    r.max_nights > 0 && t("Max {n} nights", { n: r.max_nights }),
    (r.cut_off_hours ?? 0) > 0 && t("Cut-off {n} h", { n: r.cut_off_hours ?? 0 }),
    (r.max_advance_days ?? 0) > 0 && t("Max {n} days ahead", { n: r.max_advance_days ?? 0 }),
  ].filter(Boolean).join(" · ")
}


const n0 = (n: number) => fmtAmount(n ?? 0)

interface Calendar {
  /** who may type a night's price here: the Rate Plan "set_rates" right */
  can_edit?: boolean
  from: string
  days: number
  tax_inclusive: boolean
  levy_inclusive?: boolean
  /** the hotel charges a room levy that its prices do not hold */
  levy_on_top?: boolean
  /** rate plans that keep their own nightly prices, priced here one at a time */
  own_price_plans?: { name: string; label: string }[]
  room_types: {
    room_type: string
    code: string
    name: string
    base_price: number
    /** the room type's own occupancy prices, used where a night sets none */
    single_occupancy_price?: number
    extra_adult_price?: number
    nights: NightRate[]
    /** priced from another room type: its code and the difference ("+10%") */
    follows?: { room_type: string; change: string } | null
  }[]
}

type Mode = "price" | "percent" | "occupancy" | "restrictions"
const noRules = { min: "", max: "", cut: "", adv: "", cta: false, ctd: false, stop: false }
/** a whole number of 0 or more, or null; blank is 0 */
const count = (v: string) => (v.trim() === "" ? 0 : /^\d{1,4}$/.test(v.trim()) ? Number(v) : null)

const shift = (iso: string, days: number) => {
  const d = new Date(`${iso}T00:00:00`)
  d.setDate(d.getDate() + days)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

const keyOf = (roomType: string, date: string) => `${roomType}|${date}`

/** The selection after a drag (or a click) over `keys`, added to or taken
 *  from what was picked when it started. */
const withKeys = (base: string[], keys: string[], add: boolean) =>
  add ? [...new Set([...base, ...keys])] : base.filter((k) => !keys.includes(k))

export default function RateCalendar() {
  const { t } = useT()
  const [from, setFrom] = useState<string | undefined>(undefined)
  const [days, setDays] = useState(14)
  // "" the room types' prices; else a rate plan with its own nightly prices
  const [plan, setPlan] = useState("")
  const [data, setData] = useState<Calendar | null>(null)
  const [err, setErr] = useState<string | null>(null)
  // the picked nights, as "room type|date"
  const [sel, setSel] = useState<string[]>([])
  // a touch screen has no Ctrl key: with this on, each tap adds or takes a night
  const [several, setSeveral] = useState(false)
  // one price for all of them, or a percentage on each night's BAR
  const [mode, setMode] = useState<Mode>("price")
  // this night's own occupancy prices (blank: the room type's)
  const [occ, setOcc] = useState({ single: "", extra: "" })
  // this night's own stay restrictions, set in the calendar
  const [rules, setRules] = useState(noRules)
  const [draft, setDraft] = useState("")
  const [pct, setPct] = useState("")
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const digits = maxPriceDigits(moneyDigits())
  // a mouse drag in progress: where it started and what was picked then
  const drag = useRef<{ anchor: Cell; base: string[]; add: boolean } | null>(null)
  const pointer = useRef("mouse")

  const load = useCallback(() => {
    call<Calendar>("kamra.rates.rate_calendar", {
      property: getCurrentProperty(), from_date: from, days, ...(plan ? { rate_plan: plan } : {}),
    })
      .then((d) => {
        setData(d)
        setErr(null)
      })
      .catch((e) => setErr(serverError(e)))
  }, [from, days, plan])
  useEffect(load, [load])

  useEffect(() => setSel([]), [from, days, plan])
  useEffect(() => {
    const stop = () => {
      drag.current = null
    }
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSel([])
    }
    window.addEventListener("pointerup", stop)
    window.addEventListener("pointercancel", stop)
    window.addEventListener("keydown", escape)
    return () => {
      window.removeEventListener("pointerup", stop)
      window.removeEventListener("pointercancel", stop)
      window.removeEventListener("keydown", escape)
    }
  }, [])

  const chosen = (data?.room_types ?? []).flatMap((r) =>
    r.nights
      .filter((x) => sel.includes(keyOf(r.room_type, x.date)))
      .map((night) => ({ type: r, night })),
  )
  const one = chosen.length === 1 ? chosen[0] : null
  const picked = one?.night ?? null

  const keyAt = (c: Cell) => {
    const r = data!.room_types[c.row]
    return keyOf(r.room_type, r.nights[c.col].date)
  }
  // a mouse or pen presses a cell: pick it, and start a drag from it
  const press = (e: React.PointerEvent, cell: Cell) => {
    pointer.current = e.pointerType
    if (e.pointerType === "touch" || e.button !== 0) return
    const key = keyAt(cell)
    const more = several || e.metaKey || e.ctrlKey
    const on = sel.includes(key)
    // a plain click on the only picked night lets it go
    if (!more && on && sel.length === 1) {
      setSel([])
      return
    }
    drag.current = { anchor: cell, base: more ? sel : [], add: !(more && on) }
    setSel(withKeys(drag.current.base, [key], drag.current.add))
  }
  const over = (cell: Cell) => {
    const d = drag.current
    if (d) setSel(withKeys(d.base, cellsBetween(d.anchor, cell).map(keyAt), d.add))
  }
  // the keyboard and touch pick through click; a mouse already did, on press
  const tap = (e: React.MouseEvent, cell: Cell) => {
    if (e.detail !== 0 && pointer.current !== "touch") return
    setSel(tapped(sel, keyAt(cell), several || e.metaKey || e.ctrlKey))
  }

  // what the number means: the price as the room's own price is shown, with the
  // tax and the levy inside it or before it, by the property's settings
  const basis = !data
    ? ""
    : data.levy_inclusive
      ? data.tax_inclusive
        ? t("Prices include tax and the levy.")
        : t("Prices include the levy, before tax.")
      : data.levy_on_top
        ? data.tax_inclusive
          ? t("Prices include tax. The levy is added on top.")
          : t("Prices are before tax and the levy.")
        : data.tax_inclusive
          ? t("Prices include tax.")
          : t("Prices are before tax.")
  const typed = parsePrice(draft, digits)
  const percent = parsePercent(pct)
  const selKey = sel.join(",")
  const ratesKey = chosen.map((c) => c.night.rate).join(",")
  // the percentage every picked night already carries from the calendar, if one
  const season = chosen[0]?.night.season
  const sharedPercent = season && chosen.every((c) =>
    c.night.calendar_price && c.night.season?.type === "Percent" && c.night.season.value === season.value)
    ? String(season.value)
    : ""
  // a new pick, or new prices after a save: an empty price box (the card shows
  // the price now), and the percentage that is already set
  useEffect(() => {
    setDraft("")
    setPct(sharedPercent)
  }, [selKey, ratesKey, sharedPercent])
  // one night picked: what the calendar set on it, to change
  const ownOcc = picked?.occupancy_prices ?? {}
  const ownRule = picked?.restrictions?.find((z) => z.calendar)
  const ownKey = JSON.stringify([selKey, ownOcc, ownRule ?? null])
  useEffect(() => {
    setOcc({
      single: ownOcc.single_occupancy_price ? String(ownOcc.single_occupancy_price) : "",
      extra: ownOcc.extra_adult_price ? String(ownOcc.extra_adult_price) : "",
    })
    const n = (v?: number) => (v ? String(v) : "")
    setRules(
      ownRule
        ? {
            min: n(ownRule.min_nights), max: n(ownRule.max_nights), cut: n(ownRule.cut_off_hours),
            adv: n(ownRule.max_advance_days), cta: ownRule.closed_to_arrival,
            ctd: ownRule.closed_to_departure, stop: ownRule.stop_sell,
          }
        : noRules,
    )
    // ownKey holds what the effect reads
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ownKey])
  useEffect(() => setNote(null), [selKey, from])

  const rates = chosen.map((c) => c.night.rate)
  const money = (n: number) => `${cur()}${n0(n)}`
  const nights = (n: number) => t("{n} nights", { n })
  const setHere = chosen.filter((c) => c.night.calendar_price)
  const occHere = chosen.filter((c) => Object.keys(c.night.occupancy_prices ?? {}).length > 0)
  const rulesHere = chosen.filter((c) => c.night.restrictions?.some((z) => z.calendar))
  const single = occ.single ? parsePrice(occ.single, digits) : 0
  const extra = occ.extra ? parsePrice(occ.extra, digits) : 0
  const ruleNums = { min: count(rules.min), max: count(rules.max), cut: count(rules.cut), adv: count(rules.adv) }
  const nightsOf = (list: typeof chosen) => list.map((c) => ({ room_type: c.type.room_type, date: c.night.date }))

  /** occupancy prices or stay restrictions for the picked nights; reset takes
   *  back what the calendar set on them */
  const saveMore = (reset = false) => {
    if (!chosen.length || busy) return
    const occupancy = mode === "occupancy"
    if (!reset && occupancy && (single === null || extra === null)) {
      setNote(t("Type a price above zero, with at most {n} decimals.", { n: digits }))
      return
    }
    if (!reset && !occupancy && Object.values(ruleNums).some((v) => v === null)) {
      setNote(t("Type whole numbers, 0 or more."))
      return
    }
    setBusy(true)
    const args = occupancy
      ? reset ? {} : { single_occupancy_price: single || undefined, extra_adult_price: extra || undefined }
      : reset ? {} : {
          min_nights: ruleNums.min, max_nights: ruleNums.max, cut_off_hours: ruleNums.cut,
          max_advance_days: ruleNums.adv, closed_to_arrival: rules.cta ? 1 : 0,
          closed_to_departure: rules.ctd ? 1 : 0, stop_sell: rules.stop ? 1 : 0,
        }
    call(occupancy ? "kamra.rates.set_night_occupancy" : "kamra.rates.set_night_restrictions", {
      property: getCurrentProperty(),
      nights: nightsOf(reset ? (occupancy ? occHere : rulesHere) : chosen),
      ...args,
    })
      .then(() => {
        setNote(reset ? t("Removed.") : t("Saved."))
        load()
      })
      .catch((e) => setNote(serverError(e)))
      .finally(() => setBusy(false))
  }

  const save = (clear = false) => {
    if (!chosen.length || busy) return
    if (!clear && mode === "price" && typed === null) {
      setNote(
        digits === 0
          ? t("Type a price above zero, in whole numbers.")
          : t("Type a price above zero, with at most {n} decimals.", { n: digits }),
      )
      return
    }
    if (!clear && mode === "percent" && percent === null) {
      setNote(t("Type a percentage, such as 10 or -10."))
      return
    }
    setBusy(true)
    call<{ nights?: { applies?: boolean }[] }>(
      clear ? "kamra.rates.clear_night_prices" : "kamra.rates.set_night_prices",
      {
        property: getCurrentProperty(),
        nights: (clear ? setHere : chosen).map((c) => ({ room_type: c.type.room_type, date: c.night.date })),
        ...(clear ? {} : mode === "price" ? { price: typed } : { percent }),
        ...(plan ? { rate_plan: plan } : {}),
      },
    )
      .then((r) => {
        setNote(
          clear
            ? t("Removed.")
            : r.nights?.some((n) => n.applies === false)
              ? t("Saved, but another season for this room type has a higher priority, so its price still applies.")
              : t("Saved."),
        )
        load()
      })
      .catch((e) => setNote(serverError(e)))
      .finally(() => setBusy(false))
  }

  const onEnter = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") {
      e.preventDefault()
      save()
    }
  }

  // what the card says about the pick: the rooms, when, the price and, for one
  // night, what moved it
  const rooms = [...new Set(chosen.map((c) => c.type.name))].join(", ")
  const when = picked ? nightLabel(picked.date, uiDateLocale(undefined)) : nights(chosen.length)
  // one price, or the lowest and the highest
  const span = (values: number[]) => {
    const low = Math.min(...values)
    const high = Math.max(...values)
    return low === high ? money(low) : `${money(low)} – ${money(high)}`
  }
  // what the nights will sell for is the big figure
  const big = "text-2xl font-semibold tabular-nums text-zinc-900"
  const why = picked && (picked.season || picked.demand || picked.rate !== picked.bar)
    ? [
        picked.calendar_price
          ? picked.season?.type === "Percent"
            ? t("{change} set here", { change: picked.season.change })
            : t("Typed here")
          : picked.season &&
            [picked.season.label, picked.season.type === "Absolute" ? "" : picked.season.change].filter(Boolean).join(" "),
        picked.demand &&
          `${t("Busy house")} +${picked.demand.premium_pct}%` +
            (picked.demand.min_rate ? `, ${t("never below")} ${money(picked.demand.min_rate)}` : ""),
        `${t("BAR")} ${money(picked.bar)}`,
      ].filter(Boolean).join(", ")
    : ""

  const box = "rounded-md border px-2 py-1.5 text-end font-medium tabular-nums"
  // the room type's own prices, shown where a night sets none (one type picked)
  const types = [...new Set(chosen.map((c) => c.type))]
  const fallback = (field: "single_occupancy_price" | "extra_adult_price") =>
    types.length === 1 && types[0][field] ? n0(types[0][field] ?? 0) : t("Room type's")
  const numBox = (key: "min" | "max" | "cut" | "adv", label: string) => (
    <label className="flex flex-col gap-0.5 text-xs text-zinc-600">
      {label}
      <input
        inputMode="numeric"
        className={cn(box, "w-24", ruleNums[key] === null ? "border-rose-400" : "border-zinc-300")}
        value={rules[key]}
        placeholder="0"
        aria-invalid={ruleNums[key] === null}
        onChange={(e) => setRules({ ...rules, [key]: e.target.value })}
      />
    </label>
  )
  const tick = (key: "cta" | "ctd" | "stop", label: string) => (
    <label className="inline-flex items-center gap-1.5 text-xs text-zinc-700">
      <input type="checkbox" checked={rules[key]} onChange={(e) => setRules({ ...rules, [key]: e.target.checked })} />
      {label}
    </label>
  )
  const more = mode === "occupancy" || mode === "restrictions"
  const moreForm = mode === "occupancy" ? (
    <div className="flex flex-wrap items-end gap-3">
      {([["single", t("One guest"), "single_occupancy_price"], ["extra", t("Each extra adult"), "extra_adult_price"]] as const).map(
        ([key, label, field]) => (
          <label key={key} className="flex flex-col gap-0.5 text-xs text-zinc-600">
            {label}
            <span className="inline-flex items-center gap-1">
              <span className="text-zinc-500">{cur()}</span>
              <input
                inputMode="decimal"
                className={cn(box, "w-32", (key === "single" ? single : extra) === null ? "border-rose-400" : "border-zinc-300")}
                value={occ[key]}
                placeholder={fallback(field)}
                onChange={(e) => setOcc({ ...occ, [key]: e.target.value.trim() })}
              />
            </span>
          </label>
        ),
      )}
    </div>
  ) : (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-3">
        {numBox("min", t("Minimum nights"))}
        {numBox("max", t("Maximum nights"))}
        {numBox("cut", t("Cut-off (hours)"))}
        {numBox("adv", t("Max advance (days)"))}
      </div>
      <div className="flex flex-wrap gap-4">
        {tick("cta", t("Closed to arrival"))}
        {tick("ctd", t("Closed to departure"))}
        {tick("stop", t("Stop-sell"))}
      </div>
    </div>
  )
  const editor = data?.can_edit && (
    <div className="space-y-2 border-t border-zinc-100 pt-3">
      <div className="flex items-center gap-2">
        <div className="inline-flex flex-wrap rounded-lg border border-zinc-300 p-0.5 text-xs" role="group">
          {([["price", t("Price")], ["percent", t("Percent")], ["occupancy", t("Occupancy")], ["restrictions", t("Restrictions")]] as const).map(([m, label]) => (
            <button
              key={m}
              type="button"
              aria-pressed={mode === m}
              onClick={() => {
                setMode(m)
                setNote(null)
              }}
              className={cn("rounded-md px-3 py-1", mode === m ? "bg-brand-600 text-white" : "text-zinc-600 hover:bg-zinc-50")}
            >
              {label}
            </button>
          ))}
        </div>
        <InfoTip key={mode}>
          {mode === "price"
            ? t("A typed price is final: a busy house or a long stay does not change it. Extra adults and children pay on top. One-guest and small-group prices do not apply.")
            : mode === "percent"
              ? t("A percentage works like a season on the BAR: it replaces any other season on the night, and busy-house and long-stay rules still apply. A minus lowers the price.")
              : mode === "occupancy"
                ? t("The price for one guest, and for each adult beyond the room's base occupancy, on these nights only. Leave one blank to keep the room type's price. Quotes, the booking page and the channel manager use them.")
                : t("Stay restrictions for these nights, for every rate plan. Cut-off stops new bookings that many hours before check-in time; max advance stops bookings more than that many days ahead. The desk can still book past both, with a warning. A restriction on the Stay restrictions screen also applies; the strictest wins.")}
        </InfoTip>
      </div>
      {more ? (
        <>
          {moreForm}
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={() => saveMore()} disabled={busy}>{t("Save")}</Button>
            {(mode === "occupancy" ? occHere : rulesHere).length > 0 && (
              <Button variant="outline" onClick={() => saveMore(true)} disabled={busy}>{t("Reset")}</Button>
            )}
            {note && <span role="status" className="text-xs text-zinc-500">{translate(note)}</span>}
          </div>
        </>
      ) : (
      <>
      <div className="flex flex-wrap items-center gap-2">
        {mode === "price" ? (
          <span className="inline-flex items-center gap-1">
            <span className="text-zinc-500">{cur()}</span>
            <input
              inputMode="decimal"
              className={cn(box, "w-36", draft && typed === null ? "border-rose-400" : "border-zinc-300")}
              value={draft}
              aria-label={t("Price")}
              placeholder={t("New price")}
              aria-invalid={!!draft && typed === null}
              aria-describedby="night-price-basis"
              onChange={(e) => setDraft(e.target.value.trim())}
              onKeyDown={onEnter}
            />
          </span>
        ) : (
          <span className="inline-flex items-center gap-1">
            <input
              inputMode="text"
              className={cn(box, "w-20", pct && percent === null ? "border-rose-400" : "border-zinc-300")}
              value={pct}
              placeholder="0"
              aria-label={t("Percent")}
              aria-invalid={!!pct && percent === null}
              onChange={(e) => setPct(e.target.value)}
              onKeyDown={onEnter}
            />
            <span className="text-zinc-500">%</span>
          </span>
        )}
        <Button onClick={() => save()} disabled={busy}>{t("Save")}</Button>
        {setHere.length > 0 && (
          <Button variant="outline" onClick={() => save(true)} disabled={busy}>{t("Reset")}</Button>
        )}
        {note && <span role="status" className="text-xs text-zinc-500">{translate(note)}</span>}
      </div>
      {mode === "price" ? (
        <div>
          {typed !== null && <p className={big}>{money(typed)}</p>}
          <p id="night-price-basis" className="text-xs text-zinc-500">{basis}</p>
        </div>
      ) : percent !== null && chosen.length > 0 && (
        <p className={big}>{span(chosen.map(({ night }) => raisedPrice(night.bar, percent, night.busy_house)))}</p>
      )}
      </>
      )}
    </div>
  )

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-semibold text-zinc-900">
            {t("Rate calendar")}
            <InfoTip doc="revenue">
              {t("BAR (best available rate) is the base price of a room type. A season changes it for a date range, and a busy-house rule raises it when the house fills. This table shows the result per night. Rate plans and vouchers apply on top, per booking.")}
            </InfoTip>
          </h1>
          <p className="text-sm text-zinc-500">
            {t("What each room costs per night, and what moved it.")} {basis}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" aria-label={t("Earlier")} onClick={() => setFrom(shift(data?.from ?? "", -days))} disabled={!data}>
            <ChevronLeft className="size-4" aria-hidden />
          </Button>
          <span className="text-sm tabular-nums text-zinc-600">{data?.from}</span>
          <Button variant="outline" aria-label={t("Later")} onClick={() => setFrom(shift(data?.from ?? "", days))} disabled={!data}>
            <ChevronRight className="size-4" aria-hidden />
          </Button>
          {(data?.own_price_plans?.length ?? 0) > 0 && (
            <select
              className="rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm"
              value={plan}
              onChange={(e) => setPlan(e.target.value)}
              aria-label={t("Prices of")}
            >
              <option value="">{t("Room types")}</option>
              {data?.own_price_plans?.map((p) => (
                <option key={p.name} value={p.name}>{p.label}</option>
              ))}
            </select>
          )}
          <select
            className="rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm"
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            aria-label={t("Days shown")}
          >
            {[7, 14, 21, 31].map((d) => (
              <option key={d} value={d}>{t("{n} days", { n: d })}</option>
            ))}
          </select>
        </div>
      </div>

      {err && <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{translate(err)}</p>}

      {data?.can_edit && (
        <div className="hidden any-pointer-coarse:flex">
          <Button variant={several ? "primary" : "outline"} aria-pressed={several} onClick={() => setSeveral(!several)}>
            {t("Pick several")}
          </Button>
        </div>
      )}

      {data && (
        <Card>
          <CardContent className="overflow-x-auto p-0">
            <table className="w-full min-w-max select-none text-sm">
              <thead>
                <tr className="border-b border-zinc-200 text-xs text-zinc-500">
                  <th className="sticky start-0 bg-white px-3 py-2 text-start font-medium">{t("Room type")}</th>
                  <th className="px-2 py-2 text-end font-medium">{t("BAR")}</th>
                  {data.room_types[0]?.nights.map((x) => {
                    const d = new Date(`${x.date}T00:00:00`)
                    const wk = d.getDay() === 5 || d.getDay() === 6
                    return (
                      <th key={x.date} className={cn("px-2 py-2 text-center font-medium", wk && "text-zinc-800")}>
                        <div>{d.toLocaleDateString(uiDateLocale(undefined), { weekday: "short" })}</div>
                        <div className="tabular-nums">{x.date.slice(5)}</div>
                      </th>
                    )
                  })}
                </tr>
              </thead>
              <tbody>
                {data.room_types.map((r, row) => (
                  <tr key={r.room_type} className="border-b border-zinc-100">
                    <td className="sticky start-0 bg-white px-3 py-2 font-medium">
                      {r.name}
                      {r.follows && (
                        <span className="block text-xs font-normal text-zinc-500">
                          {t("Follows {code} {change}", { code: r.follows.room_type, change: r.follows.change })}
                        </span>
                      )}
                    </td>
                    <td className="px-2 py-2 text-end tabular-nums text-zinc-500">
                      {cur()}{n0(r.base_price)}
                    </td>
                    {r.nights.map((x, i) => {
                      const up = x.rate > r.base_price
                      const down = x.rate < r.base_price
                      const on = sel.includes(keyOf(r.room_type, x.date))
                      const rs = x.restrictions ?? []
                      const closed = rs.some((z) => z.stop_sell && !z.rate_plan)
                      return (
                        <td key={x.date} className="p-0.5 text-center">
                          <button
                            type="button"
                            onPointerDown={(e) => press(e, { row, col: i })}
                            onPointerEnter={() => over({ row, col: i })}
                            onClick={(e) => tap(e, { row, col: i })}
                            // Ctrl-click on a Mac opens the menu; here it picks
                            onContextMenu={(e) => e.ctrlKey && e.preventDefault()}
                            aria-pressed={on}
                            className={cn(
                              "w-full min-w-16 rounded-md px-2 py-1.5 tabular-nums",
                              up ? "text-amber-900" : down ? "text-sky-900" : "text-zinc-700",
                              // a picked night is shown by its green background alone
                              on ? "bg-brand-100" : up ? "bg-amber-50" : down ? "bg-sky-50" : "hover:bg-zinc-50",
                              x.calendar_price && "font-semibold underline decoration-dotted decoration-brand-600 underline-offset-4",
                              closed && "line-through opacity-60",
                            )}
                            title={
                              [x.calendar_price && t("Priced in the calendar"), ...rs.map((z) => restrictionText(z, t))]
                                .filter(Boolean)
                                .join("\n") || undefined
                            }
                          >
                            {n0(x.rate)}
                            {rs.length > 0 && (
                              <span className="ms-1 text-[10px] font-semibold text-rose-700" aria-label={t("Restricted")}>R</span>
                            )}
                            {(x.season || x.demand) && (
                              <span className="ms-1 inline-block size-1.5 rounded-full bg-current align-middle opacity-60" aria-hidden />
                            )}
                          </button>
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}

      <RateSheet from={data?.from} canEdit={data?.can_edit} onApplied={load} />

      {chosen.length > 0 && (
        <Card>
          <CardContent className="space-y-3 text-sm">
            <div className="flex items-start justify-between gap-3">
              <h2>
                <span className="font-semibold text-zinc-900">{rooms}</span>{" "}
                <span className="text-zinc-500">{when}</span>
              </h2>
              <button type="button" aria-label={t("Close")} className="text-zinc-400 hover:text-zinc-700" onClick={() => setSel([])}>
                <X className="size-4" aria-hidden />
              </button>
            </div>
            <div>
              <p className="font-semibold tabular-nums text-zinc-900">
                {span(rates)}
              </p>
              {why && <p className="text-zinc-500">{why}</p>}
            </div>
            {editor}
            {chosen.some((c) => c.night.package) && (
              <p className="text-zinc-500">{t("A stay priced by a Holiday Package keeps the package price.")}</p>
            )}
            {(picked?.restrictions ?? []).map((z) => (
              <p key={`${z.name}-${z.rate_plan}`} className="text-rose-700">
                {t("Restriction")}: <span className="font-medium">{z.name}</span>
                {" "}({z.rate_plan || t("all rate plans")}) {restrictionText(z, t)}
              </p>
            ))}
          </CardContent>
        </Card>
      )}

      <div className="flex flex-wrap gap-4 text-xs text-zinc-500">
        <span className="inline-flex items-center gap-1.5"><span className="size-3 rounded bg-amber-50 ring-1 ring-amber-200" aria-hidden />{t("Above BAR")}</span>
        <span className="inline-flex items-center gap-1.5"><span className="size-3 rounded bg-sky-50 ring-1 ring-sky-200" aria-hidden />{t("Below BAR")}</span>
        <span>{t("A dot means a season or busy-house rule moved it. Select a night to see which.")}</span>
        {data?.can_edit && <span className="pointer-coarse:hidden">{t("Drag or Ctrl/Cmd-click to pick several nights.")}</span>}
        <span>{t("R means a stay restriction applies (minimum or maximum nights, closed to arrival or departure, stop-sell, cut-off or max advance).")}</span>
        <span>
          <span className="font-semibold tabular-nums underline decoration-dotted decoration-brand-600 underline-offset-4">123</span>
          {" = "}{t("set in the calendar")}
        </span>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">{t("Where to change it")}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-2 text-sm sm:grid-cols-2">
          {[
            ["/room-types", "BAR (base price)", "Set each room type's base rate, extra adult and child prices."],
            ["/seasons", "Seasons", "Raise or lower rates for dates, weekends or festivals."],
            ["/rate-restrictions", "Stay restrictions", "Minimum and maximum nights, closed to arrival or departure, stop-sell, cut-off and max advance, per rate plan."],
            ["/settings/revenue", "Busy-house rules", "Raise rates automatically as the house fills (hurdle tiers)."],
            ["/rate-plans", "Rate plans", "Corporate, package or member deals applied to a whole stay."],
            ["/vouchers", "Vouchers", "Discount codes with dates, minimum nights and use limits."],
            ["/long-stay", "Long-stay Discounts", "Take a percentage off stays of N nights or more."],
            ["/booking-window", "Early-bird and last-minute", "Take a discount off stays booked well ahead, or at the last minute."],
            ["/guardrails", "Guardrails", "Floors and ceilings no rate can cross."],
          ].map(([to, label, blurb]) => (
            <Link key={to} to={to} className="rounded-lg border border-zinc-200 px-3 py-2 hover:border-brand-600">
              <span className="font-medium text-brand-700">{t(label)} →</span>
              <span className="block text-xs text-zinc-500">{t(blurb)}</span>
            </Link>
          ))}
        </CardContent>
      </Card>
    </div>
  )
}
