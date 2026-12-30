import { useEffect, useState } from "react"
import { ExternalLink } from "lucide-react"

import CloudAIUsage from "../../components/CloudAIUsage"
import { Badge } from "../../components/ui/badge"
import { Button } from "../../components/ui/button"
import { Card } from "../../components/ui/card"
import { call } from "../../lib/api"
import { uiDateLocale, useT } from "../../lib/i18n"
import { moneyLocale } from "../../lib/money"

interface Plan {
  state: "trial" | "paid" | "failed" | "paused" | "cancelled"
  plan: string
  addons: string[]
  billing_cycle: string
  amount: number
  currency: string
  trial_ends: string
  paid_until: string
  service_ends: string
  autopay: boolean
  pay_url: string
}

/** Kamra Cloud only: the hotel's plan with Kamra. Paying, changing the plan
 *  and cancelling stay on the Cloud account page, which checks the owner by
 *  email: no card details and no cancel button in the hotel's own app. */
export function PlanBillingPage() {
  const { t } = useT()
  // undefined: asking; {}: Kamra Cloud did not answer
  const [p, setP] = useState<Partial<Plan> | undefined>(undefined)
  const load = () => {
    setP(undefined)
    call<Partial<Plan> | null>("kamra.cloud_billing.plan").then((x) => setP(x ?? {})).catch(() => setP({}))
  }
  useEffect(load, [])

  if (!p) return <p className="text-sm text-zinc-500">{t("Loading…")}</p>
  if (!p.pay_url)
    return (
      <Card className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
        <p className="text-sm text-zinc-600">{t("Kamra Cloud did not answer. Your hotel keeps working as usual.")}</p>
        <Button variant="outline" onClick={load}>{t("Try again")}</Button>
      </Card>
    )

  const day = (d?: string) =>
    d ? new Date(d + "T00:00:00").toLocaleDateString(uiDateLocale(moneyLocale()), { day: "numeric", month: "long", year: "numeric" }) : ""
  const yearly = p.billing_cycle === "Annual"
  const price = p.plan && p.amount
    ? new Intl.NumberFormat(moneyLocale(), { style: "currency", currency: p.currency || "INR", maximumFractionDigits: 2, trailingZeroDisplay: "stripIfInteger" } as Intl.NumberFormatOptions).format(p.amount)
    : ""
  const status = {
    trial: { tone: "amber", label: t("Free trial") },
    paid: { tone: "green", label: t("Paid") },
    failed: { tone: "rose", label: t("Payment failed") },
    paused: { tone: "rose", label: t("Paused") },
    cancelled: { tone: "zinc", label: t("Cancelled") },
  }[p.state ?? "trial"] as { tone: "amber" | "green" | "rose" | "zinc"; label: string }
  const rows: [string, string][] = [
    [t("Plan"), p.plan || t("Not chosen yet. Every module is open during your trial.")],
    [t("Add-ons"), (p.addons ?? []).join(", ")],
    [t("Price"), price && (yearly ? t("{price} a year, including any tax", { price }) : t("{price} a month, including any tax", { price }))],
    [t("Trial ends"), p.state === "trial" ? day(p.trial_ends) : ""],
    [t("Paid until"), p.state === "cancelled" ? "" : day(p.paid_until)],
    [t("Site stays on until"), p.state === "cancelled" ? day(p.service_ends) : ""],
    // a yearly plan is paid by link, so the hub's "autopay" only means paid there
    [t("Renewal"), p.state === "cancelled" || !p.plan ? "" : yearly ? t("We email you a payment link before the year ends") : p.autopay ? t("Autopay is on") : t("Autopay is off")],
  ]

  return (
    <div className="space-y-4">
      <Card className="divide-y divide-zinc-100">
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
          <Badge tone={status.tone}>{status.label}</Badge>
          <a
            href={p.pay_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex h-9 items-center gap-2 rounded-lg bg-brand-600 px-4 text-sm font-medium text-white hover:bg-brand-700"
          >
            {p.state === "failed" ? t("Update payment method") : t("Manage plan")}
            <ExternalLink className="size-4" aria-hidden />
          </a>
        </div>
        <dl className="divide-y divide-zinc-100">
          {rows.filter(([, v]) => v).map(([k, v]) => (
            <div key={k} className="grid gap-x-8 gap-y-0.5 px-5 py-3 text-sm sm:grid-cols-[12rem_minmax(0,1fr)]">
              <dt className="text-zinc-500">{k}</dt>
              <dd className="font-medium text-zinc-900">{v}</dd>
            </div>
          ))}
        </dl>
        <div className="px-2 pt-1 pb-3 empty:hidden">
          <CloudAIUsage usedUp={false} refresh={0} />
        </div>
      </Card>
      <p className="px-1 text-sm text-zinc-500">
        {t("Manage plan opens your Kamra Cloud account. Enter the email you signed up with and we send you a link to pay, change plan or cancel.")}
      </p>
    </div>
  )
}
