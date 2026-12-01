import { fmtAmount } from "./money"

export type VarianceStatus = "short" | "over" | "exact"

export function classifyVariance(variance: number): VarianceStatus {
  if (Math.abs(variance) <= 0.004) return "exact"
  return variance < 0 ? "short" : "over"
}

export function formatVarianceLabel(
  variance: number | null | undefined,
  t: (s: string, vars?: Record<string, string | number>) => string,
): { status: VarianceStatus; text: string; toneClass: string } | null {
  if (variance === null || variance === undefined || Number.isNaN(Number(variance))) {
    return null
  }
  const num = Math.round(Number(variance) * 100) / 100
  const status = classifyVariance(num)
  const absText = fmtAmount(Math.abs(num))
  if (status === "short") {
    return {
      status,
      text: t("Short {amount}", { amount: absText }),
      toneClass: "text-rose-700 bg-rose-50 border-rose-200",
    }
  }
  if (status === "over") {
    return {
      status,
      text: t("Over {amount}", { amount: absText }),
      toneClass: "text-amber-800 bg-amber-50 border-amber-200",
    }
  }
  return {
    status,
    text: t("Exact ({amount})", { amount: fmtAmount(0) }),
    toneClass: "text-emerald-700 bg-emerald-50 border-emerald-200",
  }
}

export function terminalDisplayName(
  terminal: string | null | undefined,
  isDefault: boolean | undefined,
  t: (s: string) => string,
): string {
  if (isDefault || !terminal || terminal === "Default") {
    return t("Unspecified terminal")
  }
  return terminal
}
