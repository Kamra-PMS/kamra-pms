/* One idempotency key per refund on the check-out window, so paying again after
   a lost reply doesn't pay twice. */

/** The refunds still owed, as the server last listed them. */
export type OwedRefund = { kind: string; folio: string; amount: number }

const owedId = (r: OwedRefund) => JSON.stringify([r.kind, r.folio, r.amount])

/** A refund keeps its key while the server still lists it. A lost reply doesn't
 *  say whether the money went out, so the key outlives a failed attempt, and a
 *  reload that failed too. */
export function refundKeys(newKey: () => string) {
  const held = new Map<string, { owed: string; key: string; paid: boolean }>()
  const entry = (r: OwedRefund, mode: string, reason: string) => JSON.stringify([owedId(r), mode, reason])
  return {
    /** The key to send: the same until the refund, its mode or its reason changes. */
    keyFor(r: OwedRefund, mode: string, reason: string): string {
      const id = entry(r, mode, reason)
      let found = held.get(id)
      if (!found) held.set(id, (found = { owed: owedId(r), key: newKey(), paid: false }))
      return found.key
    },
    /** The server answered: this refund is paid. */
    paid(r: OwedRefund, mode: string, reason: string) {
      const found = held.get(entry(r, mode, reason))
      if (found) found.paid = true
    },
    /** A fresh list from the server. One that is paid, or no longer owed, is over:
     *  the same amount owed again later is a new refund. */
    listed(refunds: OwedRefund[]) {
      const owed = new Set(refunds.map(owedId))
      for (const [id, h] of held) if (h.paid || !owed.has(h.owed)) held.delete(id)
    },
  }
}
