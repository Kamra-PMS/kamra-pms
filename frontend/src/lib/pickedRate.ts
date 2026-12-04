// The tax rate a charge form shows is the rate it sends. The bill's
// "Post a charge" starts at 5%: where that is not one of the hotel's rates the
// list showed its first rate (0%), 5% was sent, and the charge was refused.
// No imports, so scripts/money-check.mjs can load it.

/** The form's rate when it is one of the hotel's rates, or the hotel's only
 *  rate; else "": nothing is picked until the desk picks one. */
export function pickedRate(rate: string, rates: readonly number[]): string {
  if (rates.length === 1) return String(rates[0])
  return rates.some((r) => String(r) === rate) ? rate : ""
}
