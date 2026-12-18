/*  Put an add-on from the catalogue (Experiences) on a folio. A Charge adds
    to the bill; a Credit (a voucher or package credit) comes off it as an
    allowance, with its tax reversed, under the same approval and PIN as
    Pass an allowance (kamra.api.post_addon). */

import { useEffect, useState } from "react"
import { call } from "../lib/api"
import { cur, fmtAmount } from "../lib/money"
import { serverError } from "../lib/resource"
import { useT } from "../lib/i18n"
import { Button } from "./ui/button"

const inputCls =
  "rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

interface Addon { name: string; experience_name: string; price: number; gst_rate: number; posts_as: string }

export default function FolioAddon({ folio, act, onPosted }: {
  folio: string
  /** FolioView's act(): unlocks the cashier PIN, shows errors, reloads. */
  act: (fn: () => Promise<unknown>) => Promise<void>
  onPosted: (pending: boolean) => void
}) {
  const { t } = useT()
  const [addons, setAddons] = useState<Addon[]>([])
  const [pick, setPick] = useState("")
  const [qty, setQty] = useState("1")
  const [pin, setPin] = useState<string | null>(null)
  useEffect(() => {
    call<Addon[]>("kamra.api.addon_catalogue", { folio }).then(setAddons).catch(() => setAddons([]))
  }, [folio])
  if (!addons.length) return null
  const chosen = addons.find((a) => a.name === pick)
  const credit = chosen?.posts_as === "Credit"

  return (
    <div className="mt-1 w-full border-t border-zinc-100 pt-3">
      <div className="mb-2 text-xs font-medium uppercase tracking-wider text-zinc-400">
        {t("Add-on")}
        <span className="ms-1.5 normal-case tracking-normal">
          {t("- from the catalogue: a charge, or a credit that comes off the bill")}
        </span>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <select className={inputCls} aria-label={t("Add-on")} value={pick}
          onChange={(e) => { setPick(e.target.value); setPin(null) }}>
          <option value="">{t("Pick an add-on…")}</option>
          {addons.map((a) => (
            <option key={a.name} value={a.name}>
              {a.experience_name} · {a.posts_as === "Credit" ? "−" : ""}{cur()}{fmtAmount(a.price)}
              {a.posts_as === "Credit" ? ` (${t("credit")})` : ""}
            </option>
          ))}
        </select>
        <input className={`${inputCls} w-16`} type="number" min="1" step="1" aria-label={t("Quantity")}
          value={qty} onChange={(e) => setQty(e.target.value)} />
        {pin !== null && (
          <input className={`${inputCls} w-24`} type="password" inputMode="numeric" autoComplete="off" autoFocus
            value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 8))}
            placeholder={t("Your PIN")} aria-label={t("Your PIN")} />
        )}
        <Button variant="outline" disabled={!chosen || !(Number(qty) >= 1) || pin === ""}
          onClick={() => act(async () => {
            const r = await call<{ pending?: boolean }>("kamra.api.post_addon", {
              folio, experience: pick, qty: Number(qty), pin: pin || undefined,
            }).catch((e) => {
              // a manager's own credit is signed with their PIN, like an allowance
              if (serverError(e).includes("SUPERVISOR_PIN_REQUIRED")) {
                setPin("")
                return null
              }
              throw e
            })
            if (!r) return
            setPin(null)
            setPick("")
            setQty("1")
            onPosted(!!r.pending)
          })}>
          {credit ? t("Give credit") : t("Post")}
        </Button>
      </div>
      {credit && (
        <p className="mt-2 text-xs text-zinc-500">
          {t("Posts as an allowance: its tax is reversed, and a manager approves it where the property asks.")}
        </p>
      )}
    </div>
  )
}
