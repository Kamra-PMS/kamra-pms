/*  Guest QR ordering (/order/:code?table=T, or ?t=<stay link token>).

    The guest sees the outlet's menu and sends an order. It waits in the POS
    until staff accept it (kamra.guest_ordering.place_guest_order); the page
    takes no payment and the server prices every line from the menu. */

import { useEffect, useMemo, useState } from "react"
import { useParams, useSearchParams } from "react-router-dom"
import { Check, Minus, Plus } from "lucide-react"
import { callGuest } from "../lib/api"
import { serverError } from "../lib/resource"
import { adoptUiLocale, cur, fmtAmount } from "../lib/money"
import { useT } from "../lib/i18n"
import { Button } from "../components/ui/button"
import { LanguageSwitcher } from "../components/LanguageSwitcher"
import ModifierSheet, { extrasOf, type ModGroup } from "./pos/ModifierSheet"

interface Dish {
  name: string
  item_name: string
  price: number
  is_veg: number
  description: string | null
  image: string | null
  group_ids?: string[]
}
interface Menu {
  outlet_name: string
  property_name: string
  tables: string[]
  /** the outlet takes room orders only from the guest's stay link */
  room_needs_stay_link?: number
  categories: { category: string; items: Dish[] }[]
  modifier_groups: ModGroup[]
  ui_locale: Parameters<typeof adoptUiLocale>[0]
}
interface Line { key: string; dish: Dish; qty: number; picks: string[] }

const inputCls = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-base"

export default function GuestOrder() {
  const { t } = useT()
  const { code = "" } = useParams()
  const [params] = useSearchParams()
  const fixedTable = params.get("table") || ""
  const token = params.get("t") || ""
  const [menu, setMenu] = useState<Menu | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [cart, setCart] = useState<Line[]>([])
  const [choosing, setChoosing] = useState<Dish | null>(null)
  const [where, setWhere] = useState<"table" | "room">(fixedTable ? "table" : token ? "room" : "table")
  const [table, setTable] = useState(fixedTable)
  const [roomNo, setRoomNo] = useState("")
  const [lastName, setLastName] = useState("")
  const [notes, setNotes] = useState("")
  const [allergies, setAllergies] = useState("")
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState(false)

  useEffect(() => {
    callGuest<Menu>("kamra.guest_ordering.guest_menu", { code })
      .then((m) => { adoptUiLocale(m.ui_locale); setMenu(m) })
      .catch((e) => setError(serverError(e)))
  }, [code])

  const groups = useMemo(() => new Map((menu?.modifier_groups ?? []).map((g) => [g.name, g])), [menu])
  const groupsOf = (d: Dish) => (d.group_ids ?? []).map((id) => groups.get(id)).filter((g): g is ModGroup => !!g)
  const unit = (l: Line) => Number(l.dish.price) + extrasOf(groupsOf(l.dish), l.picks)
  const total = cart.reduce((s, l) => s + unit(l) * l.qty, 0)

  function add(dish: Dish, picks: string[] = []) {
    const key = `${dish.name}|${picks.join(",")}`
    setCart((c) => c.some((l) => l.key === key)
      ? c.map((l) => (l.key === key ? { ...l, qty: l.qty + 1 } : l))
      : [...c, { key, dish, qty: 1, picks }])
  }
  const bump = (key: string, by: number) =>
    setCart((c) => c.map((l) => (l.key === key ? { ...l, qty: l.qty + by } : l)).filter((l) => l.qty > 0))

  const linkOnly = !token && !!menu?.room_needs_stay_link
  const placeReady = cart.length > 0 && (where === "table" ? !!table : !!token || (!linkOnly && !!roomNo.trim() && !!lastName.trim()))

  async function send() {
    setBusy(true)
    setError(null)
    try {
      await callGuest("kamra.guest_ordering.place_guest_order", {
        code,
        items: cart.map((l) => ({ menu_item: l.dish.name, qty: l.qty, modifiers: l.picks })),
        ...(where === "table" ? { table } : token ? { token } : { room_number: roomNo.trim(), last_name: lastName.trim() }),
        notes, allergy_note: allergies,
      })
      setSent(true)
      setCart([])
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  if (!menu) {
    return <p className="p-10 text-center text-sm text-zinc-500">{error ?? t("Loading…")}</p>
  }

  return (
    <main className="mx-auto max-w-xl px-4 pb-40 pt-6">
      <header className="mb-5 flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <h1 className="text-lg font-semibold">{menu.outlet_name}</h1>
          <p className="text-sm text-zinc-500">
            {menu.property_name}{fixedTable ? ` · ${t("Table {table}", { table: fixedTable })}` : ""}
          </p>
        </div>
        <LanguageSwitcher />
      </header>

      {sent && (
        <div className="mb-5 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-emerald-800">
          <Check className="mt-0.5 size-5 shrink-0" aria-hidden />
          <p>{t("Your order was sent. The staff will check it and send it to the kitchen. You pay when it is served, or it goes on your room bill.")}</p>
        </div>
      )}

      {menu.categories.map((c) => (
        <section key={c.category} className="mb-6">
          <h2 className="mb-2 text-sm font-bold uppercase tracking-wide text-zinc-500">{c.category}</h2>
          <ul className="divide-y divide-zinc-100 rounded-xl border border-zinc-200 bg-white">
            {c.items.map((d) => (
              <li key={d.name} className="flex items-center gap-3 p-3">
                {d.image && <img src={d.image} alt="" className="size-14 shrink-0 rounded-lg object-cover" />}
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{d.item_name}</p>
                  {d.description && <p className="text-xs text-zinc-500">{d.description}</p>}
                  <p className="text-sm tabular-nums text-zinc-700">{cur()}{fmtAmount(d.price)}</p>
                </div>
                <Button variant="outline" aria-label={t("Add {dish}", { dish: d.item_name })}
                  onClick={() => (groupsOf(d).length ? setChoosing(d) : add(d))}>
                  <Plus className="size-4" />
                </Button>
              </li>
            ))}
          </ul>
        </section>
      ))}

      {cart.length > 0 && (
        <section className="space-y-3 rounded-xl border border-zinc-200 bg-white p-4">
          <h2 className="font-semibold">{t("Your order")}</h2>
          <ul className="space-y-2">
            {cart.map((l) => (
              <li key={l.key} className="flex items-center gap-2 text-sm">
                <span className="min-w-0 flex-1">
                  {l.dish.item_name}
                  {l.picks.length > 0 && (
                    <span className="block text-xs text-zinc-500">
                      {groupsOf(l.dish).flatMap((g) => g.options).filter((o) => l.picks.includes(o.name)).map((o) => o.option_name).join(", ")}
                    </span>
                  )}
                </span>
                <button className="rounded border p-1" aria-label={t("One less")} onClick={() => bump(l.key, -1)}><Minus className="size-4" /></button>
                <span className="w-6 text-center tabular-nums">{l.qty}</span>
                <button className="rounded border p-1" aria-label={t("One more")} onClick={() => bump(l.key, 1)}><Plus className="size-4" /></button>
              </li>
            ))}
          </ul>

          {!fixedTable && (
            <div className="flex gap-2" role="radiogroup">
              {(["table", "room"] as const).map((w) => (
                <button key={w} role="radio" aria-checked={where === w} onClick={() => setWhere(w)}
                  className={`flex-1 rounded-lg border px-3 py-2 text-sm font-medium ${where === w ? "border-brand-600 bg-brand-50 text-brand-800" : "border-zinc-300"}`}>
                  {w === "table" ? t("At a table") : t("To my room")}
                </button>
              ))}
            </div>
          )}
          {where === "table" && !fixedTable && (
            <select className={inputCls} value={table} onChange={(e) => setTable(e.target.value)} aria-label={t("Your table")}>
              <option value="">{t("Pick your table")}</option>
              {menu.tables.map((x) => <option key={x} value={x}>{x}</option>)}
            </select>
          )}
          {where === "room" && linkOnly && (
            <p className="text-sm text-zinc-600">{t("To order to your room, open this menu from your stay page, or ask the staff.")}</p>
          )}
          {where === "room" && !token && !linkOnly && (
            <div className="grid grid-cols-2 gap-2">
              <input className={inputCls} placeholder={t("Room number")} value={roomNo} onChange={(e) => setRoomNo(e.target.value)} />
              <input className={inputCls} placeholder={t("Last name")} value={lastName} onChange={(e) => setLastName(e.target.value)} autoComplete="family-name" />
            </div>
          )}
          <input className={inputCls} placeholder={t("Note for the kitchen (optional)")} value={notes} onChange={(e) => setNotes(e.target.value)} />
          <input className={inputCls} placeholder={t("Allergies (optional)")} value={allergies} onChange={(e) => setAllergies(e.target.value)} />
          <p className="text-xs text-zinc-500">{t("Taxes and service charges are added on the bill. You do not pay on this page.")}</p>
          {error && <p className="text-sm text-rose-600">{error}</p>}
          <Button className="h-12 w-full text-base" disabled={busy || !placeReady} onClick={send}>
            {t("Send order")} · {cur()}{fmtAmount(total)}
          </Button>
        </section>
      )}

      {choosing && (
        <ModifierSheet
          title={choosing.item_name}
          price={Number(choosing.price)}
          groups={groupsOf(choosing)}
          initial={[]}
          confirmLabel={t("Add")}
          onConfirm={(picks) => { add(choosing, picks); setChoosing(null) }}
          onClose={() => setChoosing(null)}
        />
      )}
    </main>
  )
}
