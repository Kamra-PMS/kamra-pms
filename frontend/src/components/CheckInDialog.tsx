import { useCallback, useEffect, useMemo, useRef, useState, type FocusEvent } from "react"
import {
  BedDouble,
  Camera,
  IdCard,
  Check,
  CircleCheck,
  KeyRound,
  Loader2,
  MessageCircle,
  Printer,
  Star,
  Upload,
  Wifi,
} from "lucide-react"
import { amendStayPreview, call, guestFile, idDocumentImage, type RepricePreview } from "../lib/api"
import { toDownscaledDataUrl } from "../lib/imageFile"
import { serverError } from "../lib/resource"
import { toFullPath } from "../lib/routing"
import { fmtMoney, sellsAlcohol } from "../lib/money"
import { useT, t as translateUI, useUILanguage } from "../lib/i18n"
import { cn } from "../lib/utils"
import { Button } from "./ui/button"
import { Badge } from "./ui/badge"
import { Sheet } from "./ui/sheet"
import { IdDocumentField } from "./IdDocumentField"
import CheckInGuests, {
  FaceBadge,
  facePhotoMode,
  type FacePhotoMode,
  type FacePhotoPolicy,
  type GuestOccupant,
} from "./CheckInGuests"
import CameraCapture from "./CameraCapture"
import ChangeGuestDialog from "./ChangeGuestDialog"
import NationalityList from "./NationalityList"
import OtaAccountOffer, { type OtaOffer } from "./OtaAccountOffer"
import { normalizeNationality } from "../lib/nationalities"
import IdScan, { type IdRead } from "./IdScan"
import { SignaturePad } from "./SignaturePad"
import DepositPanel, { type DepositState } from "./DepositPanel"
import SecurityDepositPanel, { type SecurityDepositState } from "./SecurityDepositPanel"
import RoomChangeDialog from "./RoomChangeDialog"
import TillCard, { type TillState } from "./TillCard"
import { isMaskedContact } from "../lib/phone"
import {
  StepFlowFooter,
  StepFlowHeader,
  useStepFlow,
  type FlowStep,
} from "./StepFlow"


/* Guided check-in: one decision per screen, in the property's order
   (Settings > Front desk > Check-in steps). Only the room hard-blocks
   check-in; other "required" steps are soft — Skip / check in anyway and
   finish later. Optional niceties (keys, Wi-Fi, requests) stay off the
   main stepper so the desk can finish in a few taps. */

type StepState = "done" | "skipped" | "todo" | "blocked"

interface Step {
  step_key: string
  step_type: string
  title: string
  instruction: string
  prompt_to_guest: string
  is_blocking: 0 | 1
  relevant: 0 | 1
  state: StepState
  done_by?: string | null
  done_at?: string | null
}

interface Room {
  name: string
  room_number: string
  housekeeping_status: string
}

interface Flow {
  reservation: {
    name: string
    status: string
    property: string
    guest: string | null
    guest_name: string
    room_type: string
    check_in_date: string
    check_out_date: string
    nights: number
    adults: number
    children: number
    vip: 0 | 1
    source: string
    special_requests: string
  }
  guest: {
    name: string | null
    full_name: string
    phone: string | null
    email: string | null
    nationality: string | null
    id_type: string | null
    id_number: string | null
    id_on_file: boolean
    /** what the profile already holds: warnings for the desk, never a block */
    id_status: "none" | "valid" | "expiring" | "expired"
    id_expiry_date: string | null
    id_used_count: number
    address: string
    has_photo: boolean
    has_id_image: boolean
    photo_ok: boolean
    /** nationality is not the property country's own: record the visa / entry doc */
    foreign: boolean
    home_nationality: string[]
    visa_type: string | null
    visa_number: string | null
    visa_expiry_date: string | null
    visa_status: "none" | "valid" | "expiring" | "expired"
    visa_on_file: boolean
    /** false under Verify & Discard — profile uploads of ID/visa photos are refused */
    keeps_id_images: boolean
  }
  vocabulary: {
    id_types: string[]
    id_type_hints?: Record<string, string>
    visa_types: string[]
    visa_section: string
    visa_hint: string
    visa_number_label: string
    visa_photo_label: string
    guest_identity?: {
      id_required: boolean
      face_photo: FacePhotoPolicy
      accepts_id_scan?: { domestic: boolean; foreign: boolean }
      setting: string
    }
  }
  steps: Step[]
  /** Hard blockers only (room). */
  missing_required: string[]
  /** Soft-required steps still open — warn, allow check-in, backfill later. */
  pending_backfill: { step: string; title: string; tip: string }[]
  rooms: Room[]
  /** booked to arrive after today: check-in moves the arrival to this date */
  early_arrival_to: string | null
  /** the night audit is overdue: a supervisor approves the check-in */
  audit_block: {
    business_date: string
    can_approve: boolean
    approvers: { user: string; full_name: string }[]
  } | null
  request_presets: { key: string; label: string; priced?: boolean }[]
  ids: {
    ok: boolean
    missing: string[]
    missing_photos?: string[]
    online: boolean
    precheckin_status: string
    precheckin_on: string | null
    occupants: GuestOccupant[]
  }
  billing: {
    payer: string
    source: string
    channel: string | null
    ota_ref: string | null
    pay_at_hotel: 0 | 1
    company: string | null
    company_name: string | null
    billing_rules: { charge_type: string; pay_by: string }[]
    group_booking: string | null
    group_name: string | null
    stay_total: number
    advance_paid: number
    balance_due: number
    options: string[]
    /** the OTA collected the room and no company is set: bill the room to its account */
    ota_offer: OtaOffer | null
  }
  room: {
    room: string | null
    room_number: string | null
    housekeeping_status: string | null
    entire_place: string[] | null
    room_type_name: string | null
    assigned_by: string | null
    assigned_at: string | null
  }
  deposit: {
    applies: boolean
    satisfied: boolean
    security: SecurityDepositState
    advance: DepositState
    security_due: number
    advance_due: number
  }
  grc: { signed: boolean }
  keys: {
    count: number
    cards: string
    issued_by: string | null
    adapter: string
    adapter_label: string
    manual: boolean
  }
  stay_info: {
    guest_wifi_name: string
    guest_wifi_password: string
    breakfast_hours: string
    emergency_number: string
    guest_info_note: string
    checkout_time: string
    configured: boolean
  }
  room_charges: { allowed: boolean; recommend_block: boolean }
  /** the operator's till: the deposit step takes money */
  till: TillState
  records: Record<string, { state: string; by: string; at: string; note?: string }>
  key_result?: { ok: boolean; manual: boolean; message: string } | null
}

/* Built-in step texts, translated here; a property that rewrote a step's
   wording in its SOP gets its own words instead. */
/** Marks a string for the i18n catalog (scripts/i18n-extract.mjs picks up
 *  translate("...")); the text is translated where it is shown, with t(). */
const translate = (s: string) => s

const BUILT_IN: Record<string, { title: string; instruction: string }> = {
  guest_ids: {
    title: translate("Guest and IDs"),
    instruction:
      translate("Check the guest's name and phone, then the ID for the guest and everyone staying. If they checked in online, review what they sent."),
  },
  billing_check: {
    title: translate("Who pays"),
    instruction:
      translate("Confirm who pays for the room and the extras: the OTA, the guest, the company or the group."),
  },
  assign_room: {
    title: translate("Room"),
    instruction:
      translate("Give a clean, empty room of the booked type, or keep the room already assigned."),
  },
  security_deposit: {
    title: translate("Deposit and advance"),
    instruction:
      translate("Take the security deposit (or waive it with a reason) and any advance the booking still owes."),
  },
  registration_card: {
    title: translate("Registration card"),
    instruction: translate("Show or print the registration card and have the guest sign it."),
  },
  keys: { title: translate("Keys"), instruction: translate("Make the room keys and note how many you gave.") },
  stay_info: {
    title: translate("Wi-Fi and stay info"),
    instruction:
      translate("Tell the guest the Wi-Fi, breakfast and check-out times. Print it or send it on WhatsApp."),
  },
  guest_requests: {
    title: translate("Anything needed?"),
    instruction: translate("Ask if they need anything: an extra bed, a wake-up call, an airport drop."),
  },
  room_charges: {
    title: translate("Charges to the room"),
    instruction:
      translate("Decide if the guest can charge the restaurant, laundry and minibar to the room."),
  },
}

/** Not the property country's own nationality ("Indian" / "IND"); blank is not foreign.
 *  An empty home list (generic pack / no country) never marks anyone foreign.
 *  Both sides are tidied first, so "india" typed at the desk is home, not foreign. */
function isForeign(nationality: string, home: string[]): boolean {
  const n = normalizeNationality(nationality).toLowerCase()
  if (!n || home.length === 0) return false
  return !home.some((h) => normalizeNationality(h).toLowerCase() === n)
}

const PAYER_LABEL: Record<string, string> = {
  "OTA prepaid": translate("OTA has paid the room"),
  "OTA, guest pays here": translate("OTA booking, guest pays here"),
  Guest: translate("Guest pays"),
  Company: translate("Company pays"),
  Group: translate("Group account pays"),
}

/** Kept off the main stepper so check-in stays short (confirm / detail later). */
const EXPRESS_HIDE = new Set(["keys", "stay_info", "guest_requests"])
const HARD_STEP = "assign_room"

const REQUEST_LABEL: Record<string, string> = {
  extra_bed: translate("Extra bed"),
  wake_up_call: translate("Wake-up call"),
  airport_drop: translate("Airport drop"),
  dietary: translate("Dietary needs"),
  special_occasion: translate("Special occasion"),
}

const hkTone: Record<string, string> = {
  Clean: "border-emerald-200 bg-emerald-50 text-emerald-800",
  Inspected: "border-sky-200 bg-sky-50 text-sky-800",
  Dirty: "border-amber-200 bg-amber-50 text-amber-800",
}

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2.5 text-base sm:text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

const who = (u?: string | null) => (u ?? "").split("@")[0]
const when = (d?: string | null) => (d ? d.replace("T", " ").slice(0, 16) : "")

function Choice(props: {
  selected: boolean
  onClick: () => void
  title: string
  hint?: string
  disabled?: boolean
}) {
  useUILanguage()
  return (
    <button
      type="button"
      disabled={props.disabled}
      onClick={props.onClick}
      aria-pressed={props.selected}
      className={cn(
        "flex w-full items-start gap-3 rounded-xl border p-4 text-start transition",
        "disabled:cursor-not-allowed disabled:opacity-50",
        props.selected
          ? "border-brand-500 bg-brand-50 ring-2 ring-brand-100"
          : "border-zinc-200 bg-white hover:border-brand-300",
      )}
    >
      <span
        aria-hidden
        className={cn(
          "mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border",
          props.selected ? "border-brand-600 bg-brand-600 text-white" : "border-zinc-300",
        )}
      >
        {props.selected && <Check className="size-3.5" />}
      </span>
      <span>
        <span className="block text-base font-semibold text-zinc-900">{translateUI(props.title)}</span>
        {props.hint && <span className="mt-0.5 block text-sm text-zinc-500">{translateUI(props.hint)}</span>}
      </span>
    </button>
  )
}

function Row(props: { label: string; value: React.ReactNode; strong?: boolean }) {
  useUILanguage()
  return (
    <div className="flex items-baseline justify-between gap-3 py-1.5">
      <dt className="text-sm text-zinc-500">{translateUI(props.label)}</dt>
      <dd className={cn("text-end text-sm tabular-nums", props.strong && "font-semibold text-zinc-900")}>
        {props.value}
      </dd>
    </div>
  )
}

function PrimaryFacePhoto({ guest, property, mode, hasPhoto, photoOk, onChanged, onBusyChange }: {
  guest: string
  property: string
  mode: FacePhotoMode
  hasPhoto: boolean
  photoOk: boolean
  onChanged: () => void
  onBusyChange?: (busy: boolean) => void
}) {
  const { t } = useT()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [camera, setCamera] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const inFlightRef = useRef(false)
  const previewSeqRef = useRef(0)
  const [preview, setPreview] = useState<string | null>(null)

  useEffect(() => {
    const seq = ++previewSeqRef.current
    if (!hasPhoto) { setPreview(null); return }
    let live = true
    guestFile(guest, "photo")
      .then((r) => {
        if (live && seq === previewSeqRef.current) setPreview(r.is_image ? r.data : null)
      })
      .catch(() => { if (live && seq === previewSeqRef.current) setPreview(null) })
    return () => { live = false }
  }, [guest, hasPhoto])

  async function upload(data: string) {
    if (inFlightRef.current) return
    inFlightRef.current = true
    setBusy(true)
    onBusyChange?.(true)
    setErr(null)
    // Close the camera before the request: errors stay visible in the card
    // and the shutter button cannot double-submit while saving.
    setCamera(false)
    try {
      await call("kamra.guest_documents.save_guest_file", { guest, kind: "photo", data, property })
      previewSeqRef.current += 1
      setPreview(data)
      onChanged()
    } catch (e) {
      setErr(serverError(e))
    } finally {
      inFlightRef.current = false
      setBusy(false)
      onBusyChange?.(false)
    }
  }

  async function pick(file: File | undefined) {
    if (!file || inFlightRef.current) return
    try {
      await upload(await toDownscaledDataUrl(file))
    } catch (e) {
      setErr(serverError(e))
    } finally {
      if (fileRef.current) fileRef.current.value = ""
    }
  }

  return (
    <div className="rounded-lg border border-zinc-100 bg-zinc-50/70 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-xs font-semibold text-zinc-700">{t("Guest face photo")}</p>
          <p className="mt-0.5 text-[11px] text-zinc-500">
            {mode === "required"
              ? (hasPhoto
                ? t("Required — face photo on file.")
                : photoOk
                  ? t("Required — satisfied by the ID document.")
                  : t("Required for this guest."))
              : t("Optional — used only for staff recognition.")}
          </p>
        </div>
        <FaceBadge mode={mode} />
      </div>
      {preview && (
        <img src={preview} alt={t("Guest face photo preview")}
          className="mt-2 max-h-40 max-w-full w-auto rounded-lg border border-zinc-200 object-contain" />
      )}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" disabled={busy} onClick={() => setCamera(true)}
          title={t("Take the guest's photo")}>
          {hasPhoto ? <Check className="size-4 text-emerald-600" /> : <Camera className="size-4" />}
          {hasPhoto ? t("Retake photo") : t("Take photo")}
        </Button>
        <Button type="button" variant="outline" disabled={busy}
          onClick={() => fileRef.current?.click()}
          title={t("Upload a saved photo from your device")}>
          <Upload className="size-4" />{hasPhoto ? t("Replace photo") : t("Upload photo")}
        </Button>
        {hasPhoto && <span className="text-xs font-medium text-emerald-700">{t("Photo on file")}</span>}
        {busy && <span role="status" className="text-xs text-zinc-500">{t("Uploading")}…</span>}
      </div>
      {err && <p role="alert" className="mt-2 text-xs font-medium text-rose-700">{err}</p>}
      <input ref={fileRef} type="file" accept="image/*" className="hidden"
        aria-hidden="true" tabIndex={-1}
        onChange={(e) => void pick(e.target.files?.[0])} />
      {camera && (
        <CameraCapture title={translateUI("Guest photo")} facing="user"
          onUse={(data) => void upload(data)} onClose={() => setCamera(false)} />
      )}
    </div>
  )
}

export default function CheckInDialog(props: {
  reservation: string
  onDone: () => void
  onClose: () => void
}) {
  const { t, tn } = useT()
  const [flow, setFlow] = useState<Flow | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [finished, setFinished] = useState<{
    room: string | null
    keys?: { message: string } | null
  } | null>(null)

  // per-step drafts
  const [details, setDetails] = useState({
    phone: "", email: "", nationality: "", id_type: "", id_number: "",
    visa_type: "", visa_number: "", visa_expiry_date: "",
  })
  const [detailsDirty, setDetailsDirty] = useState(false)
  // Mirrors detailsDirty synchronously: background refreshes (saving the
  // occupant register, uploading a document) must not overwrite what the
  // desk has typed but not saved yet (P-003).
  const detailsDirtyRef = useRef(false)
  const detailsVersionRef = useRef(0)
  // Identity whose drafts are loaded. A different reservation or guest
  // profile resets the drafts; a background refresh keeps them.
  const loadedIdentityRef = useRef<string | undefined>(undefined)
  // Newer load/response wins; stale refreshes never overwrite a save.
  const loadSeqRef = useRef(0)
  // what an ID scan read beyond the form's fields; saved with the details
  const [scanned, setScanned] = useState<IdRead | null>(null)
  const [scanningMain, setScanningMain] = useState(false)
  const [mainScanRead, setMainScanRead] = useState<IdRead | null>(null)
  const [changingGuest, setChangingGuest] = useState(false)
  const [idCamera, setIdCamera] = useState(false)
  const [primaryIdBusy, setPrimaryIdBusy] = useState(false)
  const [primaryIdPreview, setPrimaryIdPreview] = useState<string | null>(null)
  const primaryIdInFlightRef = useRef(false)
  const primaryPreviewSeqRef = useRef(0)
  const busySourcesRef = useRef<Set<string>>(new Set())
  const [uploading, setUploading] = useState(false)
  const [payer, setPayer] = useState("")
  // set once the room is billed to the OTA's account, so the step says so
  const [otaBilled, setOtaBilled] = useState<string | null>(null)
  const [room, setRoom] = useState("")
  const [changeRoom, setChangeRoom] = useState(false)
  const [upgrade, setUpgrade] = useState(false)
  const [signature, setSignature] = useState("")
  const [onPaper, setOnPaper] = useState(false)
  const [keyCount, setKeyCount] = useState(1)
  const [keyCards, setKeyCards] = useState("")
  const [requests, setRequests] = useState<string[]>([])
  // price of a paid request (extra bed, airport drop), billed to the stay
  const [prices, setPrices] = useState<Record<string, string>>({})
  const [note, setNote] = useState("")
  const [allowCharges, setAllowCharges] = useState<boolean | null>(null)
  const [chargesReason, setChargesReason] = useState("")
  const [keyMessage, setKeyMessage] = useState<string | null>(null)
  // an early arrival's new price, from the server's own preview
  const [early, setEarly] = useState<RepricePreview | null>(null)
  const [sup, setSup] = useState("")
  const [supPin, setSupPin] = useState("")

  const adopt = useCallback((f: Flow) => {
    setFlow(f)
    setError(null)
    if (f.key_result?.message) setKeyMessage(f.key_result.message)
  }, [])

  const markDetailsDirty = useCallback(() => {
    detailsVersionRef.current += 1
    detailsDirtyRef.current = true
    setDetailsDirty(true)
  }, [])

  const markBusy = useCallback((key: string, on: boolean) => {
    if (on) busySourcesRef.current.add(key)
    else busySourcesRef.current.delete(key)
    setUploading(busySourcesRef.current.size > 0)
  }, [])

  const showPrimaryPreview = useCallback((data: string) => {
    primaryPreviewSeqRef.current += 1
    setPrimaryIdPreview(data)
  }, [])

  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current
    try {
      const f = await call<Flow>("kamra.checkin.checkin_flow", { reservation: props.reservation })
      if (seq !== loadSeqRef.current) return  // a newer save or refresh won
      adopt(f)
      const identity = `${props.reservation}|${f.guest.name ?? ""}`
      const identityChanged = loadedIdentityRef.current !== identity
      loadedIdentityRef.current = identity
      // Refresh the profile snapshot only when the desk has no unsaved
      // edits, or when this is a genuinely different guest / booking.
      if (!detailsDirtyRef.current || identityChanged) {
        setDetails({
          phone: f.guest.phone ?? "",
          email: f.guest.email ?? "",
          nationality: f.guest.nationality ?? "",
          id_type: f.guest.id_type ?? "",
          id_number: "",
          visa_type: f.guest.visa_type ?? "",
          visa_number: f.guest.visa_number ?? "",
          visa_expiry_date: f.guest.visa_expiry_date ?? "",
        })
        detailsDirtyRef.current = false
        setDetailsDirty(false)
        setScanned(null)
      }
      // Other step drafts belong to this guest/booking too: hydrate them
      // once per identity, then leave the desk's choices alone on refreshes.
      if (identityChanged) {
        setMainScanRead(null)
        setScanningMain(false)
        setIdCamera(false)
        setPrimaryIdPreview(null)
        setPayer((f.records.billing_check as { payer?: string } | undefined)?.payer ?? f.billing.payer)
        setKeyCount(f.keys.count || Math.max(1, Math.min(f.reservation.adults || 1, 4)))
        setKeyCards(f.keys.cards || "")
        setAllowCharges(f.records.room_charges ? f.room_charges.allowed : !f.room_charges.recommend_block)
      }
    } catch (e) {
      if (seq !== loadSeqRef.current) return
      setError(
        (e as { status?: number }).status === 403
          ? t("Checking a guest in is for Front Desk or a Hotel Admin. Your role can see the booking but not check the guest in.")
          : serverError(e),
      )
    }
  }, [props.reservation, adopt, t])

  useEffect(() => {
    load()
  }, [load])

  // Existing primary ID document preview, fetched through the role-gated
  // endpoint (never a private file URL). Falls back to the guest profile's
  // ID image for a repeat guest, and ignores stale fetches.
  useEffect(() => {
    const seq = ++primaryPreviewSeqRef.current
    if (!flow?.guest.has_id_image) {
      setPrimaryIdPreview(null)
      return
    }
    let live = true
    const accept = (data: string) => {
      if (live && seq === primaryPreviewSeqRef.current) setPrimaryIdPreview(data)
    }
    idDocumentImage(props.reservation)
      .then((r) => accept(r.data))
      .catch(() => {
        const g = flow?.guest.name
        if (!g) return
        guestFile(g, "id")
          .then((r) => { if (r.is_image) accept(r.data) })
          .catch(() => {})
      })
    return () => { live = false }
  }, [flow?.guest.has_id_image, flow?.guest.name, props.reservation])

  const flowSteps: FlowStep[] = useMemo(() => {
    const out: FlowStep[] = (flow?.steps ?? []).map((s) => ({
      key: s.step_key,
      label: BUILT_IN[s.step_key] && s.title === BUILT_IN[s.step_key].title
        ? t(BUILT_IN[s.step_key].title)
        : s.title,
      status: s.state === "done" ? "done" : s.state === "skipped" ? "skipped" : undefined,
      // everything except the room can be skipped / finished later
      optional: s.step_key !== HARD_STEP,
      hidden: !s.relevant || EXPRESS_HIDE.has(s.step_key),
    }))
    out.push({ key: "confirm", label: t("Check in") })
    return out
  }, [flow, t])

  const nav = useStepFlow(flowSteps)
  // confirm goes red only when the room is still missing
  const headerSteps = useMemo(
    () => flowSteps.map((s) =>
      s.key === "confirm" && nav.current === "confirm" && flow?.missing_required.length
        ? { ...s, status: "blocked" as const } : s),
    [flowSteps, nav, flow],
  )
  const step = flow?.steps.find((s) => s.step_key === nav.current) ?? null
  const roomReady = !!flow && !flow.missing_required.length

  // Scanner/banner belong to the Guest and IDs step only; leaving the step
  // closes them so returning later does not reopen an old scanner.
  useEffect(() => {
    if (nav.current !== "guest_ids") {
      setScanningMain(false)
      setMainScanRead(null)
      setIdCamera(false)
    }
  }, [nav.current])

  // booked to arrive after today: check-in moves the arrival and re-prices
  // the stay, so show the new price before the desk confirms
  const earlyTo = flow?.early_arrival_to
  const checkOut = flow?.reservation.check_out_date
  const atConfirm = nav.current === "confirm"
  useEffect(() => {
    setEarly(null)
    if (!earlyTo || !checkOut || !atConfirm) return
    let live = true
    amendStayPreview(props.reservation, earlyTo, checkOut)
      .then((p) => live && setEarly(p))
      .catch((e) => live && setError(serverError(e)))
    return () => {
      live = false
    }
  }, [props.reservation, earlyTo, checkOut, atConfirm])

  // open on the first visible step still to do (room first when missing)
  const started = useRef(false)
  const { goTo } = nav
  useEffect(() => {
    if (!flow || started.current) return
    started.current = true
    const first = flow.steps.find(
      (s) => s.relevant && s.state !== "done" && !EXPRESS_HIDE.has(s.step_key),
    )
    goTo(first ? first.step_key : "confirm")
  }, [flow, goTo])

  async function run<T>(method: string, args: Record<string, unknown>, advance = true): Promise<T | null> {
    setBusy(true)
    setError(null)
    // Invalidate anything already in flight; this mutation is newer.
    loadSeqRef.current += 1
    try {
      const f = await call<Flow>(method, { reservation: props.reservation, ...args })
      // A refresh started while the mutation was in flight must not win.
      loadSeqRef.current += 1
      adopt(f)
      if (advance) nav.next()
      return f as unknown as T
    } catch (e) {
      setError(serverError(e))
      return null
    } finally {
      setBusy(false)
    }
  }

  async function saveDetails() {
    if (!detailsDirty) return true
    const version = detailsVersionRef.current
    const f = await run<Flow>("kamra.checkin.save_guest_details", {
      phone: details.phone,
      email: details.email,
      nationality: normalizeNationality(details.nationality),
      id_type: details.id_type || undefined,
      id_number: details.id_number || undefined,
      date_of_birth: scanned?.date_of_birth ?? undefined,
      gender: scanned?.gender ?? undefined,
      id_expiry_date: scanned?.id_expiry_date ?? undefined,
      address_line: scanned?.address || undefined,
      city: scanned?.city || undefined,
      visa_type: details.visa_type,
      visa_number: details.visa_number,
      visa_expiry_date: details.visa_expiry_date || undefined,
    }, false)
    if (f) {
      // If the desk typed while the request was in flight, keep their newer
      // edits and leave the step dirty rather than marking them saved.
      if (detailsVersionRef.current === version) {
        detailsDirtyRef.current = false
        setDetailsDirty(false)
        setScanned(null)
        setMainScanRead(null)
        // leave the masked numbers off the form so a re-save does not send bullets
        setDetails((d) => ({ ...d, id_number: "", visa_number: "" }))
      }
    }
    return !!f
  }

  async function billToOtaAccount(args: { company?: string; create?: boolean }) {
    const f = await run<Flow>("kamra.checkin.bill_room_to_ota_account", {
      company: args.company, create: args.create ? 1 : 0,
    }, false)
    if (f) {
      setPayer("Company")
      setOtaBilled(f.billing.company_name ?? f.billing.company)
    }
  }

  async function usePrimaryIdPhoto(data: string) {
    if (primaryIdInFlightRef.current) return
    const identity = loadedIdentityRef.current
    primaryIdInFlightRef.current = true
    setPrimaryIdBusy(true)
    markBusy("primaryIdCamera", true)
    setIdCamera(false)
    setError(null)
    try {
      await call("kamra.api.upload_id_document", { reservation: props.reservation, data })
      // the guest at the booking may have been swapped while the upload ran;
      // never show the old guest's document under the new profile
      if (loadedIdentityRef.current !== identity) return
      showPrimaryPreview(data)
      await load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      primaryIdInFlightRef.current = false
      setPrimaryIdBusy(false)
      markBusy("primaryIdCamera", false)
    }
  }

  async function onContinue() {
    if (!flow) return
    const key = nav.current
    if (key === "confirm") return confirm()
    const s = flow.steps.find((x) => x.step_key === key)
    if (s?.state === "done" && !(key === "guest_ids" && detailsDirty)) {
      nav.next()
      return
    }
    switch (key) {
      case "guest_ids":
        if (!(await saveDetails())) return
        if (detailsDirtyRef.current) {
          // the desk typed while the save was in flight: stay here so the
          // newer edits are not lost by advancing to check-in
          setError(t("That didn't go through. Please try again."))
          return
        }
        // complete when IDs are on file; otherwise soft-skip to finish later
        if (!(await run("kamra.checkin.complete_checkin_step", { step: key }))) {
          setError(null)
          await run("kamra.checkin.skip_checkin_step", {
            step: key,
            reason: "Backfill after check-in",
          })
        }
        return
      case "billing_check":
        await run("kamra.checkin.confirm_billing", { payer })
        return
      case "assign_room":
        await run("kamra.checkin.assign_checkin_room", { room: room || undefined })
        setChangeRoom(false)
        return
      case "registration_card":
        if (signature) {
          await run("kamra.checkin.sign_registration_card", { signature })
        } else if (onPaper) {
          await run("kamra.checkin.sign_registration_card", { on_paper: 1 })
        } else if (flow.grc.signed) {
          await run("kamra.checkin.complete_checkin_step", { step: key, note: "Signed online" })
        } else {
          await run("kamra.checkin.skip_checkin_step", {
            step: key,
            reason: "Backfill after check-in",
          })
        }
        return
      case "keys":
        await run("kamra.checkin.issue_keys", { key_count: keyCount, key_cards: keyCards || undefined })
        return
      case "guest_requests":
        await run("kamra.checkin.log_checkin_requests", {
          requests, note,
          prices: Object.fromEntries(Object.entries(prices).filter(([k, v]) => requests.includes(k) && Number(v) > 0)),
        })
        return
      case "room_charges":
        await run("kamra.checkin.set_room_charges", {
          allowed: allowCharges === false ? 0 : 1,
          reason: chargesReason || undefined,
        })
        return
      case "security_deposit":
        if (flow.deposit.satisfied) {
          await run("kamra.checkin.complete_checkin_step", { step: key })
        } else {
          await run("kamra.checkin.skip_checkin_step", {
            step: key,
            reason: "Backfill after check-in",
          })
        }
        return
      case "stay_info":
        await run("kamra.checkin.complete_checkin_step", { step: key, note: "Told the guest" })
        return
      default:
        await run("kamra.checkin.complete_checkin_step", { step: key })
    }
  }

  async function onSkip() {
    await run("kamra.checkin.skip_checkin_step", {
      step: nav.current,
      reason: "Backfill after check-in",
    })
  }

  async function confirm() {
    setBusy(true)
    setError(null)
    try {
      const out = await call<{ room: string | null; keys?: { message: string } }>(
        "kamra.api.check_in",
        {
          reservation: props.reservation,
          ...(early ? { early_arrival: 1, confirm_price: early.needs_confirmation ? 1 : 0 } : {}),
          ...(auditBlock && !auditBlock.can_approve ? { supervisor: sup, supervisor_pin: supPin } : {}),
        },
      )
      setFinished({ room: flow?.room.room_number ?? out.room, keys: out.keys ?? null })
    } catch (e) {
      // reload first: adopting the new flow clears the error
      await load()
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  const r = flow?.reservation
  const title = r ? t("Check in {name}", { name: r.guest_name }) : t("Check in")
  const description = r
    ? `${flow?.room.room_type_name ?? ""} · ${r.check_in_date} → ${r.check_out_date} · ${tn(r.adults, "{n} adult", "{n} adults")}${r.children ? ` + ${r.children}` : ""}`
    : undefined

  if (finished && flow) {
    return (
      <Sheet
        wide
        title={translateUI(title)}
        description={translateUI(description)}
        onClose={props.onDone}
        footer={
          <div className="flex w-full flex-wrap items-center gap-2">
            <a
              href={toFullPath(`/grc/${flow.reservation.name}`)}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-4 py-2.5 text-sm font-medium text-zinc-700 hover:bg-zinc-50"
            >
              <Printer className="size-4" aria-hidden /> {t("Print registration card")}
            </a>
            <Button className="ms-auto px-6 py-2.5 text-base" onClick={props.onDone}>
              {t("Done")}
            </Button>
          </div>
        }
      >
        <div className="space-y-4">
          <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-5 py-4 text-emerald-900">
            <CircleCheck className="mt-0.5 size-6 shrink-0 text-emerald-600" aria-hidden />
            <div>
              <p className="text-lg font-semibold">
                {finished.room
                  ? t("{name} is checked in to room {room}", { name: flow.reservation.guest_name, room: finished.room })
                  : t("{name} is checked in", { name: flow.reservation.guest_name })}
              </p>
              <p className="mt-1 text-sm">
                {flow.keys.count
                  ? t("{n} key(s) handed over.", { n: flow.keys.count })
                  : t("No keys recorded.")}
              </p>
            </div>
          </div>
          {(finished.keys?.message || keyMessage) && (
            <p className="flex items-start gap-2 rounded-xl border border-zinc-200 bg-white px-4 py-3 text-sm text-zinc-700">
              <KeyRound className="mt-0.5 size-4 shrink-0 text-zinc-500" aria-hidden />
              {translateUI(finished.keys?.message || keyMessage)}
            </p>
          )}
        </div>
      </Sheet>
    )
  }

  const isConfirm = nav.current === "confirm"
  const auditBlock = flow?.audit_block ?? null
  const needsSupervisor = !!auditBlock && !auditBlock.can_approve && !(sup && supPin.trim())
  const hardStep = step?.step_key === HARD_STEP
  const optional = !isConfirm && step && !hardStep && step.state !== "done"
  const softPending = flow?.pending_backfill?.length ?? 0
  const anyBusy = busy || uploading
  const closeIfIdle = () => { if (!anyBusy) props.onClose() }
  // use the saved profile nationality: the server decides the photo policy
  // from Guest.nationality, so an unsaved draft change must not flip the card
  const mainFaceMode = flow
    ? facePhotoMode(
      flow.guest.nationality,
      flow.vocabulary.guest_identity?.face_photo ?? { domestic: "optional", foreign: "optional" },
      flow.guest.home_nationality,
    )
    : "hidden"
  const mainFaceClass = flow && isForeign(flow.guest.nationality ?? "", flow.guest.home_nationality)
    ? "foreign"
    : "domestic"
  const mainPhotoOk = !!flow && (flow.guest.has_photo || (
    mainFaceMode === "required" &&
    !!flow.vocabulary.guest_identity?.accepts_id_scan?.[mainFaceClass] &&
    flow.guest.has_id_image
  ))
  const builtIn = step ? BUILT_IN[step.step_key] : undefined
  const instruction = step
    ? builtIn && step.instruction === builtIn.instruction
      ? t(builtIn.instruction)
      : step.instruction
    : ""

  return (
    <Sheet
      wide
      title={translateUI(title)}
      description={translateUI(description)}
      onClose={closeIfIdle}
      footer={
        <StepFlowFooter
          start={
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="outline" disabled={anyBusy} onClick={closeIfIdle}>
                {t("Close")}
              </Button>
              {!isConfirm && roomReady && (
                <Button variant="ghost" disabled={anyBusy} onClick={() => nav.goTo("confirm")}>
                  {t("Skip to check-in")}
                </Button>
              )}
            </div>
          }
          error={error}
          busy={anyBusy || !flow}
          onBack={nav.isFirst ? undefined : nav.back}
          onSkip={optional ? onSkip : undefined}
          onContinue={onContinue}
          continueDisabled={isConfirm && (!!flow?.missing_required.length || (!!earlyTo && !early) || needsSupervisor)}
          disabledReason={flow?.missing_required.length
            ? t("Assign a room before check-in.")
            : needsSupervisor
              ? t("A supervisor approves this check-in first.")
              : t("Check-in needs the new price first.")}
          continueLabel={
            busy
              ? t("Saving…")
              : isConfirm
                ? earlyTo
                  ? t("Move arrival and check in")
                  : softPending > 0
                  ? flow?.room.room_number
                    ? t("Check in to {room}, finish later", { room: flow.room.room_number })
                    : t("Check in, finish later")
                  : flow?.room.room_number
                    ? t("Check in to room {room}", { room: flow.room.room_number })
                    : t("Check in")
                : nav.current === "security_deposit" && flow && !flow.deposit.satisfied && step?.state !== "done"
                  ? t("Continue without deposit")
                  : step?.state === "done"
                    ? t("Continue")
                    : t("Done, continue")
          }
        />
      }
    >
      {!flow && !error && (
        <p className="flex items-center gap-2 text-sm text-zinc-500">
          <Loader2 className="size-4 animate-spin" aria-hidden />
          {t("Loading…")}
        </p>
      )}
      {flow && r && (
        <div className="space-y-5">
          <StepFlowHeader steps={headerSteps} current={nav.current}
            onSelect={anyBusy ? undefined : nav.goTo} />

          {r.vip ? (
            <p className="flex items-center gap-1.5 text-sm font-semibold text-amber-700">
              <Star className="size-4 fill-amber-400 text-amber-400" aria-hidden />
              {t("VIP guest")}
            </p>
          ) : null}

          {step && (
            <header className="space-y-1">
              <h3 className="flex flex-wrap items-center gap-2 text-lg font-semibold text-zinc-900">
                {translateUI(flowSteps.find((s) => s.key === step.step_key)?.label)}
                <span
                  className={cn(
                    "rounded-full border px-2 py-0.5 text-[11px] font-semibold uppercase",
                    hardStep
                      ? "border-rose-200 bg-rose-50 text-rose-700"
                      : step.is_blocking
                        ? "border-amber-200 bg-amber-50 text-amber-800"
                        : "border-zinc-200 bg-zinc-50 text-zinc-500",
                  )}
                >
                  {hardStep ? t("Must do") : step.is_blocking ? t("Do now or later") : t("Optional")}
                </span>
              </h3>
              <p className="text-sm text-zinc-600">{instruction}</p>
              {step.state !== "todo" && step.done_by && (
                <p className="text-xs text-zinc-400">
                  {step.state === "skipped"
                    ? t("Skipped by {who} at {when}", { who: who(step.done_by), when: when(step.done_at) })
                    : t("Done by {who} at {when}", { who: who(step.done_by), when: when(step.done_at) })}
                </p>
              )}
            </header>
          )}

          {nav.current === "guest_ids" && (
            <div className="space-y-4">
              {flow.ids.online && (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
                  <p className="font-semibold">{t("Done online")}</p>
                  <p>
                    {t("The guest checked in online{when}. Check what they sent against the guest at the desk.", {
                      when: flow.ids.precheckin_on ? ` (${when(flow.ids.precheckin_on)})` : "",
                    })}
                  </p>
                </div>
              )}
              <div className="space-y-4 rounded-xl border border-zinc-200 bg-white p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <p className="flex items-center gap-2 text-sm font-semibold text-zinc-900">
                      <IdCard className="size-4 text-zinc-400" aria-hidden />
                      {t("Primary guest ID document")}
                    </p>
                    <p className="mt-0.5 text-xs text-zinc-500">
                      {t("Government photo ID for the guest register. This is separate from any guest face photo.")}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={(flow.vocabulary.guest_identity?.id_required ?? true) ? "rose" : "zinc"}>
                      {(flow.vocabulary.guest_identity?.id_required ?? true) ? t("Required") : t("Optional")}
                    </Badge>
                    <button type="button" className="text-xs text-brand-700 underline"
                      disabled={anyBusy}
                      onClick={() => setChangingGuest(true)}>{t("Not the right guest?")}</button>
                  </div>
                </div>
                <dl className="divide-y divide-zinc-100 rounded-lg border border-zinc-100 bg-zinc-50/60 px-3">
                  <Row label={t("Name")} value={flow.guest.full_name} strong />
                  <Row
                    label={t("ID on file")}
                    value={
                      <span className="flex flex-wrap items-center justify-end gap-1.5">
                        {flow.guest.id_number
                          ? `${flow.guest.id_type ? t(flow.guest.id_type) + " · " : ""}${flow.guest.id_number}`
                          : flow.guest.id_on_file
                            ? t("ID document on file")
                            : <span className="text-rose-700">{t("Missing")}</span>}
                        {flow.guest.id_status === "expired" && (
                          <Badge tone="rose">{t("Expired {date}", { date: flow.guest.id_expiry_date ?? "" })}</Badge>
                        )}
                        {flow.guest.id_status === "expiring" && (
                          <Badge tone="amber">{t("Expires {date}", { date: flow.guest.id_expiry_date ?? "" })}</Badge>
                        )}
                        {flow.guest.id_used_count > 0 && (
                          <Badge tone="brand">
                            {flow.guest.id_used_count === 1
                              ? t("Used on 1 earlier stay")
                              : t("Used on {n} earlier stays", { n: flow.guest.id_used_count })}
                          </Badge>
                        )}
                      </span>
                    }
                  />
                </dl>
                <div className="grid gap-3 sm:grid-cols-2">
                  {(
                    [
                      ["phone", t("Phone"), "tel"],
                      ["email", t("Email"), "email"],
                      ["nationality", t("Nationality"), "text"],
                    ] as const
                  ).map(([k, label, type]) => (
                    <label key={k} className="block">
                      <span className="mb-1 block text-xs font-medium text-zinc-500">{translateUI(label)}</span>
                      <input
                        className={inputCls}
                        type={type}
                        value={details[k]}
                        onChange={(e) => {
                          setDetails((d) => ({ ...d, [k]: e.target.value }))
                          markDetailsDirty()
                        }}
                        {...(k === "nationality" && {
                          // pick from the list: the default is selected, so typing replaces it
                          list: "checkin-nationalities",
                          autoComplete: "off",
                          onFocus: (e: FocusEvent<HTMLInputElement>) => e.target.select(),
                          onBlur: (e: FocusEvent<HTMLInputElement>) => {
                            const tidy = normalizeNationality(e.target.value)
                            if (tidy !== e.target.value) {
                              setDetails((d) => ({ ...d, nationality: tidy }))
                              markDetailsDirty()
                            }
                          },
                        })}
                      />
                    </label>
                  ))}
                  <NationalityList id="checkin-nationalities" />
                  <label className="block">
                    <span className="mb-1 block text-xs font-medium text-zinc-500">{t("ID type")}</span>
                    <select
                      className={inputCls}
                      value={details.id_type}
                      onChange={(e) => {
                        setDetails((d) => ({ ...d, id_type: e.target.value }))
                        markDetailsDirty()
                      }}
                    >
                      <option value="">{t("Choose…")}</option>
                      {flow.vocabulary.id_types.map((x) => (
                        <option key={x} value={x}>{t(x)}</option>
                      ))}
                    </select>
                  </label>
                  <label className="block sm:col-span-2">
                    <span className="mb-1 block text-xs font-medium text-zinc-500">
                      {flow.guest.id_number ? t("New ID number (leave empty to keep)") : t("ID number")}
                    </span>
                    <input
                      className={inputCls}
                      value={details.id_number}
                      autoComplete="off"
                      onChange={(e) => {
                        setDetails((d) => ({ ...d, id_number: e.target.value }))
                        markDetailsDirty()
                      }}
                    />
                  </label>
                </div>
                {details.id_type && flow.vocabulary.id_type_hints?.[details.id_type] && (
                  <p className="text-xs text-zinc-500">{t(flow.vocabulary.id_type_hints[details.id_type])}</p>
                )}
                <IdDocumentField
                  key={`primary-id-${r.name}-${flow.guest.name ?? "none"}`}
                  method="kamra.api.upload_id_document"
                  params={{ reservation: r.name }}
                  uploaded={flow.guest.id_on_file}
                  onUploaded={load}
                  label={t("Upload the ID document")}
                  buttonLabel={t("Upload ID document")}
                  replaceLabel={t("Replace ID document")}
                  receivedLabel={t("ID document received")}
                  hint={t("Pick a saved image of the original card. Stored privately with this booking.")}
                  onScan={() => setScanningMain((open) => !open)}
                  scanOpen={scanningMain}
                  scanControls="primary-id-scanner"
                  scanTitle={t("Scan the primary guest's ID and fill the fields above")}
                  onCamera={() => setIdCamera(true)}
                  cameraBusy={primaryIdBusy}
                  previewSrc={primaryIdPreview}
                  onPreview={showPrimaryPreview}
                  onBusyChange={(on) => markBusy("primaryId", on)}
                />
                {scanningMain && (
                  <div id="primary-id-scanner"><IdScan
                    onRead={(read) => {
                      setScanningMain(false)
                      setMainScanRead(read)
                      setDetails((d) => ({
                        ...d,
                        id_type: read.id_type || d.id_type,
                        id_number: read.id_number || d.id_number,
                        nationality: read.nationality || d.nationality,
                      }))
                      setScanned(read)
                      markDetailsDirty()
                    }}
                    onClose={() => setScanningMain(false)}
                  /></div>
                )}
                {mainScanRead && (
                  <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
                    {t("Read from the ID: {name}{dob}. Check it is the guest at the desk.", {
                      name: mainScanRead.full_name || mainScanRead.id_number,
                      dob: mainScanRead.date_of_birth ? ` · ${mainScanRead.date_of_birth}` : "",
                    })}
                  </p>
                )}
                {flow.guest.name && mainFaceMode !== "hidden" && (
                  <PrimaryFacePhoto
                    key={`primary-photo-${r.name}-${flow.guest.name}`}
                    guest={flow.guest.name}
                    property={r.property}
                    mode={mainFaceMode}
                    hasPhoto={flow.guest.has_photo}
                    photoOk={mainPhotoOk}
                    onChanged={load}
                    onBusyChange={(on) => markBusy("primaryPhoto", on)}
                  />
                )}
              </div>
              {(isForeign(details.nationality, flow.guest.home_nationality) || !!flow.guest.visa_type) && (
                <div className="space-y-3 rounded-xl border border-zinc-200 bg-white p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-sm font-semibold text-zinc-800">{t(flow.vocabulary.visa_section)}</p>
                      <p className="text-xs text-zinc-500">
                        {t(flow.vocabulary.visa_hint)}
                      </p>
                    </div>
                    <span className="flex flex-wrap items-center gap-1.5">
                      {flow.guest.visa_status === "expired" && (
                        <Badge tone="rose">{t("Expired {date}", { date: flow.guest.visa_expiry_date ?? "" })}</Badge>
                      )}
                      {flow.guest.visa_status === "expiring" && (
                        <Badge tone="amber">{t("Expires {date}", { date: flow.guest.visa_expiry_date ?? "" })}</Badge>
                      )}
                      {details.visa_expiry_date && flow.reservation.check_out_date
                        && details.visa_expiry_date < flow.reservation.check_out_date
                        && flow.guest.visa_status !== "expired" && (
                        <Badge tone="amber">
                          {t("Ends before check-out ({date})", { date: details.visa_expiry_date })}
                        </Badge>
                      )}
                    </span>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <label className="block">
                      <span className="mb-1 block text-xs font-medium text-zinc-500">{t("Visa type")}</span>
                      <select
                        className={inputCls}
                        value={details.visa_type}
                        onChange={(e) => {
                          setDetails((d) => ({ ...d, visa_type: e.target.value }))
                          markDetailsDirty()
                        }}
                      >
                        <option value="">{t("Choose…")}</option>
                        {(flow.vocabulary.visa_types ?? []).map((v) => (
                          <option key={v} value={v}>{t(v)}</option>
                        ))}
                      </select>
                    </label>
                    <label className="block">
                      <span className="mb-1 block text-xs font-medium text-zinc-500">
                        {flow.guest.visa_number
                          ? t("New visa number (leave empty to keep)")
                          : t(flow.vocabulary.visa_number_label)}
                      </span>
                      <input
                        className={inputCls}
                        value={details.visa_number}
                        autoComplete="off"
                        onChange={(e) => {
                          setDetails((d) => ({ ...d, visa_number: e.target.value }))
                          markDetailsDirty()
                        }}
                      />
                    </label>
                    <label className="block">
                      <span className="mb-1 block text-xs font-medium text-zinc-500">{t("Valid until")}</span>
                      <input
                        className={inputCls}
                        type="date"
                        value={details.visa_expiry_date}
                        onChange={(e) => {
                          setDetails((d) => ({ ...d, visa_expiry_date: e.target.value }))
                          markDetailsDirty()
                        }}
                      />
                    </label>
                  </div>
                  {flow.guest.name && flow.guest.keeps_id_images && (
                    <IdDocumentField
                      key={`visa-${flow.guest.name}`}
                      method="kamra.guest_documents.save_guest_file"
                      params={{ guest: flow.guest.name, kind: "visa" }}
                      uploaded={flow.guest.visa_on_file}
                      onUploaded={load}
                      label={t(flow.vocabulary.visa_photo_label)}
                    />
                  )}
                </div>
              )}
              <CheckInGuests
                key={`${r.name}:${flow.guest.name ?? "none"}`}
                reservation={r.name}
                adults={flow.reservation.adults}
                children={flow.reservation.children}
                occupants={flow.ids.occupants}
                idTypes={flow.vocabulary.id_types}
                idTypeHints={flow.vocabulary.id_type_hints}
                idRequired={flow.vocabulary.guest_identity?.id_required ?? true}
                facePhoto={flow.vocabulary.guest_identity?.face_photo ?? { domestic: "optional", foreign: "optional" }}
                acceptsIdScan={flow.vocabulary.guest_identity?.accepts_id_scan}
                homeNationality={flow.guest.home_nationality}
                primaryNationality={details.nationality || flow.guest.nationality || ""}
                onChanged={load}
                onBusyChange={(on) => markBusy("guests", on)}
              />
              {!flow.ids.ok && (
                <div className="space-y-1 text-sm font-medium text-rose-700">
                  {(flow.ids.missing?.length ?? 0) > 0 && (
                    <p>{t("ID still needed for: {names}.", { names: flow.ids.missing.join(", ") })}</p>
                  )}
                  {(flow.ids.missing_photos?.length ?? 0) > 0 && (
                    <p>{t("Face photo still needed for: {names}.", { names: (flow.ids.missing_photos ?? []).join(", ") })}</p>
                  )}
                </div>
              )}
            </div>
          )}

          {nav.current === "billing_check" && (
            <div className="space-y-4">
              <div className="grid gap-2">
                {flow.billing.options
                  .filter((p) =>
                    p === "Guest" ||
                    (p === "Company" && flow.billing.company) ||
                    (p === "Group" && flow.billing.group_booking) ||
                    (p.startsWith("OTA") && (flow.billing.source === "OTA" || flow.billing.ota_ref)),
                  )
                  .map((p) => (
                    <Choice
                      key={p}
                      selected={payer === p}
                      onClick={() => setPayer(p)}
                      title={t(PAYER_LABEL[p] ?? p)}
                      hint={
                        translateUI(p === "Company"
                          ? flow.billing.company_name ?? undefined
                          : p === "Group"
                            ? flow.billing.group_name ?? undefined
                            : p.startsWith("OTA")
                              ? [flow.billing.channel, flow.billing.ota_ref].filter(Boolean).join(" · ") || undefined
                              : undefined)
                      }
                    />
                  ))}
              </div>
              <dl className="divide-y divide-zinc-100 rounded-xl border border-zinc-200 bg-white px-4">
                <Row label={t("Stay total")} value={fmtMoney(flow.billing.stay_total)} />
                <Row label={t("Paid so far")} value={fmtMoney(flow.billing.advance_paid)} />
                {flow.deposit.security.held > 0 && (
                  <Row label={t("Security deposit held")} value={fmtMoney(flow.deposit.security.held)} />
                )}
                <Row label={t("Left to pay")} value={fmtMoney(flow.billing.balance_due)} strong />
              </dl>
              {payer === "Company" && flow.billing.billing_rules.length > 0 && (
                <div className="rounded-xl border border-zinc-200 bg-white p-4 text-sm">
                  <p className="mb-1 font-semibold text-zinc-800">{t("What the company pays")}</p>
                  <ul className="space-y-0.5 text-zinc-600">
                    {flow.billing.billing_rules.map((b) => (
                      <li key={b.charge_type}>
                        {t(b.charge_type)}: {t(b.pay_by)}
                      </li>
                    ))}
                  </ul>
                  {sellsAlcohol() && <p className="mt-1 text-xs text-zinc-400">{t("Alcohol is always paid by the guest.")}</p>}
                </div>
              )}
              {payer === "Company" && otaBilled && flow.billing.company && (
                <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
                  {t("The room is billed to {account}. The guest pays only the extras.", { account: otaBilled })}
                </p>
              )}
              {payer === "OTA prepaid" && flow.billing.ota_offer && (
                <OtaAccountOffer offer={flow.billing.ota_offer} busy={busy} onBill={(a) => void billToOtaAccount(a)} />
              )}
              {payer === "OTA prepaid" && (
                <p className="text-sm text-zinc-600">
                  {t("Do not take money for the room. Extras are paid by the guest.")}
                </p>
              )}
            </div>
          )}

          {nav.current === "assign_room" && (
            <div className="space-y-4">
              {flow.room.entire_place && !flow.room.room ? (
                <p className="rounded-xl border border-zinc-200 bg-white px-4 py-3 text-base">
                  {t("Whole place: rooms {rooms}", { rooms: flow.room.entire_place.join(", ") })}
                </p>
              ) : flow.room.room && !changeRoom ? (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center gap-3 rounded-xl border border-zinc-200 bg-white px-4 py-4">
                    <BedDouble className="size-6 text-brand-600" aria-hidden />
                    <div>
                      <p className="text-xl font-semibold">{t("Room {n}", { n: flow.room.room_number ?? "" })}</p>
                      {flow.room.assigned_by && (
                        <p className="text-xs text-zinc-400">
                          {t("Assigned by {who} at {when}", { who: who(flow.room.assigned_by), when: when(flow.room.assigned_at) })}
                        </p>
                      )}
                    </div>
                    {flow.room.housekeeping_status && (
                      <span className={cn("ms-auto rounded-full border px-2.5 py-0.5 text-xs font-semibold", hkTone[flow.room.housekeeping_status] ?? "border-zinc-200 text-zinc-600")}>
                        {t(flow.room.housekeeping_status)}
                      </span>
                    )}
                  </div>
                  {flow.room.housekeeping_status === "Dirty" && (
                    <p className="text-sm font-medium text-amber-700">
                      {t("This room is not cleaned yet. Pick a clean room, or ask housekeeping first.")}
                    </p>
                  )}
                  {r.status === "Confirmed" && (
                    <div className="flex flex-wrap gap-2">
                      <Button variant="outline" onClick={() => setUpgrade(true)}>
                        {t("Change room or upgrade")}
                      </Button>
                    </div>
                  )}
                </div>
              ) : (
                <div className="space-y-3">
                  {flow.rooms.length === 0 ? (
                    <p className="text-sm text-rose-700">
                      {t("No free room of this type for these dates. Try an upgrade to another type.")}
                    </p>
                  ) : (
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                      {flow.rooms.map((x) => (
                        <button
                          key={x.name}
                          type="button"
                          onClick={() => setRoom(x.name)}
                          aria-pressed={room === x.name}
                          className={cn(
                            "rounded-xl border p-3 text-start transition",
                            room === x.name
                              ? "border-brand-500 bg-brand-50 ring-2 ring-brand-100"
                              : "border-zinc-200 bg-white hover:border-brand-300",
                          )}
                        >
                          <span className="block text-lg font-semibold">{x.room_number}</span>
                          <span className={cn("mt-1 inline-block rounded-full border px-2 py-0.5 text-[11px] font-semibold", hkTone[x.housekeeping_status] ?? "border-zinc-200 text-zinc-600")}>
                            {t(x.housekeeping_status || "Unknown")}
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                  <Button variant="outline" onClick={() => setUpgrade(true)}>
                    {t("Upgrade or another type")}
                  </Button>
                </div>
              )}
            </div>
          )}

          {nav.current === "security_deposit" && (
            <div className="space-y-4">
              {!flow.deposit.satisfied && (
                <TillCard till={flow.till} onOpened={load} purpose={t("to take the deposit")} />
              )}
              {flow.deposit.security.status !== "None" && (
                <SecurityDepositPanel
                  reservation={r.name}
                  deposit={flow.deposit.security}
                  canStart
                  onChanged={load}
                />
              )}
              {flow.deposit.advance_due > 0 && (
                <DepositPanel
                  reservation={r.name}
                  deposit={flow.deposit.advance}
                  guestPhone={flow.guest.phone}
                  onChanged={() => load()}
                />
              )}
              {flow.deposit.satisfied ? (
                <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
                  {flow.deposit.security.status === "Waived"
                    ? t("Security deposit waived. Continue.")
                    : t("Security deposit is taken. Continue.")}
                </p>
              ) : (
                <p className="text-sm font-medium text-rose-700">
                  {t("Take the security deposit or waive it with a reason to continue.")}
                </p>
              )}
            </div>
          )}

          {nav.current === "registration_card" && (
            <div className="space-y-4">
              <a
                href={toFullPath(`/grc/${r.name}`)}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-2 rounded-xl border border-zinc-300 bg-white px-4 py-3 text-base font-medium text-zinc-800 hover:bg-zinc-50"
              >
                <Printer className="size-5" aria-hidden /> {t("Open the card to show or print")}
              </a>
              {flow.grc.signed && !signature && (
                <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
                  {t("The guest already signed (online or earlier). Continue, or ask them to sign again below.")}
                </p>
              )}
              <div>
                <p className="mb-1 text-sm font-medium text-zinc-700">{t("Guest signs here")}</p>
                <SignaturePad onChange={setSignature} />
              </div>
              <label className="flex items-center gap-2 text-base">
                <input
                  type="checkbox"
                  className="size-5"
                  checked={onPaper}
                  onChange={(e) => setOnPaper(e.target.checked)}
                />
                {t("The guest signed the printed card")}
              </label>
            </div>
          )}

          {nav.current === "keys" && (
            <div className="space-y-4">
              {!flow.keys.manual && (
                <p className="rounded-xl border border-zinc-200 bg-white px-4 py-3 text-sm text-zinc-700">
                  {t("{lock} makes the keys when you check the guest in.", { lock: flow.keys.adapter_label })}
                </p>
              )}
              <div className="flex items-center gap-3">
                <span className="text-sm font-medium text-zinc-700">{t("Keys")}</span>
                <Button variant="outline" className="size-11 text-xl" aria-label={t("Fewer keys")}
                  disabled={keyCount <= 1} onClick={() => setKeyCount((n) => Math.max(1, n - 1))}>
                  −
                </Button>
                <span className="w-8 text-center text-2xl font-semibold tabular-nums">{keyCount}</span>
                <Button variant="outline" className="size-11 text-xl" aria-label={t("More keys")}
                  disabled={keyCount >= 10} onClick={() => setKeyCount((n) => Math.min(10, n + 1))}>
                  +
                </Button>
              </div>
              {flow.keys.manual && (
                <label className="block">
                  <span className="mb-1 block text-xs font-medium text-zinc-500">
                    {t("Key card numbers (optional)")}
                  </span>
                  <input className={inputCls} value={keyCards} onChange={(e) => setKeyCards(e.target.value)} />
                </label>
              )}
              {keyMessage && (
                <p className="flex items-start gap-2 text-sm text-zinc-600">
                  <KeyRound className="mt-0.5 size-4 shrink-0" aria-hidden /> {translateUI(keyMessage)}
                </p>
              )}
            </div>
          )}

          {nav.current === "stay_info" && <StayInfoCard flow={flow} />}

          {nav.current === "guest_requests" && (
            <div className="space-y-4">
              {r.special_requests && (
                <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                  <span className="font-semibold">{t("Booking notes")}: </span>
                  {r.special_requests}
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                {flow.request_presets.map((p) => {
                  const on = requests.includes(p.key)
                  return (
                    <button
                      key={p.key}
                      type="button"
                      aria-pressed={on}
                      onClick={() => setRequests((xs) => (on ? xs.filter((x) => x !== p.key) : [...xs, p.key]))}
                      className={cn(
                        "rounded-full border px-4 py-2 text-sm font-medium",
                        on ? "border-brand-500 bg-brand-50 text-brand-800" : "border-zinc-300 bg-white text-zinc-700",
                      )}
                    >
                      {on && <Check className="me-1 inline size-3.5" aria-hidden />}
                      {t(REQUEST_LABEL[p.key] ?? p.label)}
                    </button>
                  )
                })}
              </div>
              {flow.request_presets.filter((p) => p.priced && requests.includes(p.key)).map((p) => (
                <label key={p.key} className="flex items-center gap-2 text-sm">
                  <span className="w-40 text-zinc-600">{t("Price for {what}", { what: t(REQUEST_LABEL[p.key] ?? p.label) })}</span>
                  <input className={cn(inputCls, "w-36")} inputMode="decimal" placeholder={t("Free")}
                    value={prices[p.key] ?? ""}
                    onChange={(e) => setPrices((x) => ({ ...x, [p.key]: e.target.value.replace(/[^0-9.]/g, "") }))} />
                </label>
              ))}
              <label className="block">
                <span className="mb-1 block text-xs font-medium text-zinc-500">{t("Anything else (optional)")}</span>
                <textarea className={inputCls} rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
              </label>
              <p className="text-xs text-zinc-400">
                {t("Each request becomes a task for the right team. A price goes on the guest's bill.")}
              </p>
            </div>
          )}

          {nav.current === "room_charges" && (
            <div className="space-y-3">
              {flow.room_charges.recommend_block && (
                <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                  {t("The OTA paid the room and nothing is held for extras. Blocking charges to the room is safer.")}
                </p>
              )}
              <Choice
                selected={allowCharges === true}
                onClick={() => setAllowCharges(true)}
                title={t("Allow charges to the room")}
                hint={t("Restaurant, laundry and minibar go on the guest's bill.")}
              />
              <Choice
                selected={allowCharges === false}
                onClick={() => setAllowCharges(false)}
                title={t("Block charges to the room")}
                hint={t("The guest pays at the outlet. Outlets cannot post to this room.")}
              />
              {allowCharges === false && (
                <label className="block">
                  <span className="mb-1 block text-xs font-medium text-zinc-500">{t("Why (optional)")}</span>
                  <input className={inputCls} value={chargesReason} onChange={(e) => setChargesReason(e.target.value)} />
                </label>
              )}
            </div>
          )}

          {step && !BUILT_IN[step.step_key] && step.prompt_to_guest && (
            <p className="rounded-xl border border-zinc-200 bg-white px-4 py-3 text-sm text-zinc-700">
              {step.prompt_to_guest}
            </p>
          )}

          {isConfirm && (
            <div className="space-y-3">
              <h3 className="text-lg font-semibold text-zinc-900">{t("Check-in summary")}</h3>
              {auditBlock && (
                <div className="space-y-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900">
                  <p>
                    {t("The night audit for {date} has not run. Check-in is blocked until End of Day closes that day.", { date: auditBlock.business_date })}
                  </p>
                  {auditBlock.can_approve ? (
                    <p className="font-medium">{t("You approve this check-in as a supervisor. It is logged.")}</p>
                  ) : (
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_7rem]">
                      <select className="w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm"
                        value={sup} onChange={(e) => setSup(e.target.value)} aria-label={t("Supervisor")}>
                        <option value="">{t("Supervisor…")}</option>
                        {auditBlock.approvers.map((a) => <option key={a.user} value={a.user}>{a.full_name}</option>)}
                      </select>
                      <input className="w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm"
                        type="password" inputMode="numeric" autoComplete="off" value={supPin}
                        onChange={(e) => setSupPin(e.target.value.replace(/\D/g, "").slice(0, 8))}
                        placeholder={t("Their PIN")} aria-label={t("Supervisor PIN")} />
                      {auditBlock.approvers.length === 0 && (
                        <p className="text-xs sm:col-span-2">
                          {t("No supervisor with a cashier PIN can approve here yet. A Hotel Admin or Finance user sets a PIN first.")}
                        </p>
                      )}
                    </div>
                  )}
                </div>
              )}
              {earlyTo && early && (
                <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                  {t("Booked to arrive {date}. Checking in now moves the arrival to {target}: {n} extra night(s), total {old} → {new}.", {
                    date: r.check_in_date,
                    target: earlyTo,
                    n: Math.round((Date.parse(r.check_in_date) - Date.parse(earlyTo)) / 86400000),
                    old: fmtMoney(early.current_amount),
                    new: fmtMoney(early.new_amount),
                  })}
                </p>
              )}
              <ul className="divide-y divide-zinc-100 rounded-xl border border-zinc-200 bg-white">
                {flow.steps
                  .filter((s) => s.relevant && (!EXPRESS_HIDE.has(s.step_key) || s.state === "done"))
                  .map((s) => {
                    const hardMissing = flow.missing_required.includes(s.step_key)
                    const soft = (flow.pending_backfill ?? []).some((p) => p.step === s.step_key)
                    const ok = s.state === "done" && !soft
                    const label = BUILT_IN[s.step_key] && s.title === BUILT_IN[s.step_key].title
                      ? t(BUILT_IN[s.step_key].title)
                      : s.title
                    return (
                      <li key={s.step_key} className="flex flex-wrap items-center gap-2 px-4 py-2.5 text-sm">
                        <span
                          aria-hidden
                          className={cn(
                            "flex size-5 items-center justify-center rounded-full text-white",
                            ok
                              ? "bg-emerald-500"
                              : hardMissing
                                ? "bg-rose-500"
                                : soft
                                  ? "bg-amber-500"
                                  : "bg-zinc-300",
                          )}
                        >
                          {ok ? <Check className="size-3" /> : "!"}
                        </span>
                        <span className="font-medium">{label}</span>
                        <span className="text-zinc-400">
                          {ok
                            ? (s.done_by || (s.step_key === "assign_room" && flow.room.assigned_by))
                              ? t("by {who}", { who: who(s.done_by || flow.room.assigned_by) })
                              : ""
                            : hardMissing
                              ? t("need a room")
                              : soft
                                ? t("finish after check-in")
                                : t("not done")}
                        </span>
                        {!ok && !hardMissing && !EXPRESS_HIDE.has(s.step_key) && (
                          <Button variant="ghost" className="ms-auto h-8 px-2 text-xs" onClick={() => nav.goTo(s.step_key)}>
                            {t("Go to step")}
                          </Button>
                        )}
                      </li>
                    )
                  })}
              </ul>
              {flow.missing_required.length > 0 ? (
                <p className="text-sm font-medium text-rose-700">
                  {t("Assign a room before check-in.")}
                </p>
              ) : softPending > 0 ? (
                <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                  {tn(softPending, "{n} item left for after check-in. The guest can go to the room now.", "{n} items left for after check-in. The guest can go to the room now.")}
                </p>
              ) : (
                <p className="text-sm text-zinc-600">{t("Ready. Check the guest in.")}</p>
              )}
            </div>
          )}
        </div>
      )}

      {upgrade && flow && (
        <RoomChangeDialog
          reservation={flow.reservation.name}
          currentRoomNumber={flow.room.room_number}
          onClose={() => setUpgrade(false)}
          onMoved={async () => {
            setUpgrade(false)
            await load()
          }}
        />
      )}
      {changingGuest && flow && (
        <ChangeGuestDialog
          reservation={flow.reservation.name}
          guestName={flow.guest.full_name}
          guestPhone={flow.guest.phone}
          onlineCheckIn={["Submitted", "Verified"].includes(flow.ids.precheckin_status)}
          onClose={() => setChangingGuest(false)}
          onDone={() => {
            setChangingGuest(false)
            load()
          }}
        />
      )}
      {idCamera && (
        <CameraCapture
          title={translateUI("Guest ID document")}
          facing="environment"
          onUse={(data) => void usePrimaryIdPhoto(data)}
          onClose={() => setIdCamera(false)}
        />
      )}
    </Sheet>
  )
}

function StayInfoCard({ flow }: { flow: Flow }) {
  const { t } = useT()
  const info = flow.stay_info
  const lines: [string, string][] = (
    [
      [t("Wi-Fi"), info.guest_wifi_name],
      [t("Wi-Fi password"), info.guest_wifi_password],
      [t("Breakfast"), info.breakfast_hours],
      [t("Check-out time"), info.checkout_time],
      [t("Emergency number"), info.emergency_number],
      [t("Good to know"), info.guest_info_note],
    ] as [string, string][]
  ).filter(([, v]) => v)
  const text = lines.map(([k, v]) => `${k}: ${v}`).join("\n")
  const phone = isMaskedContact(flow.guest.phone) ? "" : (flow.guest.phone ?? "").replace(/[^\d]/g, "")

  function print() {
    const w = window.open("", "_blank", "width=420,height=600")
    if (!w) return
    const esc = (s: string) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c] ?? c)
    w.document.write(
      `<html><head><title>${esc(t("Stay info"))}</title></head><body style="font-family:system-ui;padding:24px">` +
        `<h2>${esc(flow.reservation.guest_name)}</h2>` +
        lines.map(([k, v]) => `<p><b>${esc(k)}</b><br>${esc(v).replace(/\n/g, "<br>")}</p>`).join("") +
        `</body></html>`,
    )
    w.document.close()
    w.focus()
    w.print()
  }

  return (
    <div className="space-y-4">
      <dl className="divide-y divide-zinc-100 rounded-xl border border-zinc-200 bg-white px-4">
        {lines.map(([k, v]) => (
          <div key={k} className="flex items-baseline justify-between gap-3 py-2">
            <dt className="flex items-center gap-1.5 text-sm text-zinc-500">
              {k === t("Wi-Fi") && <Wifi className="size-4" aria-hidden />}
              {translateUI(k)}
            </dt>
            <dd className="whitespace-pre-line text-end text-base font-medium text-zinc-900">{v}</dd>
          </div>
        ))}
      </dl>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" onClick={print}>
          <Printer className="size-4" aria-hidden /> {t("Print")}
        </Button>
        {phone && (
          <a
            href={`https://wa.me/${phone}?text=${encodeURIComponent(text)}`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-4 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-50"
          >
            <MessageCircle className="size-4" aria-hidden /> {t("Send on WhatsApp")}
          </a>
        )}
      </div>
    </div>
  )
}
