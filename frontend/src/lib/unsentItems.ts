/** A dish of an open bill the kitchen has not had. */
export interface UnsentItem {
  key: string
  name: string
  qty: number
}

/** What Settle asks about: saved dishes never sent, then new ones still waiting
 *  on the till. A closed bill takes no more, and a new order (no bill yet) is
 *  sent without asking. */
export function unsentItems(
  bill: {
    status: string
    items: { row: string; item_name: string; qty: number; kot_status: string; voided: number }[]
  } | null,
  cart: { key: string; item_name: string; qty: number }[],
): UnsentItem[] {
  if (!bill || bill.status === "Delivered" || bill.status === "Cancelled") return []
  return [
    ...bill.items.filter((i) => !i.voided && i.kot_status === "New")
      .map((i) => ({ key: i.row, name: i.item_name, qty: i.qty })),
    ...cart.map((l) => ({ key: l.key, name: l.item_name, qty: l.qty })),
  ]
}
