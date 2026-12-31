/** What check-out asks before a shortcut does something that can't be undone.
 *  Pure (scripts/shortcuts-check.mjs); the words are shown by Shortcuts.tsx. */

type T = (text: string, vars?: Record<string, string | number>) => string

export interface Leaving {
  guest: string
  room: string | null
  /** money, as shown on the screen */
  balance: string
  /** check-out issues the invoice in the same go */
  invoice: boolean
  /** orders still open that the bill does not have */
  notOnBill: string[]
  /** what the group leaves unpaid, when a manager lets it go */
  groupUnpaid: string | null
}

export function checkOutQuestion(l: Leaving, t: T): { title: string; text: string } {
  return {
    title: l.room ? t("Check out {guest} from room {room}?", { guest: l.guest, room: l.room })
      : t("Check out {guest}?", { guest: l.guest }),
    text: [
      `${t("Guest's balance")}: ${l.balance}`,
      l.notOnBill.length ? t("Not on the bill: {items}", { items: l.notOnBill.join(", ") }) : "",
      l.groupUnpaid ? t("The group bill stays unpaid: {amount}", { amount: l.groupUnpaid }) : "",
      l.invoice ? t("The invoice is issued now.") : "",
    ].filter(Boolean).join("\n"),
  }
}

/** Will this check-out issue an invoice itself? Only with the till open and a
 *  bill of the stay's own that has something on it. */
export const issuesInvoice = (tillOpen: boolean, folios: { side: string; status: string; has_charges: boolean }[]) =>
  tillOpen && folios.some((f) => f.side !== "group" && f.status === "Open" && f.has_charges)

export interface Paying {
  mode: string
  amount: string
  overseas?: boolean
  /** the surcharge as last worked out, and for which amount */
  quote?: { amount: number; total: number }
}

/** The payment lines, with what an overseas card is really charged. */
export function paymentText(lines: Paying[], t: T, money: (n: number) => string): string {
  return lines.map((l) => {
    const amount = Number(l.amount) || 0
    const line = `${t(l.mode)}: ${money(amount)}`
    if (!l.overseas) return line
    return l.quote?.amount === amount
      ? t("{line}, {total} with the card surcharge", { line, total: money(l.quote.total) })
      : t("{line} plus the card surcharge", { line })
  }).join(" · ")
}
