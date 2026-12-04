// An amount typed by hand. Staff write amounts the way the property's
// screens print them, so in id-ID "15.000" is fifteen thousand: Number() read it
// as 15. Anything unclear is refused (null), never guessed. No imports, so
// scripts/money-check.mjs can load it.

/** The separators the locale prints, and the size of its middle digit groups
 *  (2 for Indian lakh grouping, otherwise 3). */
function separators(locale: string) {
  let parts: Intl.NumberFormatPart[]
  try {
    parts = new Intl.NumberFormat(`${locale || "en"}-u-nu-latn`).formatToParts(1234567.5)
  } catch {
    parts = new Intl.NumberFormat("en").formatToParts(1234567.5)
  }
  const whole = parts.filter((p) => p.type === "integer")
  return {
    group: parts.find((p) => p.type === "group")?.value ?? ",",
    decimal: parts.find((p) => p.type === "decimal")?.value ?? ".",
    middle: whole[1]?.value.length ?? 3,
  }
}

const literal = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")

/** `text` as a number above zero with at most `digits` decimals (the
 *  currency's), grouped as the locale groups or not grouped at all; else null. */
export function typedAmount(text: string, locale: string, digits: number): number | null {
  const { group, decimal, middle } = separators(locale)
  let s = text.trim()
  // keyboards type a plain space or apostrophe where the locale prints a special one
  if (/^\s$/.test(group)) s = s.replace(/\s/g, group)
  if (group === "’") s = s.replace(/'/g, group)

  const G = literal(group)
  const D = literal(decimal)
  const grouped = new RegExp(
    `^([1-9]\\d{0,2}(?:${G}\\d{3})+|[1-9]\\d{0,${middle - 1}}(?:${G}\\d{${middle}})*${G}\\d{3})(?:${D}(\\d+))?$`,
  ).exec(s)
  // without grouping, the locale's decimal mark or a plain point
  const plain = new RegExp(`^(\\d+)(?:(?:${D}|\\.)(\\d+))?$`).exec(s)
  const m = grouped ?? plain
  if (!m || (m[2]?.length ?? 0) > digits) return null
  const n = Number(`${m[1].split(group).join("")}.${m[2] ?? "0"}`)
  return Number.isFinite(n) && n > 0 ? n : null
}
