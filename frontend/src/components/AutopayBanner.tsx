import { useEffect, useState } from "react"
import { CreditCard, X } from "lucide-react"
import { call } from "../lib/api"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"

type Banner = { trial_ends: string | null; failed: boolean; pay_url: string }

const ADMIN_ROLES = ["Hotel Admin", "System Manager", "Administrator"]
const KEY = "kamra:autopay-banner-hidden"

/** Kamra Cloud only: the trial ends within a week with no autopay, or a charge failed.
 * Admins only; hidden for the rest of the day when closed. Self-hosted sites never get one. */
export default function AutopayBanner() {
  const { t } = useT()
  const { roles, status } = useAuth()
  const [b, setB] = useState<Banner | null>(null)
  const today = new Date().toISOString().slice(0, 10)
  const isAdmin = ADMIN_ROLES.some((r) => roles.includes(r))

  useEffect(() => {
    if (status !== "authed" || !isAdmin || localStorage.getItem(KEY) === today) return
    let cancelled = false
    call<Banner | null>("kamra.cloud_billing.autopay_banner")
      .then((out) => !cancelled && setB(out ?? null))
      .catch(() => !cancelled && setB(null))
    return () => {
      cancelled = true
    }
  }, [status, isAdmin, today])

  if (!b) return null
  const ends = b.trial_ends ? new Date(b.trial_ends + "T00:00:00").toLocaleDateString() : ""
  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-950"
    >
      <div className="flex min-w-0 items-center gap-2">
        <CreditCard className="size-4 shrink-0 text-amber-700" aria-hidden />
        <p className="min-w-0">
          {b.failed
            ? t("Your last Kamra payment did not go through. Update your payment method so Kamra keeps running.")
            : t("Turn on autopay so Kamra keeps running after {date}. Nothing is charged before then.", { date: ends })}
        </p>
      </div>
      <div className="flex items-center gap-2">
        <a
          href={b.pay_url}
          target="_blank"
          rel="noopener noreferrer"
          className="rounded-md bg-amber-600 px-3 py-1 text-xs font-medium text-white hover:bg-amber-700"
        >
          {b.failed ? t("Update payment method") : t("Turn on autopay")}
        </a>
        <button
          type="button"
          aria-label={t("Hide for today")}
          title={t("Hide for today")}
          onClick={() => {
            localStorage.setItem(KEY, today)
            setB(null)
          }}
          className="rounded p-1 text-amber-700 hover:bg-amber-100"
        >
          <X className="size-4" aria-hidden />
        </button>
      </div>
    </div>
  )
}
