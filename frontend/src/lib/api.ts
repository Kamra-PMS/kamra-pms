// Thin client for Kamra's whitelisted API. Session-cookie auth via
// Frappe's /api/method/login; unauthenticated calls surface as 401/403
// and the shell shows the login screen.

// The served boot page injects the session's CSRF token as window.csrf_token
// (see kamra/www/kamra.py). Frappe enforces it on POSTs from a logged-in
// session; guests and the dev server (ignore_csrf) don't need it.
import { htmlToText } from "./utils"
import { t as translate } from "./i18n"
import type { NightPrice } from "./nightPrices"
import * as offline from "./offline"

function csrfToken(): string | undefined {
  const t = (window as unknown as { csrf_token?: string }).csrf_token
  return t && t !== "None" ? t : undefined
}

/** Fetch the session's current CSRF token into window.csrf_token. Signing in
 *  or out in another tab rotates it, and every POST from this tab is then
 *  refused with a 400 CSRFTokenError until the token is refreshed. Resolves
 *  false when there is no session any more. */
async function refreshCsrfToken(): Promise<boolean> {
  try {
    const res = await fetch("/api/method/kamra.api.csrf_token", { credentials: "include" })
    const token = res.ok ? ((await res.json()) as { message?: string | null }).message : null
    ;(window as unknown as { csrf_token?: string }).csrf_token = token ?? undefined
    return Boolean(token)
  } catch {
    return false
  }
}

const isCsrfError = (status: number, body: string) =>
  status === 400 && body.includes("CSRFTokenError")

// a sign-in or sign-out in one tab tells the others to take the new token
const sessionChannel = typeof BroadcastChannel !== "undefined"
  ? new BroadcastChannel("kamra-session") : null
sessionChannel?.addEventListener("message", () => { void refreshCsrfToken() })
function announceSessionChange() {
  void refreshCsrfToken()
  sessionChannel?.postMessage("changed")
}

/** Marks errors where the request never reached the server (offline, server
 * restarting). Callers keep the user's session and data intact for these. */
export function isNetworkError(err: unknown): boolean {
  return Boolean((err as { network?: boolean }).network)
}

async function doFetch(path: string, init?: RequestInit, retried = false): Promise<any> { // eslint-disable-line @typescript-eslint/no-explicit-any -- whatever the method returns
  const token = csrfToken()
  const request = () =>
    fetch(path, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(token ? { "X-Frappe-CSRF-Token": token } : {}),
        ...(init?.headers as Record<string, string> | undefined),
      },
      credentials: "include",
    })
  let res: Response
  try {
    // A failed fetch doesn't say whether the server got the request: the line
    // can drop after it saved. So only a read (GET) is sent again by itself.
    res = await request().catch(async (err) => {
      if (init?.method && init.method !== "GET") throw err
      await new Promise((r) => setTimeout(r, 800))
      return request()
    })
  } catch (err) {
    console.warn(`[kamra] network failure calling ${path}`, err)
    window.dispatchEvent(new Event("kamra:offline"))
    throw Object.assign(
      new Error("Can't reach Kamra right now. Check your connection - we'll reconnect automatically."),
      { network: true },
    )
  }
  window.dispatchEvent(new Event("kamra:online"))
  if (!res.ok) {
    const body = await res.text()
    // a stale CSRF token (a sign-in in another tab): take the current one
    // and send it again once; no session left means sign in again
    if (isCsrfError(res.status, body) && !retried) {
      if (await refreshCsrfToken()) return doFetch(path, init, true)
      window.dispatchEvent(new Event("kamra:auth-error"))
    }
    // A 401/403 on anything other than the auth endpoints means the session may
    // be gone. Signal the auth layer to re-check (and redirect to /login if so)
    // instead of leaving a dead screen. Login's own 401 (wrong password) is
    // excluded so it doesn't trigger a session re-check.
    if (
      (res.status === 401 || res.status === 403) &&
      !path.includes("/api/method/login") &&
      !path.includes("user.reset_password") &&
      !path.includes("user.update_password")
    ) {
      window.dispatchEvent(new Event("kamra:auth-error"))
    }
    throw httpError(res.status, body)
  }
  return res.json()
}

/** An HTTP failure whose message is already safe to show (see serverError);
 *  status and raw body ride along for callers that branch on them. */
function httpError(status: number, body: string): Error {
  const err = Object.assign(new Error(), { status, body })
  err.message = serverError(err)
  if (status >= 500) console.warn(`[kamra] server error ${status}`, body.slice(0, 2000))
  return err
}

/** Turn any API failure into one short sentence for a person. Messages from
 *  frappe.throw are written for users and pass through; tracebacks, Python
 *  exception names and raw status lines never do. */
export function serverError(e: unknown): string {
  const { status, body, network } = e as { status?: number; body?: string; network?: boolean }
  if (network) return translate((e as Error).message)
  let parsed: { exc_type?: string; exception?: string; _server_messages?: string } = {}
  try {
    parsed = body ? JSON.parse(body) : {}
  } catch {
    /* not JSON (proxy error page) */
  }
  if (status === 401 || parsed.exc_type === "SessionExpired")
    return translate("Your session ended. Please sign in again.")
  // 5xx is an unhandled crash (frappe.throw answers 4xx): the text is internals
  if (!status || status < 500) {
    try {
      const msgs = JSON.parse(parsed._server_messages ?? "[]")
      const text = msgs.length ? htmlToText(String(JSON.parse(msgs[0]).message)).trim() : ""
      if (text && !/Traceback|File ".*", line \d+/.test(text)) return translate(text)
    } catch {
      /* fall through */
    }
    // "frappe.exceptions.ValidationError: Room is occupied" -> "Room is occupied"
    const exc = String(parsed.exception ?? "").replace(/^[\w.]+(Error|Exception):\s*/, "").trim()
    if (exc && !/^[\w.]+$/.test(exc) && !exc.includes("Traceback")) return translate(exc)
  }
  if (status === 403)
    return translate("You don't have permission for that, or your session ended - sign in again if this persists.")
  if (status === 404) return translate("That record wasn't found - it may have been removed.")
  if (status === 429) return translate("Too many requests - give it a few seconds and try again.")
  if (status && status >= 500)
    return translate("Something went wrong on the server. Try again in a moment.")
  if (status) return translate("That didn't go through. Please try again.")
  console.warn("[kamra] unexpected error", e)
  return translate("Something unexpected went wrong. Try again - if it keeps happening, let your admin know.")
}

/** The password was right but two-step sign-in is on: no session yet.
 *  `firstTime` means the authenticator set-up link was just emailed. */
export type CodeStep = { tmpId: string; firstTime: boolean; mailFailed: boolean }

/** Signs in, or returns the code step when the site asks for one. */
export async function login(usr: string, pwd: string): Promise<CodeStep | null> {
  const res = await doFetch("/api/method/login", {
    method: "POST",
    body: JSON.stringify({ usr, pwd }),
  })
  if (res?.verification && res?.tmp_id) {
    return {
      tmpId: String(res.tmp_id),
      firstTime: res.verification.method !== "OTP App" || !res.verification.setup,
      mailFailed: res.verification.token_delivery === false,
    }
  }
  announceSessionChange()
  return null
}

/** Second step: the 6-digit code from the authenticator app. */
export async function loginWithCode(tmpId: string, otp: string) {
  await doFetch("/api/method/login", {
    method: "POST",
    body: JSON.stringify({ tmp_id: tmpId, otp }),
  })
  announceSessionChange()
}

/** A signed-out phone must stop ringing (kamra.push). Never blocks sign out. */
async function stopPhoneAlerts() {
  const reg = await navigator.serviceWorker?.getRegistration("/kamra")
  const sub = await reg?.pushManager?.getSubscription()
  if (!sub) return
  await call("kamra.push.unsubscribe", { endpoint: sub.endpoint }).catch(() => undefined)
  await sub.unsubscribe()
}

export async function logout() {
  await stopPhoneAlerts().catch(() => undefined)
  try {
    await doFetch("/api/method/logout", { method: "POST" })
  } finally {
    // even when the logout call fails, nothing of this user stays on a shared PC
    clearOfflineCache()
  }
  announceSessionChange()
}

/** Drop every offline copy and queued write (sign-out, or a session found gone). */
export function clearOfflineCache() {
  const store = offlineStore()
  if (store) offline.clearAll(store)
}

export type SignInOptions = {
  password_login: boolean
  providers: { name: string; label: string; icon: string }[]
  /** LDAP or email link: only Frappe's /login page has these. */
  other_ways: boolean
  /** Two-step sign-in sends a fresh code by email (not an authenticator app). */
  code_by_email?: boolean
}

let signIn: Promise<SignInOptions> | null = null

/** What the sign-in screen offers, asked once per page load. If the question
 *  fails, the password form is shown and it is asked again next time. */
export function signInOptions(): Promise<SignInOptions> {
  signIn ??= call<SignInOptions>("kamra.sso.options").catch(() => {
    signIn = null
    return { password_login: true, providers: [], other_ways: false }
  })
  return signIn
}

/** A full-page link: the provider takes the browser away and sends it back. */
export function ssoStartUrl(provider: string, returnTo: string): string {
  const q = new URLSearchParams({ provider, redirect_to: returnTo })
  return `/api/method/kamra.sso.start?${q}`
}

/** Ask Frappe to email a reset link. Same reply whether the account exists. */
export async function requestPasswordReset(user: string) {
  await doFetch("/api/method/frappe.core.doctype.user.user.reset_password", {
    method: "POST",
    body: JSON.stringify({ user }),
  })
}

/** Set a new password from a reset email key, or change it while signed in
 *  (pass the current password). Frappe signs the user in on success. */
export async function updatePassword(opts: {
  new_password: string
  key?: string
  old_password?: string
  logout_all_sessions?: boolean
}) {
  await doFetch("/api/method/frappe.core.doctype.user.user.update_password", {
    method: "POST",
    body: JSON.stringify({
      new_password: opts.new_password,
      key: opts.key || undefined,
      old_password: opts.old_password || undefined,
      logout_all_sessions: opts.logout_all_sessions ? 1 : 0,
    }),
  })
  announceSessionChange()
}

/** A raw POST (a multipart upload, or a stream read as it arrives) that
 *  refreshes a stale CSRF token once, like doFetch. A JSON body is sent as
 *  JSON; a FormData body lets the browser set the multipart boundary. */
export async function postRaw(url: string, body: FormData | object): Promise<Response> {
  const form = body instanceof FormData
  const send = () => {
    const token = csrfToken()
    return fetch(url, {
      method: "POST",
      headers: {
        ...(form ? {} : { "Content-Type": "application/json" }),
        ...(token ? { "X-Frappe-CSRF-Token": token } : {}),
      },
      body: form ? body : JSON.stringify(body),
      credentials: "include",
    })
  }
  const res = await send()
  if (res.status !== 400) return res
  const text = await res.clone().text()
  return isCsrfError(res.status, text) && await refreshCsrfToken() ? send() : res
}

/** Upload an image to Frappe's public files; resolves to its served URL.
 *  Pass doctype/docname/fieldname so Attach Image fields keep a real File
 *  link - otherwise the URL shows in the form but is easy to lose on save. */
export async function uploadFile(
  file: File,
  opts?: { doctype?: string; docname?: string; fieldname?: string },
): Promise<string> {
  const fd = new FormData()
  fd.append("file", file, file.name)
  fd.append("is_private", "0")
  if (opts?.doctype) fd.append("doctype", opts.doctype)
  if (opts?.docname) fd.append("docname", opts.docname)
  if (opts?.fieldname) fd.append("fieldname", opts.fieldname)
  const res = await postRaw("/api/method/upload_file", fd)
  if (!res.ok) throw httpError(res.status, await res.text())
  const out = (await res.json()) as { message?: { file_url?: string } }
  const url = out.message?.file_url
  if (!url) throw new Error("upload returned no file URL")
  return url
}

/** Upload a file to a custom Kamra endpoint (multipart), returning its result.
 *  Unlike uploadFile (Frappe's built-in upload_file, which authorises against
 *  the target doctype's own perms), this posts to a @require_roles endpoint that
 *  handles the File itself - the pattern the rest of Kamra uses. */
export async function uploadTo(
  method: string,
  file: File,
  fields: Record<string, string> = {},
): Promise<{ file_url: string; file_name: string }> {
  const fd = new FormData()
  fd.append("file", file, file.name)
  for (const [k, v] of Object.entries(fields)) fd.append(k, v)
  const res = await postRaw(`/api/method/${method}`, fd)
  if (!res.ok) throw httpError(res.status, await res.text())
  const out = (await res.json()) as {
    message?: { file_url?: string; file_name?: string }
  }
  if (!out.message?.file_url) throw new Error("upload returned no file URL")
  return out.message as { file_url: string; file_name: string }
}

export async function frappeFetch<T = unknown>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  return (await doFetch(path, init)) as T
}

/** A fresh idempotency key: one per money action, reused on its retries. */
export function newIdempotencyKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

/** Frappe's own (readable) cookie names the signed-in user: the offline
 *  copies are kept per user, so a shared desk PC never mixes them. */
function cookieUser(): string {
  const m = document.cookie.match(/(?:^|;\s*)user_id=([^;]*)/)
  return m ? decodeURIComponent(m[1]) : "Guest"
}

function offlineStore(): offline.Store | null {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

export async function call<T = unknown>(
  method: string,
  params: Record<string, unknown> = {},
): Promise<T> {
  try {
    const data = await frappeFetch<{ message: T }>(`/api/method/${method}`, {
      method: "POST",
      body: JSON.stringify(params),
    })
    const store = offlineStore()
    if (store) offline.saveRead(store, cookieUser(), method, params, data.message, Date.now())
    return data.message
  } catch (e) {
    // an outage (#228): the last copy of a read-only screen, or a safe
    // write kept to send when the server is back. Everything else fails.
    const store = offlineStore()
    if (!store || !isNetworkError(e)) throw e
    const kept = offline.loadRead<T>(store, cookieUser(), method, params)
    if (kept) {
      window.dispatchEvent(new CustomEvent("kamra:stale", { detail: kept.at }))
      return kept.data
    }
    if (offline.enqueue(store, cookieUser(), method, params, Date.now())) {
      window.dispatchEvent(new Event("kamra:queue"))
      return { ok: true, queued: true, ...params } as T
    }
    throw e
  }
}

// every successful call says "online", so replays would overlap: one at a
// time, or a queued change could be sent twice
let replaying: Promise<unknown> | null = null

/** Send the writes kept during an outage, one replay at a time. */
export function replayOffline() {
  const store = offlineStore()
  if (replaying || !store || !offline.queued(store).length) return replaying
  replaying = offline.replay(
    store,
    (method, params) => frappeFetch(`/api/method/${method}`, { method: "POST", body: JSON.stringify(params) }),
    isNetworkError,
    serverError,
  ).finally(() => {
    replaying = null
    window.dispatchEvent(new Event("kamra:queue"))
  })
  return replaying
}

/** Call an allow_guest endpoint as a guest, whoever is logged in.
 *  Public pages (booking, listings) must not ride the staff session: a CSRF
 *  token captured at page load goes stale the moment someone logs in or out
 *  in another tab, and Frappe then rejects every POST with a 400. Without
 *  the cookie there is no session, so no CSRF check and no auth redirect. */
export async function callGuest<T = unknown>(
  method: string,
  params: Record<string, unknown> = {},
): Promise<T> {
  const path = `/api/method/${method}`
  let res: Response
  try {
    // no auto-retry here: guest calls include book/pay, which must not repeat
    res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
      credentials: "omit",
    })
  } catch (err) {
    console.warn(`[kamra] network failure calling ${path}`, err)
    window.dispatchEvent(new Event("kamra:offline"))
    throw Object.assign(
      new Error("You seem to be offline. Check your connection and try again."),
      { network: true },
    )
  }
  window.dispatchEvent(new Event("kamra:online"))
  if (!res.ok) throw httpError(res.status, await res.text())
  return ((await res.json()) as { message: T }).message
}

export interface WhoAmI {
  user: string
  full_name: string
  roles: string[]
  /** {doctype: [permission types]} from Frappe's role permissions
   *  (Role Permission Manager). Missing on an older server. */
  can?: Record<string, string[]>
}

export const whoami = () => call<WhoAmI>("kamra.api.whoami")

/** Which parts of Kamra this property runs. Empty on the server means
 *  "all of them", so an existing property is untouched. */
export const enabledModules = () =>
  call<string[]>("kamra.api.enabled_modules", {
    property: getCurrentProperty(),
  })

/** Simple: a short menu for a small hotel. Advanced: the full menu. */
export type HotelMode = "Simple" | "Advanced"
export const hotelMode = () =>
  call<HotelMode>("kamra.api.hotel_mode", { property: getCurrentProperty() })

export interface ReservationRow {
  name: string
  guest_name: string
  room_type: string
  room: string | null
  status: string
  source: string
  check_in_date: string
  check_out_date: string
  nights: number
  adults: number
  children: number
  special_requests: string | null
  channel: string | null
  precheckin_status: "Not Started" | "Submitted" | "Verified" | null
  eta: string | null
  precheckin_token: string | null
  booked_by_name: string | null
  booked_by_phone: string | null
  booker_relation: string | null
  contact_preference: "Guest" | "Booker" | "Both" | null
  company: string | null
  paid_total: number
  balance_due: number
}

export interface RoomRow {
  name: string
  room_number: string
  room_type: string
  floor: string | null
  housekeeping_status: "Clean" | "Dirty" | "Inspected" | "Out of Order"
  occupancy_status: "Vacant" | "Occupied"
  // held out of service today (Room Blocks); null when sellable
  block?: { reason: string | null; to_date: string } | null
}

export interface Snapshot {
  date: string
  business_date?: string | null
  arrivals: ReservationRow[]
  departures: ReservationRow[]
  in_house: ReservationRow[]
  rooms: RoomRow[]
  minutes_saved_30d: number
}

export interface CalendarCell {
  date: string
  available: number
  rate: number
}

export interface CalendarRow {
  room_type: string
  room_type_name: string
  total_rooms: number
  cells: CalendarCell[]
}

export interface CalendarData {
  start: string
  days: number
  dates: string[]
  room_types: CalendarRow[]
}

export interface GuestCount {
  adults: number
  children: number
  infants: number
  beds: number
  /** guests the room price covers */
  included: number
  max_adults: number
  max_children: number
  max_total: number
  /** the extra bed starts ticked (Settings > Front Desk) */
  ticked?: 0 | 1
}

export interface BookingOptions {
  room_types: {
    name: string
    room_type_name: string
    base_price: number
    adults_capacity: number
    children_capacity: number
    max_extra_beds?: number
    max_total_occupants?: number
    /** guests the room price covers: above it the desk is offered an extra bed */
    base_occupancy?: number
  }[]
  meal_plans: {
    name: string
    code: string
    label: string
    price_per_adult: number
    is_default: 0 | 1
  }[]
  rate_plans: {
    name: string
    rate_plan_name: string
    code: string
    is_default?: 0 | 1
  }[]
  companies: {
    name: string
    company_name: string
    negotiated_rate_plan?: string | null
  }[]
  travel_agents: { name: string; agent_name: string; commission_pct: number }[]
  /** what "Booked via" offers (Settings > Booking sources), by type */
  direct_sources?: string[]
  ota_channels?: string[]
  /** each OTA's default commission % */
  ota_commission?: Record<string, number>
  /** may type a night's price (Revenue Manager / Hotel Admin) */
  can_set_rate?: boolean
  experiences: {
    name: string
    experience_name: string
    category: string | null
    price: number
    gst_rate: number
    /** what the guest pays for one, where extras carry the levy */
    levy_gross?: number
    exempt_gross?: number
  }[]
  property: {
    sell_message: string | null
    /** 0 when the hotel sells no day-use (hourly) stays */
    offer_day_use?: 0 | 1
    /** default length of a desk enquiry hold (Settings > Front Desk) */
    desk_hold_hours?: number
    /** the extra bed starts ticked (Settings > Front Desk) */
    extra_bed_ticked?: 0 | 1
    free_cancel_days: number
    cancellation_fee: "None" | "First Night" | "Full Stay"
    no_show_charge: "None" | "First Night" | "Full Stay"
    deposit_pct: number
    country: string
    pets_allowed: 0 | 1
    pet_charge: number
    pet_charge_basis: "Per stay" | "Per night"
    /** the property charges a room levy (city tax) the desk can waive per stay */
    has_levy: 0 | 1
    room_levy_label: string
    /** the property's standard times, HH:MM */
    checkin_time: string
    checkout_time: string
  }
}

export interface Quote {
  nights: number
  /** same-day stay: nights is 0 and one date is billed */
  day_use?: boolean
  /** extra_guest_rate: the part of `rate` that guests above the base occupancy pay */
  nightly: { date: string; rate: number; hand_set?: boolean; extra_guest_rate?: number }[]
  room_total: number
  meal_total: number
  /** the rate plan the price is on - picked, or the company's negotiated one */
  rate_plan?: string | null
  /** guests above the room's capacity, at the price agreed on the booking */
  over_capacity_total?: number
  pet_charge?: number
  /** the levy on the room, and on the extras where they carry it */
  room_levy?: number
  extras_levy?: number
  levy_on_extras?: boolean
  levy_label?: string
  discount: number
  /** long-stay discount already taken off room_total */
  long_stay?: { rule: string; min_nights: number; percent: number; amount: number } | null
  /** early-bird or last-minute discount already taken off room_total */
  booking_window?: {
    rule: string; kind: "Early bird" | "Last minute"; days: number
    discount_type: "Percent" | "Amount"; value: number; amount: number
  } | null
  /** advance the stay's dates ask for: a season's %, else the property's */
  advance?: { percent: number; season: string | null; amount: number }
  amount_before_tax: number
  tax_percent: number
  tax_amount: number
  amount_after_tax: number
  /** the desk books inside a cut-off or past the max advance with this warning */
  restriction_warning?: string | null
  /** closed holiday package covering these dates, even while overridden by a manager */
  holiday_package_rule?: {
    name: string
    package_name: string
    start_date: string
    end_date: string
    package_nights: number
    requires_override: boolean
  } | null
  /** what cancelling would cost, judged from today by the same rules as
   * cancellation_preview - free_until is never in the past */
  cancellation?: CancellationOutlook
}

export interface CancellationOutlook {
  free_now: boolean
  /** last free date; null while free_now means free up to arrival */
  free_until: string | null
  fee_basis: string
  /** "the first night", "50% of the stay" */
  fee_label: string
  non_refundable_season: string | null
}

export const DEMO_PROPERTY = "Kamra Demo Palace"

// Every Kamra site hosts exactly one Property. The public booking engine
// (/book) has no logged-in session to read a chosen property from, so it
// asks the site which one to show instead of assuming the demo property.
export const getDefaultProperty = () =>
  callGuest<string>("kamra.public_api.default_property")

// Active property - set by the header switcher, read at call time.
let currentProperty =
  localStorage.getItem("kamra_property") || DEMO_PROPERTY

export function getCurrentProperty() {
  return currentProperty
}

export function setCurrentProperty(p: string) {
  currentProperty = p
  localStorage.setItem("kamra_property", p)
}

export interface PropertyRow {
  name: string
  property_name: string
  city: string | null
}

export const myProperties = () =>
  call<PropertyRow[]>("kamra.api.my_properties")

/** The desk's shell takes one of the user's hotels as it loads. A screen
 *  outside it has to do the same, or a device that has only opened that screen
 *  keeps asking for the demo hotel. Keeps the hotel already held when the user
 *  may open it, else takes their first. */
export const pickOwnProperty = () =>
  myProperties().then((mine) => {
    if (mine.length && !mine.some((p) => p.name === getCurrentProperty()))
      setCurrentProperty(mine[0].name)
  })

export const getSnapshot = (date?: string) =>
  call<Snapshot>("kamra.api.front_desk_snapshot", {
    property: getCurrentProperty(),
    ...(date ? { date } : {}),
  })

export const getCalendar = (days = 14, startDate?: string) =>
  call<CalendarData>("kamra.api.availability_calendar", {
    property: getCurrentProperty(),
    days,
    start_date: startDate ?? null,
  })

export const getBookingOptions = () =>
  call<BookingOptions>("kamra.api.booking_options", {
    property: getCurrentProperty(),
  })

export interface QuoteParams {
  room_type: string
  check_in_date: string
  check_out_date: string
  adults: number
  children: number
  meal_plan?: string
  /** blank: the company's negotiated plan applies (server-side) */
  rate_plan?: string
  /** the Corporate Account the stay is for - prices on its negotiated plan */
  company?: string
  voucher_code?: string
  over_capacity_charge?: number
  pets?: number
  /** 1 = this stay pays no room levy (city tax) */
  levy_exempt?: number
  /** nights the desk priced by hand; the rest are priced by Kamra */
  night_prices?: NightPrice[]
  /** Revenue Manager / Hotel Admin only: agreed nightly rate overriding card/package */
  agreed_rate?: number
  /** Revenue Manager / Hotel Admin only: override a closed holiday package */
  override_package?: number | boolean
  /** a day-use slot (HH:MM): an Hourly or Block plan prices these hours */
  check_in_time?: string
  check_out_time?: string
}

export const getQuote = (params: QuoteParams) =>
  call<Quote>("kamra.api.get_quote", { property: getCurrentProperty(), ...params })

export interface GuestHit {
  name: string
  full_name: string
  phone: string | null
  email: string | null
  vip: 0 | 1
  blacklisted: 0 | 1
  blacklist_reason?: string | null
  stays: number
  last_stay: string | null
}

export const guestSearch = (q: string) =>
  call<GuestHit[]>("kamra.api.guest_search", { q })

/** Server-side blacklist check for the guest a booking would attach to:
 *  the picked profile, else the profile matching this phone. */
export interface GuestAlert {
  guest: string | null
  full_name?: string | null
  blacklisted: 0 | 1
  blacklist_reason: string | null
  can_override?: 0 | 1
}

export const guestAlert = (params: { guest?: string; phone?: string }) =>
  call<GuestAlert>("kamra.api.guest_alert", params)

export const setGuestBlacklist = (guest: string, blacklisted: boolean, reason: string) =>
  call<{ guest: string; blacklisted: 0 | 1; blacklist_reason: string | null }>(
    "kamra.api.set_guest_blacklist",
    { guest, blacklisted: blacklisted ? 1 : 0, reason },
  )

export const createBooking = (
  params: QuoteParams & {
    guest_name: string
    phone?: string
    guest?: string
    room?: string
    company?: string
    travel_agent?: string
    booking_type?: string
    booked_by_name?: string
    booked_by_phone?: string
    booker_relation?: string
    contact_preference?: string
    waitlist?: number
    over_capacity_reason?: string
    over_capacity_guests?: number
    over_capacity_charge?: number
    addons?: { experience: string; qty: number }[]
    guest_category?: string
    stay_details?: Record<string, unknown>
    instructions?: { department: string; instruction: string }[]
    /** HH:MM - a day-use slot, or the ETA / ETD of an overnight stay */
    check_in_time?: string
    check_out_time?: string
    blacklist_override_reason?: string
    /** Finance / Hotel Admin only: book past a company credit block (logged) */
    credit_override_reason?: string
    /** Revenue Manager / Hotel Admin only: reason logged when overriding a closed holiday package */
    package_override_reason?: string
    booked_via?: string
    ota_ref?: string
    ota_total?: number
    ota_commission_pct?: number
    marketing_consent?: number
    market_segment?: string
    /** "Held": an enquiry hold, released after hold_hours unless confirmed */
    status?: "Held"
    hold_hours?: number
  },
) =>
  call<{
    reservation: string
    room: string | null
    amount_after_tax: number
    status?: string
    credit_warning?: { company: string; reasons: string[]; overridden: boolean }
  }>("kamra.api.create_booking", { property: getCurrentProperty(), ...params })

/** Request to Book: confirm the stay and take a room (refused, with the
 * reason, when the dates sold out meanwhile). */
export const acceptBookingRequest = (reservation: string, room?: string) =>
  call<{ reservation: string; status: string; room: string | null; notified: string[] }>(
    "kamra.booking_requests.accept_booking_request",
    { reservation, ...(room ? { room } : {}) },
  )

/** Request to Book: decline with a reason (sent to the guest), no fee. */
export const declineBookingRequest = (reservation: string, reason: string) =>
  call<{ reservation: string; status: string; notified: string[]; note?: string }>(
    "kamra.booking_requests.decline_booking_request",
    { reservation, reason },
  )

/** Confirm a Held enquiry. Without `reprice`, a price that moved since the
 *  hold comes back as price_changed and nothing is confirmed yet. */
export const confirmHold = (reservation: string, reprice?: 0 | 1) =>
  call<{
    reservation: string
    status: string
    price_changed?: 1
    held_total?: number
    current_total?: number
  }>("kamra.api.confirm_pending_reservation", { reservation, reprice })

export const promoteWaitlist = (reservation: string) =>
  call<{ ok: boolean; reservation: string; room: string }>(
    "kamra.api.promote_waitlist",
    { reservation },
  )

export const changeWaitlistRoomType = (
  reservation: string, room_type: string, keep_rate: boolean,
) =>
  call<{ ok: boolean; room_type: string; amount_after_tax?: number }>(
    "kamra.api.change_waitlist_room_type",
    { reservation, room_type, keep_rate: keep_rate ? 1 : 0 },
  )

// --- Banquets: the function business, enquiry → event order → bill ---

export type FunctionStatus =
  | "Enquiry"
  | "Tentative"
  | "Confirmed"
  | "Completed"
  | "Cancelled"
  | "Lost"

export interface BanquetMenuCourse {
  name?: string
  course: string
  dishes: string | null
  choice_of: number
  is_live_counter: 0 | 1
}
export interface BanquetMenu {
  name: string
  menu_name: string
  menu_code: string | null
  meal_period: string
  food_type: string
  service_style: string
  cuisine: string | null
  rate_per_pax: number
  min_pax: number
  gst_rate: number
  tax_split?: string | null
  rates_include_tax?: 0 | 1
  inclusions: string | null
  exclusions: string | null
  courses: BanquetMenuCourse[]
}
export interface BanquetService {
  name: string
  item_name: string
  category: string
  uom: string
  rate: number
  gst_rate: number
  tax_split?: string | null
  rates_include_tax?: 0 | 1
  chargeable: 0 | 1
  is_alcohol: 0 | 1
  on_pack_list: 0 | 1
  description: string | null
  /** units owned; 0 = not tracked on the equipment calendar */
  stock_qty?: number
}
export interface BanquetVenue {
  name: string
  venue_name: string
  venue_code: string | null
  venue_type: string
  capacity: number
  min_capacity: number
  area_sqft: number
  base_price: number
  hourly_rate: number
  min_hours: number
  gst_rate: number
  rates_include_tax?: 0 | 1
  setup_styles: string | null
  amenities: string | null
}
export interface EquipmentCalendar {
  start: string
  end: string
  items: {
    item: string
    item_name: string
    category: string
    stock_qty: number
    days: {
      date: string
      confirmed: number
      tentative: number
      over: boolean
      functions: { function: string; customer_name: string; status: string; qty: number }[]
    }[]
  }[]
}
export interface BanquetPackage {
  name: string
  package_name: string
  description: string | null
  lines: Pick<FunctionItem, "item_name" | "item_type" | "uom" | "qty" | "rate" | "chargeable" | "rates_include_tax">[]
  /** chargeable per-guest lines added up, and the flat part */
  per_pax: number
  flat: number
  rates_include_tax: boolean
}

export interface BanquetTemplate {
  name: string
  template_name: string
  event_type: string | null
  venue: string | null
  setup: Record<string, string | number | null>
  tasks: number
  lines: number
}

export interface BanquetCatalogue {
  menus: BanquetMenu[]
  services: BanquetService[]
  venues: BanquetVenue[]
  packages: BanquetPackage[]
  templates: BanquetTemplate[]
}

export interface FunctionItem {
  name: string
  item_type: string
  item_name: string
  banquet_menu: string | null
  service_item: string | null
  description: string | null
  qty: number
  uom: string
  list_rate: number
  rate: number
  chargeable: 0 | 1
  is_alcohol: 0 | 1
  on_pack_list: 0 | 1
  rates_include_tax?: 0 | 1
  tax_exempt: 0 | 1
  amount: number
  net_amount: number
  gst_rate: number
  gst_amount: number
  total: number
  notes: string | null
}
export interface PaymentTerm {
  name: string
  milestone: string
  due_date: string | null
  percent: number
  amount: number
  status: "Pending" | "Overdue" | "Received" | "Waived"
  received_on: string | null
  reference: string | null
  payment_link_url?: string | null
  guest_reminded_on?: string | null
}
export interface OpenItem {
  name: string
  title: string
  detail: string | null
  owner_side: "Hotel" | "Client"
  due_date: string | null
  price_impact: number
  status: "Open" | "Agreed" | "Dropped"
}
export interface QuoteRevision {
  name: string
  version: number
  revised_on: string
  revised_by: string
  grand_total: number
  pax: number
  change_note: string | null
}
export interface BanquetReceipt {
  name: string
  receipt_date: string
  kind: string
  mode: string
  amount: number
  reference: string | null
}
export interface FunctionAlert {
  kind: string
  urgency: "high" | "normal"
  message: string
}
export interface FunctionSheet {
  name: string
  property: string
  venue: string
  event_type: string
  event_name: string | null
  status: FunctionStatus
  enquiry_date: string
  source: string
  sales_owner: string | null
  follow_up_date: string | null
  tentative_until: string | null
  lost_reason: string | null
  event_date: string
  end_date: string | null
  start_time: string | null
  end_time: string | null
  billable_hours: number
  session: string
  setup_style: string | null
  setup_notes: string | null
  setup_from: string | null
  teardown_by: string | null
  customer_name: string
  customer_phone: string | null
  customer_email: string | null
  customer_confirmed_on: string | null
  customer_confirm_channel: string | null
  customer_confirm_outcome: string | null
  customer_confirm_notes: string | null
  company: string | null
  travel_agent: string | null
  billing_name: string | null
  gstin: string | null
  billing_address: string | null
  place_of_supply: string | null
  attendees: number
  pax_guaranteed: number
  pax_actual: number
  billable_pax: number
  rate_basis: string
  green_room: string | null
  green_room_from: string | null
  green_room_to: string | null
  green_room_complimentary: 0 | 1
  green_room_block: string | null
  venue_rental_list: number
  venue_rental: number
  subtotal: number
  discount_amount: number
  service_charge_percent: number
  service_charge: number
  taxable_amount: number
  tax_amount: number
  grand_total: number
  non_chargeable_value: number
  advance_received: number
  balance_due: number
  food_cost: number
  service_cost: number
  total_cost: number
  input_tax_credit: number
  itc_eligible: 0 | 1
  net_cost: number
  gross_margin: number
  margin_percent: number
  customer: string | null
  refundable_deposit: number
  deposit_held: number
  deposit_refunded: number
  damage_amount: number
  damage_note: string | null
  closed_out_on: string | null
  closed_out_by: string | null
  quote_version: number
  quote_sent_on: string | null
  quote_emailed_on: string | null
  quote_valid_till: string | null
  beo_number: string | null
  beo_generated_on: string | null
  contract_signed_on: string | null
  contract_signed_by?: string | null
  contract_file?: string | null
  contract_recorded_by?: string | null
  tasting_status?: "" | "Requested" | "Scheduled" | "Done" | "Waived" | null
  tasting_on?: string | null
  tasting_pax?: number | null
  tasting_chef?: string | null
  tasting_notes?: string | null
  tasting_invited_on?: string | null
  wifi_ssid?: string | null
  wifi_password?: string | null
  speed_test_mbps?: number | null
  av_notes?: string | null
  staff_male?: number | null
  staff_female?: number | null
  bar_setup?: "" | "No" | "Yes" | null
  payment_terms_note: string | null
  requirements: string | null
  beo_notes: string | null
  internal_notes: string | null
  group_booking: string | null
  folio: string | null
  posted_to_folio: 0 | 1
  items: FunctionItem[]
  selections: {
    name: string
    banquet_menu: string
    course: string | null
    dish: string | null
    dish_name: string
    food_type: string | null
    kitchen: string | null
    supplement_per_pax: number
    cost_per_portion: number
    portion_per_pax: number
    note: string | null
  }[]
  payment_terms: PaymentTerm[]
  open_items: OpenItem[]
  revisions: QuoteRevision[]
  receipts: BanquetReceipt[]
  venue_detail: Partial<BanquetVenue>
  group_detail: {
    name: string
    group_name: string
    check_in_date?: string
    check_out_date?: string
    status?: string
  } | null
  scheduled_total: number
  open_item_impact: number
  next_actions: FunctionAlert[]
}

export interface BanquetCalendarCell {
  name: string
  venue: string
  event_type: string
  event_name: string | null
  status: FunctionStatus
  event_date: string
  end_date: string | null
  start_time: string
  end_time: string
  customer_name: string
  company: string | null
  pax: number
  grand_total: number
  advance_received: number
  balance_due: number
  setup_style: string | null
  day_index: number
  day_span: number
}
export interface BanquetCalendarData {
  start: string
  days: number
  dates: string[]
  venues: (BanquetVenue & {
    bookings: BanquetCalendarCell[]
    by_date: Record<string, BanquetCalendarCell[]>
  })[]
}

export interface AvailabilityVenue extends BanquetVenue {
  available: boolean
  fits: boolean
  under_minimum: boolean
  conflicts: {
    name: string
    customer_name: string
    event_date: string
    start_time: string | null
    end_time: string | null
    status: string
    kind: "confirmed" | "tentative"
  }[]
}

export interface PipelineBucket {
  key: string
  count: number
  value: number
  pax: number
}
export interface PipelineMonth {
  month: string
  count: number
  pax: number
  confirmed_value: number
  pipeline_value: number
  lost_value: number
  received: number
  outstanding: number
  statuses: Record<string, { count: number; value: number; pax: number }>
}
export interface BanquetPipeline {
  from: string
  to: string
  months: PipelineMonth[]
  by_status: PipelineBucket[]
  by_event_type: PipelineBucket[]
  by_venue: PipelineBucket[]
  by_source: PipelineBucket[]
  totals: {
    functions: number
    confirmed_value: number
    pipeline_value: number
    outstanding: number
    conversion_rate: number | null
    /** each stage at its odds: Enquiry 20%, Tentative 50%, Confirmed 100% */
    weighted_value?: number
  }
  lost_reasons: { reason: string; count: number }[]
}

export interface ReminderRow {
  function: string
  customer_name: string
  venue: string
  event_date: string
  status: FunctionStatus
  grand_total: number
  balance_due: number
  sales_owner: string | null
  alerts: FunctionAlert[]
}

export type DocumentKind = "quote" | "contract" | "beo" | "pack_list" | "invoice"
export interface BanquetDocument {
  header: {
    kind: DocumentKind
    title: string
    number: string
    is_final: boolean
    function: string
    reference: string
    issued_on: string | null
    version: number
    printed_on: string
    valid_till: string | null
    beo_number: string | null
    amount_in_words: string
    service_code_label: string
    footer: string | null
    invoice_footer?: string | null
    place_of_supply: string | null
    tax_label: string
    tax_id_label: string
  }
  property: Record<string, string | null>
  customer: Record<string, string | null>
  event: Record<string, string | number | boolean | null>
  totals: {
    subtotal: number
    discount: number
    service_charge: number
    service_charge_percent: number
    taxable: number
    tax: number
    grand_total: number
    complimentary_value: number
    received: number
    balance_due: number
    tax_summary: { gst_rate: number; taxable: number; tax: number }[]
  }
  lines: (FunctionItem & { service_code: string | null })[]
  complimentary: (FunctionItem & { service_code: string | null })[]
  tax_breakup?: {
    rate: number
    taxable: number
    total_tax: number
    parts: { label: string; rate: number; amount: number }[]
  }[]
  terms: Omit<PaymentTerm, "name" | "received_on">[]
  terms_note: string | null
  open_items: Omit<OpenItem, "name">[]
  requirements: string | null
  menus?: {
    menu_name: string
    menu_code: string | null
    meal_period: string
    food_type: string
    service_style: string
    cuisine: string | null
    pax: number
    chargeable: boolean
    inclusions: string | null
    exclusions: string | null
    courses: BanquetMenuCourse[]
  }[]
  notes?: string | null
  pack?: {
    deliver_by: string
    collect_after: string | null
    venue: string
    total_items: number
    groups: {
      group: string
      items: {
        item_name: string
        qty: number
        uom: string
        chargeable: boolean
        notes: string | null
        description: string | null
      }[]
    }[]
  }
  signatures?: { for: string; role: string }[]
  signed_on?: string | null
  receipts?: { date: string; kind: string; mode: string; amount: number; reference: string | null }[]
}


export interface MonthCell {
  name: string
  venue: string
  session: string
  status: FunctionStatus
  event_date: string
  end_date: string | null
  customer_name: string
  event_type: string
  event_name: string | null
  grand_total: number
  balance_due: number
  pax: number
  spans_day: boolean
}
export interface MonthAvailability {
  month: string
  start: string
  end: string
  dates: string[]
  utilisation: number
  venues: BanquetVenue[]
  rows: {
    venue: string
    venue_name: string
    venue_type: string
    capacity: number
    base_price: number
    session: string
    sold_days: number
    by_date: Record<string, MonthCell[]>
  }[]
}

export interface RegisterRow {
  name: string
  event_date: string
  end_date: string | null
  session: string
  status: FunctionStatus
  customer_name: string
  company: string | null
  customer_phone: string | null
  venue: string
  event_type: string
  event_name: string | null
  pax: number
  rate_per_pax: number
  subtotal: number
  discount_amount: number
  service_charge: number
  tax_amount: number
  grand_total: number
  advance_received: number
  balance_due: number
  food_cost: number
  service_cost: number
  total_cost: number
  input_tax_credit: number
  itc_eligible: 0 | 1
  net_cost: number
  gross_margin: number
  margin_percent: number
  customer: string | null
  refundable_deposit: number
  deposit_held: number
  deposit_refunded: number
  damage_amount: number
  damage_note: string | null
  closed_out_on: string | null
  closed_out_by: string | null
  quote_version: number
  source: string | null
  lost_reason: string | null
  /** receipts register only */
  parent?: string
  receipt_date?: string
  kind?: string
  mode?: string
  amount?: number
  signed_amount?: number
  reference?: string | null
}
export interface RegisterRollup {
  key: string
  count: number
  pax: number
  value: number
  received: number
}
export interface BanquetRegister {
  register: string
  title: string
  from: string
  to: string
  rows: RegisterRow[]
  totals: {
    count: number
    pax?: number
    value: number
    received?: number
    outstanding?: number
  }
  by_mode?: { mode: string; amount: number }[]
  by_venue?: RegisterRollup[]
  by_event_type?: RegisterRollup[]
  by_session?: RegisterRollup[]
  by_source?: RegisterRollup[]
}

export interface ReceiptDocument {
  header: {
    title: string
    reference: string
    receipt_no: string
    date: string
    printed_on: string
    amount_in_words: string
  }
  property: Record<string, string | null>
  customer: Record<string, string | null>
  event: Record<string, string | number | null>
  receipt: {
    kind: string
    mode: string
    amount: number
    reference: string | null
    received_by: string | null
  }
  running: {
    grand_total: number
    received: number
    deposit_held: number
    balance_due: number
  }
}

export interface MenuCard {
  header: { title: string; reference: string; printed_on: string }
  property: Record<string, string | null>
  event: Record<string, string | number | null>
  menus: NonNullable<BanquetDocument["menus"]>
  extras: {
    item_name: string
    description: string | null
    qty: number
    uom: string
    chargeable: boolean
  }[]
  notes: string | null
  signatures: { for: string; role: string }[]
}


export interface RecipeRow {
  name?: string
  ingredient: string
  qty: number
  note: string | null
}
export interface BanquetDish {
  name: string
  dish_name: string
  course_type: string
  food_type: string
  kitchen: string
  portion_per_pax: number
  cost_per_portion: number
  allergens: string | null
  description: string | null
  recipe: RecipeRow[]
}
export interface DishOption {
  dish: string
  dish_name: string
  food_type: string | null
  kitchen: string | null
  allergens: string | null
  cost_per_portion: number
  portion_per_pax: number
  supplement_per_pax: number
  is_default: boolean
  chosen: boolean
}
export interface MenuChoices {
  menu: string
  menu_name: string
  meal_period: string
  courses: {
    course: string
    choice_of: number
    is_live_counter: boolean
    free_text: string | null
    options: DishOption[]
    chosen_count: number
  }[]
}
export interface MenuCost {
  menu: string
  menu_name: string
  rate_per_pax: number
  cost_per_pax: number
  margin_per_pax: number
  margin_percent: number
  courses: { course: string; dishes: number; cost_per_pax: number; costed: boolean }[]
  uncosted_courses: string[]
}
export interface KitchenIndent {
  function: string
  customer_name: string
  event_date: string
  session: string
  venue: string
  pax: number
  total_cost: number
  shortfall_lines: number
  uncosted: string[]
  ingredients: {
    ingredient: string
    ingredient_name: string
    category: string | null
    uom: string
    required: number
    /** What this function has already had off the shelf, and what is left. */
    issued: number
    to_issue: number
    on_hand: number
    short_by: number
    cost: number
    for_dishes: string[]
  }[]
  by_kitchen: {
    kitchen: string
    dishes: {
      dish: string
      course: string
      food_type: string | null
      portions: number
      note: string | null
    }[]
  }[]
}
export interface FunctionEconomics {
  function: string
  pax: number
  revenue: {
    subtotal: number
    discount: number
    service_charge: number
    taxable: number
    tax: number
    grand_total: number
    complimentary: number
    supplementary: number
  }
  cost: {
    food: number
    service: number
    total: number
    input_tax: number
    itc_eligible: boolean
    net: number
  }
  margin: { gross: number; percent: number; per_pax: number }
  lines: {
    row: string
    item_name: string
    item_type: string
    uom: string
    quoted_qty: number
    actual_qty: number | null
    variance: number
    rate: number
    amount: number
    net_amount: number
    cost_rate: number
    cost_amount: number
    input_tax: number
    margin: number
    chargeable: boolean
    is_supplementary: boolean
  }[]
  uncosted_lines: string[]
}
export interface CustomerProfile {
  found: boolean
  guest?: {
    name: string
    full_name: string
    phone: string | null
    email: string | null
    vip: 0 | 1
    guest_notes: string | null
    guest_category: string | null
    city: string | null
    blacklisted: 0 | 1
    blacklist_reason: string | null
  }
  functions?: {
    name: string
    event_date: string
    event_type: string
    event_name: string | null
    venue: string
    session: string
    status: FunctionStatus
    grand_total: number
    balance_due: number
    company: string | null
  }[]
  stats?: {
    functions: number
    won: number
    lifetime_value: number
    average_value: number
    average_pax: number
    outstanding: number
    usual_venue: string | null
    usual_event: string | null
    room_stays: number
    last_event: string | null
  }
}

export interface LinkableGroup {
  name: string
  group_name: string
  company: string | null
  check_in_date: string
  check_out_date: string
  status: string
  /** already tied to another function */
  taken: boolean
}

const banquetCall = <T,>(method: string, params: Record<string, unknown> = {}) =>
  call<T>(`kamra.banquet.${method}`, {
    property: getCurrentProperty(),
    ...params,
  })

export const banquet = {
  catalogue: () => banquetCall<BanquetCatalogue>("banquet_catalogue"),
  saveMenu: (params: Record<string, unknown>) =>
    banquetCall<{ ok: boolean; name: string }>("save_banquet_menu", params),
  deleteMenu: (name: string) =>
    call<{ ok: boolean }>("kamra.banquet.delete_banquet_menu", { name }),
  saveService: (params: Record<string, unknown>) =>
    banquetCall<{ ok: boolean; name: string }>("save_service_item", params),
  deleteService: (name: string) =>
    call<{ ok: boolean }>("kamra.banquet.delete_service_item", { name }),

  createEnquiry: (params: Record<string, unknown>) =>
    banquetCall<{ ok: boolean; function: string; grand_total: number }>(
      "create_enquiry",
      params,
    ),
  sheet: (fn: string) =>
    call<FunctionSheet>("kamra.banquet.function_sheet", { function: fn }),
  update: (fn: string, fields: Record<string, unknown>) =>
    call<{ ok: boolean; grand_total: number; balance_due: number }>(
      "kamra.banquet.update_function",
      { function: fn, fields },
    ),
  setStatus: (fn: string, status: FunctionStatus, reason?: string) =>
    call<{ ok: boolean; status: FunctionStatus; from: string }>(
      "kamra.banquet.set_status",
      { function: fn, status, reason: reason ?? null },
    ),
  /** Completed -> Confirmed, with a reason (Revenue Manager / Finance /
   *  Hotel Admin only; logged). */
  reopen: (fn: string, reason: string) =>
    call<{ ok: boolean; status: FunctionStatus }>(
      "kamra.banquet.reopen_function",
      { function: fn, reason },
    ),
  linkableGroups: (fn: string) =>
    call<LinkableGroup[]>("kamra.banquet.linkable_groups", { function: fn }),
  linkGroup: (fn: string, group: string | null) =>
    call<{ ok: boolean; group_booking: string | null }>(
      "kamra.banquet.link_group",
      { function: fn, group_booking: group },
    ),

  addMenu: (fn: string, menu: string, opts: Record<string, unknown> = {}) =>
    call("kamra.banquet.add_menu", { function: fn, menu, ...opts }),
  addService: (fn: string, service: string, opts: Record<string, unknown> = {}) =>
    call("kamra.banquet.add_service", {
      function: fn,
      service_item: service,
      ...opts,
    }),
  saveItems: (fn: string, items: Partial<FunctionItem>[]) =>
    call("kamra.banquet.save_items", { function: fn, items }),
  removeItem: (fn: string, row: string) =>
    call("kamra.banquet.remove_item", { function: fn, row }),
  applyPackage: (fn: string, pkg: string) =>
    call("kamra.banquet.apply_package", { function: fn, package: pkg }),
  savePackage: (fn: string, packageName: string) =>
    call<{ ok: boolean; name: string; replaced: boolean }>(
      "kamra.banquet.save_package", { function: fn, package_name: packageName }),
  deletePackage: (name: string) =>
    call<{ ok: boolean }>("kamra.banquet.delete_package", { name }),
  saveTemplate: (fn: string, templateName: string) =>
    call<{ ok: boolean; name: string; replaced: boolean }>(
      "kamra.banquet.save_event_template", { function: fn, template_name: templateName }),
  deleteTemplate: (name: string) =>
    call<{ ok: boolean }>("kamra.banquet.delete_event_template", { name }),
  /** Mark the contract signed (or `signed: 0` to take it off); a file goes
   *  up with it as the scan of the signed copy. */
  recordContract: (
    fn: string,
    params: { signed?: number; signed_on?: string | null; signed_by?: string | null },
    file?: File | null,
  ) => {
    const fields: Record<string, string> = Object.fromEntries(
      Object.entries({ function: fn, ...params })
        .filter(([, v]) => v != null && v !== "")
        .map(([k, v]) => [k, String(v)]),
    )
    return file
      ? uploadTo("kamra.banquet.record_contract", file, fields)
      : call("kamra.banquet.record_contract", fields)
  },

  negotiate: (fn: string, params: Record<string, unknown>) =>
    call<{
      ok: boolean
      was: number
      now: number
      moved_by: number
      changes: string[]
    }>("kamra.banquet.negotiate", { function: fn, ...params }),
  saveOpenItems: (fn: string, rows: Partial<OpenItem>[]) =>
    call("kamra.banquet.save_open_items", { function: fn, rows }),
  setPaymentTerms: (fn: string, terms: Partial<PaymentTerm>[], note?: string) =>
    call("kamra.banquet.set_payment_terms", {
      function: fn,
      terms,
      note: note ?? null,
    }),
  defaultPaymentTerms: (fn: string) =>
    call("kamra.banquet.default_payment_terms", { function: fn }),
  recordReceipt: (fn: string, params: Record<string, unknown>) =>
    call<{ ok: boolean; received: number; balance_due: number }>(
      "kamra.banquet.record_receipt",
      { function: fn, ...params },
    ),
  assignGreenRoom: (fn: string, params: Record<string, unknown>) =>
    call("kamra.banquet.assign_green_room", { function: fn, ...params }),

  availability: (params: Record<string, unknown>) =>
    banquetCall<{ venues: AvailabilityVenue[] }>("venue_availability", params),
  calendar: (startDate?: string, days = 31) =>
    banquetCall<BanquetCalendarData>("banquet_calendar", {
      start_date: startDate ?? null,
      days,
    }),
  pipeline: (params: Record<string, unknown> = {}) =>
    banquetCall<BanquetPipeline>("banquet_pipeline", params),
  reminders: (days = 30) =>
    banquetCall<{ count: number; functions: ReminderRow[] }>(
      "banquet_reminders",
      { days },
    ),

  // the buy side: dishes, recipes, what a plate costs
  dishes: (courseType?: string) =>
    banquetCall<BanquetDish[]>("dish_library", {
      course_type: courseType ?? null,
    }),
  saveDish: (params: Record<string, unknown>) =>
    banquetCall<{ ok: boolean; name: string; cost_per_portion: number }>(
      "save_dish",
      params,
    ),
  deleteDish: (name: string) =>
    call<{ ok: boolean }>("kamra.banquet.delete_dish", { name }),
  recostDishes: () =>
    banquetCall<{ ok: boolean; recosted: number }>("recost_dishes"),
  menuCost: (menu: string, pax?: number) =>
    call<MenuCost>("kamra.banquet.menu_cost", { menu, pax: pax ?? 0 }),

  // what the customer chose
  menuChoices: (fn: string, menu: string) =>
    call<MenuChoices>("kamra.banquet.menu_choices", { function: fn, menu }),
  composeMenu: (fn: string, menu: string, picks: Record<string, unknown>[]) =>
    call<{
      ok: boolean
      chosen: number
      cost_per_pax: number
      supplement_per_pax: number
      grand_total: number
      margin_percent: number
    }>("kamra.banquet.compose_menu", { function: fn, menu, picks }),

  // the kitchen, and the night itself
  /** `outlet` counts on hand and short on that outlet's shelf only. */
  indent: (fn: string, outlet?: string) =>
    call<KitchenIndent>("kamra.banquet.kitchen_indent", { function: fn, ...(outlet ? { outlet } : {}) }),
  issueIndent: (fn: string, outlet: string) =>
    call<{ ok: boolean; issued: number }>("kamra.banquet.issue_indent", {
      function: fn,
      outlet,
    }),
  recordConsumption: (
    fn: string,
    rows: Record<string, number>,
    paxActual?: number,
  ) =>
    call<{ ok: boolean; grand_total: number; changes: string[] }>(
      "kamra.banquet.record_consumption",
      { function: fn, rows, pax_actual: paxActual ?? null },
    ),
  addSupplementary: (fn: string, params: Record<string, unknown>) =>
    call<{ ok: boolean; grand_total: number; supplementary_total: number }>(
      "kamra.banquet.add_supplementary",
      { function: fn, ...params },
    ),
  economics: (fn: string) =>
    call<FunctionEconomics>("kamra.banquet.function_economics", {
      function: fn,
    }),

  // the customer as a person, not a string
  linkCustomer: (fn: string, guest?: string) =>
    call<{ ok: boolean; customer: string; customer_name: string }>(
      "kamra.banquet.link_customer",
      { function: fn, guest: guest ?? null },
    ),
  customerProfile: (params: { guest?: string; phone?: string }) =>
    banquetCall<CustomerProfile>("customer_profile", {
      guest: params.guest ?? null,
      phone: params.phone ?? null,
    }),

  closeOut: (fn: string, params: Record<string, unknown>) =>
    call<{
      ok: boolean
      status: FunctionStatus
      damage: number
      refunded: number
      deposit_held: number
      balance_due: number
    }>("kamra.banquet.close_out", { function: fn, ...params }),
  receiptDocument: (fn: string, receipt: string) =>
    call<ReceiptDocument>("kamra.banquet.receipt_document", {
      function: fn,
      receipt,
    }),
  menuCard: (fn: string) =>
    call<MenuCard>("kamra.banquet.menu_card", { function: fn }),
  monthAvailability: (month?: string) =>
    banquetCall<MonthAvailability>("month_availability", {
      month: month ?? null,
    }),
  register: (register: string, fromDate?: string, toDate?: string) =>
    banquetCall<BanquetRegister>("banquet_register", {
      register,
      from_date: fromDate ?? null,
      to_date: toDate ?? null,
    }),

  document: (fn: string, kind: DocumentKind) =>
    call<BanquetDocument>("kamra.banquet.banquet_document", {
      function: fn,
      kind,
    }),
  generateQuote: (fn: string, validDays = 15, note?: string) =>
    call<BanquetDocument>("kamra.banquet.generate_quote", {
      function: fn,
      valid_days: validDays,
      note: note ?? null,
    }),
  sendQuotation: (fn: string, channels: string[] = ["email"]) =>
    call<{
      ok: boolean
      sent: string[]
      quote_emailed_on: string
      quote_version: number
    }>("kamra.banquet_ops.send_quotation", {
      function: fn,
      channels,
    }),
  recordGuestResponse: (
    fn: string,
    outcome: "Confirmed" | "Changes Requested" | "Declined",
    opts?: { channel?: string; notes?: string; confirmStatus?: boolean },
  ) =>
    call<{
      ok: boolean
      customer_confirmed_on: string
      customer_confirm_outcome: string
      customer_confirm_channel: string
      status: { ok: boolean; status: string } | null
    }>("kamra.banquet_ops.record_guest_response", {
      function: fn,
      outcome,
      channel: opts?.channel ?? "Phone",
      notes: opts?.notes ?? null,
      confirm_status: opts?.confirmStatus ? 1 : 0,
    }),
  functionTasks: (fn: string) =>
    call<{
      function: string
      open: number
      done: number
      total: number
      departments: {
        department: string
        tasks: {
          name: string
          department: string
          title: string
          due_date: string | null
          status: string
          completed_on: string | null
          completed_by: string | null
        }[]
      }[]
    }>("kamra.banquet_ops.function_tasks", { function: fn }),
  scheduleTasting: (fn: string, tastingOn: string, opts?: { pax?: number; chef?: string; notes?: string }) =>
    call<{ ok: boolean; tasting_status: string; tasting_on: string; emailed: boolean }>(
      "kamra.banquet_ops.schedule_tasting",
      { function: fn, tasting_on: tastingOn, pax: opts?.pax ?? null, chef: opts?.chef ?? null, notes: opts?.notes ?? null },
    ),
  recordTasting: (fn: string, outcome: "Done" | "Waived", notes?: string) =>
    call<{ ok: boolean; tasting_status: string }>("kamra.banquet_ops.record_tasting", {
      function: fn, outcome, notes: notes ?? null,
    }),
  sendPaymentLink: (fn: string, term: string, channels: string[] = ["email"]) =>
    call<{ url: string; amount: number; currency: string; sent: string[]; test_mode: boolean }>(
      "kamra.banquet_ops.send_payment_link", { function: fn, term, channels },
    ),
  equipmentCalendar: (startDate?: string, days = 30) =>
    call<EquipmentCalendar>("kamra.banquet_ops.equipment_calendar", {
      property: getCurrentProperty(), start_date: startDate ?? null, days,
    }),
  completeFunctionTask: (task: string, done = true) =>
    call<{ ok: boolean; name: string; status: string }>(
      "kamra.banquet_ops.complete_function_task",
      { task, done: done ? 1 : 0 },
    ),
  generateBeo: (fn: string) =>
    call<BanquetDocument>("kamra.banquet.generate_beo", { function: fn }),
  generateInvoice: (fn: string) =>
    call<BanquetDocument>("kamra.banquet.generate_invoice", { function: fn }),
  postToFolio: (fn: string, folio?: string) =>
    call<{
      ok: boolean
      folio: string
      posted: { item_name: string; amount: number }[]
      payments: { mode: string; amount: number; reference: string }[]
      settle_separately: { item_name: string; amount: number }[]
      note: string | null
    }>("kamra.banquet.post_to_folio", { function: fn, folio: folio ?? null }),
}

// --- Assistant conversations (full-page module) ---
export interface ChatMsg {
  role: "user" | "assistant"
  content: string
  /** pending: proposed, runs only when the user presses Confirm */
  actions?: { tool: string; ok: boolean; pending?: boolean }[]
  /** Stays and quotes the turn touched (kamra.assistant._turn_cards). */
  cards?: import("../components/AgentCards").AgentCard[]
  /** Tap answers under a guided question (components/AgentGuide). */
  choices?: import("../components/AgentGuide").Choice[]
}
export interface ConversationSummary {
  name: string
  title: string
  modified: string
}
export const listConversations = () =>
  call<ConversationSummary[]>("kamra.assistant.list_conversations", {
    property: getCurrentProperty(),
  })
export const getConversation = (name: string) =>
  call<{ name: string; title: string; messages: ChatMsg[] }>(
    "kamra.assistant.get_conversation",
    { name },
  )
export const createConversation = (title?: string) =>
  call<{ name: string; title: string }>("kamra.assistant.create_conversation", {
    property: getCurrentProperty(),
    title: title ?? "New chat",
  })
export const saveConversation = (
  name: string,
  messages: ChatMsg[],
  title?: string,
) =>
  call<{ ok: boolean }>("kamra.assistant.save_conversation", {
    name,
    messages,
    title: title ?? null,
  })
export const deleteConversation = (name: string) =>
  call<{ ok: boolean }>("kamra.assistant.delete_conversation", { name })

export const checkIn = (reservation: string) =>
  call("kamra.api.check_in", { reservation })

export const checkOut = (reservation: string) =>
  call("kamra.api.check_out", { reservation })

export const setHousekeepingStatus = (room: string, status: string) =>
  call("kamra.api.set_housekeeping_status", { room, status })

export interface ReservationDetail {
  name: string
  /** set when the stay is one room of a group booking */
  group: { name: string; group_name: string; rooms: number; to_check_in: number } | null
  status: string
  /** how many sleep in the room, and its limits (kamra.extra_bed.state) */
  guest_count?: GuestCount
  /** Held / Pending Payment: seconds until the hold is released */
  hold_seconds_left: number | null
  source: string | null
  /** how a direct booking reached the hotel, e.g. WhatsApp */
  direct_source?: string | null
  channel: string | null
  ota_ref?: string | null
  /** the channel manager can carry a first message to this guest */
  can_message?: boolean
  booking_type: string | null
  property: string
  check_in_date: string
  check_out_date: string
  nights: number
  is_day_use?: number
  /** "HH:MM", or null when none was set */
  planned_check_in_time?: string | null
  planned_check_out_time?: string | null
  adults: number
  children: number
  room: string | null
  room_type: string | null
  room_type_name: string | null
  meal_plan: string | null
  /** The meal plan's label - meal_plan is its internal ID. */
  meal_plan_name?: string | null
  rate_plan: string | null
  special_requests: string | null
  eta: string | null
  /** Flagged late: the night audit holds it as Due In, not a no-show. */
  late_arrival?: number
  /** Everyone on the register and when each arrived / left */
  occupants?: {
    full_name: string; arrived_at: string | null; left_at: string | null
    age?: number | null; gender?: string | null; nationality?: string | null
    date_of_birth?: string | null; country?: string | null; signed?: boolean
  }[]
  /** Set when an early check-out shortened the stay */
  booked_check_out_date?: string | null
  early_departure_reason?: string | null
  /** Room rate confirmed per night at booking - what the folio bills. */
  night_rates?: { date: string; rate: number; demand_premium_pct: number }[]
  precheckin_status: string | null
  precheckin_token: string | null
  amount_after_tax: number
  advance_paid: number
  company: string | null
  travel_agent: string | null
  room_number: string | null
  folio_name: string | null
  money: {
    total: number
    paid: number
    due: number
    has_folio: boolean
    // "folio" once the stay has started or ended with a folio; "none" when
    // a no-show / cancellation never opened one (nothing owed)
    source?: "folio" | "booking" | "none"
    /** No-show / cancelled with no folio: the advance to hand back. */
    refund_due?: number
  }
  /** Deposit before arrival (#114): expected by policy, received, still due. */
  deposit: import("../components/DepositPanel").DepositState
  /** the refundable security (damage) deposit; null if it could not be read */
  security_deposit: import("../components/SecurityDepositPanel").SecurityDepositState | null
  guest: {
    name: string
    full_name: string
    phone: string | null
    email: string | null
    vip: 0 | 1
    blacklisted: 0 | 1
    stays: number
    last_stay: string | null
  } | null
  booker: {
    name: string
    phone: string | null
    relation: string | null
    contact_preference: string | null
  } | null
  cancellation: {
    reason: string | null
    note: string | null
    number: string | null
    fee: number
    cancelled_on: string | null
  } | null
  id_document: string | null
  id_document_source: string | null
  id_document_on: string | null
  id_document_discarded: 0 | 1
  /** the guest's profile shows this same picture */
  id_on_profile: boolean
  precheckin_verified_by: string | null
  precheckin_verified_on: string | null
  /** typed at self check-in on a stay booked on a matched profile (kept off the profile) */
  precheckin_details: {
    id_type?: string; id_number?: string; nationality?: string | null
    address_line?: string | null; city?: string | null
    gender?: string | null; date_of_birth?: string | null
    postcode?: string | null; country?: string | null
  } | null
  actions: {
    can_check_in: boolean
    can_check_out: boolean
    can_cancel: boolean
    can_no_show?: boolean
    can_amend: boolean
    can_reinstate: boolean
    /** same-day check-in with nothing on the bill (api.reverse_check_in) */
    can_reverse_check_in?: boolean
  }
  /** Things the desk should see but which must never gate an arrival. Kept
   *  apart from `actions` on purpose: a missing ID is a warning, not a
   *  capability, and conflating the two is how check-in quietly gets blocked. */
  warnings: {
    id_document_missing: boolean
    id_unverified: boolean
  }
  /** Soft-required check-in steps still open (finish after the guest is in). */
  checkin_backfill: { step: string; title: string; tip: string }[]
}

export const reservationDetail = (name: string) =>
  call<ReservationDetail>("kamra.api.reservation_detail", { reservation: name })

/** The ID scan as a data URL. Served through a role-gated endpoint rather than
 *  its /private/files/ URL: Frappe would authorise that via the Reservation's
 *  doctype perms, which this site's Custom DocPerm rows deny to Front Desk. */
export const idDocumentImage = (reservation: string) =>
  call<{ data: string; captured_on: string }>("kamra.api.id_document_image", { reservation })

/** What saving an ID picture answers: should the desk be asked whether it is
 *  the guest's own, and does the profile hold another one now? */
export type IdUploadResult = { ask_own_id?: boolean; replaces_id?: boolean }

/** The desk said Yes: the booking's ID picture goes on the profile too. */
export const saveIdToProfile = (reservation: string) =>
  call<{ ok: boolean }>("kamra.api.save_id_to_profile", { reservation })

export const removeIdDocument = (reservation: string) =>
  call<{ ok: boolean }>("kamra.api.remove_id_document", { reservation })
/** An extra guest's ID picture or photo, on this stay's register. */
export const occupantPicture = (reservation: string, row: string, kind: "id" | "photo") =>
  call<{ data: string }>("kamra.api.occupant_picture", { reservation, row, kind })
export const removeOccupantPicture = (reservation: string, row: string, kind: "id" | "photo") =>
  call<{ ok: boolean }>("kamra.api.remove_occupant_picture", { reservation, row, kind })

/** Images kept on the guest profile: an optional photo, the ID, the address proof. */
export type GuestFileKind = "photo" | "id" | "address"
export const guestFile = (guest: string, kind: GuestFileKind) =>
  call<{ data: string; is_image: boolean }>("kamra.guest_documents.guest_file", { guest, kind })
export const saveGuestFile = (guest: string, kind: GuestFileKind, data: string) =>
  call<{ ok: boolean }>("kamra.guest_documents.save_guest_file", { guest, kind, data })
export const removeGuestFile = (guest: string, kind: GuestFileKind) =>
  call<{ ok: boolean }>("kamra.guest_documents.remove_guest_file", { guest, kind })
/** The ID picture, from the profile and from every stay of this guest. */
export const removeAllIdPictures = (guest: string) =>
  call<{ ok: boolean; stays: number }>("kamra.guest_documents.remove_all_id_pictures", { guest })

export const verifyPrecheckin = (reservation: string) =>
  call<{ ok: boolean; status: string }>("kamra.api.verify_precheckin", { reservation })

export const developerInfo = () =>
  call<{ user: string; has_key: boolean; base_url: string }>(
    "kamra.api.developer_info",
  )

export const generateApiKey = () =>
  call<{ api_key: string; api_secret: string }>("kamra.api.generate_api_key")

/** What an amendment would do to the bill (amend_stay_preview /
 * room_move_preview). A booking bills the nightly rates confirmed at
 * booking; a change to what is sold re-quotes them, and the server refuses
 * the change unless the new price is confirmed. */
export interface RepricePreview {
  current_amount: number
  new_amount: number
  difference: number
  needs_confirmation: boolean
  nights: { date: string; rate: number; demand_premium_pct: number }[]
  /** a stay in house: what the rate-change policy does to nights already
   * on the folio (kept at their charged rate, or credited by Kamra) */
  charged_nights?: {
    policy: string
    nights: { date: string; charged: number; new: number; action: string }[]
    kept_difference: number
    credit_total: number
  }
}

export const amendStayPreview = (
  reservation: string,
  check_in_date: string,
  check_out_date: string,
  early_arrival = 0,
) =>
  call<RepricePreview>("kamra.api.amend_stay_preview", {
    reservation,
    check_in_date,
    check_out_date,
    early_arrival,
  })

export const amendStay = (
  reservation: string,
  check_in_date: string,
  check_out_date: string,
  confirm_price = 0,
) =>
  call<{ nights: number; amount_after_tax: number }>("kamra.api.amend_stay", {
    reservation,
    check_in_date,
    check_out_date,
    confirm_price,
  })

/** Preview the new price, ask the user when it changes, then amend with the
 * price confirmed. Resolves null when the user declines. */
export async function amendStayConfirmed(
  reservation: string,
  check_in_date: string,
  check_out_date: string,
  ask: (p: RepricePreview) => boolean,
) {
  const p = await amendStayPreview(reservation, check_in_date, check_out_date)
  if (p.needs_confirmation && !ask(p)) return null
  return amendStay(reservation, check_in_date, check_out_date, p.needs_confirmation ? 1 : 0)
}

export const setLateArrival = (reservation: string, late_arrival: boolean, eta?: string) =>
  call<{ ok: boolean }>("kamra.api.set_late_arrival", {
    reservation,
    late_arrival: late_arrival ? 1 : 0,
    ...(eta !== undefined ? { eta } : {}),
  })
