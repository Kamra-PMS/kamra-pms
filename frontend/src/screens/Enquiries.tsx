/** Front Desk → Enquiries: guests who asked about a room but have not booked.
    A saved enquiry never holds the room; one made with Hold as enquiry does,
    until its time runs out, and is confirmed or released from its reservation.
    Book one (New booking opens filled in and links
    the booking to it), or drop it. A room someone else booked shows as
    "Room given away" with who got it, so the desk knows to call the guest. */
import { useCallback, useEffect, useState } from "react"
import { Link, useOutletContext } from "react-router-dom"
import { MessageSquareText, Phone, RefreshCw } from "lucide-react"
import type { ShellContext } from "../AppShell"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import HoldCountdown from "../components/HoldCountdown"
import { stayDates } from "../components/EnquiryClashWarning"
import { dropEnquiry, listEnquiries, type Enquiry, type EnquiryStatus } from "../lib/enquiries"
import { serverError } from "../lib/resource"
import { nightsBetween } from "../lib/stay"
import { useT, t as translate } from "../lib/i18n"
import { cn } from "../lib/utils"

const TABS: (EnquiryStatus | "all")[] = ["Open", "On hold", "Room given away", "Booked", "Dropped", "Expired", "all"]
const TONE: Record<EnquiryStatus, "sky" | "amber" | "green" | "zinc"> = {
  Open: "sky",
  "On hold": "amber",
  "Room given away": "amber",
  Booked: "green",
  Dropped: "zinc",
  Expired: "zinc",
}

export default function Enquiries() {
  const { t } = useT()
  const { refreshKey, openBooking, canBook } = useOutletContext<ShellContext>()
  const [tab, setTab] = useState<EnquiryStatus | "all">("Open")
  const [rows, setRows] = useState<Enquiry[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [dropping, setDropping] = useState<string | null>(null)
  const [reason, setReason] = useState("")
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    listEnquiries(tab)
      .then((r) => { setRows(r); setError(null) })
      .catch((e) => setError(serverError(e)))
  }, [tab])
  useEffect(() => { load() }, [load, refreshKey])

  async function drop(name: string) {
    setBusy(true)
    try {
      await dropEnquiry(name, reason.trim() || undefined)
      setDropping(null)
      setReason("")
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  function book(e: Enquiry) {
    openBooking({
      room_type: e.room_type,
      room: e.room ?? undefined,
      room_number: e.room_number ?? undefined,
      date: e.check_in_date,
      nights: Math.max(1, nightsBetween(e.check_in_date, e.check_out_date) || 1),
      guest_name: e.guest_name,
      phone: e.phone ?? undefined,
      adults: e.adults,
      children: e.children,
      enquiry: e.name,
    })
  }

  return (
    <div className="min-w-0 space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">{t("Enquiries")}</h1>
          <p className="mt-0.5 text-sm text-zinc-500">
            {t("Guests who asked about a room but have not booked. A room on hold is kept until the hold ends. Any other room stays on sale, and whoever books it is warned first.")}
          </p>
        </div>
        <Button variant="outline" className="min-h-10" onClick={load} aria-label={t("Refresh")}>
          <RefreshCw className="size-4" />
        </Button>
      </div>

      <div className="flex flex-wrap gap-1.5" role="tablist">
        {TABS.map((s) => (
          <button
            key={s}
            role="tab"
            aria-selected={tab === s}
            onClick={() => setTab(s)}
            className={cn(
              "min-h-10 rounded-full border px-3 text-sm font-medium",
              tab === s ? "border-brand-600 bg-brand-600 text-white" : "border-zinc-200 bg-white text-zinc-700 hover:border-zinc-400",
            )}
          >
            {s === "all" ? t("All") : translate(s)}
          </button>
        ))}
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-700">{translate(error)}</div>
      )}

      {!rows ? (
        !error && <p className="text-sm text-zinc-400">{t("Loading…")}</p>
      ) : rows.length === 0 ? (
        <p className="rounded-xl border border-dashed border-zinc-300 p-8 text-center text-sm text-zinc-500">
          {t("No enquiries here. In New booking, use Hold as enquiry or Save as enquiry.")}
        </p>
      ) : (
        <ul className="space-y-2">
          {rows.map((e) => (
            <li key={e.name} className="rounded-xl border border-zinc-200 bg-white p-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-zinc-900">{e.guest_name}</span>
                    <Badge tone={TONE[e.status]}>{translate(e.status)}</Badge>
                    <span className="text-xs text-zinc-400">{e.name}</span>
                  </div>
                  <div className="mt-1 text-sm text-zinc-700">
                    {stayDates(e.check_in_date, e.check_out_date)} · {e.room_type_name}
                    {e.room_number ? ` · ${t("Room {n}", { n: e.room_number })}` : ""}
                    {" · "}
                    {t("{a} adults, {c} children", { a: String(e.adults), c: String(e.children) })}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-3 text-sm text-zinc-600">
                    {e.phone && (
                      <a href={`tel:${e.phone}`} className="inline-flex items-center gap-1 text-brand-700 hover:underline">
                        <Phone className="size-3.5" aria-hidden /> {e.phone}
                      </a>
                    )}
                    {e.email && <span>{e.email}</span>}
                    {e.note && (
                      <span className="inline-flex items-center gap-1">
                        <MessageSquareText className="size-3.5" aria-hidden /> {e.note}
                      </span>
                    )}
                  </div>
                  {e.hold_seconds_left != null && (
                    <p className="mt-1 text-sm font-medium text-amber-800">
                      <HoldCountdown key={e.hold_seconds_left} seconds={e.hold_seconds_left} />
                    </p>
                  )}
                  {e.given_away && (
                    <p className="mt-1 text-sm font-medium text-amber-800">
                      {t("Room given to {guest} ({ref}{room}). Call the guest to offer another room or dates.", {
                        guest: e.given_away.guest_name,
                        ref: e.given_away.reservation,
                        room: e.given_away.room_number ? `, ${t("Room {n}", { n: e.given_away.room_number })}` : "",
                      })}
                    </p>
                  )}
                  {e.booked_as && (
                    <p className="mt-1 text-sm text-emerald-700">{t("Booked as {ref}", { ref: e.booked_as })}</p>
                  )}
                  {e.drop_reason && <p className="mt-1 text-sm text-zinc-500">{e.drop_reason}</p>}
                </div>
                {e.status === "On hold" && (
                  <Link
                    to={`/reservations?open=${encodeURIComponent(e.name)}`}
                    className="inline-flex min-h-10 shrink-0 items-center rounded-lg border border-zinc-300 px-3 text-sm font-medium text-zinc-800 hover:bg-zinc-50"
                  >
                    {t("Confirm or release")}
                  </Link>
                )}
                {(e.status === "Open" || e.status === "Room given away") && (
                  <div className="flex shrink-0 gap-2">
                    {canBook && <Button onClick={() => book(e)}>{t("Book")}</Button>}
                    <Button variant="outline" onClick={() => { setDropping(e.name); setReason("") }}>
                      {t("Drop")}
                    </Button>
                  </div>
                )}
              </div>
              {dropping === e.name && (
                <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-zinc-100 pt-2">
                  <input
                    value={reason}
                    onChange={(ev) => setReason(ev.target.value)}
                    placeholder={t("Why (optional): booked elsewhere, no answer…")}
                    aria-label={t("Reason")}
                    className="min-h-10 min-w-0 flex-1 rounded-lg border border-zinc-300 px-3 text-sm"
                  />
                  <Button variant="outline" disabled={busy} onClick={() => setDropping(null)}>{t("Cancel")}</Button>
                  <Button disabled={busy} onClick={() => void drop(e.name)}>{t("Drop enquiry")}</Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
