import { RateOptions } from "./RateOptions"
import { useEffect, useRef, useState } from "react"
import { htmlToText } from "../lib/utils"
import { useNavigate } from "react-router-dom"
import { ChevronDown, FileText, Loader2, Megaphone, Plus, Receipt, ShieldAlert, Star, Trash2, X } from "lucide-react"
import {
  call,
  createBooking,
  getBookingOptions,
  getCurrentProperty,
  getQuote,
  guestAlert,
  guestSearch,
  newIdempotencyKey,
  type BookingOptions,
  type GuestAlert,
  type GuestHit,
  type Quote,
} from "../lib/api"
import { pickDefaultRoomType } from "../lib/bookingDefaults"
import { Button } from "./ui/button"
import { inputCls as deskInputCls } from "./ui/input"
import { cur, useLocale, fmtAmount } from "../lib/money"
import { isPhoneComplete } from "../lib/phone"
import { nightsBetween, parseDate, shiftDate } from "../lib/stay"
import { typedNights, type NightPrice } from "../lib/nightPrices"
import PhoneInput from "./PhoneInput"
import { clampGuests, sleeps } from "../lib/occupancy"
import { useT, t as translate, useUILanguage } from "../lib/i18n"
import { petChargeBasis } from "../lib/pets"
import { useCashierAuth } from "../lib/cashierAuth"
import DepositPanel, { type DepositState } from "./DepositPanel"
import CheckInDialog from "./CheckInDialog"
import TillCard, { ActiveTillBadge, useTill } from "./TillCard"
import { CardNetworkPicker } from "./CardNetworkPicker"
import { cardProblem, isCard } from "../lib/cardNetwork"
import CashChangeFields from "./CashChangeFields"
import { computeCashChange } from "../lib/cashChange"

/** Reservation.market_segment options (same list as the doctype). */
const MARKET_SEGMENTS = ["Corporate", "Leisure", "Group", "MICE", "Government", "Wedding",
  "Long Stay", "Airline Crew", "Complimentary", "House Use"]


interface CompanyCredit {
  applies: boolean
  ok: boolean
  blocked?: boolean
  policy: string
  company?: string
  reasons: string[]
  can_override?: boolean
}

interface ExtraRoom {
  room_type: string
  adults: number
  children: number
  meal_plan: string
  /** blank → the main guest; named later from the rooming list */
  guest_name: string
  /** rooms of this kind ("Deluxe × 5") */
  count: number
  /** nights the desk priced by hand for this room (its own, not the main room's) */
  night_prices?: NightPrice[]
}

const inputCls = deskInputCls + " px-3.5 py-2.5 text-base"


function Field(props: { label: string; children: React.ReactNode }) {
  useUILanguage()
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-medium text-zinc-600">
        {translate(props.label)}
      </span>
      {props.children}
    </label>
  )
}


interface FreeRoom {
  name: string
  room_number: string
  housekeeping_status?: string
}

interface WalkInResult {
  reservation: string
  room: string
  room_number: string
  folio: string | null
  paid?: number
  amount_after_tax?: number
  /** 0: booked and room assigned, check-in still to finish (defer_check_in) */
  checked_in?: 0 | 1
}

function todayLocal() {
  const d = new Date()
  const m = `${d.getMonth() + 1}`.padStart(2, "0")
  const day = `${d.getDate()}`.padStart(2, "0")
  return `${d.getFullYear()}-${m}-${day}`
}

const inr = (n: number) =>
  fmtAmount(n)

export function BookingDialog(props: {
  initial: {
    room_type?: string
    room?: string
    room_number?: string
    date?: string
    guest?: string
    guest_name?: string
    phone?: string
    stays?: number
    adults?: number
    children?: number
    walkIn?: boolean
  }
  onClose: () => void
  onBooked: () => void
}) {
  const { t, tn } = useT()
  const [options, setOptions] = useState<BookingOptions | null>(null)
  const [quote, setQuote] = useState<Quote | null>(null)
  const [quoting, setQuoting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<{
    ref: string
    room: string | null
    waitlist?: boolean
    walkIn?: WalkInResult
    /** a single booking: take the deposit right here (#114) */
    deposit?: DepositState
    total?: number
    paid?: number
    folio?: string | null
    quote?: Quote | null
  } | null>(
    null,
  )
  const [showChargeDetails, setShowChargeDetails] = useState(false)
  const [bookingKey, setBookingKey] = useState(newIdempotencyKey)
  /** a deferred walk-in: the guided check-in is open for it */
  const [guidedCheckIn, setGuidedCheckIn] = useState<string | null>(null)
  const [walkInCheckedIn, setWalkInCheckedIn] = useState(false)

  // the other people staying, by name; their IDs come at check-in
  const [others, setOthers] = useState("")
  async function addOthers(reservation: string | undefined) {
    if (!reservation || !others.trim()) return
    try {
      await call("kamra.api.add_occupant_names", { reservation, names: others })
    } catch (e) {
      setError(t("Booked, but the other guests' names were not saved: {v0}", { v0: shortErr(e) }))
    }
  }
  const [form, setForm] = useState({
    guest_name: props.initial.guest_name ?? "",
    phone: props.initial.phone ?? "",
    room_type: props.initial.room_type ?? "",
    check_in_date: props.initial.date ?? todayLocal(),
    nights: props.initial.stays ?? 1,
    adults: props.initial.adults ?? 2,
    children: props.initial.children ?? 0,
    meal_plan: "",
    // "" = no plan picked: the company's negotiated plan applies, if any
    rate_plan: "",
    voucher_code: "",
    over_capacity_reason: "",
    over_capacity_guests: 0,
    over_capacity_charge: 0,
    pets: 0,
    company: "",
    travel_agent: "",
    market_segment: "",
    booked_by_name: "",
    booked_by_phone: "",
    booker_relation: "",
    contact_preference: "Booker",
  })
  // Booked via an OTA (keyed from its email): the site, its reference and
  // the price it charged (all rooms) and its commission %, prefilled from
  // the site's default. "" = direct, "other" = a site typed by hand.
  const [via, setVia] = useState({ site: "", other: "", ref: "", total: "", pct: "" })
  const viaName = via.site === "other" ? via.other.trim() : via.site
  const otaTotal = viaName ? Number(via.total) || 0 : 0
  const viaArgs = viaName
    ? {
        booked_via: viaName,
        ota_ref: via.ref.trim() || undefined,
        ota_total: otaTotal || undefined,
        // blank = the site's default
        ota_commission_pct: via.pct.trim() === "" ? undefined : Number(via.pct) || 0,
      }
    : {}
  const [onBehalf, setOnBehalf] = useState(false)
  // explicit opt-in to promotional WhatsApp; never ticked by default
  const [offers, setOffers] = useState(false)
  // Day use (hourly): check in and out the same day, inside a time slot.
  // The server prices it (one billable date) - the quote shows that rate.
  const [dayUse, setDayUse] = useState(false)
  const [slot, setSlot] = useState({ from: "10:00", to: "18:00" })
  const badSlot = dayUse && (!slot.from || !slot.to || slot.to <= slot.from)
  const [moreOpen, setMoreOpen] = useState(false)
  const [moreRooms, setMoreRooms] = useState<ExtraRoom[]>([])
  const [groupName, setGroupName] = useState("")
  const [moreQuotes, setMoreQuotes] = useState<(Quote | null)[]>([])
  const [addonQty, setAddonQty] = useState<Record<string, number>>({})
  const [extra, setExtra] = useState({
    special_requests: "",
    arrival_mode: "",
    arrival_ref: "",
    arrival_datetime: "",
    purpose: "",
    guest_category: "",
    extra_beds: 0,
    pickup_required: false,
    valet_parking: false,
    early_checkin: false,
    late_checkout: false,
    needs_accessible: false,
    needs_connecting: false,
  })
  const setX = (
    k: keyof typeof extra,
    v: string | number | boolean,
  ) => setExtra((e) => ({ ...e, [k]: v }))
  const [profile, setProfile] = useState<GuestHit | null>(() =>
    props.initial.guest
      ? {
          name: props.initial.guest,
          full_name: props.initial.guest_name ?? "",
          phone: props.initial.phone ?? null,
          email: null,
          vip: 0,
          blacklisted: 0,
          stays: props.initial.stays ?? 0,
          last_stay: null,
        }
      : null,
  )
  const [hits, setHits] = useState<GuestHit[]>([])
  // blacklist check for the profile this booking will attach to - asked of
  // the server (picked profile, else the phone match create_booking uses)
  const [alert, setAlert] = useState<GuestAlert | null>(null)
  const [blAck, setBlAck] = useState(false)
  const [blReason, setBlReason] = useState("")
  // company credit control (#238): the same check create_booking runs,
  // asked up front so the desk sees a warning or a block before booking
  const [credit, setCredit] = useState<CompanyCredit | null>(null)
  const [creditReason, setCreditReason] = useState("")
  const creditAmount = quote?.amount_after_tax ?? 0
  useEffect(() => {
    if (!form.company) {
      setCredit(null)
      return
    }
    let live = true
    const timer = setTimeout(() => {
      call<CompanyCredit>("kamra.credit.company_credit_status", {
        company: form.company,
        property: getCurrentProperty(),
        amount: creditAmount,
      })
        .then((c) => live && setCredit(c))
        .catch(() => live && setCredit(null))
    }, 300)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [form.company, creditAmount])

  // Walk-in: book + ID + room + payment + check-in on this one screen
  // (issue #97). Arrival is always today, one room, no waitlist.
  const navigate = useNavigate()
  // ID documents and ways to pay come from the property's country pack
  const loc = useLocale()
  const { ensureUnlocked, status: pinStatus } = useCashierAuth()
  const [walkIn, setWalkIn] = useState(!!props.initial.walkIn)
  // Overnight stay: the arrival and departure time. They default to the
  // property's standard check-in / check-out time until the desk changes them,
  // and are kept on the reservation as planned times (display only, never price).
  const [stayTimes, setStayTimes] = useState<{ from: string | null; to: string | null }>({ from: null, to: null })
  const stayIn = stayTimes.from ?? (options?.property?.checkin_time ?? "").slice(0, 5)
  const stayOut = stayTimes.to ?? (options?.property?.checkout_time ?? "").slice(0, 5)
  // what is typed in the check-out box until it is a valid date after check-in;
  // null once it is (the nights then follow it)
  const [outDraft, setOutDraft] = useState<string | null>(null)
  const outError = outDraft !== null && parseDate(outDraft) !== null
  const slotArgs = dayUse
    ? { check_in_time: slot.from, check_out_time: slot.to }
    : !walkIn && stayIn && stayOut
      ? { check_in_time: stayIn, check_out_time: stayOut }
      : {}
  // the room clicked on the tape chart; dropped once the desk picks another type
  const pinnedRoom = !!props.initial.room && !walkIn && form.room_type === props.initial.room_type
  const fromTape = pinnedRoom && !!props.initial.date
  const [freeRooms, setFreeRooms] = useState<FreeRoom[] | null>(null)
  const [walk, setWalk] = useState({
    room: "",
    id_type: "",
    id_number: "",
    nationality: "",
    pay_mode: "Cash",
    pay_amount: "",
    pay_reference: "",
    pay_network: "",
    pay_last4: "",
    cash_tendered: "",
  })
  const setW = (k: keyof typeof walk, v: string) =>
    setWalk((w) => ({ ...w, [k]: v }))
  useEffect(() => {
    setWalk((w) => ({
      ...w,
      pay_mode: loc.payment_modes.includes(w.pay_mode)
        ? w.pay_mode
        : (loc.payment_modes[0] ?? "Cash"),
      nationality: w.nationality || loc.default_nationality,
    }))
  }, [loc])
  // until the desk edits the amount, it tracks the live total
  const [amountTouched, setAmountTouched] = useState(false)

  function toggleWalkIn(on: boolean) {
    setWalkIn(on)
    setError(null)
    if (on) {
      setForm((f) => ({ ...f, check_in_date: todayLocal() }))
      setMoreRooms([])
      setGroupName("")
      setAddonQty({})
      setMoreOpen(false)
    }
  }

  // profile typeahead - find the returning guest before creating a dupe
  useEffect(() => {
    if (profile || form.guest_name.trim().length < 2) {
      setHits([])
      return
    }
    const t = setTimeout(
      () => guestSearch(form.guest_name).then(setHits).catch(() => setHits([])),
      250,
    )
    return () => clearTimeout(t)
  }, [form.guest_name, profile])

  useEffect(() => {
    const guest = profile?.name
    const phone = form.phone && isPhoneComplete(form.phone, options?.property?.country)
      ? form.phone
      : ""
    if (!guest && !phone) {
      setAlert(null)
      return
    }
    let live = true
    const t = setTimeout(() => {
      guestAlert({ guest: guest || undefined, phone: guest ? undefined : phone })
        .then((a) => {
          if (!live) return
          setAlert(a)
          if (!a.blacklisted) {
            setBlAck(false)
            setBlReason("")
          }
        })
        .catch(() => live && setAlert(null))
    }, 250)
    return () => {
      live = false
      clearTimeout(t)
    }
  }, [profile?.name, form.phone, options?.property?.country])

  // When the desk did not pass a room type, keep auto-picking the cheapest
  // type that has rooms for the selected dates until they change it (#549).
  const autoRoomType = useRef(!props.initial.room_type)

  useEffect(() => {
    getBookingOptions().then((o) => {
      setOptions(o)
      setForm((f) => ({
        ...f,
        meal_plan: (o.meal_plans ?? []).find((m) => m.is_default)?.name ?? "",
      }))
    })
  }, [])

  useEffect(() => {
    document.body.style.overflow = "hidden"
    return () => {
      document.body.style.overflow = ""
    }
  }, [])

  // With no plan picked, a company's negotiated plan prices the stay - the
  // server decides (pricing.negotiated_rate_plan); the quote says which.
  const companyPlan =
    form.company && !form.rate_plan && quote?.rate_plan
      ? options?.rate_plans.find((rp) => rp.name === quote.rate_plan) ?? null
      : null

  // a new booking cannot start in the past - the input's `min` is advisory
  // only (typed and pasted values bypass it), so gate the submit too
  const pastCheckIn = !!form.check_in_date && form.check_in_date < todayLocal()

  // a date typed key by key is empty, or a year like 0002, until the year is
  // complete: leave check-out empty and hold quotes and submit until then
  const badDate = !parseDate(form.check_in_date) || pastCheckIn
  const checkOut = badDate
    ? ""
    : dayUse
      ? form.check_in_date
      : shiftDate(form.check_in_date, Math.max(1, form.nights))

  // Nights the desk priced by hand (date -> price, in the basis the rates
  // screen shows). Only a Revenue Manager / Hotel Admin may; an OTA total
  // already sets the price, and a day-use stay is priced by its slot.
  const [nightPrices, setNightPrices] = useState<Record<string, number>>({})
  const canSetPrice = !!options?.can_set_rate && otaTotal <= 0 && !dayUse
  const stayNights = badDate || dayUse
    ? []
    : Array.from({ length: Math.max(1, form.nights) }, (_, i) => shiftDate(form.check_in_date, i))
  const nightPricesArg = canSetPrice ? typedNights(nightPrices, stayNights) : []
  // a night that is no longer in the stay is dropped with the date change
  const stayKey = stayNights.join(",")
  useEffect(() => {
    if (!stayKey) return // a date still being typed: keep what was entered
    setNightPrices((p) => {
      const keep = Object.fromEntries(Object.entries(p).filter(([d]) => stayKey.split(",").includes(d)))
      return Object.keys(keep).length === Object.keys(p).length ? p : keep
    })
  }, [stayKey])
  const nightPricesParam = nightPricesArg.length ? { night_prices: nightPricesArg } : {}

  useEffect(() => {
    if (!autoRoomType.current || !options?.room_types.length || badDate) return
    let live = true
    const types = options.room_types
    Promise.all(
      types.map((rt) =>
        call<FreeRoom[]>("kamra.api.available_rooms", {
          property: getCurrentProperty(),
          room_type: rt.name,
          check_in_date: form.check_in_date,
          check_out_date: checkOut,
          ...(walkIn ? { ready_now: 1 } : {}),
        })
          .then((rs) => ({ name: rt.name, n: rs.length }))
          .catch(() => ({ name: rt.name, n: 0 })),
      ),
    ).then((hits) => {
      if (!live || !autoRoomType.current) return
      const counts = Object.fromEntries(hits.map((h) => [h.name, h.n]))
      const pick = pickDefaultRoomType(types, counts)
      setForm((f) => (f.room_type === pick ? f : { ...f, room_type: pick }))
    })
    return () => {
      live = false
    }
  }, [options, form.check_in_date, checkOut, walkIn, badDate])

  // a blacklisted guest needs an explicit, reasoned confirmation (Hotel
  // Admin only - the server enforces it); a multi-room group can't override
  const blacklisted = !!alert?.blacklisted
  const blacklistBlocked =
    blacklisted && (moreRooms.length > 0 || !blAck || !blReason.trim() || !alert?.can_override)
  const blacklistOverride = blacklisted && blAck ? blReason.trim() || undefined : undefined

  const creditFails = !!credit?.applies && !credit.ok
  const creditBlocked =
    creditFails && !!credit?.blocked &&
    (moreRooms.length > 0 || !credit.can_override || !creditReason.trim())
  const creditOverride =
    creditFails && credit?.blocked && creditReason.trim() ? creditReason.trim() : undefined

  // phone is optional, but a half-typed one is a data-entry slip, not a choice
  const country = options?.property?.country
  const badPhone =
    !isPhoneComplete(form.phone, country) ||
    (onBehalf && !isPhoneComplete(form.booked_by_phone, country))

  useEffect(() => {
    if (!form.room_type) return
    if (badDate) {
      setQuote(null)
      setQuoting(false)
      return
    }
    setQuoting(true)
    const t = setTimeout(() => {
      getQuote({
        room_type: form.room_type,
        check_in_date: form.check_in_date,
        check_out_date: checkOut,
        adults: form.adults,
        children: form.children,
        meal_plan: form.meal_plan || undefined,
        rate_plan: form.rate_plan || undefined,
        company: form.company || undefined,
        voucher_code: form.voucher_code || undefined,
        over_capacity_charge: extraCharge || undefined,
        pets: form.pets || undefined,
        ...nightPricesParam,
      })
        .then((q) => {
          setQuote(q)
          setError(null)
        })
        .catch((e) => {
          setQuote(null)
          setError(shortErr(e))
        })
        .finally(() => setQuoting(false))
    }, 300)
    return () => clearTimeout(t)
  }, [
    form.room_type,
    form.check_in_date,
    form.nights,
    form.adults,
    form.children,
    form.meal_plan,
    form.rate_plan,
    form.company,
    form.voucher_code,
    // the agreed amount for guests above capacity rides the room night, so a
    // change to it has to re-quote - without this the panel kept showing the
    // rate card total while the desk typed the price they had agreed
    form.over_capacity_charge,
    form.over_capacity_guests,
    form.pets,
    checkOut,
    // a typed price re-quotes: the totals, tax and advance follow it
    JSON.stringify(nightPricesArg),
  ])

  // quotes for the additional rooms
  useEffect(() => {
    if (moreRooms.length === 0 || badDate) {
      setMoreQuotes([])
      return
    }
    const t = setTimeout(() => {
      Promise.all(
        moreRooms.map((r) =>
          r.room_type
            ? getQuote({
                room_type: r.room_type,
                check_in_date: form.check_in_date,
                check_out_date: checkOut,
                adults: r.adults,
                children: r.children,
                meal_plan: r.meal_plan || undefined,
                rate_plan: form.rate_plan || undefined,
                company: form.company || undefined,
                ...(r.night_prices?.length && canSetPrice ? { night_prices: r.night_prices } : {}),
              }).catch(() => null)
            : Promise.resolve(null),
        ),
      ).then(setMoreQuotes)
    }, 300)
    return () => clearTimeout(t)
  }, [moreRooms, form.check_in_date, checkOut, form.rate_plan, form.company, canSetPrice])

  // walk-in: the actual rooms free tonight, clean ones first
  useEffect(() => {
    if (!walkIn || !form.room_type || badDate) return
    setFreeRooms(null)
    let live = true
    call<FreeRoom[]>("kamra.api.available_rooms", {
      property: getCurrentProperty(),
      room_type: form.room_type,
      check_in_date: form.check_in_date,
      check_out_date: checkOut,
      // the guest takes the key now: a room whose guest has not checked
      // out yet is not free, even on their departure day
      ready_now: 1,
    })
      .then((rs) => {
        if (!live) return
        const rank = (r: FreeRoom) =>
          r.housekeeping_status === "Clean" ||
          r.housekeeping_status === "Inspected"
            ? 0
            : 1
        const sorted = [...rs].sort(
          (a, b) =>
            rank(a) - rank(b) ||
            a.room_number.localeCompare(b.room_number, undefined, {
              numeric: true,
            }),
        )
        setFreeRooms(sorted)
        setWalk((w) => ({
          ...w,
          room: sorted.some((r) => r.name === w.room)
            ? w.room
            : (sorted[0]?.name ?? ""),
        }))
      })
      .catch(() => live && setFreeRooms([]))
    return () => {
      live = false
    }
  }, [walkIn, form.room_type, form.check_in_date, checkOut])

  function shortErr(e: unknown): string {
    const body = (e as { body?: string }).body
    if (body) {
      try {
        const msgs = JSON.parse(JSON.parse(body)._server_messages ?? "[]")
        if (msgs.length)
          return htmlToText(String(JSON.parse(msgs[0]).message))
      } catch {
        /* fall through */
      }
    }
    return (e as Error).message
  }

  async function submit(waitlist = false) {
    setBusy(true)
    setError(null)
    try {
      if (waitlist) {
        const res = await createBooking({
          over_capacity_reason: form.over_capacity_reason || undefined,
          over_capacity_guests: form.over_capacity_guests || undefined,
          over_capacity_charge: extraCharge || undefined,
          guest_name: form.guest_name,
          phone: form.phone || undefined,
          guest: profile?.name,
          room_type: form.room_type,
          check_in_date: form.check_in_date,
          check_out_date: checkOut,
          adults: form.adults,
          children: form.children,
          meal_plan: form.meal_plan || undefined,
          rate_plan: form.rate_plan || undefined,
          voucher_code: form.voucher_code || undefined,
          pets: form.pets || undefined,
          company: form.company || undefined,
          waitlist: 1,
          ...nightPricesParam,
          ...slotArgs,
          blacklist_override_reason: blacklistOverride,
        })
        setDone({ ref: res.reservation, room: null, waitlist: true })
        props.onBooked()
        return
      }
      if (moreRooms.length > 0 && !dayUse) {
        // several rooms → one group booking, billable as a block
        const rooms = [
          {
            room_type: form.room_type,
            count: 1,
            adults: form.adults,
            children: form.children,
            meal_plan: form.meal_plan || undefined,
            // the main room's own nights; each extra room carries its own below
            ...nightPricesParam,
          },
          ...moreRooms.map((r) => ({
            room_type: r.room_type,
            count: r.count,
            adults: r.adults,
            children: r.children,
            meal_plan: r.meal_plan || undefined,
            guest_name: (r.count === 1 && r.guest_name.trim()) || undefined,
            night_prices: (canSetPrice && r.night_prices?.length ? r.night_prices : undefined),
          })),
        ]
        const roomCount = rooms.reduce((s, r) => s + r.count, 0)
        const out = await call<{
          group_booking: string
          created: string[]
          skipped: { room_type: string; reason: string }[]
        }>("kamra.api.create_group_booking", {
          property: getCurrentProperty(),
          group_name:
            groupName.trim() || `${form.guest_name} · ${roomCount} rooms`,
          check_in_date: form.check_in_date,
          check_out_date: checkOut,
          rooms,
          guest_name: form.guest_name,
          phone: form.phone || undefined,
          company: form.company || undefined,
          rate_plan: form.rate_plan || undefined,
          stay_details: {
            needs_accessible: extra.needs_accessible ? 1 : undefined,
            needs_connecting: extra.needs_connecting ? 1 : undefined,
          },
          ...viaArgs,
        })
        if (out.skipped.length > 0) {
          setError(
            translate("Booked {v0} of {v1} rooms - ", { v0: String(out.created.length), v1: String(roomCount) }) +
              out.skipped.map((s) => s.reason).join("; "),
          )
          if (out.created.length === 0) return
        }
        setDone({ ref: out.group_booking, room: null })
        props.onBooked()
        return
      }
      if (pinnedRoom && props.initial.room) {
        const chk = await call<{ available: boolean; sellable: number; reason?: string | null }>(
          "kamra.api.check_room_bookable",
          {
            property: getCurrentProperty(),
            room_type: form.room_type,
            room: props.initial.room,
            check_in_date: form.check_in_date,
            check_out_date: checkOut,
          },
        )
        if (!chk?.available) {
          setError(
            t("Room {room} is no longer available for {from} → {to}. Please pick another room or dates.", {
              room: props.initial.room_number || props.initial.room,
              from: form.check_in_date,
              to: checkOut,
            }),
          )
          return
        }
      }
      if (!viaName && quote && !Object.keys(nightPricesParam).length) {
        try {
          const fresh = await getQuote({
            room_type: form.room_type,
            check_in_date: form.check_in_date,
            check_out_date: checkOut,
            adults: form.adults,
            children: form.children,
            meal_plan: form.meal_plan || undefined,
            rate_plan: form.rate_plan || undefined,
            voucher_code: form.voucher_code || undefined,
            pets: form.pets || undefined,
            company: form.company || undefined,
            ...slotArgs,
          })
          if (Math.abs(Number(fresh.amount_after_tax) - Number(quote.amount_after_tax)) > 0.01) {
            const oldAmt = `${cur()}${inr(quote.amount_after_tax)}`
            const newAmt = `${cur()}${inr(fresh.amount_after_tax)}`
            setQuote(fresh)
            setBookingKey(newIdempotencyKey())
            setError(
              t("Price updated from {old} to {now}. Review the new total and confirm again.", {
                old: oldAmt,
                now: newAmt,
              }),
            )
            return
          }
        } catch {
          // fall through to server validation in createBooking
        }
      }
      const res = await createBooking({
        over_capacity_reason: form.over_capacity_reason || undefined,
          over_capacity_guests: form.over_capacity_guests || undefined,
          over_capacity_charge: extraCharge || undefined,
        guest_name: form.guest_name,
        phone: form.phone || undefined,
        guest: profile?.name,
        room_type: form.room_type,
        room: pinnedRoom ? props.initial.room : undefined,
        check_in_date: form.check_in_date,
        check_out_date: checkOut,
        adults: form.adults,
        children: form.children,
        meal_plan: form.meal_plan || undefined,
        rate_plan: form.rate_plan || undefined,
        voucher_code: form.voucher_code || undefined,
        pets: form.pets || undefined,
        company: form.company || undefined,
        travel_agent: form.travel_agent || undefined,
        booking_type: form.company ? "Corporate" : undefined,
        market_segment: form.market_segment || undefined,
        booked_by_name: onBehalf ? form.booked_by_name || undefined : undefined,
        booked_by_phone: onBehalf
          ? form.booked_by_phone || undefined
          : undefined,
        booker_relation: onBehalf
          ? form.booker_relation || undefined
          : undefined,
        contact_preference:
          onBehalf && form.booked_by_name ? form.contact_preference : undefined,
        guest_category: extra.guest_category || undefined,
        stay_details: {
          arrival_mode: extra.arrival_mode || undefined,
          arrival_ref: extra.arrival_ref || undefined,
          arrival_datetime: extra.arrival_datetime || undefined,
          purpose: extra.purpose || undefined,
          extra_beds: extra.extra_beds || undefined,
          pickup_required: extra.pickup_required ? 1 : undefined,
          valet_parking: extra.valet_parking ? 1 : undefined,
          early_checkin: extra.early_checkin ? 1 : undefined,
          late_checkout: extra.late_checkout ? 1 : undefined,
          needs_accessible: extra.needs_accessible ? 1 : undefined,
        },
        instructions: extra.special_requests
          ? [
              {
                department: "Front Desk",
                instruction: extra.special_requests,
              },
            ]
          : undefined,
        addons: Object.entries(addonQty)
          .filter(([, q]) => q > 0)
          .map(([experience, qty]) => ({ experience, qty })),
        idempotency_key: bookingKey,
        ...slotArgs,
        blacklist_override_reason: blacklistOverride,
        credit_override_reason: creditOverride,
        ...viaArgs,
        marketing_consent: offers ? 1 : undefined,
        ...nightPricesParam,
      })
      await addOthers(res.reservation)
      const bookedTotal =
        (res as { amount_after_tax?: number }).amount_after_tax ??
        (otaTotal > 0 ? otaTotal : (quote?.amount_after_tax ?? 0) + addonsGross)
      setDone({
        ref: res.reservation,
        room: res.room,
        total: bookedTotal,
        paid: 0,
        folio: null,
        quote,
      })
      setShowChargeDetails(false)
      props.onBooked()
      call<{
        deposit: DepositState
        folio?: string | null
        amount_after_tax?: number
      }>("kamra.api.reservation_detail", {
        reservation: res.reservation,
      })
        .then((d) =>
          setDone((cur) =>
            cur && cur.ref === res.reservation
              ? {
                  ...cur,
                  deposit: d.deposit,
                  paid: d.deposit?.paid ?? cur.paid ?? 0,
                  total: d.amount_after_tax ?? cur.total,
                  folio: d.folio ?? cur.folio ?? null,
                }
              : cur,
          ),
        )
        .catch(() => {})
    } catch (e) {
      setError(shortErr(e))
    } finally {
      setBusy(false)
    }
  }

  // one key per open dialog: a double-tap replays instead of double-booking
  const [walkInKey] = useState(() =>
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `walkin-${Date.now()}-${Math.random().toString(36).slice(2)}`,
  )

  async function submitWalkIn() {
    setBusy(true)
    setError(null)
    try {
      const amount = Number(walk.pay_amount) || 0
      if (amount > 0 && pinStatus?.required) await ensureUnlocked()
      const res = await call<WalkInResult>("kamra.api.walk_in", {
        property: getCurrentProperty(),
        room_type: form.room_type,
        room: walk.room,
        check_out_date: checkOut,
        guest_name: form.guest_name,
        phone: form.phone || undefined,
        guest: profile?.name,
        adults: form.adults,
        children: form.children,
        meal_plan: form.meal_plan || undefined,
        rate_plan: form.rate_plan || undefined,
        company: form.company || undefined,
        voucher_code: form.voucher_code || undefined,
        id_type: walk.id_type || undefined,
        id_number: walk.id_number.trim() || undefined,
        nationality: walk.nationality.trim() || undefined,
        payment_mode: amount > 0 ? walk.pay_mode : undefined,
        payment_amount: amount,
        payment_reference: walk.pay_reference.trim() || undefined,
        ...(amount > 0 && walk.pay_mode === "Cash" && walk.cash_tendered.trim() !== ""
          ? { cash_tendered: Number(walk.cash_tendered) }
          : {}),
        ...(amount > 0 && isCard(walk.pay_mode) && walk.pay_network ? { payment_card_network: walk.pay_network, ...(walk.pay_last4 ? { payment_card_last4: walk.pay_last4 } : {}) } : {}),
        idempotency_key: walkInKey,
        ...slotArgs,
        blacklist_override_reason: blacklistOverride,
        ...viaArgs,
        ...nightPricesParam,
        // book, assign and take the money now; the guided check-in
        // (property's required steps) finishes it right after
        defer_check_in: 1,
      })
      await addOthers(res.reservation)
      setDone({
        ref: res.reservation,
        room: res.room,
        walkIn: res,
        total: res.amount_after_tax ?? grandTotal,
        paid: res.paid ?? 0,
        folio: res.folio,
        quote,
      })
      setGuidedCheckIn(res.checked_in === 0 ? res.reservation : null)
      props.onBooked()
    } catch (e) {
      setError(shortErr(e))
    } finally {
      setBusy(false)
    }
  }

  const set = (k: string, v: string | number) =>
    setForm((f) => ({ ...f, [k]: v }))

  const selectedRt = options?.room_types.find(
    (rt) => rt.name === form.room_type,
  )
  const roomTypeName = selectedRt?.room_type_name ?? ""
  // Adults and Children stop at what the room sleeps; anyone above that is an
  // extra guest by arrangement, counted on its own up to the room type's
  // extra beds, at a price the desk agrees and a reason that records who did
  const adultsCap = sleeps(selectedRt, "adults")
  const childrenCap = sleeps(selectedRt, "children")
  const extraBeds = Number(selectedRt?.max_extra_beds || 0)
  // a charge left behind after the count goes back to 0 must not bill
  const extraCharge =
    form.over_capacity_guests > 0 ? form.over_capacity_charge : 0
  const extraNeedsReason =
    form.over_capacity_guests > 0 && !form.over_capacity_reason.trim()

  // the advance each room's dates ask for, priced by the server
  const advanceNow = quote
    ? (quote.advance?.amount ?? 0) +
      moreQuotes.reduce((s, q) => s + (q?.advance?.amount ?? 0), 0)
    : 0
  // each room's own advance (server amounts): one % for all reads as one
  // figure, mixed ones are listed per room
  const advanceRooms = quote
    ? [
        { room_type: form.room_type, advance: quote.advance },
        ...moreRooms.map((r, i) => ({ room_type: r.room_type, advance: moreQuotes[i]?.advance })),
      ].map((r) => ({
        name: options?.room_types.find((x) => x.name === r.room_type)?.room_type_name ?? r.room_type,
        percent: r.advance?.percent ?? 0,
        amount: r.advance?.amount ?? 0,
      }))
    : []
  const advancePercents = new Set(advanceRooms.map((r) => r.percent))

  const grandTotal = (() => {
    if (!quote) return 0
    const addonsGross = Object.entries(addonQty).reduce((s, [n, q]) => {
      const x = options?.experiences.find((e) => e.name === n)
      return x && q > 0 ? s + q * x.price * (1 + x.gst_rate / 100) : s
    }, 0)
    // the OTA's sold price covers every room of the booking
    return (
      (otaTotal > 0
        ? otaTotal
        : quote.amount_after_tax +
          moreQuotes.reduce(
            (s, q, i) =>
              s + (q?.amount_after_tax ?? 0) * (moreRooms[i]?.count ?? 1),
            0,
          )) +
      addonsGross
    )
  })()

  useEffect(() => {
    if (walkIn && !amountTouched)
      setWalk((w) => ({
        ...w,
        pay_amount: grandTotal > 0 ? String(Math.round(grandTotal * 100) / 100) : "",
      }))
  }, [walkIn, amountTouched, grandTotal])

  const payAmount = Number(walk.pay_amount) || 0
  // taking the walk-in's money needs the operator's till open
  const { till, refresh: refreshTill } = useTill(undefined, walkIn)
  const tillClosed = walkIn && payAmount > 0 && !!till && !till.open
  const walkCashCheck =
    walkIn && walk.pay_mode === "Cash" && payAmount > 0
      ? computeCashChange(walk.pay_amount, walk.cash_tendered, loc.currency)
      : null
  const walkInBlocked =
    blacklistBlocked ||
    busy ||
    !form.guest_name ||
    !quote ||
    badDate ||
    badPhone ||
    badSlot ||
    !walk.room ||
    payAmount < 0 ||
    !!walkCashCheck?.insufficient ||
    (payAmount > 0 && !!cardProblem(walk.pay_mode, walk.pay_network, walk.pay_last4)) ||
    (!!walk.id_number.trim() && !walk.id_type)

  // the server judges the terms from today (season, tiers, free window);
  // a window that has already closed reads as non-refundable, never as a
  // "free until" date in the past
  const cancelText = (() => {
    const c = quote?.cancellation
    if (!c) return ""
    if (c.non_refundable_season)
      return t("Non-refundable dates ({season}): the full stay is charged on cancellation.", {
        season: c.non_refundable_season,
      })
    if (!c.free_now)
      return t("Non-refundable from now: {fee} is charged on cancellation.", {
        fee: c.fee_label,
      })
    if (c.free_until)
      return t("Free cancellation until {date}; after that {fee} is charged.", {
        date: c.free_until,
        fee: c.fee_label,
      })
    return t("Free cancellation.")
  })()

  const addonsGross = Object.entries(addonQty).reduce((s, [n, q]) => {
    const x = options?.experiences.find((e) => e.name === n)
    return x && q > 0 ? s + q * x.price * (1 + x.gst_rate / 100) : s
  }, 0)

  return (
    <div
      className="fixed inset-0 z-50"
      role="dialog"
      aria-modal="true"
      aria-label={(walkIn ? t("Walk-in") : t("New booking"))}
      onKeyDown={(e) => e.key === "Escape" && props.onClose()}
    >
      <div
        className="absolute inset-0 bg-black/40 animate-fade-in"
        onClick={props.onClose}
        aria-hidden
      />
      <div
        className="absolute inset-y-0 end-0 flex h-[100dvh] w-full flex-col bg-white shadow-2xl animate-sheet-in md:w-2/3"
      >
        <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-zinc-200 px-4 py-3 pt-[max(0.75rem,env(safe-area-inset-top))] sm:gap-4 sm:px-6 sm:py-4 md:px-8">
          <div className="min-w-0">
            <h2 className="text-xl font-semibold tracking-tight text-zinc-900">
              {walkIn ? t("Walk-in") : t("New booking")}
            </h2>
            <p className="mt-0.5 truncate text-sm text-zinc-500">
              {getCurrentProperty()}
              <span className="text-zinc-300"> · </span>
              {walkIn
                ? t("Book, check in and collect in one step")
                : t("Live quote as you type")}
              {pinnedRoom && (
                <>
                  <span className="text-zinc-300"> · </span>
                  {t("Room {n}", { n: props.initial.room_number || props.initial.room || "" })}
                </>
              )}
            </p>
          </div>
          {!done && (
            <div
              role="radiogroup"
              aria-label={t("Booking mode")}
              className="ml-auto inline-flex shrink-0 flex-wrap rounded-lg bg-zinc-100 p-0.5 text-sm font-medium"
            >
              {[
                { key: "daily", active: !walkIn, label: t("Daily") },
                { key: "monthly", active: false, label: t("Monthly") },
                { key: "walkin", active: walkIn, label: t("Walk-in") },
              ].map((m) => (
                <button
                  key={m.key}
                  type="button"
                  role="radio"
                  aria-checked={m.active}
                  onClick={() => {
                    if (m.key === "monthly") {
                      const params = new URLSearchParams({ create: "1" })
                      const preRoom = props.initial.room || walk.room
                      if (preRoom) params.set("room", preRoom)
                      if (form.check_in_date) params.set("start", form.check_in_date)
                      props.onClose()
                      navigate(`/apartment?${params.toString()}`)
                      return
                    }
                    toggleWalkIn(m.key === "walkin")
                  }}
                  className={
                    "min-h-9 rounded-md px-3 py-1.5 transition-colors " +
                    (m.active
                      ? "bg-white text-zinc-900 shadow-sm"
                      : "text-zinc-500 hover:text-zinc-800")
                  }
                >
                  {translate(m.label)}
                </button>
              ))}
            </div>
          )}
          <Button variant="ghost" onClick={props.onClose} aria-label={t("Close")}>
            <X className="size-5" />
          </Button>
        </header>

        {done ? (
          <div className="space-y-5 overflow-y-auto px-6 py-8 md:px-8">
            {done.walkIn ? (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-5 py-4 text-emerald-800">
                <p className="text-lg font-semibold">
                  {done.walkIn.checked_in === 0 && !walkInCheckedIn
                    ? t("Booked · Room {n}. Check-in not finished yet.", { n: done.walkIn.room_number })
                    : t("Checked in · Room {n}", { n: done.walkIn.room_number })}
                </p>
                <p className="mt-1 text-sm">
                  {done.ref}
                  {" · "}
                  {(done.walkIn.paid ?? 0) > 0
                    ? t("{amt} of {total} collected", {
                        amt: `${cur()}${inr(done.walkIn.paid ?? 0)}`,
                        total: `${cur()}${inr(done.walkIn.amount_after_tax ?? 0)}`,
                      })
                    : t("Nothing collected yet - it's all on the bill.")}
                </p>
              </div>
            ) : done.waitlist ? (
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-5 py-4 text-amber-800">
                <p className="text-lg font-semibold">{t("Waitlisted · {ref}", { ref: done.ref })}</p>
                <p className="mt-1 text-sm">
                  {t("Parked with no room. Promote it from the reservation when a room frees. Auto-purges 2 days after departure.")}
                </p>
              </div>
            ) : (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-5 py-4 text-emerald-800">
                <p className="text-lg font-semibold">{t("Booked · {ref}", { ref: done.ref })}</p>
                <p className="mt-1 text-sm">
                  {done.room
                    ? t("Room {n} assigned.", { n: done.room.split("-").pop() ?? "" })
                    : t("No room auto-assigned - pick one from Reservations.")}{" "}
                  {t("Find it under Arrivals on the stay date.")}
                </p>
              </div>
            )}

            {/* Stay receipt for the desk: guest, room and dates in one place
                so staff can confirm without opening the reservation. */}
            <div className="space-y-3 border-t border-zinc-100 pt-4 text-sm text-zinc-800">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-zinc-500">{t("Guest name")}</span>
                <span className="font-medium">{form.guest_name || "-"}</span>
              </div>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-zinc-500">{t("Phone")}</span>
                <span className="font-medium">{form.phone || "-"}</span>
              </div>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-zinc-500">{t("Room")}</span>
                <span className="text-right font-medium">
                  {done.room
                    ? (done.room.split("-").pop() ?? done.room)
                    : t("Unassigned")}
                  <span className="mt-0.5 block text-xs font-normal text-zinc-500">
                    {roomTypeName || form.room_type}
                    {moreRooms.length > 0
                      ? ` · ${1 + moreRooms.reduce((s, r) => s + r.count, 0)} ${t("Rooms")}`
                      : ""}
                  </span>
                </span>
              </div>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-zinc-500">{t("Check-in")}</span>
                <span className="font-medium">
                  {form.check_in_date}
                  {!dayUse && !walkIn && stayIn ? ` · ${stayIn}` : ""}
                </span>
              </div>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-zinc-500">{t("Check-out")}</span>
                <span className="font-medium">
                  {checkOut}
                  {!dayUse && !walkIn && stayOut ? ` · ${stayOut}` : ""}
                </span>
              </div>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-zinc-500">
                  {dayUse ? t("Day use") : t("Nights")}
                </span>
                <span className="font-medium">
                  {dayUse ? `${slot.from}-${slot.to}` : form.nights}
                </span>
              </div>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-zinc-500">{t("Guests")}</span>
                <span className="font-medium">
                  {form.adults} {t("Adults")}
                  {form.children > 0
                    ? ` · ${form.children} ${t("Children")}`
                    : ""}
                </span>
              </div>
            </div>

            {done.deposit && !done.walkIn && !done.waitlist && (
              <DepositPanel
                reservation={done.ref}
                deposit={done.deposit}
                guestPhone={form.phone}
                onChanged={(dep, folioName) => {
                  setDone((cur) =>
                    cur
                      ? {
                          ...cur,
                          deposit: dep,
                          paid: dep.paid,
                          folio: folioName ?? cur.folio ?? null,
                        }
                      : cur,
                  )
                  props.onBooked()
                }}
              />
            )}

            {/* Financial summary + status-aware document links */}
            {!done.waitlist && (() => {
              const totalAmt = Number(done.total ?? done.walkIn?.amount_after_tax ?? quote?.amount_after_tax ?? 0)
              const paidAmt = Number(done.deposit?.paid ?? done.paid ?? done.walkIn?.paid ?? 0)
              const balanceAmt = Math.max(0, totalAmt - paidAmt)
              const folioId = done.folio ?? done.walkIn?.folio ?? null
              const q = done.quote ?? quote
              return (
                <div className="space-y-3 rounded-xl border border-zinc-200 bg-zinc-50/60 p-4 text-sm">
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <div className="rounded-lg border border-zinc-200 bg-white px-3 py-2">
                      <span className="block text-xs text-zinc-500">{t("Total")}</span>
                      <span className="font-mono text-base font-semibold text-zinc-900 tabular-nums">
                        {cur()}{inr(totalAmt)}
                      </span>
                    </div>
                    <div className="rounded-lg border border-zinc-200 bg-white px-3 py-2">
                      <span className="block text-xs text-zinc-500">{t("Paid")}</span>
                      <span className="font-mono text-base font-semibold text-emerald-700 tabular-nums">
                        {cur()}{inr(paidAmt)}
                      </span>
                    </div>
                    <div className="rounded-lg border border-zinc-200 bg-white px-3 py-2">
                      <span className="block text-xs text-zinc-500">{t("Balance due")}</span>
                      <span className="font-mono text-base font-semibold text-zinc-900 tabular-nums">
                        {cur()}{inr(balanceAmt)}
                      </span>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      className="min-h-11 px-3"
                      onClick={() => setShowChargeDetails((v) => !v)}
                    >
                      <Receipt className="size-4" aria-hidden />
                      {t("View charge details")}
                    </Button>
                  </div>

                  {showChargeDetails && (
                    <div className="space-y-1.5 rounded-lg border border-zinc-200 bg-white p-3 text-xs text-zinc-700">
                      {q ? (
                        <>
                          <div className="flex justify-between gap-2">
                            <span>{t("Room charges")}</span>
                            <span className="font-mono tabular-nums">{cur()}{inr(q.room_total)}</span>
                          </div>
                          {q.meal_total > 0 && (
                            <div className="flex justify-between gap-2">
                              <span>{t("Meal plan")}</span>
                              <span className="font-mono tabular-nums">{cur()}{inr(q.meal_total)}</span>
                            </div>
                          )}
                          {addonsGross > 0 && (
                            <div className="flex justify-between gap-2">
                              <span>{t("Add-ons")}</span>
                              <span className="font-mono tabular-nums">{cur()}{inr(addonsGross)}</span>
                            </div>
                          )}
                          {q.tax_amount > 0 && (
                            <div className="flex justify-between gap-2">
                              <span>{t("Tax")}</span>
                              <span className="font-mono tabular-nums">{cur()}{inr(q.tax_amount)}</span>
                            </div>
                          )}
                          <div className="flex justify-between gap-2 border-t border-zinc-100 pt-1.5 font-semibold text-zinc-900">
                            <span>{t("Grand total")}</span>
                            <span className="font-mono tabular-nums">{cur()}{inr(totalAmt)}</span>
                          </div>
                        </>
                      ) : (
                        <p className="text-zinc-500">
                          {t("Charge breakdown is not ready yet; open the booking or folio to inspect details.")}
                        </p>
                      )}
                    </div>
                  )}

                  <div className="space-y-1.5 border-t border-zinc-200 pt-3">
                    <p className="text-xs font-semibold uppercase tracking-wider text-zinc-500">
                      {t("Documents")}
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <Button
                        type="button"
                        variant="outline"
                        className="min-h-11 px-3"
                        onClick={() => {
                          navigate(`/grc/${encodeURIComponent(done.ref)}`)
                          props.onClose()
                        }}
                      >
                        <FileText className="size-4" aria-hidden />
                        {t("Booking confirmation")}
                      </Button>

                      {folioId ? (
                        <Button
                          type="button"
                          variant="outline"
                          className="min-h-11 px-3"
                          onClick={() => {
                            navigate(`/billing/${encodeURIComponent(folioId)}`)
                            props.onClose()
                          }}
                        >
                          <Receipt className="size-4" aria-hidden />
                          {t("Pre-payment statement")}
                        </Button>
                      ) : (
                        <span className="inline-flex min-h-11 items-center rounded-lg border border-dashed border-zinc-300 px-3 text-xs text-zinc-500">
                          {t("Pre-payment statement: available once Folio opens (on deposit or check-in)")}
                        </span>
                      )}

                      {paidAmt > 0 && folioId ? (
                        <Button
                          type="button"
                          variant="outline"
                          className="min-h-11 border-emerald-300 bg-emerald-50 px-3 text-emerald-800 hover:bg-emerald-100"
                          onClick={() => {
                            navigate(`/billing/${encodeURIComponent(folioId)}`)
                            props.onClose()
                          }}
                        >
                          <Receipt className="size-4" aria-hidden />
                          {t("Payment receipt ({amt})", { amt: `${cur()}${inr(paidAmt)}` })}
                        </Button>
                      ) : (
                        <span className="inline-flex min-h-11 items-center rounded-lg border border-dashed border-zinc-300 px-3 text-xs text-zinc-500">
                          {t("Payment receipt: no payment recorded yet")}
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              )
            })()}

            <div className="flex flex-wrap gap-2">
              {done.walkIn?.checked_in === 0 && !walkInCheckedIn && (
                <Button className="px-5 py-2.5 text-base" onClick={() => setGuidedCheckIn(done.ref)}>
                  {t("Finish check-in")}
                </Button>
              )}
              <Button
                variant={done.walkIn?.checked_in === 0 && !walkInCheckedIn ? "outline" : undefined}
                className="px-5 py-2.5 text-base"
                onClick={props.onClose}
              >
                {t("Done")}
              </Button>
              {done.walkIn?.folio && (
                <Button
                  variant="outline"
                  className="px-5 py-2.5 text-base"
                  onClick={() => {
                    navigate(`/billing/${done.walkIn!.folio}`)
                    props.onClose()
                  }}
                >
                  {t("Open bill")}
                </Button>
              )}
            </div>
          </div>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
            {/* Form — natural height on mobile so form + quote scroll together; independent rail on lg+ */}
            <div className="px-6 py-5 md:px-8 md:py-6 lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:pb-6">
              <div className="w-full max-w-none space-y-6 pb-8 lg:pb-0">
                {options?.property?.sell_message && (
                  <div className="flex items-start gap-2 rounded-xl bg-brand-50 px-4 py-3 text-sm text-brand-900">
                    <Megaphone
                      className="mt-0.5 size-4 shrink-0 text-brand-700"
                      aria-hidden
                    />
                    <span>{options.property.sell_message}</span>
                  </div>
                )}

                {fromTape && (
                  <div
                    className="rounded-xl border border-brand-200 bg-brand-50/70 px-4 py-3 text-sm text-brand-900"
                    data-testid="tape-booking-lock"
                  >
                    <p className="font-semibold">
                      {t("Room {n}", { n: props.initial.room_number || props.initial.room || "" })}
                      <span className="mx-1.5 text-brand-300">·</span>
                      {roomTypeName || form.room_type}
                    </p>
                    <p className="mt-0.5 text-xs text-brand-800/80">
                      {t("Check-in {date} — pick check-out, guest name, then confirm.", {
                        date: form.check_in_date,
                      })}
                    </p>
                  </div>
                )}

                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label={t("Guest name")}>
                    <div className="relative">
                      <input
                        className={inputCls}
                        value={form.guest_name}
                        onChange={(e) => {
                          setProfile(null)
                          set("guest_name", e.target.value)
                        }}
                        placeholder={t("Type to find or create")}
                        autoFocus
                        onFocus={(e) => {
                          // keep the focused field above the mobile keyboard / quote rail
                          requestAnimationFrame(() =>
                            e.target.scrollIntoView({ block: "center", behavior: "smooth" }),
                          )
                        }}
                      />
                      {hits.length > 0 && (
                        <ul className="absolute z-10 mt-1 w-full overflow-hidden rounded-xl border border-zinc-200 bg-white shadow-lg">
                          {hits.map((h) => (
                            <li key={h.name}>
                              <button
                                type="button"
                                className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-zinc-50"
                                onClick={() => {
                                  setProfile(h)
                                  setHits([])
                                  setForm((f) => ({
                                    ...f,
                                    guest_name: h.full_name,
                                    phone: h.phone ?? f.phone,
                                  }))
                                }}
                              >
                                <span className="font-medium">{h.full_name}</span>
                                {Boolean(h.blacklisted) && (
                                  <span className="rounded-full bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-rose-700">
                                    {t("Blacklisted")}
                                  </span>
                                )}
                                {Boolean(h.vip) && (
                                  <Star
                                    className="size-3 fill-amber-400 text-amber-400"
                                    aria-label={t("VIP")}
                                  />
                                )}
                                <span className="ml-auto text-xs text-zinc-400">
                                  {h.phone ? `${h.phone} · ` : ""}
                                  {tn(h.stays, "{n} stay", "{n} stays")}
                                </span>
                              </button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                    {profile && (
                      <span className="mt-1.5 inline-flex items-center gap-1.5 rounded-full bg-brand-50 px-2.5 py-1 text-xs font-medium text-brand-700">
                        {tn(profile.stays, "Returning guest · {n} stay", "Returning guest · {n} stays")}
                        <button
                          type="button"
                          aria-label={t("Detach profile")}
                          onClick={() => setProfile(null)}
                          className="text-brand-700/60 hover:text-brand-700"
                        >
                          <X className="size-3" aria-hidden />
                        </button>
                      </span>
                    )}
                  </Field>
                  <Field label={t("Phone")}>
                    <PhoneInput
                      value={form.phone}
                      country={options?.property?.country}
                      onChange={(v) => set("phone", v)}
                    />
                  </Field>
                </div>
                <Field label={t("Others staying (optional)")}>
                  <input
                    className="w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm"
                    value={others}
                    placeholder={t("e.g. Ravi Sharma; Meera Sharma - their IDs are taken at check-in")}
                    onChange={(e) => setOthers(e.target.value)}
                  />
                </Field>

                {blacklisted && (
                  <div
                    role="alert"
                    className="space-y-3 rounded-xl border-2 border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800"
                  >
                    <div className="flex items-start gap-2">
                      <ShieldAlert className="mt-0.5 size-5 shrink-0 text-rose-600" aria-hidden />
                      <div>
                        <p className="font-semibold">
                          {alert?.full_name
                            ? t("{name} is blacklisted", { name: alert.full_name })
                            : t("This guest is blacklisted")}
                        </p>
                        {alert?.blacklist_reason && (
                          <p className="mt-0.5">{alert.blacklist_reason}</p>
                        )}
                      </div>
                    </div>
                    {moreRooms.length > 0 ? (
                      <p>{t("A multi-room booking can't override a blacklist. Book one room, or remove the flag on the guest profile.")}</p>
                    ) : alert?.can_override ? (
                      <>
                        <label className="flex items-start gap-2">
                          <input
                            type="checkbox"
                            className="mt-0.5"
                            checked={blAck}
                            onChange={(e) => setBlAck(e.target.checked)}
                          />
                          <span>{t("I understand and want to book this guest anyway")}</span>
                        </label>
                        {blAck && (
                          <input
                            className={inputCls}
                            value={blReason}
                            onChange={(e) => setBlReason(e.target.value)}
                            placeholder={t("Reason for overriding the blacklist")}
                          />
                        )}
                      </>
                    ) : (
                      <p>{t("Only a Hotel Admin can book a blacklisted guest.")}</p>
                    )}
                  </div>
                )}

                {creditFails && credit && (
                  <div
                    role="alert"
                    className={
                      credit.blocked
                        ? "space-y-2 rounded-xl border-2 border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800"
                        : "space-y-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900"
                    }
                  >
                    <div className="flex items-start gap-2">
                      <ShieldAlert className="mt-0.5 size-5 shrink-0" aria-hidden />
                      <div>
                        <p className="font-semibold">
                          {credit.blocked
                            ? t("{company}: company credit is blocked", { company: credit.company ?? "" })
                            : t("{company}: company credit warning", { company: credit.company ?? "" })}
                        </p>
                        <ul className="mt-1 list-disc space-y-0.5 pl-4">
                          {credit.reasons.map((r) => (
                            <li key={r}>{translate(r)}</li>
                          ))}
                        </ul>
                      </div>
                    </div>
                    {credit.blocked &&
                      (moreRooms.length > 0 ? (
                        <p>{t("A multi-room booking can't override a credit block. Book one room, or have Finance raise the limit.")}</p>
                      ) : credit.can_override ? (
                        <input
                          className={inputCls}
                          value={creditReason}
                          maxLength={500}
                          onChange={(e) => setCreditReason(e.target.value)}
                          placeholder={t("Reason for the credit override (logged)")}
                        />
                      ) : (
                        <p>{t("Only Finance or a Hotel Admin can override it.")}</p>
                      ))}
                  </div>
                )}

                {walkIn && (
                  <div className="grid gap-3 sm:grid-cols-3">
                    <Field label={t("ID type")}>
                      <select
                        className={inputCls}
                        value={walk.id_type}
                        onChange={(e) => setW("id_type", e.target.value)}
                      >
                        <option value="">{t("Select")}</option>
                        {loc.id_types.map((x) => (
                          <option key={x} value={x}>
                            {t(x)}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field label={t("ID number")}>
                      <input
                        className={inputCls}
                        value={walk.id_number}
                        onChange={(e) => setW("id_number", e.target.value)}
                        autoComplete="off"
                      />
                      {!!walk.id_number.trim() && !walk.id_type && (
                        <p className="mt-1.5 text-xs text-rose-600">
                          {t("Pick the ID type too.")}
                        </p>
                      )}
                    </Field>
                    <Field label={t("Nationality")}>
                      <input
                        className={inputCls}
                        value={walk.nationality}
                        onChange={(e) => setW("nationality", e.target.value)}
                      />
                    </Field>
                  </div>
                )}

                <div className={walkIn ? "grid gap-3 sm:grid-cols-2" : ""}>
                {!fromTape && (
                <Field label={t("Room type")}>
                  <select
                    className={inputCls}
                    value={form.room_type}
                    onChange={(e) => {
                      // a smaller room type leaves a party it cannot sleep
                      autoRoomType.current = false
                      const rt = options?.room_types.find(
                        (x) => x.name === e.target.value,
                      )
                      setForm((f) => ({
                        ...f,
                        room_type: e.target.value,
                        adults: clampGuests(f.adults, 1, sleeps(rt, "adults")),
                        children: clampGuests(
                          f.children,
                          0,
                          sleeps(rt, "children"),
                        ),
                        over_capacity_guests: Math.min(
                          f.over_capacity_guests,
                          Number(rt?.max_extra_beds || 0),
                        ),
                      }))
                    }}
                  >
                    {options?.room_types.map((rt) => (
                      <option key={rt.name} value={rt.name}>
                        {rt.room_type_name} · {t("BAR")} {cur()}
                        {inr(rt.base_price)}/{t("night")}
                      </option>
                    ))}
                  </select>
                  {selectedRt &&
                    (selectedRt.adults_capacity > 0 ||
                      selectedRt.children_capacity > 0) && (
                      <p className="mt-1.5 text-xs text-zinc-400">
                        {t("Sleeps up to {guests}", {
                          guests: [
                            selectedRt.adults_capacity > 0 &&
                              tn(selectedRt.adults_capacity, "{n} adult", "{n} adults"),
                            selectedRt.children_capacity > 0 &&
                              tn(selectedRt.children_capacity, "{n} child", "{n} children"),
                          ]
                            .filter(Boolean)
                            .join(" · "),
                        })}
                      </p>
                    )}
                </Field>
                )}
                {walkIn && (
                  <Field label={t("Room")}>
                    <select
                      className={inputCls}
                      value={walk.room}
                      disabled={!freeRooms?.length}
                      onChange={(e) => setW("room", e.target.value)}
                    >
                      {freeRooms === null ? (
                        <option value="">{t("Loading…")}</option>
                      ) : freeRooms.length === 0 ? (
                        <option value="">{t("No free room tonight")}</option>
                      ) : (
                        freeRooms.map((r) => (
                          <option key={r.name} value={r.name}>
                            {r.room_number}
                            {r.housekeeping_status
                              ? ` · ${t(r.housekeeping_status)}`
                              : ""}
                          </option>
                        ))
                      )}
                    </select>
                    {freeRooms?.length === 0 && (
                      <p className="mt-1.5 text-xs text-rose-600">
                        {t("This type is full tonight - try another room type.")}
                      </p>
                    )}
                    {(() => {
                      const r = freeRooms?.find((x) => x.name === walk.room)
                      return r?.housekeeping_status &&
                        !["Clean", "Inspected"].includes(r.housekeeping_status) ? (
                        <p className="mt-1.5 text-xs text-amber-700">
                          {t("{room} hasn't been cleaned yet - housekeeping will see the room flip to occupied.", {
                            room: r.room_number,
                          })}
                        </p>
                      ) : null
                    })()}
                  </Field>
                )}
                </div>

                <div
                  role="radiogroup"
                  aria-label={t("Stay type")}
                  className="inline-flex rounded-lg border border-zinc-200 bg-zinc-50 p-0.5 text-sm"
                >
                  {([false, true] as const).map((du) => (
                    <button
                      key={String(du)}
                      type="button"
                      role="radio"
                      aria-checked={dayUse === du}
                      onClick={() => {
                        setDayUse(du)
                        if (du) setMoreRooms([])
                      }}
                      className={
                        "rounded-md px-3 py-1.5 font-medium " +
                        (dayUse === du
                          ? "bg-white text-brand-800 shadow-sm"
                          : "text-zinc-500 hover:text-zinc-700")
                      }
                    >
                      {du ? t("Day use") : t("Overnight")}
                    </button>
                  ))}
                </div>

                <div className={"grid grid-cols-2 gap-3 " + (dayUse ? "sm:grid-cols-4" : "sm:grid-cols-5")}>
                  <Field label={t("Check-in")}>
                    <input
                      type="date"
                      className={inputCls + ((walkIn || fromTape) ? " bg-zinc-50 text-zinc-500" : "")}
                      min={todayLocal()}
                      value={form.check_in_date}
                      readOnly={walkIn || fromTape}
                      title={
                        walkIn
                          ? t("A walk-in arrives today")
                          : fromTape
                            ? t("Check-in locked from the tape chart")
                            : undefined
                      }
                      data-testid={fromTape ? "tape-locked-check-in" : undefined}
                      onChange={(e) => {
                        setOutDraft(null)
                        set("check_in_date", e.target.value)
                      }}
                    />
                    {pastCheckIn && (
                      <p className="mt-1.5 text-xs text-rose-600">
                        {t("That date has already passed.")}
                      </p>
                    )}
                  </Field>
                  {dayUse ? (
                    /* Two time inputs need two columns - a single cell overflows
                       into Adults and looks like a double text box. */
                    <div className="col-span-2 min-w-0 sm:col-span-3">
                      <Field label={t("Time slot")}>
                        <div className="flex min-w-0 items-center gap-1">
                          <input
                            type="time"
                            aria-label={t("From")}
                            className={inputCls + " min-w-0 flex-1 px-2"}
                            value={slot.from}
                            onChange={(e) => setSlot((x) => ({ ...x, from: e.target.value }))}
                          />
                          <span className="shrink-0 text-zinc-400" aria-hidden>
                            -
                          </span>
                          <input
                            type="time"
                            aria-label={t("To")}
                            className={inputCls + " min-w-0 flex-1 px-2"}
                            value={slot.to}
                            onChange={(e) => setSlot((x) => ({ ...x, to: e.target.value }))}
                          />
                        </div>
                        {badSlot && (
                          <p className="mt-1.5 text-xs text-rose-600">
                            {t("The slot must end after it starts.")}
                          </p>
                        )}
                      </Field>
                    </div>
                  ) : (
                    <>
                      <Field label={t("Check-out")}>
                        <input
                          type="date"
                          className={inputCls}
                          min={shiftDate(form.check_in_date || todayLocal(), 1)}
                          value={outDraft ?? checkOut}
                          onChange={(e) => {
                            const v = e.target.value
                            // keep a half-typed or too-early date in the box (it
                            // blocks Confirm); only a date after check-in sets the nights
                            if (!parseDate(v) || badDate || v <= form.check_in_date) {
                              setOutDraft(v)
                              return
                            }
                            setOutDraft(null)
                            set("nights", Math.max(1, nightsBetween(form.check_in_date, v)))
                          }}
                        />
                        {outError && (
                          <p className="mt-1.5 text-xs text-rose-600">
                            {t("Check-out must be after check-in.")}
                          </p>
                        )}
                      </Field>
                      <Field label={t("Nights")}>
                        <input
                          type="number"
                          min={1}
                          className={inputCls}
                          value={form.nights}
                          onChange={(e) => {
                            setOutDraft(null)
                            set("nights", Math.max(1, Number(e.target.value)))
                          }}
                        />
                      </Field>
                    </>
                  )}
                  <Field label={t("Adults")}>
                    <input
                      type="number"
                      min={1}
                      max={adultsCap || undefined}
                      className={inputCls}
                      value={form.adults}
                      onChange={(e) =>
                        set(
                          "adults",
                          clampGuests(Number(e.target.value), 1, adultsCap),
                        )
                      }
                    />
                  </Field>
                  <Field label={t("Children")}>
                    <input
                      type="number"
                      min={0}
                      max={childrenCap || undefined}
                      className={inputCls}
                      value={form.children}
                      onChange={(e) =>
                        set(
                          "children",
                          clampGuests(Number(e.target.value), 0, childrenCap),
                        )
                      }
                    />
                  </Field>
                </div>

                {!fromTape && !dayUse && !walkIn && (
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <Field label={t("Arrival time")}>
                      <input
                        type="time"
                        className={inputCls}
                        value={stayIn}
                        onChange={(e) => setStayTimes((x) => ({ ...x, from: e.target.value }))}
                      />
                    </Field>
                    <Field label={t("Departure time")}>
                      <input
                        type="time"
                        className={inputCls}
                        value={stayOut}
                        onChange={(e) => setStayTimes((x) => ({ ...x, to: e.target.value }))}
                      />
                    </Field>
                    <p className="col-span-2 self-end pb-2 text-xs text-zinc-500">
                      {t("Standard times from the property. Change them for this booking if the guest agreed otherwise.")}
                    </p>
                  </div>
                )}

                {!fromTape && options?.property.pets_allowed ? (
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <Field label={t("Pets")}>
                      <input
                        type="number"
                        min={0}
                        className={inputCls}
                        value={form.pets}
                        onChange={(e) =>
                          set("pets", Math.max(0, Number(e.target.value)))
                        }
                      />
                    </Field>
                    {options.property.pet_charge > 0 && (
                      <p className="col-span-1 self-end pb-2 text-xs text-zinc-500 sm:col-span-3">
                        {cur()}
                        {inr(options.property.pet_charge)}{" "}
                        {t(petChargeBasis(options.property.pet_charge_basis))}
                      </p>
                    )}
                  </div>
                ) : null}

                {selectedRt && extraBeds > 0 && (
                  <div
                    className={
                      "space-y-2 rounded-xl border px-3 py-2.5 text-sm " +
                      (form.over_capacity_guests > 0
                        ? "border-amber-200 bg-amber-50 text-amber-800"
                        : "border-zinc-200 text-zinc-600")
                    }
                  >
                    <div>
                      {t("Extra guests by arrangement - up to {beds} above the {cap} it sleeps, at a price you agree", {
                        beds: extraBeds,
                        cap: selectedRt.adults_capacity,
                      })}
                    </div>
                    <div className="grid gap-2 sm:grid-cols-2">
                      <label className="block">
                        <span className="mb-1 block text-xs font-medium">
                          {t("Extra guests")}
                        </span>
                        <input
                          type="number"
                          min={0}
                          max={extraBeds}
                          className={inputCls}
                          value={form.over_capacity_guests}
                          onChange={(e) =>
                            set(
                              "over_capacity_guests",
                              clampGuests(Number(e.target.value), 0, extraBeds),
                            )
                          }
                        />
                      </label>
                      {form.over_capacity_guests > 0 && (
                        <label className="block">
                          <span className="mb-1 block text-xs font-medium">
                            {t("Agreed charge / night, all of them")}
                          </span>
                          <input
                            type="number"
                            min={0}
                            className={inputCls}
                            value={form.over_capacity_charge}
                            onChange={(e) =>
                              set("over_capacity_charge", Math.max(0, Number(e.target.value)))
                            }
                            placeholder={t("What you agreed for them")}
                          />
                        </label>
                      )}
                    </div>
                    {form.over_capacity_guests > 0 && (
                      <input
                        className={inputCls}
                        value={form.over_capacity_reason}
                        onChange={(e) =>
                          set("over_capacity_reason", e.target.value)
                        }
                        placeholder={t("Who agreed it, and why (required)")}
                      />
                    )}
                  </div>
                )}

                {!fromTape && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label={t("Meal plan")}>
                    <select
                      className={inputCls}
                      value={form.meal_plan}
                      onChange={(e) => set("meal_plan", e.target.value)}
                    >
                      <option value="">{t("Room only")}</option>
                      {options?.meal_plans.map((mp) => (
                        <option key={mp.name} value={mp.name}>
                          {translate(mp.label)} (+{cur()}
                          {inr(mp.price_per_adult)}{translate("/adult)")}</option>
                      ))}
                    </select>
                  </Field>
                  {(options?.rate_plans.length ?? 0) > 0 && (
                    <Field label={t("Rate plan")}>
                      <select
                        className={inputCls}
                        value={form.rate_plan}
                        onChange={(e) => set("rate_plan", e.target.value)}
                      >
                        <option value="">
                          {companyPlan
                            ? `${t("Company rate")}: ${companyPlan.rate_plan_name}`
                            : t("Standard rate (no plan)")}
                        </option>
                        {options?.rate_plans.map((rp) => (
                          <option key={rp.name} value={rp.name}>
                            {rp.rate_plan_name}
                            {rp.code ? ` (${rp.code})` : ""}
                          </option>
                        ))}
                      </select>
                    </Field>
                  )}
                  <Field label={t("Voucher")}>
                    <input
                      className={inputCls}
                      value={form.voucher_code}
                      onChange={(e) =>
                        set("voucher_code", e.target.value.toUpperCase())
                      }
                      placeholder={t("Optional code")}
                    />
                  </Field>
                </div>
                )}

                {form.room_type && (
                  <RateOptions
                    roomType={form.room_type}
                    checkIn={form.check_in_date}
                    checkOut={checkOut}
                    adults={form.adults}
                    children={form.children}
                    mealPlan={form.meal_plan || undefined}
                    voucher={form.voucher_code || undefined}
                    ratePlan={form.rate_plan}
                    onPickPlan={(p) => set("rate_plan", p)}
                    nightPrices={nightPrices}
                    onNightPrices={setNightPrices}
                    canSetPrice={canSetPrice}
                    lockedNote={
                      options?.can_set_rate && otaTotal > 0
                        ? t("The OTA total sets the price, so nights cannot be priced one by one.")
                        : undefined
                    }
                  />
                )}

                {walkIn && (
                  <div className="space-y-3 rounded-xl border border-zinc-200 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-sm font-semibold text-zinc-800">
                        {t("Payment")}
                      </h3>
                      <ActiveTillBadge till={till} />
                    </div>
                    <div
                      role="radiogroup"
                      aria-label={t("Payment mode")}
                      className="flex flex-wrap gap-2"
                    >
                      {loc.payment_modes.map((m) => (
                        <button
                          key={m}
                          type="button"
                          role="radio"
                          aria-checked={walk.pay_mode === m}
                          onClick={() => {
                            setW("pay_mode", m)
                            if (m !== "Cash") setW("cash_tendered", "")
                          }}
                          className={
                            "rounded-lg border px-3.5 py-2 text-sm font-medium transition-colors " +
                            (walk.pay_mode === m
                              ? "border-brand-600 bg-brand-50 text-brand-800"
                              : "border-zinc-200 text-zinc-600 hover:border-zinc-300")
                          }
                        >
                          {t(m)}
                        </button>
                      ))}
                    </div>
                    {isCard(walk.pay_mode) && (
                      <CardNetworkPicker size="md" network={walk.pay_network} last4={walk.pay_last4}
                        onChange={(patch) => setWalk((w) => ({ ...w, ...(patch.network !== undefined ? { pay_network: patch.network } : {}), ...(patch.last4 !== undefined ? { pay_last4: patch.last4 } : {}) }))} />
                    )}
                    <div className="grid gap-3 sm:grid-cols-2">
                      <Field label={t("Amount collected")}>
                        <input
                          type="number"
                          min={0}
                          step="0.01"
                          inputMode="decimal"
                          className={inputCls}
                          value={walk.pay_amount}
                          onChange={(e) => {
                            setAmountTouched(true)
                            setW("pay_amount", e.target.value)
                          }}
                        />
                        <p className="mt-1.5 text-xs text-zinc-400">
                          {payAmount <= 0
                            ? t("Nothing collected now - the full amount stays on the bill.")
                            : payAmount < grandTotal
                              ? t("{amt} left on the bill.", {
                                  amt: `${cur()}${inr(grandTotal - payAmount)}`,
                                })
                              : t("Paid in full.")}
                        </p>
                      </Field>
                      {walk.pay_mode !== "Cash" && (
                        <Field label={t("Reference")}>
                          <input
                            className={inputCls}
                            value={walk.pay_reference}
                            onChange={(e) => setW("pay_reference", e.target.value)}
                            placeholder={t("Card slip / transfer ref (optional)")}
                          />
                        </Field>
                      )}
                    </div>
                    {walk.pay_mode === "Cash" && payAmount > 0 && (
                      <CashChangeFields
                        amount={walk.pay_amount}
                        tendered={walk.cash_tendered}
                        onTenderedChange={(v) => setW("cash_tendered", v)}
                        currency={loc.currency}
                        symbol={cur()}
                        idPrefix="walkin"
                      />
                    )}
                  </div>
                )}

                {!walkIn && (<>
                {moreRooms.length > 0 && (
                  <Field label={t("Group name")}>
                    <input
                      className={inputCls}
                      value={groupName}
                      onChange={(e) => setGroupName(e.target.value)}
                      placeholder={t("e.g. Infosys offsite (optional)")}
                    />
                  </Field>
                )}
                {moreRooms.map((r, i) => {
                  const rt = options?.room_types.find(
                    (o) => o.name === r.room_type,
                  )
                  return (
                  <div
                    key={i}
                    className="flex flex-wrap items-end gap-2 rounded-xl border border-zinc-200 bg-zinc-50/50 px-3 py-2.5"
                  >
                    <span className="w-full text-xs font-medium uppercase tracking-wider text-zinc-400">{translate("Room ")}{i + 2}
                    </span>
                    <select
                      className={`${inputCls} !w-auto flex-1`}
                      aria-label={translate("Room {v0} type", { v0: String(i + 2) })}
                      value={r.room_type}
                      onChange={(e) =>
                        setMoreRooms((rs) =>
                          rs.map((x, j) =>
                            j === i ? { ...x, room_type: e.target.value } : x,
                          ),
                        )
                      }
                    >
                      {options?.room_types.map((rt) => (
                        <option key={rt.name} value={rt.name}>
                          {rt.room_type_name}
                        </option>
                      ))}
                    </select>
                    <label className="flex items-center gap-1 text-xs text-zinc-500">
                      {t("Qty")}
                      <input
                        type="number"
                        min={1}
                        max={50}
                        aria-label={translate("Room {v0} quantity", { v0: String(i + 2) })}
                        className={`${inputCls} !w-16`}
                        value={r.count}
                        onChange={(e) =>
                          setMoreRooms((rs) =>
                            rs.map((x, j) =>
                              j === i
                                ? {
                                    ...x,
                                    count: Math.min(
                                      50,
                                      Math.max(1, Math.floor(Number(e.target.value) || 1)),
                                    ),
                                  }
                                : x,
                            ),
                          )
                        }
                      />
                    </label>
                    {r.count === 1 && (
                      <input
                        className={`${inputCls} !w-auto min-w-36 flex-1`}
                        aria-label={translate("Room {v0} guest name", { v0: String(i + 2) })}
                        placeholder={t("Guest name (optional)")}
                        value={r.guest_name}
                        onChange={(e) =>
                          setMoreRooms((rs) =>
                            rs.map((x, j) =>
                              j === i ? { ...x, guest_name: e.target.value } : x,
                            ),
                          )
                        }
                      />
                    )}
                    <input
                      type="number"
                      min={1}
                      max={sleeps(rt, "adults") || undefined}
                      aria-label={translate("Room {v0} adults", { v0: String(i + 2) })}
                      className={`${inputCls} !w-16`}
                      value={r.adults}
                      onChange={(e) =>
                        setMoreRooms((rs) =>
                          rs.map((x, j) =>
                            j === i
                              ? {
                                  ...x,
                                  adults: clampGuests(
                                    Number(e.target.value), 1,
                                    sleeps(rt, "adults"),
                                  ),
                                }
                              : x,
                          ),
                        )
                      }
                    />
                    <select
                      className={`${inputCls} !w-auto`}
                      aria-label={translate("Room {v0} meal plan", { v0: String(i + 2) })}
                      value={r.meal_plan}
                      onChange={(e) =>
                        setMoreRooms((rs) =>
                          rs.map((x, j) =>
                            j === i ? { ...x, meal_plan: e.target.value } : x,
                          ),
                        )
                      }
                    >
                      <option value="">{translate("Room only")}</option>
                      {options?.meal_plans.map((mp) => (
                        <option key={mp.name} value={mp.name}>
                          {translate(mp.label)}
                        </option>
                      ))}
                    </select>
                    <button
                      className="rounded p-1.5 text-zinc-400 hover:text-rose-500"
                      aria-label={translate("Remove room {v0}", { v0: String(i + 2) })}
                      onClick={() =>
                        setMoreRooms((rs) => rs.filter((_, j) => j !== i))
                      }
                    >
                      <Trash2 className="size-4" aria-hidden />
                    </button>
                  </div>
                  )
                })}

                <div className="border-t border-zinc-100 pt-2">
                  <button
                    type="button"
                    data-more-details-toggle
                    className="flex min-h-11 w-full items-center justify-between py-2 text-left text-sm font-medium text-zinc-700"
                    onClick={() => setMoreOpen((o) => !o)}
                    aria-expanded={moreOpen}
                  >
                    <span>
                      {fromTape
                        ? t("More details (meals, rates, company, OTA & extras)")
                        : t("More details (Company, OTA, voucher & extra rooms)")}
                    </span>
                    <ChevronDown
                      className={
                        "size-4 text-zinc-400 transition-transform " +
                        (moreOpen ? "rotate-180" : "")
                      }
                      aria-hidden
                    />
                  </button>

                  {moreOpen && (
                    <div className="space-y-5 pb-2 pt-1">
                      {fromTape && (
                        <div className="grid gap-3 sm:grid-cols-2">
                          <Field label={t("Meal plan")}>
                            <select
                              className={inputCls}
                              value={form.meal_plan}
                              onChange={(e) => set("meal_plan", e.target.value)}
                            >
                              <option value="">{t("Room only")}</option>
                              {options?.meal_plans.map((mp) => (
                                <option key={mp.name} value={mp.name}>
                                  {translate(mp.label)} (+{cur()}
                                  {inr(mp.price_per_adult)}{translate("/adult)")}</option>
                              ))}
                            </select>
                          </Field>
                          {(options?.rate_plans.length ?? 0) > 0 && (
                            <Field label={t("Rate plan")}>
                              <select
                                className={inputCls}
                                value={form.rate_plan}
                                onChange={(e) => set("rate_plan", e.target.value)}
                              >
                                <option value="">
                                  {companyPlan
                                    ? `${t("Company rate")}: ${companyPlan.rate_plan_name}`
                                    : t("Standard rate (no plan)")}
                                </option>
                                {options?.rate_plans.map((rp) => (
                                  <option key={rp.name} value={rp.name}>
                                    {rp.rate_plan_name}
                                    {rp.code ? ` (${rp.code})` : ""}
                                  </option>
                                ))}
                              </select>
                            </Field>
                          )}
                          <Field label={t("Voucher")}>
                            <input
                              className={inputCls}
                              value={form.voucher_code}
                              onChange={(e) =>
                                set("voucher_code", e.target.value.toUpperCase())
                              }
                              placeholder={t("Optional code")}
                            />
                          </Field>
                          {!dayUse && !walkIn && (
                            <>
                              <Field label={t("Arrival time")}>
                                <input
                                  type="time"
                                  className={inputCls}
                                  value={stayIn}
                                  onChange={(e) => setStayTimes((x) => ({ ...x, from: e.target.value }))}
                                />
                              </Field>
                              <Field label={t("Departure time")}>
                                <input
                                  type="time"
                                  className={inputCls}
                                  value={stayOut}
                                  onChange={(e) => setStayTimes((x) => ({ ...x, to: e.target.value }))}
                                />
                              </Field>
                            </>
                          )}
                          {options?.property.pets_allowed ? (
                            <Field label={t("Pets")}>
                              <input
                                type="number"
                                min={0}
                                className={inputCls}
                                value={form.pets}
                                onChange={(e) =>
                                  set("pets", Math.max(0, Number(e.target.value)))
                                }
                              />
                            </Field>
                          ) : null}
                        </div>
                      )}
                      {!dayUse && !walkIn && (
                        <div className="flex flex-wrap items-center gap-3">
                          <button
                            type="button"
                            className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-dashed border-zinc-300 px-3 py-2 text-sm font-medium text-zinc-600 hover:border-brand-500 hover:bg-brand-50/40 hover:text-brand-800"
                            onClick={() =>
                              setMoreRooms((rs) => [
                                ...rs,
                                {
                                  room_type: form.room_type,
                                  adults: 2,
                                  children: 0,
                                  meal_plan: form.meal_plan,
                                  guest_name: "",
                                  count: 1,
                                },
                              ])
                            }
                          >
                            <Plus className="size-4" aria-hidden />
                            {t("Add another room")}
                          </button>
                          <button
                            type="button"
                            className="min-h-11 text-sm font-medium text-brand-700 hover:underline"
                            onClick={() => {
                              props.onClose()
                              navigate("/groups?new=1")
                            }}
                          >
                            {t("Group booking with a main room")}
                          </button>
                        </div>
                      )}

                      <div className="grid gap-3 sm:grid-cols-3">
                        <Field label={translate("Booked via")}>
                          <select
                            className={inputCls}
                            value={via.site}
                            onChange={(e) =>
                              setVia({
                                ...via,
                                site: e.target.value,
                                pct: String(options?.ota_commission?.[e.target.value] ?? ""),
                              })
                            }
                          >
                            <option value="">{translate("Direct")}</option>
                            {options?.ota_channels?.map((c) => (
                              <option key={c} value={c}>{c}</option>
                            ))}
                            <option value="other">{translate("Other site…")}</option>
                          </select>
                        </Field>
                        {via.site === "other" && (
                          <Field label={translate("Site name")}>
                            <input
                              className={inputCls}
                              value={via.other}
                              onChange={(e) => setVia({ ...via, other: e.target.value })}
                            />
                          </Field>
                        )}
                        {via.site && (
                          <>
                            <Field label={translate("OTA booking ref")}>
                              <input
                                className={inputCls}
                                value={via.ref}
                                onChange={(e) => setVia({ ...via, ref: e.target.value })}
                              />
                            </Field>
                            <Field
                              label={
                                moreRooms.length > 0
                                  ? translate("Sold for, all rooms (incl. tax)")
                                  : translate("Sold for (incl. tax)")
                              }
                            >
                              <input
                                className={inputCls}
                                inputMode="decimal"
                                placeholder={translate("Rate card price")}
                                value={via.total}
                                onChange={(e) => setVia({ ...via, total: e.target.value })}
                              />
                            </Field>
                            <Field label={translate("Commission %")}>
                              <input
                                className={inputCls}
                                inputMode="decimal"
                                value={via.pct}
                                onChange={(e) => setVia({ ...via, pct: e.target.value })}
                              />
                            </Field>
                          </>
                        )}
                      </div>
                      <div className="grid gap-3 sm:grid-cols-2">
                        <Field label={translate("Company (bill corporate)")}>
                          <select
                            className={inputCls}
                            value={form.company}
                            onChange={(e) => set("company", e.target.value)}
                          >
                            <option value="">-</option>
                            {options?.companies.map((c) => (
                              <option key={c.name} value={c.name}>
                                {c.company_name}
                              </option>
                            ))}
                          </select>
                        </Field>
                        <Field label={translate("Travel agent")}>
                          <select
                            className={inputCls}
                            value={form.travel_agent}
                            onChange={(e) =>
                              set("travel_agent", e.target.value)
                            }
                          >
                            <option value="">-</option>
                            {options?.travel_agents.map((t) => (
                              <option key={t.name} value={t.name}>
                                {t.agent_name} ({t.commission_pct}%)
                              </option>
                            ))}
                          </select>
                        </Field>
                        <Field label={translate("Market segment")}>
                          <select
                            className={inputCls}
                            value={form.market_segment}
                            onChange={(e) => set("market_segment", e.target.value)}
                          >
                            <option value="">{form.company ? translate("Corporate") : "-"}</option>
                            {MARKET_SEGMENTS.map((m) => (
                              <option key={m} value={m}>{translate(m)}</option>
                            ))}
                          </select>
                        </Field>
                      </div>

                      {moreRooms.length === 0 &&
                        (options?.experiences.length ?? 0) > 0 && (
                          <div>
                            <span className="mb-1.5 block text-sm font-medium text-zinc-600">{translate("Add-ons")}</span>
                            <div className="flex flex-wrap gap-1.5">
                              {options?.experiences.map((x) => {
                                const on = (addonQty[x.name] ?? 0) > 0
                                return (
                                  <button
                                    key={x.name}
                                    type="button"
                                    aria-pressed={on}
                                    className={
                                      on
                                        ? "rounded-full bg-brand-600 px-3 py-1.5 text-sm font-medium text-white"
                                        : "rounded-full border border-zinc-300 px-3 py-1.5 text-sm text-zinc-600 hover:border-brand-600"
                                    }
                                    onClick={() =>
                                      setAddonQty((q) => ({
                                        ...q,
                                        [x.name]: on ? 0 : 1,
                                      }))
                                    }
                                  >
                                    {x.experience_name} · {cur()}
                                    {inr(x.price)}
                                  </button>
                                )
                              })}
                            </div>
                          </div>
                        )}

                      {moreRooms.length > 0 && (
                        <p className="text-xs text-zinc-400">{translate("Multi-room bookings are created as a group - vouchers, add-ons and booker details can be added per stay afterwards.")}</p>
                      )}

                      {moreRooms.length === 0 && (
                        <>
                          <label className="flex items-center gap-2 text-sm font-medium text-zinc-700">
                            <input
                              type="checkbox"
                              className="size-4 accent-brand-600"
                              checked={offers}
                              onChange={(e) => setOffers(e.target.checked)}
                            />{translate("Guest agrees to offers on WhatsApp")}</label>
                          <label className="flex items-center gap-2 text-sm font-medium text-zinc-700">
                            <input
                              type="checkbox"
                              className="size-4 accent-brand-600"
                              checked={onBehalf}
                              onChange={(e) => setOnBehalf(e.target.checked)}
                            />{translate("Booked on someone's behalf")}</label>
                          {onBehalf && (
                            <div className="space-y-3">
                              <div className="grid gap-3 sm:grid-cols-2">
                                <Field label={translate("Booker name")}>
                                  <input
                                    className={inputCls}
                                    value={form.booked_by_name}
                                    onChange={(e) =>
                                      set("booked_by_name", e.target.value)
                                    }
                                    placeholder={translate("Who arranged this stay")}
                                  />
                                </Field>
                                <Field label={translate("Booker phone")}>
                                  <PhoneInput
                                    value={form.booked_by_phone}
                                    country={options?.property?.country}
                                    onChange={(v) =>
                                      set("booked_by_phone", v)
                                    }
                                  />
                                </Field>
                              </div>
                              <div className="grid gap-3 sm:grid-cols-2">
                                <Field label={translate("Relation")}>
                                  <select
                                    className={inputCls}
                                    value={form.booker_relation}
                                    onChange={(e) =>
                                      set("booker_relation", e.target.value)
                                    }
                                  >
                                    <option value="">-</option>
                                    {[
                                      "Assistant",
                                      "Family",
                                      "Company Travel Desk",
                                      "Travel Agent",
                                    ].map((r) => (
                                      <option key={r} value={r}>{translate(r)}</option>
                                    ))}
                                  </select>
                                </Field>
                                <Field label={translate("Send links & updates to")}>
                                  <select
                                    className={inputCls}
                                    value={form.contact_preference}
                                    onChange={(e) =>
                                      set("contact_preference", e.target.value)
                                    }
                                  >
                                    <option value="Booker">{translate("Booker")}</option>
                                    <option value="Guest">{translate("Guest")}</option>
                                    <option value="Both">{translate("Both")}</option>
                                  </select>
                                </Field>
                              </div>
                            </div>
                          )}

                          <Field label={translate("Special requests")}>
                            <textarea
                              className={inputCls}
                              rows={2}
                              placeholder={translate("e.g. prayer mat, high floor, allergy notes")}
                              value={extra.special_requests}
                              onChange={(e) =>
                                setX("special_requests", e.target.value)
                              }
                            />
                          </Field>
                          <div className="flex flex-wrap gap-x-4 gap-y-2 text-sm">
                            {(
                              [
                                ["pickup_required", "Airport pickup"],
                                ["valet_parking", "Valet parking"],
                                ["early_checkin", "Early check-in"],
                                ["late_checkout", "Late check-out"],
                                ["needs_accessible", "Accessible room"],
                                // a pair of connecting rooms needs a second room
                                ...(moreRooms.length > 0
                                  ? [["needs_connecting", "Connecting rooms"] as const]
                                  : []),
                              ] as const
                            ).map(([k, lbl]) => (
                              <label
                                key={k}
                                className="flex items-center gap-1.5 font-medium text-zinc-700"
                              >
                                <input
                                  type="checkbox"
                                  checked={extra[k]}
                                  onChange={(e) => setX(k, e.target.checked)}
                                />
                                {translate(lbl)}
                              </label>
                            ))}
                          </div>
                          {extra.pickup_required && (
                            <div className="grid gap-3 sm:grid-cols-2">
                              <Field label={translate("Arrival mode")}>
                                <select
                                  className={inputCls}
                                  value={extra.arrival_mode}
                                  onChange={(e) =>
                                    setX("arrival_mode", e.target.value)
                                  }
                                >
                                  <option value=""> - </option>
                                  <option value={"Air"}>{translate("Air")}</option>
                                  <option value={"Road"}>{translate("Road")}</option>
                                  <option value={"Rail"}>{translate("Rail")}</option>
                                  <option value={"Sea"}>{translate("Sea")}</option>
                                  <option value={"Own vehicle"}>{translate("Own vehicle")}</option>
                                </select>
                              </Field>
                              <Field label={translate("Flight / train no.")}>
                                <input
                                  className={inputCls}
                                  value={extra.arrival_ref}
                                  onChange={(e) =>
                                    setX("arrival_ref", e.target.value)
                                  }
                                />
                              </Field>
                              <Field label={translate("Arrival time")}>
                                <input
                                  type="datetime-local"
                                  className={inputCls}
                                  value={extra.arrival_datetime}
                                  onChange={(e) =>
                                    setX("arrival_datetime", e.target.value)
                                  }
                                />
                              </Field>
                              <Field label={translate("Extra beds")}>
                                <input
                                  type="number"
                                  min={0}
                                  className={inputCls}
                                  value={extra.extra_beds}
                                  onChange={(e) =>
                                    setX("extra_beds", Number(e.target.value))
                                  }
                                />
                              </Field>
                            </div>
                          )}
                          <div className="grid gap-3 sm:grid-cols-2">
                            <Field label={translate("Purpose of visit")}>
                              <select
                                className={inputCls}
                                value={extra.purpose}
                                onChange={(e) =>
                                  setX("purpose", e.target.value)
                                }
                              >
                                <option value=""> - </option>
                                <option value={"Leisure"}>{translate("Leisure")}</option>
                                <option value={"Business"}>{translate("Business")}</option>
                                <option value={"Event / Wedding"}>{translate("Event / Wedding")}</option>
                                <option value={"Medical"}>{translate("Medical")}</option>
                                <option value={"Pilgrimage"}>{translate("Pilgrimage")}</option>
                                <option value={"Crew"}>{translate("Crew")}</option>
                                <option value={"Other"}>{translate("Other")}</option>
                              </select>
                            </Field>
                            <Field label={translate("Guest category")}>
                              <select
                                className={inputCls}
                                value={extra.guest_category}
                                onChange={(e) =>
                                  setX("guest_category", e.target.value)
                                }
                              >
                                <option value="">{translate("Standard")}</option>
                                <option value={"VIP"}>{translate("VIP")}</option>
                                <option value={"Corporate"}>{translate("Corporate")}</option>
                                <option value={"Complimentary"}>{translate("Complimentary")}</option>
                                <option value={"Crew"}>{translate("Crew")}</option>
                              </select>
                            </Field>
                          </div>
                        </>
                      )}
                    </div>
                  )}
                </div>
                </>)}
              </div>
            </div>

            {/* Quote rail: scrolls with the form on mobile; independent rail on lg+ */}
            <aside className="flex w-full shrink-0 flex-col border-t border-zinc-200 bg-zinc-50 lg:h-full lg:w-80 lg:overflow-hidden lg:border-l lg:border-t-0 xl:w-[22rem]">
              <div className="flex-1 px-6 py-5 md:px-7 lg:overflow-y-auto">
                <div className="mb-4 flex items-center justify-between">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-500">
                    {t("Quote")}
                  </h3>
                  {quoting && (
                    <Loader2
                      className="size-4 animate-spin text-zinc-400"
                      aria-label={t("Updating quote")}
                    />
                  )}
                </div>

                {quote ? (
                  <div className="space-y-2.5 text-[15px]">
                    <div className="flex justify-between gap-3 text-zinc-600">
                      <span className="min-w-0 truncate">
                        {roomTypeName} ·{" "}
                        {quote.day_use
                          ? t("Day use {from}-{to}", { from: slot.from, to: slot.to })
                          : tn(quote.nights, "{n} night", "{n} nights")}
                      </span>
                      <span className="shrink-0 tabular-nums">
                        {cur()}
                        {inr(quote.room_total)}
                      </span>
                    </div>
                    {(quote.over_capacity_total ?? 0) > 0 && (
                      <div className="flex justify-between text-zinc-600">
                        <span>{t("Extra guests")}</span>
                        <span className="tabular-nums">
                          {cur()}
                          {inr(quote.over_capacity_total ?? 0)}
                        </span>
                      </div>
                    )}
                    {quote.meal_total > 0 && (
                      <div className="flex justify-between text-zinc-600">
                        <span>{t("Meals")}</span>
                        <span className="tabular-nums">
                          {cur()}
                          {inr(quote.meal_total)}
                        </span>
                      </div>
                    )}
                    {(quote.pet_charge || 0) > 0 && (
                      <div className="flex justify-between text-zinc-600">
                        <span>
                          {t("Pets")} × {form.pets}
                        </span>
                        <span className="tabular-nums">
                          {cur()}
                          {inr(quote.pet_charge || 0)}
                        </span>
                      </div>
                    )}
                    {quote.long_stay && (
                      <div className="flex justify-between font-medium text-emerald-700">
                        <span>{t("Long stay {pct}% off (in the room price)", { pct: String(quote.long_stay.percent) })}</span>
                        <span className="tabular-nums">
                          −{cur()}
                          {inr(quote.long_stay.amount)}
                        </span>
                      </div>
                    )}
                    {quote.discount > 0 && (
                      <div className="flex justify-between font-medium text-emerald-700">
                        <span>{t("Voucher")}</span>
                        <span className="tabular-nums">
                          −{cur()}
                          {inr(quote.discount)}
                        </span>
                      </div>
                    )}
                    <div className="flex justify-between text-zinc-600">
                      <span>
                        {loc.tax_label} {quote.tax_percent}%
                      </span>
                      <span className="tabular-nums">
                        {cur()}
                        {inr(quote.tax_amount)}
                      </span>
                    </div>
                    {moreQuotes.map((mq, i) =>
                      mq ? (
                        <div
                          key={i}
                          className="flex justify-between gap-3 text-zinc-600"
                        >
                          <span className="min-w-0 truncate">{translate("Room ")}{i + 2} ·{" "}
                            {options?.room_types.find(
                              (rt) => rt.name === moreRooms[i]?.room_type,
                            )?.room_type_name ?? ""}
                            {(moreRooms[i]?.count ?? 1) > 1
                              ? ` × ${moreRooms[i].count}`
                              : ""}
                          </span>
                          <span className="shrink-0 tabular-nums">
                            {cur()}
                            {inr(mq.amount_after_tax * (moreRooms[i]?.count ?? 1))}
                          </span>
                        </div>
                      ) : null,
                    )}
                    {addonsGross > 0 && (
                      <div className="flex justify-between text-zinc-600">
                        <span>
                          {t("Add-ons (incl. {tax})", { tax: loc.tax_label })}
                        </span>
                        <span className="tabular-nums">
                          {cur()}
                          {inr(addonsGross)}
                        </span>
                      </div>
                    )}

                    <div className="mt-3 rounded-xl border border-zinc-200 bg-white px-4 py-3.5 shadow-sm">
                      <div className="flex items-baseline justify-between gap-2">
                        <span>{t("Total")}{moreRooms.length > 0 ? t(" · all rooms") : ""}</span>
                        <span className="text-3xl font-semibold tabular-nums tracking-tight text-zinc-900">
                          {cur()}
                          {inr(grandTotal)}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-zinc-400">
                        {dayUse
                          ? `${form.check_in_date} · ${slot.from}-${slot.to}`
                          : `${form.check_in_date} → ${checkOut}`}
                      </p>
                      {otaTotal > 0 && (
                        <p className="mt-1 text-xs font-medium text-indigo-600">
                          {t("Billed at the price {site} sold it for", { site: viaName })}
                        </p>
                      )}
                    </div>

                    {options?.property && (
                      <p className="pt-1 text-xs leading-relaxed text-zinc-500">
                        {cancelText}
                        {(options.property.no_show_charge || "None") !== "None" &&
                          translate(" No-show: {v0} charged.", { v0: String(String(options.property.no_show_charge).toLowerCase()) })}
                        {advanceNow > 0 && advancePercents.size <= 1 &&
                          translate(" Deposit expected now: {v0}{v1} ({v2}%).", { v0: String(cur()), v1: String(inr(advanceNow)), v2: String(advanceRooms[0]?.percent ?? 0) })}
                        {advanceNow > 0 && advancePercents.size > 1 &&
                          translate(" Advance {v0}{v1}:", { v0: String(cur()), v1: String(inr(advanceNow)) })}
                      </p>
                    )}
                    {options?.property && advanceNow > 0 && advancePercents.size > 1 && (
                      <ul className="text-xs text-zinc-500">
                        {advanceRooms.map((r, i) => (
                          <li key={i}>{`${r.name} · ${r.percent}% · ${cur()}${inr(r.amount)}`}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                ) : (
                  <p className="text-sm text-zinc-400">
                    {error ? t("Fix the issue below to see a price.") : "…"}
                  </p>
                )}

                {error && (
                  <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-700">
                    {translate(error)}
                  </div>
                )}
              </div>

              <div className="shrink-0 space-y-2 border-t border-zinc-200 bg-white px-6 py-4 md:px-7">
                {walkIn ? (
                  <>
                    {tillClosed && (
                      <>
                        <TillCard till={till} onOpened={() => void refreshTill()}
                          purpose={t("to take the walk-in's payment")} />
                        <p className="text-xs text-zinc-500">
                          {t("Or set the amount to 0: the stay goes on the bill and the guest pays at check-out.")}
                        </p>
                      </>
                    )}
                    <Button
                      className="w-full justify-center py-2.5 text-base"
                      disabled={walkInBlocked || tillClosed}
                      onClick={() => submitWalkIn()}
                    >
                      {busy
                        ? t("Saving…")
                        : payAmount > 0
                          ? t("Collect {amt} and continue to check-in", {
                              amt: `${cur()}${inr(payAmount)}`,
                            })
                          : t("Continue to check-in")}
                    </Button>
                    <Button
                      variant="outline"
                      className="w-full justify-center"
                      onClick={props.onClose}
                    >
                      {t("Cancel")}
                    </Button>
                  </>
                ) : (
                <>
                <Button
                  className="w-full justify-center py-2.5 text-base"
                  disabled={busy || !form.guest_name || !quote || badDate || pastCheckIn || badPhone || badSlot || outDraft !== null || blacklistBlocked || creditBlocked || extraNeedsReason}
                  onClick={() => submit()}
                >
                  {busy ? t("Booking…") : t("Confirm booking")}
                </Button>
                <div className="grid grid-cols-2 gap-2">
                  <Button
                    variant="outline"
                    className="justify-center"
                    onClick={props.onClose}
                  >
                    {t("Cancel")}
                  </Button>
                  <Button
                    variant="outline"
                    className="justify-center"
                    disabled={busy || !form.guest_name || badDate || pastCheckIn || badPhone || badSlot || outDraft !== null || blacklistBlocked || extraNeedsReason}
                    onClick={() => submit(true)}
                    title={t("Park this stay with no room; promote when inventory frees")}
                  >
                    {t("Waitlist")}
                  </Button>
                </div>
                </>
                )}
              </div>
            </aside>
          </div>
        )}
      </div>
      {guidedCheckIn && (
        <CheckInDialog
          reservation={guidedCheckIn}
          onClose={() => setGuidedCheckIn(null)}
          onDone={() => {
            setGuidedCheckIn(null)
            setWalkInCheckedIn(true)
            props.onBooked()
          }}
        />
      )}
    </div>
  )
}
