import { useEffect, useState } from "react"
import { UtensilsCrossed } from "lucide-react"
import { call } from "../lib/api"
import { t as translate, useUILanguage } from "../lib/i18n"

/** In-stay guest page: links to the outlets that take QR orders. The link
 *  carries the stay token, so the guest orders to their room without typing
 *  a room number. Hidden unless the guest is checked in. */
export function GuestOrderCard({ token }: Readonly<{ token: string }>) {
  useUILanguage()
  const [outlets, setOutlets] = useState<{ outlet_name: string; url: string }[]>([])

  useEffect(() => {
    call<{ outlet_name: string; url: string }[]>("kamra.guest_ordering.guest_order_outlets", { token })
      .then(setOutlets).catch(() => setOutlets([]))
  }, [token])

  if (!outlets.length) return null
  return (
    <div className="mb-5 rounded-xl border border-zinc-200 bg-white p-4 shadow-sm">
      <div className="flex items-center gap-2">
        <UtensilsCrossed className="size-5 text-brand-600" aria-hidden />
        <p className="font-medium">{translate("Order food and drinks")}</p>
      </div>
      <ul className="mt-2 space-y-1">
        {outlets.map((o) => (
          <li key={o.url}>
            <a href={o.url} className="text-sm font-medium text-brand-700 underline">{o.outlet_name}</a>
          </li>
        ))}
      </ul>
    </div>
  )
}
