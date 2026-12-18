/*  Room check alerts on this phone (kamra.push): the browser gives a push
    address, the server rings it. Turning on needs a tap; signing out turns
    it off (lib/api.ts logout). */

import { call } from "./api"

export type AlertState = "on" | "off" | "denied" | "insecure" | "unsupported"

export const alertStatus = (property: string) =>
  call<{ enabled: boolean; key: string }>("kamra.push.status", { property })

const bytes = (key: string) =>
  Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0))

function madeWith(sub: PushSubscription, key: string) {
  const used = sub.options.applicationServerKey
  const want = bytes(key)
  return !!used && used.byteLength === want.length && new Uint8Array(used).every((b, i) => b === want[i])
}

const current = async () =>
  (await navigator.serviceWorker.getRegistration("/kamra"))?.pushManager.getSubscription()

function save(sub: PushSubscription) {
  const keys = sub.toJSON().keys
  return call("kamra.push.subscribe", { endpoint: sub.endpoint, p256dh: keys?.p256dh, auth: keys?.auth })
}

/** What this phone can do about alerts right now. */
export async function alertState(): Promise<AlertState> {
  if (!window.isSecureContext) return "insecure"
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window))
    return "unsupported"
  if (Notification.permission === "denied") return "denied"
  return (await current()) && Notification.permission === "granted" ? "on" : "off"
}

/** Ring this phone for whoever is signed in on it. Call from a tap. */
export async function turnOnAlerts(key: string): Promise<AlertState> {
  if ((await Notification.requestPermission()) !== "granted") return alertState()
  const reg = await navigator.serviceWorker.ready
  let sub = await reg.pushManager.getSubscription()
  // an address made with another site key (a restored server) starts again
  if (sub && !madeWith(sub, key)) {
    await sub.unsubscribe()
    sub = null
  }
  sub ??= await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) })
  await save(sub)
  return "on"
}

/** A phone already turned on: tell the server who is signed in on it now. */
export async function keepAlerts(key: string): Promise<AlertState> {
  const state = await alertState()
  if (state !== "on") return state
  return turnOnAlerts(key) // permission is already given: no question is asked
}
