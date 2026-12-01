export interface CashChangeResult {
  valid: boolean
  amountMinor: number
  tenderedMinor: number | null
  changeMinor: number
  change: number
  insufficient: boolean
  decimals: number
}

const ZERO_DECIMAL_CURRENCIES = new Set([
  "JPY",
  "KRW",
  "VND",
  "IDR",
  "CLP",
  "PYG",
  "UGX",
  "RWF",
])

export function currencyDecimals(currency?: string | null): number {
  const code = (currency || "").trim().toUpperCase()
  return ZERO_DECIMAL_CURRENCIES.has(code) ? 0 : 2
}

export function toMinorUnits(raw: string | number, decimals = 2): number | null {
  if (raw === "" || raw === null || raw === undefined) return null
  const str = String(raw).trim()
  if (!str) return null
  const n = Number(str)
  if (!Number.isFinite(n)) return null
  const factor = 10 ** decimals
  return Math.round(n * factor)
}

export function fromMinorUnits(minor: number, decimals = 2): number {
  const factor = 10 ** decimals
  return minor / factor
}

export function computeCashChange(
  amountInput: string | number,
  tenderedInput: string | number,
  currency?: string | null,
): CashChangeResult {
  const decimals = currencyDecimals(currency)
  const amountMinor = toMinorUnits(amountInput, decimals)
  const tenderedMinor = toMinorUnits(tenderedInput, decimals)

  if (amountMinor === null || amountMinor <= 0) {
    return {
      valid: false,
      amountMinor: amountMinor ?? 0,
      tenderedMinor,
      changeMinor: 0,
      change: 0,
      insufficient: false,
      decimals,
    }
  }

  if (tenderedMinor === null) {
    return {
      valid: true,
      amountMinor,
      tenderedMinor: null,
      changeMinor: 0,
      change: 0,
      insufficient: false,
      decimals,
    }
  }

  if (tenderedMinor < 0 || tenderedMinor < amountMinor) {
    return {
      valid: false,
      amountMinor,
      tenderedMinor,
      changeMinor: 0,
      change: 0,
      insufficient: true,
      decimals,
    }
  }

  const changeMinor = tenderedMinor - amountMinor
  return {
    valid: true,
    amountMinor,
    tenderedMinor,
    changeMinor,
    change: fromMinorUnits(changeMinor, decimals),
    insufficient: false,
    decimals,
  }
}
