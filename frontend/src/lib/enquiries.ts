/** Room enquiries (kamra.enquiries): a guest's details kept without holding
    the room, listed together with the enquiry holds. New booking reads the clashes before booking it to someone else. */
import { call, getCurrentProperty } from "./api"

/** "On hold": a reservation that keeps its room until the hold ends; its
    `name` is the reservation */
export type EnquiryStatus = "Open" | "On hold" | "Room given away" | "Booked" | "Dropped" | "Expired"

export interface EnquiryClash {
  name: string
  guest_name: string
  phone: string | null
  room_type: string
  room: string | null
  room_number: string | null
  check_in_date: string
  check_out_date: string
  /** room: the picked room is the one asked for; type: the type runs short */
  reason: "room" | "type"
}

export interface Enquiry {
  name: string
  status: EnquiryStatus
  guest_name: string
  phone: string | null
  email: string | null
  source: string | null
  room_type: string
  room_type_name: string
  room: string | null
  room_number: string | null
  check_in_date: string
  check_out_date: string
  adults: number
  children: number
  note: string | null
  given_away: { reservation: string; guest_name: string; room_number: string | null } | null
  booked_as: string | null
  drop_reason: string | null
  /** On hold only: seconds until the room goes back on sale */
  hold_seconds_left?: number | null
  creation: string
}

export const saveEnquiry = (args: {
  guest_name: string
  phone?: string
  email?: string
  room_type: string
  room?: string
  check_in_date: string
  check_out_date: string
  adults: number
  children: number
  source?: string
  note?: string
}) =>
  call<{ ok: boolean; enquiry: string }>("kamra.enquiries.save_enquiry", {
    property: getCurrentProperty(),
    ...args,
  })

export const enquiryClashes = (args: {
  room_type: string
  check_in_date: string
  check_out_date: string
  room?: string
  exclude?: string
}) =>
  call<{ clashes: EnquiryClash[]; free: number | null }>("kamra.enquiries.enquiry_clashes", {
    property: getCurrentProperty(),
    ...args,
  })

export const listEnquiries = (status: EnquiryStatus | "all" = "Open") =>
  call<Enquiry[]>("kamra.enquiries.list_enquiries", { property: getCurrentProperty(), status })

export const dropEnquiry = (enquiry: string, reason?: string) =>
  call<{ ok: boolean }>("kamra.enquiries.drop_enquiry", { enquiry, reason })

export const markEnquiryBooked = (enquiry: string, reservation: string) =>
  call<{ ok: boolean }>("kamra.enquiries.mark_enquiry_booked", { enquiry, reservation })
