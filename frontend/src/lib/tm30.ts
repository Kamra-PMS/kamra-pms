import { frappeFetch, postRaw } from "./api"

export interface TM30Person {
  key: string
  reservation: string
  person_key: string
  name: string
  passport: string
  nationality: string
  nationality_state: "foreign" | "unknown"
  room: string
  arrived_at: string
  issues: string[]
  review_only: true
}
export interface TM30Review {
  property: string
  start_date: string
  end_date: string
  timezone: "Asia/Bangkok"
  rows: TM30Person[]
  excluded_counts?: Record<"thai" | "nationality_unknown" | "passport_missing_or_redacted" | "privacy_unavailable", number>
  can_view_sensitive: boolean
  export_gate: { allowed: false; code: string; review_only: true }
}

// Bypass call() and its offline cache/replay. No guest data in browser storage.
async function request<T>(method: string, values: object): Promise<T> {
  const result = await frappeFetch<{ message: T }>(`/api/method/kamra.tm30.${method}`, {
    method: "POST", body: JSON.stringify(values), cache: "no-store",
  })
  return result.message
}

export interface ExportConfirmation {
  key: string
  revision: string
  first_name?: string
  middle_name?: string
  last_name?: string
  gender?: string
  confirmed: boolean
}
export interface ConfirmationRequest {
  key: string
  revision: string
  reservation: string
  room: string
  name: string
  passport: string
  needs_name: boolean
  needs_gender: boolean
}
export interface OfficialPreflight {
  confirmation_requests?: ConfirmationRequest[]
  ready_count: number
  excluded_counts: Record<string, number>
  incomplete_counts: Record<string, number>
  allowed: boolean
}
export const tm30Api = {
  officialPreflight: (property: string, start_date: string, end_date: string, confirmations: ExportConfirmation[] = []) =>
    request<OfficialPreflight>("official_preflight", { property, start_date, end_date, confirmations }),
  review: (property: string, start_date: string, end_date: string) =>
    request<TM30Review>("get_review", { property, start_date, end_date }),
  person: (property: string, reservation: string, key: string, start_date: string, end_date: string) =>
    request<TM30Person>("get_person", { property, reservation, key, start_date, end_date }),
  exportExcel: async (property: string, start_date: string, end_date: string, official = false, confirmations: ExportConfirmation[] = []): Promise<void> => {
    const res = await postRaw(
      `/api/method/kamra.tm30.${official ? "export_official" : "export_excel"}`,
      { property, start_date, end_date, ...(official ? { confirmations } : {}) },
      "no-store",
    )
    if (res.status === 401) {
      window.dispatchEvent(new CustomEvent("kamra:auth-error", { detail: { status: 401 } }))
      throw new Error("tm30_access_denied")
    }
    if (!res.ok) {
      let code = "tm30_export_failed"
      try {
        const body = await res.json() as { _server_messages?: string; exc_type?: string }
        if (body._server_messages) {
          const parsed = JSON.parse(body._server_messages) as string[]
          const first = parsed[0] ? JSON.parse(parsed[0]) as { message?: string } : null
          if (first?.message) code = first.message
        }
      } catch { /* ignore */ }
      throw new Error(code)
    }
    const blob = await res.blob()
    if (official) {
      const magic = new Uint8Array(await blob.slice(0, 8).arrayBuffer())
      if (Array.from(magic).join(",") !== "208,207,17,224,161,177,26,225") throw new Error("tm30_export_failed")
    }
    const url = URL.createObjectURL(blob)
    const a = document.createElement("a")
    const safeProp = property.replace(/[^A-Za-z0-9._-]+/g, "_").replace(/^[._-]+|[._-]+$/g, "") || "property"
    a.href = url
    a.download = official ? `tm30-upload-${safeProp}-${start_date}.xls` : `tm30-${safeProp}-${start_date}-to-${end_date}.xlsx`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
}

export function bangkokToday(): string {
  const parts = new Intl.DateTimeFormat("en", { timeZone: "Asia/Bangkok", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date())
  const value = (type: string) => parts.find(p => p.type === type)!.value
  return `${value("year")}-${value("month")}-${value("day")}`
}
