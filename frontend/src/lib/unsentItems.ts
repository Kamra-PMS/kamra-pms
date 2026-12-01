/** A dish of an open bill the kitchen has not had. */
export interface UnsentItem {
  key: string
  name: string
  qty: number
}

/** Whether the bill picked on the till has arrived. Until it has, there is
 *  nothing to settle or send against: its waiting dishes must not pass for a new
 *  order. With no bill picked the till is on a new order. */
export const billReady = (selected: string | null, bill: { name: string } | null) =>
  !selected || bill?.name === selected

/** What pressing Settle (or F4) does now. `unsent` counts what the kitchen has
 *  not had, `settling` says the payment panel is already open, and `cart` counts
 *  the new lines on the till. */
export function settleStep(
  selected: string | null, bill: { name: string } | null,
  unsent: number, settling: boolean, cart: number,
): "wait" | "nothing" | "create" | "ask" | "pay" {
  if (!billReady(selected, bill)) return "wait"
  if (!selected) return cart > 0 ? "create" : "nothing"
  return unsent > 0 && !settling ? "ask" : "pay"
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
