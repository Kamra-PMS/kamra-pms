export const APARTMENT_IMPORT_FIELDS = [
  "external_id", "room", "tenant_name", "start_date", "end_date", "billing_interval_months", "monthly_rent",
  "opening_due", "deposit_received", "deposit_reference", "baseline_date", "water", "electricity", "meter_reference",
]
const REQUIRED = ["external_id", "room", "tenant_name", "start_date", "end_date", "monthly_rent"]

/** Parse source cells as strings to preserve IDs and decimal amounts exactly. */
export function parseApartmentCSV(text: string): Record<string, string>[] {
  const rows: string[][] = []
  let row: string[] = [], cell = "", quoted = false
  const finish = () => { row.push(cell); if (row.some((value) => value.trim())) rows.push(row); row = []; cell = "" }
  for (let i = 0; i < text.length; i++) {
    const char = text[i]
    if (char === '"') {
      if (quoted && text[i + 1] === '"') { cell += '"'; i++ }
      else quoted = !quoted
    } else if (char === "," && !quoted) { row.push(cell); cell = "" }
    else if ((char === "\n" || char === "\r") && !quoted) { if (char === "\r" && text[i + 1] === "\n") i++; finish() }
    else cell += char
  }
  if (quoted) throw new Error("CSV has an unclosed quoted field.")
  finish()
  const headers = (rows.shift() || []).map((value, i) => (i === 0 ? value.replace(/^\uFEFF/, "") : value).trim())
  if (!headers.length || headers.some((value) => !value) || new Set(headers).size !== headers.length) throw new Error("CSV headers must be present, unique and nonempty.")
  if (headers.some((value) => !APARTMENT_IMPORT_FIELDS.includes(value))) throw new Error("CSV contains unsupported columns.")
  if (REQUIRED.some((value) => !headers.includes(value))) throw new Error("CSV is missing required contract columns.")
  if (!rows.length || rows.length > 100) throw new Error("Import requires 1 to 100 source rows.")
  return rows.map((values) => {
    if (values.length !== headers.length) throw new Error("CSV row width does not match its headers.")
    return Object.fromEntries(headers.map((key, i) => [key, values[i].trim()]))
  })
}

export function parseApartmentImport(text: string, filename: string): Record<string, unknown>[] {
  if (!/\.json$/i.test(filename)) return parseApartmentCSV(text)
  const rows: unknown = JSON.parse(text)
  if (!Array.isArray(rows) || !rows.length || rows.length > 100 || rows.some((row) => !row || typeof row !== "object" || Array.isArray(row))) throw new Error("Import requires a JSON array of 1 to 100 row objects.")
  return rows as Record<string, unknown>[]
}
