/*  New-order alerts on the Kitchen screen's device (kamra.kitchen_alerts):
    nothing is shown unless the property has them on. */

import { useEffect, useState } from "react"
import { getCurrentProperty } from "../lib/api"
import { alertStatus, keepAlerts, turnOnAlerts, type AlertState } from "../lib/push"
import { serverError } from "../lib/resource"
import { useT } from "../lib/i18n"
import { Button } from "./ui/button"

/** `started`: the tickets on the board that nobody needs to press Start on. */
export function KitchenAlerts({ started }: { started: string[] }) {
  const { t } = useT()
  const [alerts, setAlerts] = useState<{ key: string; state: AlertState } | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    alertStatus(getCurrentProperty(), "kitchen")
      .then(async ({ enabled, key }) => {
        if (enabled) setAlerts({ key, state: await keepAlerts(key, "kitchen") })
      })
      .catch(() => undefined) // alerts are extra: the board works without them
  }, [])

  // A started order's notification is cleared, but only while the screen is in
  // view: an auto KOT order arrives started, and a sleeping tablet must keep it.
  const done = started.join("\n")
  useEffect(() => {
    const clear = () => {
      if (document.visibilityState !== "visible") return
      const names = new Set(done.split("\n"))
      navigator.serviceWorker?.getRegistration("/kamra")
        .then((reg) => reg?.getNotifications())
        .then((shown) => shown?.forEach((n) => { if (n.data?.url === "/kamra/kitchen" && names.has(n.tag)) n.close() }))
        .catch(() => undefined)
    }
    clear()
    document.addEventListener("visibilitychange", clear)
    return () => document.removeEventListener("visibilitychange", clear)
  }, [done])

  if (!alerts) return null
  const ring = async () => {
    setError(null)
    try {
      setAlerts({ key: alerts.key, state: await turnOnAlerts(alerts.key, "kitchen") })
    } catch (e) {
      setError(serverError(e))
    }
  }

  if (alerts.state === "on")
    return <p className="shrink-0 px-1 text-xs text-zinc-500">{t("This device rings for new orders.")}</p>
  return (
    <div className="flex shrink-0 items-center gap-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
      <span className="flex-1">
        {error ?? (alerts.state === "denied"
          ? t("Alerts are blocked for this site. Allow notifications in the browser's settings.")
          : alerts.state === "insecure"
            ? t("Phone alerts need an https address.")
            : alerts.state === "unsupported"
              ? t("This browser can't ring. On an iPhone, add this app to the Home Screen and open it from there.")
              : t("Get a ring on this device when a new order comes in."))}
      </span>
      {alerts.state === "off" && <Button onClick={ring}>{t("Turn on alerts")}</Button>}
    </div>
  )
}
