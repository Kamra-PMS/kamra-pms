/*  An outlet whose menu prices already include its tax and / or its levy.

    The till shows menu prices; a bill is read the way a room bill is: lines before tax and
    levy, then levy, tax and total. These are the figures for a bill still in the cart, worked
    the same way the server works the saved one (kamra/pos_prices.py). */

export interface PriceOutlet {
  gst_rate?: number | null
  levy_percent?: number | null
  levy_taxable?: number | null
  prices_include_tax?: number | null
  prices_include_levy?: number | null
}

export interface MenuBill {
  /** each cart line before tax and levy */
  lines: number[]
  /** the discount before tax and levy */
  discount: number
  /** the lines less the discount */
  base: number
  levy: number
  tax: number
  /** what the guest pays */
  total: number
}

export const includesCharges = (o?: PriceOutlet | null) =>
  Number(o?.prices_include_tax) === 1 || Number(o?.prices_include_levy) === 1

/** a line before tax and levy keeps what it takes to add back to the menu price */
const six = (n: number) => Math.round(n * 1e6) / 1e6

/** `lines` are quantities at menu price (dish and choices); `discount` is money off those. */
export function menuBill(outlet: PriceOutlet, lines: { qty: number; unit: number }[], discount: number): MenuBill {
  const taxIn = Number(outlet.prices_include_tax) === 1
  const levyIn = Number(outlet.prices_include_levy) === 1
  const t = Number(outlet.gst_rate ?? 5) / 100
  const lv = Number(outlet.levy_percent ?? 0) / 100
  const taxable = outlet.levy_taxable !== 0
  const inT = taxIn ? t : 0
  const inL = levyIn ? lv : 0
  const divisor = inT && inL && !taxable ? 1 + inT + inL : (1 + inT) * (1 + inL)

  const nets = lines.map((l) => l.qty * six(l.unit / divisor))
  const menuSubtotal = lines.reduce((s, l) => s + l.qty * l.unit, 0)
  const menuDiscount = Math.max(0, Math.min(discount, menuSubtotal))
  const menuTotal = menuSubtotal - menuDiscount
  const subtotal = nets.reduce((s, n) => s + n, 0)
  const off = menuDiscount > 0 && menuTotal <= 0
    ? subtotal : Math.min(six(menuDiscount / divisor), subtotal)
  const base = subtotal - off

  let levy = 0
  if (lv > 0 && base > 0) {
    if (levyIn) {
      // cut out of the menu total, so the pieces add back to it
      const total = !taxIn ? menuTotal : taxable ? menuTotal / (1 + t) : menuTotal * (1 + lv) / (1 + t + lv)
      levy = total - base
    } else {
      levy = six(base * lv)
    }
  }
  const orderTotal = base + levy
  // with tax inside the price it is what the menu total leaves over
  const tax = !taxIn ? (taxable ? orderTotal : base) * t
    : levyIn ? menuTotal - orderTotal
      : menuTotal - base + (taxable ? levy * t : 0)
  return { lines: nets, discount: off, base, levy, tax, total: orderTotal + tax }
}
