/** Items added to an open bill but not yet sent or added. They are kept in this
 *  browser, so switching bills, leaving the till or reloading does not lose them.
 *  One entry per bill, so two tabs cannot overwrite each other's bills. A store
 *  that is blocked or full never stops the till. */

const PREFIX = "kamra.pos.waiting."

export type Store = Pick<Storage, "getItem" | "setItem" | "removeItem" | "key" | "length">

/** What a line of the till's basket must have to be kept. */
export interface WaitingLine {
  key: string
  menu_item: string
  qty: number
  options: string[]
}

export interface Waiting<T> {
  outlet: string
  lines: T[]
}

export function browserStore(): Store | null {
  try {
    return window.localStorage
  } catch {
    return null // private mode, or storage switched off
  }
}

const text = (value: unknown, otherwise = "") => (typeof value === "string" ? value : otherwise)
const texts = (value: unknown) => (Array.isArray(value) ? value.filter((v) => typeof v === "string") : [])

/** A stored line made safe for the screen, whatever an older or newer version
 *  (or anything else) left there. One without a dish or a whole quantity is
 *  not a line. */
const readLine = (value: unknown) => {
  const l = value as Record<string, unknown> | null
  if (typeof l?.key !== "string" || typeof l.menu_item !== "string") return []
  const qty = l.qty as number
  if (!Number.isInteger(qty) || qty <= 0) return []
  return [{
    ...l,
    key: l.key,
    menu_item: l.menu_item,
    qty,
    item_name: text(l.item_name, l.menu_item),
    price: Number.isFinite(l.price) ? l.price : 0,
    is_veg: l.is_veg ? 1 : 0,
    instructions: text(l.instructions),
    options: texts(l.options),
    group_ids: texts(l.group_ids),
  }]
}

export function readWaiting<T extends WaitingLine>(store: Store | null, order: string): Waiting<T> | null {
  try {
    const entry = JSON.parse(store?.getItem(PREFIX + order) ?? "null")
    if (!Array.isArray(entry?.lines)) return null
    const seen = new Set<string>() // a repeated id would make two lines move as one
    const lines = (entry.lines as unknown[]).flatMap(readLine)
      .filter((l) => !seen.has(l.key) && !!seen.add(l.key)) as unknown as T[]
    return lines.length ? { outlet: String(entry.outlet ?? ""), lines } : null
  } catch {
    return null
  }
}

/** Every bill with waiting items, by bill number. */
export function readAllWaiting<T extends WaitingLine>(store: Store | null): Record<string, Waiting<T>> {
  const all: Record<string, Waiting<T>> = {}
  try {
    for (let i = 0; i < (store?.length ?? 0); i++) {
      const name = store?.key(i)
      if (!name?.startsWith(PREFIX)) continue
      const order = name.slice(PREFIX.length)
      const entry = readWaiting<T>(store, order)
      if (entry) all[order] = entry
    }
  } catch { /* blocked: nothing kept */ }
  return all
}

/** Replace a bill's entry; with no lines left the bill is forgotten. */
export function saveWaiting<T extends WaitingLine>(store: Store | null, order: string, entry: Waiting<T>): void {
  try {
    if (entry.lines.length) {
      store?.setItem(PREFIX + order, JSON.stringify(entry))
      return
    }
  } catch {
    // full: better to forget than to leave an older entry that could be sent again
  }
  try {
    store?.removeItem(PREFIX + order)
  } catch { /* blocked */ }
}

/** How many items wait on a bill. */
export const countWaiting = (entry?: Waiting<WaitingLine>) =>
  entry?.lines.reduce((sum, l) => sum + l.qty, 0) ?? 0

/** The lines without those the server is taking (or has taken): a line added
 *  meanwhile stays, and so does one more of a dish already on its way. */
export function notYetSent<T extends WaitingLine>(lines: T[], sent?: WaitingLine[]): T[] {
  if (!sent) return lines
  return lines.flatMap((l) => {
    const gone = sent.find((s) => s.key === l.key)?.qty ?? 0
    if (!gone) return [l]
    return l.qty > gone ? [{ ...l, qty: l.qty - gone }] : []
  })
}

/** What stays stored plus lines the server refused after all. */
export function putBack<T extends WaitingLine>(kept: T[], sent: T[]): T[] {
  return [
    ...sent.map((s) => ({ ...s, qty: s.qty + (kept.find((l) => l.key === s.key)?.qty ?? 0) })),
    ...kept.filter((l) => !sent.some((s) => s.key === l.key)),
  ]
}

/** After a send: what still waits on this till, plus what was stored for the
 *  bill meanwhile (another tab, or an earlier visit's send that failed). */
export function withStored<T extends WaitingLine>(here: T[], stored: T[], sent: WaitingLine[]): T[] {
  const known = new Set([...here, ...sent].map((l) => l.key))
  return [...here, ...stored.filter((l) => !known.has(l.key))]
}

/** Rounded as the server rounds: by the figure as the machine holds it, and to
 *  the even last digit on an exact half (only a multiple of 1/2^(digits+1) can
 *  be one). */
export const serverRound = (n: number, digits = 2) => {
  const f = 10 ** digits
  if (Number.isInteger(n * 2 ** (digits + 1)) && Math.abs((n * f) % 1) === 0.5) {
    const below = Math.floor(n * f)
    return (below % 2 ? below + 1 : below) / f
  }
  return Number(n.toFixed(digits))
}

/** An open bill as it will read once the lines waiting on this till are on it,
 *  priced the way the server prices a bill, line by line in the same order: the
 *  outlet's levy on the items after discount, to `digits` decimals (the
 *  currency's, cents at least), then tax on the
 *  items, and on the levy where it is taxed. A complimentary bill stays at
 *  nothing. A bill whose rates are before charges its menu prices already
 *  contain gives null: the waiting prices still contain them, and these sums
 *  would charge them twice, so the till keeps to the saved bill. */
export function billWithWaiting(
  bill: {
    items: { qty: number; rate: number; voided?: number }[]
    discount_amount: number
    nc?: number | null
    prices_include_tax?: number | null
    prices_include_levy?: number | null
  },
  waiting: { qty: number; unit: number }[],
  outlet: { gst_rate?: number | null; levy_percent?: number | null; levy_taxable?: number | null },
  digits = 2,
) {
  if (bill.prices_include_tax || bill.prices_include_levy) return null
  const subtotal = [
    ...bill.items.filter((i) => !i.voided).map((i) => i.qty * i.rate),
    ...waiting.map((l) => l.qty * l.unit),
  ].reduce((sum, amount) => sum + amount, 0)
  const discount = Math.min(Number(bill.discount_amount || 0), subtotal)
  const base = bill.nc ? 0 : subtotal - discount
  const percent = Number(outlet.levy_percent ?? 0)
  const levy = percent > 0 && base > 0 ? serverRound(base * percent / 100, digits) : 0
  const tax = (base + (outlet.levy_taxable === 0 ? 0 : levy)) * Number(outlet.gst_rate ?? 5) / 100
  return { base, discount, levy, tax, total: base + levy + tax }
}

/** The bill a storage key belongs to, or null for anything else. */
export const waitingOrder = (key: string | null) =>
  key?.startsWith(PREFIX) ? key.slice(PREFIX.length) : null

// not a counter alone (it restarts on reload, while kept lines keep their ids),
// and not crypto.randomUUID (missing on a till served over plain http)
const session = Date.now().toString(36) + Math.random().toString(36).slice(2, 8)
let sequence = 0
export const newLineKey = () => `line-${session}-${++sequence}`
