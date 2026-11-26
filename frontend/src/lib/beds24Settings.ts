/** The setup UI never requests Password fields or raw connection documents. */
export const BEDS24_CONNECTION_FIELDS = [
  "name", "provider", "property", "company", "external_property_id", "active",
  "beds24_timezone", "beds24_currency", "beds24_inventory_verified",
  "beds24_inbound_enabled", "beds24_poll_start", "sync_days",
  "last_push", "last_push_status", "last_full_sync",
]

export const isBeds24ITAdmin = (roles: readonly string[]) =>
  roles.some((role) => role === "System Manager" || role === "Administrator")

export const emptyBeds24Settings = () => ({
  external_property_id: "", beds24_timezone: "", beds24_poll_start: "",
  beds24_inventory_verified: 0, beds24_inbound_enabled: 0, active: 0, sync_days: 365,
  api_key: "", beds24_refresh_token: "", webhook_secret: "",
})

export type Beds24SettingsDraft = ReturnType<typeof emptyBeds24Settings>

export function beds24SettingsDraft(row: Record<string, unknown>): Beds24SettingsDraft {
  const draft = emptyBeds24Settings()
  // Never hydrate passwords, including masked values returned by older servers.
  for (const field of ["external_property_id", "beds24_timezone", "beds24_poll_start"] as const)
    draft[field] = String(row[field] ?? "")
  for (const field of ["beds24_inventory_verified", "beds24_inbound_enabled", "active"] as const)
    draft[field] = Number(row[field]) === 1 ? 1 : 0
  draft.sync_days = Number(row.sync_days) || 365
  return draft
}

export function beds24SettingsPayload(draft: Beds24SettingsDraft, property: string, company: string) {
  const payload: Record<string, string | number> = {
    provider: "Beds24", property, company,
    external_property_id: draft.external_property_id.trim(),
    beds24_timezone: draft.beds24_timezone.trim(),
    beds24_poll_start: draft.beds24_poll_start.trim(),
    beds24_inventory_verified: draft.beds24_inventory_verified,
    beds24_inbound_enabled: draft.beds24_inbound_enabled,
    active: draft.active, sync_days: draft.sync_days,
  }
  for (const field of ["api_key", "beds24_refresh_token", "webhook_secret"] as const)
    if (draft[field]) payload[field] = draft[field]
  return payload
}
