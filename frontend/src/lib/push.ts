/*  Alerts on this device (kamra.push): the browser gives a push address, the
    server rings it. A device remembers what it rings for: room checks (the
    housekeeping app), new orders (the Kitchen screen) or both. Turning on
    needs a tap; signing out turns everything off (lib/api.ts logout). */

import { call } from "./api"

export type AlertState = "on" | "off" | "denied" | "insecure" | "unsupported"
export type AlertKind = "rooms" | "kitchen"

// each kind has its own endpoints: they need different permissions
const METHODS = {
  rooms: { status: "kamra.push.status", subscribe: "kamra.push.subscribe" },
  kitchen: { status: "kamra.push.kitchen_status", subscribe: "kamra.push.kitchen_subscribe" },
} as const

export const alertStatus = (property: string, kind: AlertKind) =>
  call<{ enabled: boolean; key: string }>(METHODS[kind].status, { property })

const bytes = (key: string) =>
  Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0))

function madeWith(sub: PushSubscription, key: string) {
  const used = sub.options.applicationServerKey
  const want = bytes(key)
  return !!used && used.byteLength === want.length && new Uint8Array(used).every((b, i) => b === want[i])
}

const current = async () =>
  (await navigator.serviceWorker.getRegistration("/kamra"))?.pushManager.getSubscription()

const address = (sub: PushSubscription) => {
  const keys = sub.toJSON().keys
  return { endpoint: sub.endpoint, p256dh: keys?.p256dh, auth: keys?.auth }
}

/** What this browser can do about alerts right now ("on": it has a push
    address, for some kind). */
export async function alertState(): Promise<AlertState> {
  if (!window.isSecureContext) return "insecure"
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window))
    return "unsupported"
  if (Notification.permission === "denied") return "denied"
  return (await current()) && Notification.permission === "granted" ? "on" : "off"
}

/** Ring this device for `kind`, for whoever is signed in on it. Call from a tap. */
export async function turnOnAlerts(key: string, kind: AlertKind): Promise<AlertState> {
  if ((await Notification.requestPermission()) !== "granted") return alertState()
  const reg = await navigator.serviceWorker.ready
  let sub = await reg.pushManager.getSubscription()
  // an address made with another site key (a restored server) starts again
  if (sub && !madeWith(sub, key)) {
    await sub.unsubscribe()
    sub = null
  }
  sub ??= await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) })
  await call(METHODS[kind].subscribe, address(sub))
  return "on"
}

/** A device already turned on: tell the server who is signed in on it now.
    "off" when it rings for something else only; nothing is turned on here. */
export async function keepAlerts(key: string, kind: AlertKind): Promise<AlertState> {
  const state = await alertState()
  const sub = state === "on" ? await current() : null
  if (!sub) return state
  const rings = await call<Record<AlertKind, boolean>>("kamra.push.keep", address(sub))
  if (!rings[kind]) return "off"
  return turnOnAlerts(key, kind) // permission is already given: no question is asked
}
