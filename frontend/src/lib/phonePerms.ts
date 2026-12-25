/*  Who may do what in the Phones app: the permission types of kamra.phones
    (Role Permission Manager). The role lists are only the fallback for a
    server that does not send them. Kept apart from the screens so the app
    shell can ask about emergency calls without loading them. */

import { useAuth } from "./auth"

const DESK = ["Front Desk", "Night Auditor", "Hotel Admin", "System Manager", "Administrator"]
const ADMIN = ["Hotel Admin", "System Manager", "Administrator"]
const MONEY = ["Finance", ...ADMIN]

export function usePhonePerms() {
  const { allowed } = useAuth()
  return {
    view: allowed("Phone Extension", "view_phones", DESK),
    handle: allowed("Phone Extension", "handle_room_phones", DESK),
    manage: allowed("Phone Extension", "manage_phones", ADMIN),
    calls: allowed("Phone Call", "view_calls", ["Finance", ...DESK]),
    settle: allowed("Phone Call", "settle_calls", MONEY),
    rates: allowed("Phone Rate", "manage_rates", MONEY),
    emergencies: allowed("Phone Emergency Call", "view_emergencies", DESK),
  }
}
