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

const isLine = (value: unknown) => {
  const l = value as Partial<WaitingLine> | null
  return typeof l?.key === "string" && typeof l.menu_item === "string" &&
    Number(l.qty) > 0 && Array.isArray(l.options)
}

export function readWaiting<T extends WaitingLine>(store: Store | null, order: string): Waiting<T> | null {
  try {
    const entry = JSON.parse(store?.getItem(PREFIX + order) ?? "null")
    if (!Array.isArray(entry?.lines)) return null
    const lines = (entry.lines as unknown[]).filter(isLine) as T[]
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

/** The bill a storage key belongs to, or null for anything else. */
export const waitingOrder = (key: string | null) =>
  key?.startsWith(PREFIX) ? key.slice(PREFIX.length) : null

// not a counter alone (it restarts on reload, while kept lines keep their ids),
// and not crypto.randomUUID (missing on a till served over plain http)
const session = Date.now().toString(36) + Math.random().toString(36).slice(2, 8)
let sequence = 0
export const newLineKey = () => `line-${session}-${++sequence}`
