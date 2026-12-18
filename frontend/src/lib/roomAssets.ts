/** Room assets: the hotel's own rooms x items sheet (kamra.room_assets). */
import { call, postRaw, serverError } from "./api"

export interface AssetItem {
  name: string
  item_name: string
  group_name: string | null
  sort_order: number
}

export interface AssetRoom {
  name: string
  room_number: string
  room_type: string
  floor: string | null
}

export interface LastCount {
  name: string
  status: "All present" | "Items missing" | "Settled"
  counted_by_name: string
  counted_on: string
  /** item -> how many were short on that count */
  short: Record<string, number>
}

export interface AssetSheet {
  items: AssetItem[]
  rooms: AssetRoom[]
  /** room -> item -> how many the room holds */
  quantities: Record<string, Record<string, number>>
  last_count: Record<string, LastCount>
  /** every room, to pick where an item goes */
  all_rooms: AssetRoom[]
  /** today's departures on the sheet: the rooms housekeeping counts */
  to_count: ToCount[]
  room_types: { name: string; room_type_name: string }[]
  /** room -> its guest's stay; only these rooms can be checked */
  stays: Record<string, Stay>
  can_edit: boolean
}

/** A room's current stay: the guest in it, or one who left in the last day. */
export interface Stay {
  reservation: string
  guest_name: string | null
  left: boolean
  /** housekeeping has checked the room's items for this stay */
  counted: boolean
}

export interface ToCount {
  room: string
  room_number: string
  reservation: string
  guest_name: string | null
  /** the guest has checked out already */
  left: boolean
  counted: boolean
}

export interface CountItem extends AssetItem {
  expected: number
  last_counted: number | null
}

export interface RoomList {
  room: string
  room_number: string
  /** false: the room is not on the sheet, so there is nothing to count */
  on_sheet: boolean
  /** null: no guest has checked in, so the list is only viewed */
  stay: Stay | null
  items: CountItem[]
  last_count: { counted_on: string; status: string } | null
}

export interface MissingItem {
  line: string
  item_name: string
  group_name: string | null
  expected: number
  counted: number
  short: number
  decision: "Charged" | "Not charged" | null
  amount: number
}

export interface StayAssetCheck {
  enabled: boolean
  room_number?: string | null
  /** the property wants the room counted before this guest leaves */
  required?: boolean
  request?: {
    task: string
    status: "Waiting" | "Taken"
    by: string | null
    /** phone alerts, when the property has them on and nobody has taken it */
    alerts?: { sent: number; of: number; phones: number; unanswered: boolean } | null
  } | null
  can_skip?: boolean
  count?: {
    name: string
    status: string
    counted_on: string
    counted_by: string
    items: number
    missing: MissingItem[]
  } | null
}

export const requestRoomCheck = (reservation: string) =>
  call("kamra.room_assets.request_room_check", { reservation })

/** Items in their groups, each group where its first item sits, so an item
 * added later still lands under its own heading. A blank group is "". */
export function groupItems<T extends AssetItem>(items: T[]): { group: string; items: T[] }[] {
  const out: { group: string; items: T[] }[] = []
  for (const item of items) {
    const group = (item.group_name || "").trim()
    const at = out.find((g) => g.group.toLowerCase() === group.toLowerCase())
    if (at) at.items.push(item)
    else out.push({ group, items: [item] })
  }
  return out
}

export const assetSheet = (property: string) =>
  call<AssetSheet>("kamra.room_assets.asset_sheet", { property })

export const roomsToCount = (property: string) =>
  call<ToCount[]>("kamra.room_assets.rooms_to_count", { property })

export const roomAssetList = (room: string) =>
  call<RoomList>("kamra.room_assets.room_asset_list", { room })

export const recordRoomCount = (room: string, counts: Record<string, number>, task?: string) =>
  call<{ count: string; status: string; missing: string[] }>(
    "kamra.room_assets.record_room_count",
    { room, counts, task: task || null },
  )

export const stayAssetCheck = (reservation: string) =>
  call<StayAssetCheck>("kamra.room_assets.stay_asset_check", { reservation })

export const settleMissingItem = (
  count: string,
  line: string,
  charge: boolean,
  confirmed: boolean,
  amount?: number | null,
) =>
  call<{ status: string; decision: string }>("kamra.room_assets.settle_missing_item", {
    count,
    line,
    charge: charge ? 1 : 0,
    confirmed: confirmed ? 1 : 0,
    amount: amount ?? null,
  })

/** Send the hotel's own Excel/CSV checklist to fill the sheet. */
export async function importAssetSheet(property: string, file: File) {
  const fd = new FormData()
  fd.append("file", file, file.name)
  fd.append("property", property)
  const res = await postRaw("/api/method/kamra.room_assets.import_asset_sheet", fd)
  const body = await res.text()
  if (!res.ok) throw new Error(serverError(Object.assign(new Error(), { status: res.status, body })))
  return (JSON.parse(body) as {
    message: { items: number; new_items: number; rooms: number; changed: number; unknown_rooms: string[] }
  }).message
}
