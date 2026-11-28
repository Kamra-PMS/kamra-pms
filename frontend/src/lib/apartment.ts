/** Apartment dates are property-local calendar dates; end dates are exclusive. */
export const APARTMENT_BILLING_INTERVALS = [1, 6, 12] as const
export const APARTMENT_READ_ROLES = ["Front Desk", "Finance", "Revenue Manager", "Hotel Admin", "System Manager", "Administrator"]
export const APARTMENT_MANAGE_ROLES = ["Front Desk", "Finance", "Hotel Admin", "System Manager", "Administrator"]
export type ApartmentDepositEvent = "Receipt" | "Withheld" | "Applied" | "RefundConfirmed"

/** Missing or explicit negative capabilities never become grants from role names. */
export function apartmentDepositEvents(position: { can_manage?: boolean; can_approve_finance?: boolean; allowed_event_types?: unknown } | null, leaseStatus?: string): ApartmentDepositEvent[] {
  if (position?.can_manage !== true || !Array.isArray(position.allowed_event_types)) return []
  const known: ApartmentDepositEvent[] = ["Receipt", "Withheld", "Applied", "RefundConfirmed"]
  return known.filter((event) => position.allowed_event_types instanceof Array && position.allowed_event_types.includes(event)
    && (event === "Receipt" ? !leaseStatus || leaseStatus === "Active" : position.can_approve_finance === true))
}

export interface ApartmentRoom { name: string; room_number: string; room_type: string }
export interface ApartmentOptions {
  rooms: ApartmentRoom[]
  currency: string
  currency_symbol: string
  can_manage: boolean
  today?: string
}
export interface ApartmentPeriod { period_start: string; period_end: string; due_date: string; amount: string }
export interface ApartmentSchedule {
  start_date: string
  end_date: string
  term_end?: string
  billing_interval_months: number
  monthly_rent: string
  schedule: ApartmentPeriod[]
  total: string
  proration_basis?: string
}
export interface ApartmentLease {
  name: string
  property: string
  room: string
  room_number: string
  room_type: string
  tenant_name: string
  start_date: string
  end_date: string
  effective_end_date: string
  status: "Active" | "Handover Pending" | "Closed" | "Released"
  billing_interval_months: number
  monthly_rent: string
  room_block: string
  release_reason?: string
  released_by?: string
  released_on?: string
  close_date?: string
  ready_date?: string
  original_start_date?: string
  original_end_date?: string
  close_reason?: string
  ready_reason?: string
  holds_until_handover?: boolean
}
export interface ApartmentHistory {
  action: string
  date?: string
  reason?: string
  recorded_by?: string
  recorded_at?: string
  old_room?: string
  new_room?: string
  old_end_date?: string
  new_end_date?: string
  previous_room?: string
  room?: string
  move_date?: string
  previous_end_date?: string
  end_date?: string
  close_date?: string
  ready_date?: string
}
export interface ApartmentLeaseDetail extends ApartmentLease {
  schedule: ApartmentPeriod[]
  schedule_total: string
  history?: ApartmentHistory[]
  occupancy_segments?: ApartmentOccupancySegment[]
  pending_unit_handovers?: ApartmentOccupancySegment[]
}

export interface ApartmentOccupancySegment {
  room: string
  from_date: string
  to_date: string
  room_block: string
  handover_status?: "Current" | "Pending" | "Ready"
  vacated_on?: string
  ready_date?: string
  ready_reason?: string
  ready_by?: string
  ready_on?: string
}

/** Server-labelled prior rooms remain blocked independently of the current room. */
export function apartmentPendingUnits(detail: ApartmentLeaseDetail): ApartmentOccupancySegment[] {
  return (detail.pending_unit_handovers ?? detail.occupancy_segments ?? [])
    .filter((segment) => segment.handover_status === "Pending")
}

export function apartmentAmount(value: string): string {
  const [whole, fraction = "00"] = value.split(".")
  return `${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${fraction.padEnd(2, "0")}`
}
export interface ApartmentDraft {
  property: string
  room: string
  tenant_name: string
  start_date: string
  end_date: string
  monthly_rent: string
  billing_interval_months: number
  term_months?: number
}

export function isApartmentDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || Number(value.slice(0, 4)) < 1) return false
  const at = new Date(`${value}T00:00:00Z`)
  return Number.isFinite(at.getTime()) && at.toISOString().slice(0, 10) === value
}

function shiftApartmentDate(value: string, days: number): string {
  if (!isApartmentDate(value)) return ""
  const [year, month, day] = value.split("-").map(Number)
  const at = new Date(Date.UTC(year, month - 1, day + days))
  if (!Number.isFinite(at.getTime()) || at.getUTCFullYear() < 1 || at.getUTCFullYear() > 9999) return ""
  return at.toISOString().slice(0, 10)
}

export function apartmentInclusiveEnd(exclusiveEnd: string): string {
  return shiftApartmentDate(exclusiveEnd, -1)
}

export function apartmentExclusiveEnd(inclusiveEnd: string): string {
  return shiftApartmentDate(inclusiveEnd, 1)
}

/** Immediate date hint only. The server's term_end is used when saving. */
export function apartmentTermEnd(start: string, months: number): string {
  if (!isApartmentDate(start) || !Number.isSafeInteger(months) || months < 1) return ""
  const [year, month, day] = start.split("-").map(Number)
  const target = new Date(0)
  target.setUTCFullYear(year, month - 1 + months, 1)
  if (!Number.isFinite(target.getTime()) || target.getUTCFullYear() > 9999) return ""
  const last = new Date(target)
  last.setUTCMonth(last.getUTCMonth() + 1, 0)
  const lastDay = last.getUTCDate()
  target.setUTCDate(Math.min(day, lastDay))
  return target.toISOString().slice(0, 10)
}

export function apartmentDraftIssue(draft: ApartmentDraft): string | null {
  if (!draft.property || !draft.room || !draft.tenant_name.trim()) return "Select a room and enter the tenant name."
  if (!isApartmentDate(draft.start_date)) return "Enter a valid lease start date."
  const end = draft.term_months === undefined ? draft.end_date : apartmentTermEnd(draft.start_date, draft.term_months)
  if (!isApartmentDate(end) || end <= draft.start_date) return "The exclusive end date must be after the start date."
  if (!APARTMENT_BILLING_INTERVALS.includes(draft.billing_interval_months as 1 | 6 | 12)) return "Choose a billing interval of 1, 6 or 12 months."
  if (!/^\d+(\.\d{1,2})?$/.test(draft.monthly_rent) || !Number.isFinite(Number(draft.monthly_rent))) return "Enter a non-negative monthly rent with up to two decimal places."
  return null
}

/** Room and tenant are part of the reviewed draft, even though preview is pure. */
export function apartmentDraftKey(draft: ApartmentDraft): string {
  return JSON.stringify([
    draft.property, draft.room, draft.tenant_name.trim(), draft.start_date,
    draft.end_date, draft.term_months ?? null, draft.billing_interval_months, draft.monthly_rent,
  ])
}

export function apartmentPreviewParams(draft: ApartmentDraft): Record<string, unknown> {
  return {
    property: draft.property, start_date: draft.start_date,
    end_date: draft.term_months === undefined ? draft.end_date : "",
    billing_interval_months: draft.billing_interval_months,
    monthly_rent: draft.monthly_rent,
    ...(draft.term_months === undefined ? {} : { term_months: draft.term_months }),
  }
}

export function apartmentCreateParams(draft: ApartmentDraft, schedule: ApartmentSchedule, idempotencyKey: string): Record<string, unknown> {
  return {
    property: draft.property, room: draft.room, tenant_name: draft.tenant_name.trim(),
    start_date: schedule.start_date, end_date: schedule.term_end || schedule.end_date,
    billing_interval_months: schedule.billing_interval_months,
    monthly_rent: schedule.monthly_rent, idempotency_key: idempotencyKey,
  }
}
