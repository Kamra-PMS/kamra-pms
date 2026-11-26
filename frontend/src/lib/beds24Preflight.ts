/** Only the non-sensitive result of a read-only Beds24 check reaches the UI. */
export type Beds24Preflight = {
  property_id: string
  property_name: string
  currency: string
  timezone: string
  mapped_rooms: number
  room_count: number
  read_only: true
  warnings: string[]
}

export function beds24PreflightResult(value: unknown): Beds24Preflight {
  const invalid = () => new Error("Beds24 preflight returned an incomplete response.")
  if (!value || typeof value !== "object") throw invalid()
  const row = value as Record<string, unknown>
  if (typeof row.property_id !== "string" && typeof row.property_id !== "number") throw invalid()
  const propertyId = String(row.property_id ?? "")
  if (row.read_only !== true || !/^\d+$/.test(propertyId)
    || !Number.isSafeInteger(Number(propertyId)) || Number(propertyId) <= 0
    || typeof row.property_name !== "string" || !row.property_name.trim()
    || typeof row.currency !== "string" || !/^[A-Z]{3}$/.test(row.currency)
    || typeof row.timezone !== "string" || !row.timezone.trim()
    || !Number.isInteger(row.mapped_rooms) || Number(row.mapped_rooms) < 0
    || !Number.isInteger(row.room_count) || Number(row.room_count) < 0) throw invalid()
  const warnings = Array.isArray(row.warnings)
    ? row.warnings.flatMap((warning) => {
      if (typeof warning === "string") return [warning]
      if (warning && typeof warning === "object"
        && typeof (warning as { message?: unknown }).message === "string")
        return [(warning as { message: string }).message]
      return []
    }) : []
  // Deliberately reconstruct this object: request headers, tokens and other
  // unexpected response properties are never retained or rendered.
  return {
    property_id: propertyId,
    property_name: row.property_name,
    currency: row.currency,
    timezone: row.timezone,
    mapped_rooms: Number(row.mapped_rooms),
    room_count: Number(row.room_count),
    read_only: true,
    warnings,
  }
}
