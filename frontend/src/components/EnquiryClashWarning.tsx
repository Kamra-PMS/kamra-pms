/** New booking: the open enquiries this booking would take the room from.
    The room was never held, so the desk may still book it - after ticking
    "Book it anyway". Kamra then marks those enquiries Room given away. */
import { useEffect, useState } from "react"
import { TriangleAlert } from "lucide-react"
import { enquiryClashes, type EnquiryClash } from "../lib/enquiries"
import { uiDateLocale, useT } from "../lib/i18n"
import { parseDate } from "../lib/stay"

export function stayDates(checkIn: string, checkOut: string): string {
  const fmt = (s: string) =>
    parseDate(s)?.toLocaleDateString(uiDateLocale(), { day: "numeric", month: "short" }) ?? s
  return `${fmt(checkIn)} - ${fmt(checkOut)}`
}

/** Clashes for a stay; [] while loading, on error, or with nothing to check. */
export function useEnquiryClashes(args: {
  room_type: string
  check_in_date: string
  check_out_date: string
  room?: string
  exclude?: string
  off?: boolean
}): EnquiryClash[] {
  const [clashes, setClashes] = useState<EnquiryClash[]>([])
  const { room_type, check_in_date, check_out_date, room, exclude, off } = args
  useEffect(() => {
    setClashes([])
    if (off || !room_type || !check_in_date || !check_out_date || check_out_date <= check_in_date) return
    let live = true
    const timer = setTimeout(() => {
      enquiryClashes({ room_type, check_in_date, check_out_date, room: room || undefined, exclude })
        .then((r) => { if (live) setClashes(r.clashes) })
        .catch(() => {}) // a warning only: never stop a booking because it failed
    }, 300)
    return () => { live = false; clearTimeout(timer) }
  }, [room_type, check_in_date, check_out_date, room, exclude, off])
  return clashes
}

export function EnquiryClashWarning(props: {
  clashes: EnquiryClash[]
  roomNumber?: string
  checked: boolean
  onChange: (checked: boolean) => void
}) {
  const { t } = useT()
  if (props.clashes.length === 0) return null
  return (
    <div role="alert" className="space-y-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2.5 text-sm text-amber-900">
      <p className="flex items-center gap-1.5 font-semibold">
        <TriangleAlert className="size-4 shrink-0" aria-hidden />
        {props.clashes.some((c) => c.reason === "room") && props.roomNumber
          ? t("Room {n} has an enquiry for these dates", { n: props.roomNumber })
          : t("Enquiries are waiting for the last rooms of this type")}
      </p>
      <ul className="space-y-0.5">
        {props.clashes.map((c) => (
          <li key={c.name}>
            {c.guest_name}
            {c.phone ? ` (${c.phone})` : ""} · {stayDates(c.check_in_date, c.check_out_date)}
            {c.room_number ? ` · ${t("Room {n}", { n: c.room_number })}` : ""}
          </li>
        ))}
      </ul>
      <label className="flex items-center gap-2 font-medium">
        <input type="checkbox" checked={props.checked} onChange={(e) => props.onChange(e.target.checked)} />
        {t("Book it anyway (call the guest to say the room is gone)")}
      </label>
    </div>
  )
}
