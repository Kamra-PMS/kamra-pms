import { useEffect, useState } from "react"

import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import { startTrackers } from "../lib/tracking"
import { Button } from "./ui/button"

/** Accept / decline before the property's GA4 or Meta Pixel loads, for
 *  signed-out visitors only (the booking pages share an origin with the
 *  desk). The answer is remembered per property in this browser. Give it
 *  key={property} so another property asks for itself. */
export default function TrackingConsent({ property, ga4, pixel }: {
  property: string
  ga4?: string | null
  pixel?: string | null
}) {
  const { t } = useT()
  const { status } = useAuth()
  const key = `kamra_tracking_consent:${property}`
  const [choice, setChoice] = useState(() => {
    try { return localStorage.getItem(key) } catch { return null }
  })
  const offered = status === "anon" && Boolean(ga4 || pixel)

  useEffect(() => {
    if (offered && choice === "yes") return startTrackers(ga4, pixel)
  }, [offered, choice, ga4, pixel])

  if (!offered || choice) return null

  function answer(value: "yes" | "no") {
    try { localStorage.setItem(key, value) } catch { /* ask again next visit */ }
    setChoice(value)
  }

  return (
    <div role="region" aria-label={t("Cookie consent")}
      className="fixed inset-x-0 bottom-0 z-50 border-t border-zinc-200 bg-white px-4 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] shadow-[0_-4px_16px_rgba(0,0,0,0.08)]">
      <div className="mx-auto flex max-w-6xl flex-col gap-3 sm:flex-row sm:items-center">
        <p className="flex-1 text-sm text-zinc-600">
          {t("May we use Google or Meta cookies to measure visits and bookings on this page? You can book either way.")}
        </p>
        <div className="flex gap-2">
          <Button variant="outline" className="flex-1 justify-center" onClick={() => answer("no")}>{t("Decline")}</Button>
          <Button variant="outline" className="flex-1 justify-center" onClick={() => answer("yes")}>{t("Accept")}</Button>
        </div>
      </div>
    </div>
  )
}
