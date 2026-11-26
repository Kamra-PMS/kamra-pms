import { frappeFetch } from "./api"

/** RR4 deliberately bypasses call(): guest data and writes must never enter
 * the shared browser's offline cache or replay queue. */
export type RegistrationState = "draft" | "exported" | "accepted" | "rejected"
export type BatchState = RegistrationState | "partial"
export type RegisterError = { field: string; code: string; message: string }
export interface Registration {
  name: string
  registration_id: string
  revision: number
  property: string
  reservation: string
  source_key: string
  full_name: string
  identity_type: string
  identity_number: string
  nationality: string
  room: string
  check_in: string
  current_address: string
  current_country: string
  occupation: string
  arrived_from: string
  arrived_from_country: string
  departing_to: string
  departing_to_country: string
  completion_due_at: string | null
  completion_overdue?: boolean
  state: RegistrationState
  errors: RegisterError[]
}
export interface BatchRow {
  registration: string
  revision: number
  full_name: string
  room: string
  check_in: string
  outcome: "pending" | "accepted" | "rejected"
  reason_code?: string
}
export interface RR4Batch {
  name: string
  status: BatchState
  revision: number
  created_at: string
  start_date?: string
  end_date?: string
  rows: BatchRow[]
}
export interface RR4Register {
  property: string
  start_date: string
  end_date: string
  capabilities: { can_edit: boolean; can_manage: boolean; can_configure_schedule?: boolean }
  export_gate: { allowed: boolean; reasons: string[] }
  schedule: { mode: "weekly" | "registrar"; instruction: string; due_at: string | null; revision?: number }
  rows: Registration[]
  batches: RR4Batch[]
  summary: Record<string, unknown>
}
export type RegistrationValues = Pick<Registration,
  "full_name" | "identity_type" | "identity_number" | "nationality" |
  "current_address" | "current_country" | "occupation" | "arrived_from" |
  "arrived_from_country" | "departing_to" | "departing_to_country">
export type RowOutcome = {
  registration: string
  outcome: "accepted" | "rejected"
  reason_code: string
}

async function request<T>(action: string, values: Record<string, unknown>): Promise<T> {
  const result = await frappeFetch<{ message: T }>(`/api/method/kamra.rr4.${action}`, {
    method: "POST",
    body: JSON.stringify(values),
    cache: "no-store",
  })
  return result.message
}
export const rr4Api = {
  register: (property: string, start_date: string, end_date: string) =>
    request<RR4Register>("get_register", { property, start_date, end_date }),
  registration: (name: string) => request<Registration>("get_registration", { name }),
  save: (name: string, expected_revision: number, values: RegistrationValues) =>
    request<Registration>("save_registration", { name, expected_revision, values }),
  sync: (reservation: string) => request<unknown>("sync_reservation", { reservation }),
  syncRange: (property: string, start_date: string, end_date: string) =>
    request<{ reservations: number; created: number }>("sync_range", { property, start_date, end_date }),
  createBatch: (property: string, start_date: string, end_date: string, rows: Registration[]) =>
    request<RR4Batch>("create_batch", {
      property, start_date, end_date,
      registrations: rows.map(({ name, revision }) => ({ name, revision })),
    }),
  exportBatch: (batch: string, expected_revision: number) =>
    request<unknown>("export_batch", { batch, expected_revision }),
  recordResult: (batch: string, expected_revision: number, outcomes: RowOutcome[], evidence_confirmed: boolean) =>
    request<RR4Batch>("record_result", { batch, expected_revision, outcomes, evidence_confirmed }),
  saveSchedule: (property: string, expected_revision: number, mode: "weekly" | "registrar", instruction: string, due_at: string | null) =>
    request<unknown>("save_schedule", { property, expected_revision, mode, instruction, due_at }),
  correction: (registration: string, expected_revision: number) =>
    request<Registration>("create_correction", { registration, expected_revision }),
}
export type RR4Api = typeof rr4Api

export function readyForReview(row: Registration): boolean {
  return row.state === "draft" && row.errors.length === 0
}
export function selectedReadyRows(rows: Registration[], names: ReadonlySet<string>): Registration[] {
  return rows.filter((row) => names.has(row.name) && readyForReview(row))
}
export function canExport(batch: RR4Batch | null, register: RR4Register | null): boolean {
  return !!batch && !!register && register.capabilities.can_manage && register.export_gate.allowed &&
    batch.status === "draft" && batch.rows.length > 0
}
export function editableValues(row: Registration): RegistrationValues {
  return {
    full_name: row.full_name || "", identity_type: row.identity_type || "",
    identity_number: row.identity_number || "", nationality: row.nationality || "",
    current_address: row.current_address || "", current_country: row.current_country || "",
    occupation: row.occupation || "", arrived_from: row.arrived_from || "",
    arrived_from_country: row.arrived_from_country || "", departing_to: row.departing_to || "",
    departing_to_country: row.departing_to_country || "",
  }
}
export function validRange(start: string, end: string): boolean {
  const validDate = (value: string) => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
    const date = new Date(value + "T00:00:00Z")
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
  }
  return validDate(start) && validDate(end) && start <= end
}
/** Values are the hotel's wall clock. Do not shift them through the desk's
 * browser timezone, UTC, or the financial business date. */
export function localStamp(value: string | null | undefined, language = "th"): string {
  if (!value) return "—"
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?/.exec(value)
  if (!match) return "—"
  const [, year, month, day, time] = match
  const displayYear = language === "th" ? Number(year) + 543 : year
  return `${day}/${month}/${displayYear}${time ? ` ${time}` : ""}`
}
export function localToday(now = new Date()): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Bangkok", year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(now)
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? ""
  return `${part("year")}-${part("month")}-${part("day")}`
}
export function statusText(status: BatchState, language = "th"): string {
  const labels: Record<BatchState, [string, string]> = {
    draft: ["ฉบับร่าง", "Draft"],
    exported: ["ส่งออกแล้ว · รอยืนยันผล", "Exported · result pending"],
    accepted: ["ผู้จัดการยืนยันว่ารับแล้ว", "Manager-confirmed accepted"],
    rejected: ["ไม่รับ · ต้องแก้ไข", "Rejected · correction needed"],
    partial: ["รับบางรายการ · ตรวจผลรายคน", "Partially accepted · review rows"],
  }
  return labels[status]?.[language === "th" ? 0 : 1] ?? status
}


/** Preparation issues name the missing field, never its personal value. */
export function registrationIssueText(issue: RegisterError, language = "th"): string {
  const labels: Record<string, [string, string]> = {
    registration_id: ["รหัสทะเบียน", "Registration reference"], property: ["โรงแรม", "Property"],
    reservation: ["การจอง", "Reservation"], revision: ["รุ่นข้อมูล", "Record revision"],
    full_name: ["ชื่อและนามสกุล", "Full name"], nationality: ["สัญชาติ", "Nationality"],
    identity_type: ["ประเภทเอกสาร", "Document type"], identity_number: ["เลขเอกสาร", "Document number"],
    room: ["ห้องพัก", "Room"], check_in: ["เวลาเข้าพักจริง", "Actual arrival"],
    current_address: ["ที่อยู่ปัจจุบัน", "Current address"], current_country: ["ประเทศที่อยู่ปัจจุบัน", "Current country"],
    occupation: ["อาชีพ", "Occupation"], arrived_from: ["มาจากที่ใด", "Arrived from"],
    arrived_from_country: ["ประเทศที่มา", "Origin country"], departing_to: ["จะไปที่ใด", "Departing to"],
    departing_to_country: ["ประเทศที่จะไป", "Destination country"],
  }
  const reasons: Record<string, [string, string]> = {
    required: ["กรุณาระบุข้อมูล", "This information is required."],
    invalid_control_character: ["ลบอักขระควบคุมที่ไม่รองรับ", "Remove unsupported control characters."],
    unsafe_spreadsheet_text: ["ตรวจข้อความที่อาจถูกตีความเป็นสูตรในตาราง", "Review text that a spreadsheet could interpret as a formula."],
    invalid_revision: ["ข้อมูลรุ่นไม่ถูกต้อง กรุณาโหลดใหม่", "Reload this record's revision."],
    invalid_timestamp: ["ตรวจวันเวลาเข้าพักจริงและเขตเวลา", "Check the actual arrival time and its timezone."],
    identity_redacted_or_incomplete: ["ไม่มีเลขเอกสารฉบับเต็ม กรุณาตรวจนโยบายเก็บข้อมูล", "The full document number is unavailable; check the retention policy."],
    thai_identity_length: ["เลขบัตรประชาชนไทยต้องมี 13 หลัก", "A Thai identity number must contain 13 digits."],
    source_unavailable: ["ไม่พบผู้พักที่เข้าพักจริง กรุณาตรวจการเช็กอินและรายชื่อ", "The actual guest is unavailable; check arrival and occupants."],
    privacy_erased: ["ข้อมูลถูกลบตามนโยบายความเป็นส่วนตัว", "The data was erased under the privacy policy."],
  }
  const index = language === "th" ? 0 : 1
  const field = labels[issue.field]?.[index]
  const reason = reasons[issue.code]?.[index] || issue.message
  return field ? `${field}: ${reason}` : reason
}
