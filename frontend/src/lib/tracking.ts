/** GA4 and Meta Pixel for the public booking pages. Nothing here runs until a
 *  guest accepts (components/TrackingConsent). Events carry the stay and the
 *  price - never the guest's name, email or phone. */

type Fbq = ((...args: unknown[]) => void) & Record<string, any>
type Win = Window & Record<string, any> & { dataLayer?: unknown[]; fbq?: Fbq }

let active: { ga4?: string | null; pixel?: string | null } | null = null
const started = new Set<string>()

function addScript(src: string) {
  const s = document.createElement("script")
  s.async = true
  s.src = src
  document.head.appendChild(s)
}

function gtag(..._args: unknown[]) {
  // gtag.js only reads real `arguments` objects, not arrays
  // eslint-disable-next-line prefer-rest-params
  ;(window as Win).dataLayer!.push(arguments)
}

/** Load the property's trackers; the returned function silences them again. */
export function startTrackers(ga4?: string | null, pixel?: string | null) {
  const w = window as Win
  // the boot page marks a signed-in session (kamra/www/kamra.py): no trackers,
  // no conversions, whatever the consent banner or auth state says
  if (w.kamra_signed_in) return () => {}
  active = { ga4, pixel }
  if (ga4) {
    w[`ga-disable-${ga4}`] = false
    if (!started.has(ga4)) {
      started.add(ga4)
      if (!w.dataLayer) {
        w.dataLayer = []
        gtag("js", new Date())
        addScript(`https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(ga4)}`)
      }
      gtag("config", ga4)
    }
  }
  if (pixel) {
    if (!w.fbq) {
      // Meta's loader stub: queue calls until fbevents.js takes over
      const f: Fbq = ((...args: unknown[]) =>
        f.callMethod ? f.callMethod(...args) : f.queue.push(args)) as Fbq
      Object.assign(f, { queue: [], loaded: true, version: "2.0", push: f, disablePushState: true })
      w.fbq = w._fbq = f
      addScript("https://connect.facebook.net/en_US/fbevents.js")
    }
    if (!started.has(pixel)) {
      started.add(pixel)
      // no automatic button / form metadata collection
      w.fbq("set", "autoConfig", false, pixel)
      w.fbq("init", pixel)
    }
    w.fbq("trackSingle", pixel, "PageView")
  }
  return () => {
    active = null
    if (ga4) w[`ga-disable-${ga4}`] = true
  }
}

const PIXEL_EVENTS = { search: "Search", begin_checkout: "InitiateCheckout", purchase: "Purchase" }

export function trackEvent(name: keyof typeof PIXEL_EVENTS, payload: Record<string, unknown>) {
  if (!active || (window as Win).kamra_signed_in) return
  try {
    if (active.ga4) gtag("event", name, { ...payload, send_to: active.ga4 })
    if (active.pixel) (window as Win).fbq?.("trackSingle", active.pixel, PIXEL_EVENTS[name], payload)
  } catch {
    // tracking must never break the booking flow
  }
}
