import { useCallback, useEffect, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { useRealtime } from "../lib/realtime"
import {
  BedDouble,
  CalendarDays,
  CreditCard,
  Fingerprint,
  FileText,
  LogIn,
  LogOut,
  ShieldCheck,
  Star,
  TriangleAlert,
  User,
  UserX,
} from "lucide-react"

import {
  acceptBookingRequest,
  amendStayConfirmed,
  call,
  confirmHold,
  declineBookingRequest,
  idDocumentImage,
  removeIdDocument,
  promoteWaitlist,
  changeWaitlistRoomType,
  reservationDetail,
  setLateArrival,
  verifyPrecheckin,
  type ReservationDetail as Detail,
} from "../lib/api"
import DeletePicture from "../components/DeletePicture"
import { IdDocumentField } from "../components/IdDocumentField"
import OwnIdQuestion, { type TakenId } from "../components/OwnIdQuestion"
import { listResource, serverError, updateResource, type Row } from "../lib/resource"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import CancelPanel from "../components/CancelPanel"
import NoShowDialog from "../components/NoShowDialog"
import ReinstatePanel from "../components/ReinstatePanel"
import ReverseCheckInPanel from "../components/ReverseCheckInPanel"
import LinkedRecords from "../components/LinkedRecords"
import DepositPanel from "../components/DepositPanel"
import SecurityDepositPanel from "../components/SecurityDepositPanel"
import RoomChangeDialog from "../components/RoomChangeDialog"
import CheckOutDialog from "../components/CheckOutDialog"
import CheckInDialog from "../components/CheckInDialog"
import StayInstructions from "../components/StayInstructions"
import StayRates from "../components/StayRates"
import ChangeGuestDialog from "../components/ChangeGuestDialog"
import EditableGuestName from "../components/EditableGuestName"
import ChangeSourceDialog from "../components/ChangeSourceDialog"
import { GuestCountRow } from "../components/GuestCountDialog"
import HoldCountdown from "../components/HoldCountdown"
import { useAuth } from "../lib/auth"
import { DELETE_ID } from "../lib/can"
import { stayRatesVersion } from "../lib/nightPrices"
import { cur, fmtAmount, moneyEps } from "../lib/money"
import { t as translate, tn, useUILanguage } from "../lib/i18n"

const inr = (n: number) =>
  `${cur()}` + fmtAmount(n || 0)

const STATUS_TONE: Record<string, string> = {
  Waitlist: "bg-amber-100 text-amber-800",
  Held: "bg-amber-100 text-amber-800",
  "Pending Payment": "bg-amber-100 text-amber-800",
  Confirmed: "bg-sky-100 text-sky-800",
  "Checked In": "bg-emerald-100 text-emerald-800",
  "Checked Out": "bg-zinc-200 text-zinc-700",
  Cancelled: "bg-rose-100 text-rose-800",
  "No Show": "bg-amber-100 text-amber-800",
}

function Card(props: {
  icon: React.ReactNode
  title: string
  action?: React.ReactNode
  children: React.ReactNode
}) {
  useUILanguage()
  return (
    <div className="rounded-xl border border-zinc-200 bg-white p-4">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm font-semibold text-zinc-700">
          <span className="text-zinc-400">{props.icon}</span>
          {translate(props.title)}
        </div>
        {props.action}
      </div>
      {props.children}
    </div>
  )
}

function Field(props: { label: string; value: React.ReactNode }) {
  useUILanguage()
  return (
    <div>
      <dt className="text-xs text-zinc-400">{translate(props.label)}</dt>
      <dd className="mt-0.5 text-sm text-zinc-800">{props.value || "-"}</dd>
    </div>
  )
}

/* The guest's ID for this stay: the photo, and whether a human has checked it
   against the person. The image is fetched through a role-gated endpoint, not
   linked by its /private/files/ URL - Frappe authorises that URL through the
   Reservation's doctype permissions, which this site's Custom DocPerm rows
   deny to Front Desk. Linking it would show the GM a photo and the desk a
   broken image. */
function IdentityCard({ d, reload }: { d: Detail; reload: () => void }) {
  useUILanguage()
  const mayDeleteId = useAuth().allowed(...DELETE_ID)
  const [img, setImg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [taken, setTaken] = useState<TakenId | null>(null)

  useEffect(() => {
    setImg(null)
    if (!d.id_document) return
    idDocumentImage(d.name).then((r) => setImg(r.data)).catch(() => setImg(null))
  }, [d.id_document, d.name])

  const verify = async () => {
    setBusy(true)
    setErr(null)
    try {
      await verifyPrecheckin(d.name)
      reload()
    } catch (e) {
      setErr(e instanceof Error ? translate(e.message) : String(e))
    } finally {
      setBusy(false)
    }
  }

  const open = d.status === "Confirmed" || d.status === "Checked In"

  return (
    <Card
      icon={<Fingerprint className="size-4" />}
      title={translate("Identity")}
      action={
        d.warnings.id_unverified ? (
          <Button variant="outline" disabled={busy} onClick={verify}>
            <ShieldCheck className="size-4" />{translate(" Verify identity")}</Button>
        ) : d.precheckin_verified_by ? (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700">
            <ShieldCheck className="size-3.5" />{translate("Verified by ")}{d.precheckin_verified_by.split("@")[0]}
          </span>
        ) : undefined
      }
    >
      <dl className="mb-3 grid grid-cols-2 gap-3">
        <Field label={translate("Pre-check-in")} value={d.precheckin_status} />
        <Field label={translate("ID captured by")} value={d.id_document_source} />
      </dl>
      {d.precheckin_details ? (
        <dl className="mb-3 grid grid-cols-2 gap-3">
          <Field label={translate("ID type")} value={d.precheckin_details.id_type} />
          <Field label={translate("ID number")} value={d.precheckin_details.id_number} />
          <Field label={translate("Nationality")} value={d.precheckin_details.nationality} />
          <Field label={translate("Gender")} value={d.precheckin_details.gender} />
          <Field label={translate("Date of birth")} value={d.precheckin_details.date_of_birth} />
          <Field label={translate("City")} value={d.precheckin_details.city} />
          <Field label={translate("Postal code")} value={d.precheckin_details.postcode} />
          <Field label={translate("Country")} value={d.precheckin_details.country} />
          <Field label={translate("Address")} value={d.precheckin_details.address_line} />
        </dl>
      ) : null}

      {img ? (
        <div className="relative w-fit">
          <img src={img} alt={translate("Guest ID document")}
            className="max-h-56 w-auto rounded-lg border border-zinc-200" />
          {mayDeleteId && <DeletePicture label={translate("Picture of the ID")} onProfile={d.id_on_profile}
            onDelete={async () => {
              await removeIdDocument(d.name)
              setImg(null)
              setTaken(null)
              reload()
            }} />}
        </div>
      ) : d.id_document ? (
        <p className="text-sm text-zinc-400">{translate("Loading the document…")}</p>
      ) : d.id_document_discarded ? (
        <p className="rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 text-xs text-zinc-500">{translate("ID document discarded at checkout, per this property's retention policy.")}</p>
      ) : open ? (
        <div className="space-y-2">
          {/* A warning, never a gate. The guest is standing here with a
              physical card; check-in works with or without this. */}
          <div className="flex items-start gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800">
            <TriangleAlert className="mt-px size-3.5 shrink-0" />{translate("No ID document on file - capture it at the counter.")}</div>
          <IdDocumentField
            method="kamra.api.upload_id_document"
            params={{ reservation: d.name }}
            uploaded={false}
            onUploaded={(saved) => {
              setTaken(saved ?? null)
              reload()
            }}
            label={translate("Photograph the guest's ID")}
          />
        </div>
      ) : null}

      {taken && (
        <div className="mt-3">
          <OwnIdQuestion reservation={d.name} guestName={d.guest?.full_name ?? ""} taken={taken} onSaved={reload}
            onAnswer={(answer) => setTaken((was) => was && { ...was, answer })} />
        </div>
      )}

      {err && (
        <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {translate(err)}
        </p>
      )}
    </Card>
  )
}

function todayLocal() {
  const d = new Date()
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, "0")
  const day = String(d.getDate()).padStart(2, "0")
  return `${y}-${m}-${day}`
}

export default function ReservationDetail({
  row,
  reload,
  onClose,
}: {
  row: Row
  reload: () => void
  onClose: () => void
}) {
  useUILanguage()
  const name = String(row.name)
  const [d, setD] = useState<Detail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [reinstated, setReinstated] = useState<string[]>([])
  const [reverseKeys, setReverseKeys] = useState<string | null>(null)
  const [changingRoom, setChangingRoom] = useState(false)
  const [changingGuest, setChangingGuest] = useState(false)
  const [changingSource, setChangingSource] = useState(false)
  const { allowed } = useAuth()
  const [declineReason, setDeclineReason] = useState("")

  const refresh = useCallback(() => {
    reservationDetail(name)
      .then(setD)
      .catch((e) => setError(serverError(e)))
  }, [name])

  useEffect(() => refresh(), [refresh])

  // A payment through the gateway lands server-side (webhook → folio save →
  // "kamra_changed"); re-fetch this booking when the property changes.
  useRealtime(refresh)

  // While a payment link is out and money is still due, also poll gently
  // (the socket may be down, e.g. behind the dev proxy) and re-check when
  // the tab regains focus - the guest often pays while staff wait.
  const linkPending =
    !!d?.deposit?.link_url && (d?.deposit?.due ?? 0) > moneyEps()
  useEffect(() => {
    if (!linkPending) return
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") refresh()
    }, 8000)
    const onVis = () => {
      if (document.visibilityState === "visible") refresh()
    }
    document.addEventListener("visibilitychange", onVis)
    return () => {
      clearInterval(timer)
      document.removeEventListener("visibilitychange", onVis)
    }
  }, [linkPending, refresh])

  // stay-date amend - re-seeded only when the stored dates change, so a
  // background refresh never wipes what staff are typing
  const [ci, setCi] = useState("")
  const [co, setCo] = useState("")
  const savedCi = d?.check_in_date
  const savedCo = d?.check_out_date
  useEffect(() => {
    if (savedCi) setCi(savedCi)
    if (savedCo) setCo(savedCo)
  }, [savedCi, savedCo])

  // editable special requests
  const [req, setReq] = useState<string>("")
  const [reqDirty, setReqDirty] = useState(false)
  const savedReq = d ? d.special_requests ?? "" : null
  useEffect(() => {
    if (savedReq !== null) {
      setReq(savedReq)
      setReqDirty(false)
    }
  }, [savedReq])
  const navigate = useNavigate()
  const [checkingOut, setCheckingOut] = useState(false)
  const [checkingIn, setCheckingIn] = useState(false)
  const [markingNoShow, setMarkingNoShow] = useState(false)
  const [groupNotice, setGroupNotice] = useState<string | null>(null)
  // a Held enquiry whose price moved since it was held: the desk picks one
  const [priceCheck, setPriceCheck] = useState<{ held: number; now: number } | null>(null)
  const confirmEnquiry = (reprice?: 0 | 1) =>
    act(async () => {
      const out = await confirmHold(name, reprice)
      setPriceCheck(out.price_changed ? { held: out.held_total ?? 0, now: out.current_total ?? 0 } : null)
    })

  function checkInGroup(group: NonNullable<Detail["group"]>) {
    if (!confirm(translate("Check in all {v0} waiting rooms of {v1}? Rooms with no room number get a free room of their type.", {
      v0: String(group.to_check_in), v1: group.group_name,
    }))) return
    act(async () => {
      const out = await call<{ results: { checked_in?: number; skipped?: string; error?: string }[] }>(
        "kamra.api.group_check_in", { group_booking: group.name })
      const done = out.results.filter((r) => r.checked_in).length
      const failed = out.results.filter((r) => r.skipped || r.error)
      setGroupNotice([
        translate("{v0} checked in", { v0: String(done) }),
        failed.length
          ? translate("{v0} skipped: {v1}", {
              v0: String(failed.length),
              v1: [...new Set(failed.map((r) => translate(r.skipped ?? r.error ?? "")))].join("; "),
            })
          : "",
      ].filter(Boolean).join(", "))
    })
  }

  async function act(fn: () => Promise<unknown>) {
    setBusy(true)
    setError(null)
    try {
      await fn()
      refresh()
      reload()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  if (!d)
    return (
      <p className="py-10 text-center text-sm text-zinc-400">
        {translate(error) ?? translate("Loading…")}
      </p>
    )

  const datesChanged = ci !== d.check_in_date || co !== d.check_out_date
  const money = d.money

  return (
    <div className="space-y-4">
            <LinkedRecords doctype="Reservation" name={String(row.name)} />
      {/* status + provenance */}
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={
            "rounded-full px-2.5 py-1 text-xs font-semibold " +
            (STATUS_TONE[d.status] ?? "bg-zinc-100 text-zinc-700")
          }
        >
          {translate(d.status)}
        </span>
        {d.booking_type && d.booking_type !== "Individual" && (
          <Badge>{translate(d.booking_type)}</Badge>
        )}
        {(d.direct_source || d.source) && <Badge>{d.direct_source || translate(d.source ?? "")}</Badge>}
        {d.channel && <Badge>{translate(d.channel)}</Badge>}
        {d.can_message && allowed("OTA Message", "write", ["Front Desk", "Hotel Admin"]) && (
          <Link to={`/channel-inbox?stay=${d.name}`} className="text-xs font-medium text-brand-700 hover:underline">
            {translate("Message guest")}
          </Link>
        )}
        {/* before check-in only, like Change guest */}
        {!["Checked In", "Checked Out", "Cancelled", "No Show"].includes(d.status) &&
          allowed("Reservation", "handle_stays", ["Front Desk", "Hotel Admin"]) && (
            <button
              type="button"
              className="text-xs font-medium text-brand-700 hover:underline"
              onClick={() => setChangingSource(true)}
            >{translate("Change source")}</button>
          )}
        {d.guest?.vip === 1 && (
          <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-800">
            <Star className="size-3" /> VIP
          </span>
        )}
        {d.guest?.blacklisted === 1 && <Badge tone="rose">{translate("Blacklisted")}</Badge>}
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {translate(error)}
        </div>
      )}

      {/* money - the question everyone asks first */}
      <Card
        icon={<CreditCard className="size-4" />}
        title={translate("Billing")}
        action={
          d.folio_name ? (
            <Link
              to={`/billing/${encodeURIComponent(d.folio_name)}`}
              onClick={onClose}
              className="text-xs font-medium text-brand-700 hover:underline"
            >{translate("Open folio →")}</Link>
          ) : undefined
        }
      >
        <div className="grid grid-cols-3 gap-3">
          <div>
            <div className="text-xs text-zinc-400">{translate("Total")}</div>
            <div className="text-lg font-semibold text-zinc-900">
              {inr(money.total)}
            </div>
          </div>
          <div>
            <div className="text-xs text-zinc-400">{translate("Paid")}</div>
            <div className="text-lg font-semibold text-emerald-700">
              {inr(money.paid)}
            </div>
          </div>
          <div>
            <div className="text-xs text-zinc-400">{translate("Balance due")}</div>
            <div
              className={
                "text-lg font-semibold " +
                (money.due > 0 ? "text-rose-600" : "text-zinc-400")
              }
            >
              {inr(money.due)}
            </div>
          </div>
        </div>
        {Number(money.refund_due ?? 0) > 0 && (
          <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">{translate("Refund due: ")}<span className="font-semibold">{inr(money.refund_due ?? 0)}</span>{" "}{translate("- the advance taken at booking, with no folio or fee against it.")}</div>
        )}
        <p className="mt-2 text-xs text-zinc-400">
          {money.source === "folio"
            ? translate("Live from the guest folio.")
            : money.source === "none"
              ? translate("The booking ended without a stay - nothing is owed.")
              : money.has_folio
                ? translate("Booking total; deposits sit on the guest folio and count at check-in.")
                : money.paid > 0
                  ? translate("Advance taken at booking; the rest is due at check-in.")
                  : translate("No payment yet - take a deposit below to secure the booking.")}
        </p>
      </Card>

      {d.deposit && (d.deposit.can_take || d.deposit.paid > 0) && (
        <DepositPanel
          reservation={d.name}
          deposit={d.deposit}
          guestPhone={d.guest?.phone}
          onChanged={() => refresh()}
        />
      )}

      {d.security_deposit && (
        <SecurityDepositPanel
          reservation={d.name}
          deposit={d.security_deposit}
          canStart={["Confirmed", "Checked In"].includes(d.status)}
          onChanged={() => {
            refresh()
            reload()
          }}
        />
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        {/* stay + dates (editable) */}
        <Card icon={<CalendarDays className="size-4" />} title={translate("Stay")}>
          <div className="grid grid-cols-2 gap-3">
            <label className="block">
              <span className="text-xs text-zinc-400">{translate("Check-in")}</span>
              <input
                type="date"
                value={ci}
                min={
                  // keep existing past check-in visible for in-house stays,
                  // but do not allow amending into an earlier past date
                  d.check_in_date && d.check_in_date < todayLocal()
                    ? d.check_in_date
                    : todayLocal()
                }
                disabled={!d.actions.can_amend}
                onChange={(e) => setCi(e.target.value)}
                className="mt-0.5 w-full rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm disabled:bg-zinc-50 disabled:text-zinc-400"
              />
            </label>
            <label className="block">
              <span className="text-xs text-zinc-400">{translate("Check-out")}</span>
              <input
                type="date"
                value={co}
                disabled={!d.actions.can_amend}
                onChange={(e) => setCo(e.target.value)}
                className="mt-0.5 w-full rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm disabled:bg-zinc-50 disabled:text-zinc-400"
              />
            </label>
          </div>
          {datesChanged && d.actions.can_amend && (
            <Button
              className="mt-3"
              disabled={busy}
              onClick={() =>
                act(() =>
                  amendStayConfirmed(name, ci, co, (p) =>
                    window.confirm(
                      translate("New dates re-price this stay: {v0} → {v1}", { v0: String(inr(p.current_amount)), v1: String(inr(p.new_amount)) }) +
                        ` (${p.difference >= 0 ? "+" : "−"}${inr(Math.abs(p.difference))}).` +
                        translate(" Confirm the new price with the guest?"),
                    ),
                  ),
                )
              }
            >
              {busy ? translate("Updating…") : translate("Update dates & re-price")}
            </Button>
          )}
          {d.status === "Confirmed" && (
            <label className="mt-3 flex items-start gap-2 text-sm text-zinc-700">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={Boolean(d.late_arrival)}
                disabled={busy}
                onChange={(e) => act(() => setLateArrival(name, e.target.checked))}
              />
              <span>{translate("Late arrival")}<span className="block text-xs text-zinc-400">{translate("The night audit holds this arrival as Due In instead of marking a no-show; the next audit decides.")}</span>
              </span>
            </label>
          )}
          <dl className="mt-3 grid grid-cols-2 gap-3">
            {d.is_day_use ? (
              <Field label={translate("Day-use hours")}
                value={d.planned_check_in_time && d.planned_check_out_time
                  ? `${d.planned_check_in_time}-${d.planned_check_out_time}`
                  : translate("Day use")} />
            ) : (
              <Field label={translate("Nights")} value={d.nights} />
            )}
            <Field
              label={translate("Guests")}
              value={`${tn(d.adults, "{n} adult", "{n} adults")}${
                d.children ? ` · ${d.children} child` : ""
              }`}
            />
            {d.eta && <Field label={translate("ETA")} value={d.eta} />}
            {d.night_rates && d.night_rates.length > 0 && (
              <Field
                label={translate("Confirmed rate / night")}
                value={
                  new Set(d.night_rates.map((n) => n.rate)).size === 1
                    ? inr(d.night_rates[0].rate)
                    : `${inr(Math.min(...d.night_rates.map((n) => n.rate)))}-${inr(
                        Math.max(...d.night_rates.map((n) => n.rate)),
                      )}`
                }
              />
            )}
            {d.precheckin_status && d.precheckin_status !== "Not Started" && (
              <Field label={translate("Pre-check-in")} value={d.precheckin_status} />
            )}
          </dl>
          <GuestCountRow
            className="mt-3 border-t border-zinc-100 pt-3"
            reservation={d.name}
            guests={d.guest_count}
            tellsNow={d.status === "Checked In" || (d.check_in_date ?? "") <= todayLocal()}
            canChange={["Confirmed", "Checked In"].includes(d.status) &&
              allowed("Reservation", "handle_stays", ["Front Desk", "Hotel Admin"])}
            onDone={() => { refresh(); reload() }}
          />
          <StayRates reservation={name} version={stayRatesVersion(d)} onSaved={() => { refresh(); reload() }} />
          {d.booked_check_out_date && (
            <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
              {translate("Left early: booked to {date}.", { date: d.booked_check_out_date })}
              {d.early_departure_reason ? ` ${d.early_departure_reason}` : ""}
            </p>
          )}
          {(d.occupants ?? []).length > 0 && (
            <div className="mt-3">
              <span className="text-xs text-zinc-400">{translate("In the room")}</span>
              <ul className="mt-1 space-y-0.5 text-sm">
                {(d.occupants ?? []).map((o, i) => (
                  <li key={i} className="flex flex-wrap justify-between gap-x-2">
                    <span className={o.left_at ? "text-zinc-400 line-through" : ""}>
                      {o.full_name}
                      {/* what the guest gave online or the desk typed; IDs stay on the registration card */}
                      <span className="block text-xs text-zinc-500 no-underline">
                        {[o.age != null ? translate("Age") + " " + o.age : null,
                          o.gender ? translate(o.gender) : null,
                          o.date_of_birth ? translate("Born {date}", { date: o.date_of_birth }) : null,
                          o.nationality, o.country, o.signed ? translate("Signed online") : null,
                        ].filter(Boolean).join(" · ")}
                      </span>
                    </span>
                    <span className="text-xs tabular-nums text-zinc-500">
                      {o.arrived_at ? translate("Arrived {time}", { time: o.arrived_at.slice(0, 16) }) : ""}
                      {o.left_at ? ` · ${translate("Left {time}", { time: o.left_at.slice(0, 16) })}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>

        {/* another guest on the booking: a question about the last one's ID goes away */}
        <IdentityCard key={d.guest?.name ?? ""} d={d} reload={refresh} />

        {/* room */}
        <Card
          icon={<BedDouble className="size-4" />}
          title={translate("Room")}
          action={
            d.status === "Confirmed" || d.status === "Checked In" ? (
              <button
                type="button"
                onClick={() => setChangingRoom(true)}
                className="text-xs font-medium text-brand-700 hover:underline"
              >
                {d.room ? translate("Change room") : translate("Assign room")}
              </button>
            ) : undefined
          }
        >
          <dl className="grid grid-cols-2 gap-3">
            <Field label={translate("Room type")} value={d.room_type_name ?? d.room_type} />
            <Field label={translate("Room")} value={d.room_number ?? d.room ?? "Unassigned"} />
            {d.meal_plan && <Field label={translate("Meal plan")} value={d.meal_plan_name || d.meal_plan} />}
            {d.rate_plan && <Field label={translate("Rate plan")} value={d.rate_plan} />}
          </dl>
          {!d.room && d.status === "Confirmed" && (
            <p className="mt-2 text-xs text-amber-600">{translate("No room assigned yet - use Assign room above before check-in.")}</p>
          )}
        </Card>

        {/* guest - connected to the journey */}
        <Card
          icon={<User className="size-4" />}
          title={translate("Guest")}
          action={
            <span className="flex items-center gap-3">
              {/* before check-in only: a different person arrived for the booking */}
              {!["Checked In", "Checked Out", "Cancelled", "No Show"].includes(d.status) &&
                allowed("Reservation", "handle_stays", ["Front Desk", "Hotel Admin"]) && (
                  <button
                    type="button"
                    className="text-xs font-medium text-brand-700 hover:underline"
                    onClick={() => setChangingGuest(true)}
                  >{translate("Change guest")}</button>
                )}
              {d.guest && (
                <Link
                  to={`/guests/${encodeURIComponent(d.guest.name)}`}
                  onClick={onClose}
                  className="text-xs font-medium text-brand-700 hover:underline"
                >{translate("Guest journey →")}</Link>
              )}
            </span>
          }
        >
          {d.guest ? (
            <dl className="grid grid-cols-2 gap-3">
              <Field
                label={translate("Name")}
                value={
                  <EditableGuestName
                    value={d.guest.full_name}
                    guestId={d.guest.name}
                    reservation={d.name}
                    editable={allowed("Guest", "handle_guests", ["Front Desk", "Hotel Admin"])}
                    onSaved={() => {
                      refresh()
                      reload()
                    }}
                  />
                }
              />
              <Field label={translate("Phone")} value={d.guest.phone} />
              {d.guest.email && <Field label={translate("Email")} value={d.guest.email} />}
              <Field
                label={translate("History")}
                value={
                  d.guest.stays > 0
                    ? `${tn(d.guest.stays, "{n} stay", "{n} stays")}${
                        d.guest.last_stay ? ` · last ${d.guest.last_stay}` : ""
                      }`
                    : "First stay"
                }
              />
            </dl>
          ) : (
            <p className="text-sm text-zinc-400">{translate("No linked guest profile.")}</p>
          )}
        </Card>

        {/* booker / company, when someone booked on the guest's behalf */}
        {(d.booker || d.company || d.travel_agent) && (
          <Card icon={<User className="size-4" />} title={translate("Booked by")}>
            <dl className="grid grid-cols-2 gap-3">
              {d.booker && (
                <>
                  <Field label={translate("Booker")} value={d.booker.name} />
                  <Field label={translate("Phone")} value={d.booker.phone} />
                  {d.booker.relation && (
                    <Field label={translate("Relation")} value={d.booker.relation} />
                  )}
                  {d.booker.contact_preference && (
                    <Field
                      label={translate("Send updates to")}
                      value={d.booker.contact_preference}
                    />
                  )}
                </>
              )}
              {d.company && <Field label={translate("Company")} value={d.company} />}
              {d.travel_agent && (
                <Field label={translate("Travel agent")} value={d.travel_agent} />
              )}
            </dl>
          </Card>
        )}
      </div>

      {/* special requests - editable */}
      <Card icon={<FileText className="size-4" />} title={translate("Special requests")}>
        <textarea
          value={req}
          onChange={(e) => {
            setReq(e.target.value)
            setReqDirty(true)
          }}
          placeholder={translate("Late check-in, high floor, allergies…")}
          className="w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
          rows={2}
        />
        {reqDirty && (
          <Button
            variant="outline"
            className="mt-2"
            disabled={busy}
            onClick={() =>
              act(() =>
                updateResource("Reservation", name, {
                  special_requests: req,
                }),
              )
            }
          >{translate("Save note")}</Button>
        )}
      </Card>

      {/* per-department instructions (Stay Instruction rows) */}
      <StayInstructions
        reservation={name}
        canAdd={!["Cancelled", "Checked Out", "No Show"].includes(d.status)}
      />

      {/* cancellation record, if any */}
      {d.cancellation && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <p className="font-semibold">{translate("Cancelled - ")}{d.cancellation.number}
          </p>
          <p className="mt-0.5">
            {d.cancellation.reason}
            {d.cancellation.fee > 0
              ? translate(" · fee {v0}", { v0: String(inr(d.cancellation.fee)) })
              : translate(" · no fee")}
            {d.cancellation.cancelled_on
              ? ` · ${d.cancellation.cancelled_on}`
              : ""}
          </p>
          <Link
            to={`/cancelled/${encodeURIComponent(name)}`}
            onClick={onClose}
            className="mt-1 inline-block font-medium text-rose-900 underline"
          >{translate("Cancellation letter")}</Link>
        </div>
      )}

      {(d.status === "Held" || d.status === "Pending Payment") && (
        <div className="rounded-xl border border-dashed border-amber-400 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <p className="font-semibold">
            {d.status === "Held" ? translate("Enquiry hold") : translate("Waiting for payment")}
            {d.hold_seconds_left != null && (
              <>
                {" · "}
                <HoldCountdown key={d.hold_seconds_left} seconds={d.hold_seconds_left} />
              </>
            )}
          </p>
          <p className="mt-0.5 text-xs">{translate("The room is kept for this guest until the hold ends. Then it is released and goes back on sale.")}</p>
          {priceCheck ? (
            <div className="mt-2 space-y-2">
              <p className="text-xs">
                {translate("The price changed since the hold: held {held}, today {now}.", {
                  held: inr(priceCheck.held), now: inr(priceCheck.now),
                })}
              </p>
              <div className="flex flex-wrap gap-2">
                <Button disabled={busy} onClick={() => confirmEnquiry(1)}>
                  {translate("Confirm at today's price")}
                </Button>
                <Button variant="outline" disabled={busy} onClick={() => confirmEnquiry(0)}>
                  {translate("Confirm at the held price")}
                </Button>
              </div>
            </div>
          ) : (
            <div className="mt-2 flex flex-wrap gap-2">
              <Button disabled={busy} onClick={() => confirmEnquiry()}>{translate("Confirm booking")}</Button>
              <Button
                variant="outline"
                className="text-rose-700"
                disabled={busy}
                onClick={() =>
                  act(() => call("kamra.api.cancel_reservation", {
                    reservation: name, reason: "Other", note: "Hold released by the desk",
                  }))
                }
              >{translate("Release hold")}</Button>
            </div>
          )}
        </div>
      )}

      {d.status === "Requested" && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <p className="font-semibold">{translate("Booking request - waiting for your answer")}</p>
          <p className="mt-0.5 text-xs">{translate("A request holds no room. Accepting checks availability again and takes a room; declining cancels it with no fee and tells the guest.")}</p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button disabled={busy} onClick={() => act(() => acceptBookingRequest(name))}>{translate("Accept")}</Button>
            <input
              value={declineReason}
              onChange={(e) => setDeclineReason(e.target.value)}
              placeholder={translate("Reason for declining")}
              className="min-w-0 flex-1 rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
            />
            <Button
              variant="outline"
              disabled={busy || !declineReason.trim()}
              onClick={() =>
                act(() => declineBookingRequest(name, declineReason.trim()))
              }
            >{translate("Decline")}</Button>
          </div>
        </div>
      )}

      {/* primary actions */}
      <div className="flex flex-wrap items-center gap-2 border-t border-zinc-200 pt-4">
        {d.status === "Waitlist" && (
          <WaitlistRoomType
            reservation={name}
            property={d.property}
            current={d.room_type ?? ""}
            busy={busy}
            act={act}
          />
        )}
        {d.status === "Waitlist" && (
          <Button
            disabled={busy}
            onClick={() =>
              act(async () => {
                await promoteWaitlist(name)
              })
            }
          >
            <LogIn className="size-4" />{translate(" Promote to a room")}</Button>
        )}
        {/* Adjacent to the button, never wired into it: can_check_in stays
            `status === "Confirmed" && room`. A stale or missing upload must
            not turn a real guest away at the counter. */}
        {d.actions.can_check_in && d.warnings.id_document_missing && (
          <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-xs font-medium text-amber-800">
            <TriangleAlert className="size-3.5" />{translate(" No ID document on file")}</span>
        )}
        {d.actions.can_check_in && (
          <Button disabled={busy} onClick={() => setCheckingIn(true)}>
            <LogIn className="size-4" />{translate(" Check in")}</Button>
        )}
        {d.group && d.group.to_check_in > 1 && (
          <Button variant="outline" disabled={busy} onClick={() => checkInGroup(d.group!)}>
            <LogIn className="size-4" />
            {translate("Check in whole group ({v0})", { v0: String(d.group.to_check_in) })}
          </Button>
        )}
        {groupNotice && (
          <span className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-medium text-emerald-800">
            {d.group?.group_name}: {groupNotice}
          </span>
        )}
        {d.status === "Checked In" && (d.checkin_backfill?.length ?? 0) > 0 && (
          <Button variant="outline" disabled={busy} onClick={() => setCheckingIn(true)}>
            <TriangleAlert className="size-4 text-amber-600" />
            Finish check-in ({d.checkin_backfill.length})
          </Button>
        )}
        {d.actions.can_no_show && (
          <Button variant="outline" className="text-rose-700" disabled={busy} onClick={() => setMarkingNoShow(true)}>
            <UserX className="size-4" />{translate("Mark no-show")}</Button>
        )}
        {d.actions.can_check_out && d.security_deposit?.blocks_checkout && (
          <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-xs font-medium text-amber-800">
            <ShieldCheck className="size-3.5" />{translate(" Security deposit still held - withhold or refund it")}</span>
        )}
        {d.actions.can_check_out && (
          <Button disabled={busy} onClick={() => setCheckingOut(true)}>
            <LogOut className="size-4" />{translate(" Check out")}</Button>
        )}
        {d.actions.can_reinstate && (
          <ReinstatePanel reservation={name} onDone={(w) => { setReinstated(w); refresh(); reload() }} />
        )}
        {d.actions.can_reverse_check_in && (
          <ReverseCheckInPanel reservation={name} onDone={(k) => { setReverseKeys(k); refresh(); reload() }} />
        )}
        {reverseKeys && (
          <div className="w-full rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            <p>{translate(reverseKeys)}</p>
          </div>
        )}
        {reinstated.length > 0 && (
          <div className="w-full space-y-1 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            {reinstated.map((w) => <p key={w}>{w}</p>)}
          </div>
        )}
        <Link
          to={`/grc/${encodeURIComponent(name)}`}
          onClick={onClose}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-sm font-medium text-zinc-600 hover:border-brand-600 hover:text-brand-700"
        >
          <FileText className="size-4" />{translate(" Registration card")}</Link>
      </div>

      {/* cancel flow (self-guards to Confirmed) */}
      {d.actions.can_cancel && (
        <CancelPanel
          row={row}
          reload={() => {
            refresh()
            reload()
          }}
        />
      )}
      {markingNoShow && (
        <NoShowDialog
          reservation={name}
          onClose={() => setMarkingNoShow(false)}
          onDone={() => {
            setMarkingNoShow(false)
            refresh()
            reload()
          }}
        />
      )}
      {checkingIn && (
        <CheckInDialog
          reservation={name}
          onClose={() => {
            setCheckingIn(false)
            refresh()
          }}
          onDone={() => {
            setCheckingIn(false)
            refresh()
            reload()
          }}
        />
      )}
      {checkingOut && (
        <CheckOutDialog
          reservation={name}
          onClose={() => setCheckingOut(false)}
          onDone={() => {
            setCheckingOut(false)
            refresh()
            reload()
          }}
          onOpenReservation={(resName) => {
            setCheckingOut(false)
            onClose()
            navigate("/", { state: { checkout: resName } })
          }}
        />
      )}
      {changingSource && (
        <ChangeSourceDialog
          reservation={d.name}
          property={d.property}
          source={d.source}
          directSource={d.direct_source}
          channel={d.channel}
          otaRef={d.ota_ref}
          onClose={() => setChangingSource(false)}
          onDone={() => {
            setChangingSource(false)
            refresh()
            reload()
          }}
        />
      )}
      {changingGuest && (
        <ChangeGuestDialog
          reservation={d.name}
          guestName={d.guest?.full_name ?? ""}
          guestPhone={d.guest?.phone}
          onlineCheckIn={["Submitted", "Verified"].includes(d.precheckin_status ?? "")}
          onClose={() => setChangingGuest(false)}
          onDone={() => {
            setChangingGuest(false)
            refresh()
            reload()
          }}
        />
      )}
      {changingRoom && (
        <RoomChangeDialog
          reservation={d.name}
          currentRoomNumber={d.room_number}
          onClose={() => setChangingRoom(false)}
          onMoved={() => {
            refresh()
            reload()
          }}
        />
      )}
    </div>
  )
}

/** A waitlisted stay offered another room type (an upgrade, or a type with
 * rooms free), before it is promoted. Keeps the booked rate unless the
 * desk unticks it (an OTA's contracted price must not move). #974 */
function WaitlistRoomType({ reservation, property, current, busy, act }: {
  reservation: string
  property: string
  current: string
  busy: boolean
  act: (fn: () => Promise<unknown>) => Promise<void> | void
}) {
  const [types, setTypes] = useState<Row[]>([])
  const [pick, setPick] = useState(current)
  const [keep, setKeep] = useState(true)
  useEffect(() => {
    listResource("Room Type", {
      fields: ["name", "room_type_name"],
      filters: [["property", "=", property], ["disabled", "=", 0]],
      orderBy: "room_type_name asc",
    }).then(setTypes).catch(() => setTypes([]))
  }, [property])
  useEffect(() => setPick(current), [current])
  if (types.length < 2) return null
  return (
    <div className="flex flex-wrap items-center gap-2">
      <select
        aria-label={translate("Room type")}
        value={pick}
        onChange={(e) => setPick(e.target.value)}
        className="rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm"
      >
        {types.map((rt) => (
          <option key={rt.name} value={rt.name}>
            {String(rt.room_type_name ?? rt.name)}
          </option>
        ))}
      </select>
      <label className="flex items-center gap-1.5 text-xs text-zinc-700">
        <input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} />
        {translate("Keep the booked rate")}
      </label>
      <Button
        variant="outline"
        disabled={busy || pick === current}
        onClick={() => act(() => changeWaitlistRoomType(reservation, pick, keep))}
      >{translate("Change room type")}</Button>
    </div>
  )
}
