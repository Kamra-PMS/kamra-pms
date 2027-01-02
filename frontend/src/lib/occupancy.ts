/** Party-size limits shared by the public booking screens.
 *
 * Both the property page and a single listing have to stop a guest asking for
 * more people than the room can sleep - the booking refuses it on submit
 * (Reservation.validate_occupancy), and a guest who gets a price first and a
 * refusal afterwards has been wasted. The rule lived in both screens; it lives
 * here so a correction reaches both.
 */

export interface RoomCapacity {
  adults_capacity: number
  children_capacity: number
  max_total_occupants?: number
  /** Beds the house will add to a let room by arrangement. */
  max_extra_beds?: number
}

/** Hold a guest count inside its floor and, when there is one, its cap. */
export function clampGuests(value: number, floor: number, cap: number) {
  const n = Number.isFinite(value) ? value : floor
  const atLeast = Math.max(floor, n)
  return cap > 0 ? Math.min(atLeast, cap) : atLeast
}

/** The count a box holds after a keystroke, or null while it is empty or
 * half-typed. To change 1 to 2 on a touch keyboard staff delete the 1 first;
 * snapping the empty box straight back to 1 made 2 impossible to type, so an
 * empty box waits and the count is only held inside its limits. */
export function typedCount(text: string, floor: number, cap: number): number | null {
  const s = text.trim()
  if (!s) return null
  const n = Number(s)
  return Number.isFinite(n) ? clampGuests(Math.trunc(n), floor, cap) : null
}

/** What the roomiest of these room types can sleep.
 *
 * A property page lists several and the guest has not picked one yet, so the
 * largest bounds the search - capping at the smallest would block a party a
 * bigger room could take. One room type with no capacity set means no cap at
 * all, since a stated limit of zero is "unset", not "nobody".
 */
export function maxCapacity(
  roomTypes: RoomCapacity[] | undefined,
  field: keyof RoomCapacity,
) {
  const caps = (roomTypes || []).map((rt) => Number(rt[field]) || 0)
  return caps.length && caps.every((c) => c > 0) ? Math.max(...caps) : 0
}

/** The most guests of one kind a room of this type sleeps: its stated
 * occupancy. Guests above it are not more adults - they are extra guests by
 * arrangement, counted and priced on their own (over_capacity_guests, up to
 * the room type's max_extra_beds).
 *
 * A bigger party is still bookable - it splits across rooms and each one
 * carries its own count. A stated capacity of 0 means "unset", so it caps
 * nothing.
 */
export function sleeps(
  rt: RoomCapacity | undefined,
  kind: "adults" | "children",
) {
  return Number(rt?.[`${kind}_capacity`] || 0)
}

/** The max total occupants any single room type in the property can accommodate. */
export function singleRoomMaxCapacity(roomTypes: RoomCapacity[] | undefined): number {
  if (!roomTypes || roomTypes.length === 0) return 0
  const totals = roomTypes.map((rt) => {
    const total = Number(rt.max_total_occupants) || (Number(rt.adults_capacity) || 0) + (Number(rt.children_capacity) || 0)
    const extra = Number(rt.max_extra_beds) || 0
    return total + extra
  })
  return totals.length ? Math.max(...totals) : 0
}

/** What a saved booking is told about its meals: always the number on screen.
 * Left out when it equals the old one, "2 of 3 guests" on a booking where both
 * guests ate would read as "everyone", and the added guest would pay too. */
export function mealsToSend(meals: number, plan: string, current?: string | null) {
  return meals > 0 && plan !== current ? { meals, meal_plan: plan } : { meals }
}
