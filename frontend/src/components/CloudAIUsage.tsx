import { useEffect, useState } from "react"
import { call } from "../lib/api"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import { moneyLocale } from "../lib/money"

type Usage = {
  used: number
  allowance: number
  wallet_questions: number
  resets_on: string
  packs: { questions: number; price: number }[]
  currency?: string
}

const ADMIN_ROLES = ["Hotel Admin", "System Manager", "Administrator"]

/** Kamra Cloud's AI questions: "37 of 250 used this month", and packs to buy when they run out.
 * Renders nothing on a self-hosted site or with the hotel's own AI key (the server returns null). */
export default function CloudAIUsage({ usedUp, refresh }: { usedUp: boolean; refresh: number }) {
  const { t } = useT()
  const { roles } = useAuth()
  const [u, setU] = useState<Usage | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState("")
  const isAdmin = ADMIN_ROLES.some((r) => roles.includes(r))

  useEffect(() => {
    call<Usage | null>("kamra.cloud_billing.ai_usage")
      .then((out) => setU(out ?? null))
      .catch(() => setU(null))
  }, [refresh])

  if (!u) return null
  const out = usedUp || (u.used >= u.allowance && u.wallet_questions <= 0)

  async function buy(questions: number) {
    setBusy(true)
    setErr("")
    try {
      const r = await call<{ url: string }>("kamra.cloud_billing.ai_topup", { questions })
      window.open(r.url, "_blank", "noopener,noreferrer")
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="px-3 pt-2 text-xs text-zinc-500">
      <p>
        {t("{used} of {allowance} AI questions used this month", {
          used: String(Math.min(u.used, u.allowance)),
          allowance: String(u.allowance),
        })}
        {u.wallet_questions > 0 && " · " + t("{n} extra questions left", { n: String(u.wallet_questions) })}
      </p>
      {out && isAdmin && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <span>{t("Buy more questions:")}</span>
          {u.packs.map((p) => (
            <button
              key={p.questions}
              type="button"
              disabled={busy}
              onClick={() => buy(p.questions)}
              className="rounded-full border border-brand-200 bg-brand-50 px-2.5 py-0.5 font-medium text-brand-700 hover:border-brand-300 disabled:opacity-50"
            >
              {t("{n} for {price}", {
                n: String(p.questions),
                price: new Intl.NumberFormat(moneyLocale(), { style: "currency", currency: u.currency || "INR", maximumFractionDigits: 0 }).format(p.price),
              })}
            </button>
          ))}
        </div>
      )}
      {out && !isAdmin && <p className="mt-1">{t("Ask a hotel admin to buy more AI questions.")}</p>}
      {err && <p className="mt-1 text-rose-600">{err}</p>}
    </div>
  )
}
