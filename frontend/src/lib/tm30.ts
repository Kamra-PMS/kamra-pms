import { frappeFetch } from "./api"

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

export const tm30Api = {
  review: (property: string, start_date: string, end_date: string) =>
    request<TM30Review>("get_review", { property, start_date, end_date }),
  person: (property: string, reservation: string, key: string, start_date: string, end_date: string) =>
    request<TM30Person>("get_person", { property, reservation, key, start_date, end_date }),
  exportExcel: async (property: string, start_date: string, end_date: string): Promise<void> => {
    const token = (window as unknown as { csrf_token?: string }).csrf_token
    const res = await fetch("/api/method/kamra.tm30.export_excel", {
      method: "POST",
      credentials: "include",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        ...(token && token !== "None" ? { "X-Frappe-CSRF-Token": token } : {}),
      },
      body: JSON.stringify({ property, start_date, end_date }),
    })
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
    const url = URL.createObjectURL(blob)
    const a = document.createElement("a")
    a.href = url
    a.download = `tm30-${property}-${start_date}-to-${end_date}.xlsx`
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
