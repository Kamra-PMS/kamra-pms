import { useEffect, useState } from "react"
import PrivacyNotice, { setPrivacyTerms } from "../components/PrivacyNotice"
import { CalendarDays, Check, Clock } from "lucide-react"
import { useParams } from "react-router-dom"
import { call } from "../lib/api"
import { Button } from "../components/ui/button"
import { SignaturePad } from "../components/SignaturePad"
import { IdDocumentField } from "../components/IdDocumentField"
import NationalityList from "../components/NationalityList"
import { NATIONALITIES, isForeign, normalizeNationality } from "../lib/nationalities"
import ForeignFormFields, { type ForeignField } from "../components/ForeignFormFields"
import { GuestLaundryCard } from "./laundry/GuestLaundryCard"
import { GuestSelfServiceCard } from "./GuestSelfServiceCard"
import { adoptUiLocale } from "../lib/money"
import { useT, t as translate } from "../lib/i18n"
import { adoptGuestLanguage } from "../lib/dir"
import { LanguageSwitcher } from "../components/LanguageSwitcher"
import { GuestOrderCard } from "./GuestOrderCard"


/** Downscale a picked/captured photo so the upload stays small (max edge
 * 1600px, JPEG) - phone camera originals are 5-12 MB otherwise. */
function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    const url = URL.createObjectURL(file)
    img.onload = () => {
      const max = 1600
      const scale = Math.min(1, max / Math.max(img.width, img.height))
      const canvas = document.createElement("canvas")
      canvas.width = Math.round(img.width * scale)
      canvas.height = Math.round(img.height * scale)
      canvas.getContext("2d")!.drawImage(img, 0, 0, canvas.width, canvas.height)
      URL.revokeObjectURL(url)
      resolve(canvas.toDataURL("image/jpeg", 0.85))
    }
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("unreadable image")) }
    img.src = url
  })
}

function DocCapture(props: {
  title: string
  note: string
  value: string
  onChange: (v: string) => void
  onFile: (f: File) => Promise<string>
  hasExisting?: boolean
}) {
  const { title, note, value, onChange, onFile, hasExisting } = props
  const { t } = useT()
  return (
    <div className="rounded-xl border border-zinc-200 p-3">
      <span className="block text-sm font-medium text-zinc-600">{translate(title)}</span>
      <p className="mb-2 mt-0.5 text-xs text-zinc-400">{note}</p>
      {hasExisting && !value && (
        <p className="mb-2 rounded-lg bg-emerald-50 px-2.5 py-1.5 text-xs text-emerald-800">
          ✓ {t("We already have this from your last visit - we'll use it. Add a photo below only to replace it with a newer one.")}
        </p>
      )}
      {value ? (
        <div className="flex items-center gap-3">
          <img src={value} alt={translate(title)} className="h-20 rounded-lg border border-zinc-200 object-cover" />
          <button type="button" className="text-sm font-medium text-rose-600 hover:underline"
            onClick={() => onChange("")}>
            {t("Remove & retake")}
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <label className="cursor-pointer rounded-lg bg-brand-600 px-3 py-2 text-sm font-semibold text-white">
            {t("Take photo")}
            <input type="file" accept="image/*" capture="environment" className="hidden"
              onChange={async (e) => {
                const f = e.target.files?.[0]
                if (f) onChange(await onFile(f))
              }} />
          </label>
          <label className="cursor-pointer rounded-lg border border-zinc-300 px-3 py-2 text-sm font-semibold text-zinc-700">
            {t("Upload image")}
            <input type="file" accept="image/*" className="hidden"
              onChange={async (e) => {
                const f = e.target.files?.[0]
                if (f) onChange(await onFile(f))
              }} />
          </label>
        </div>
      )}
    </div>
  )
}

/** Countries for the address, from the nationality list (any name can be typed). */
const COUNTRIES = [...new Set(NATIONALITIES.map(([, country]) => country))].sort()

const GENDERS = ["Male", "Female", "Other"]

/** Parse a YYYY-MM-DD value without shifting the calendar day across time zones. */
function ymdParts(value?: string | null): { y: number; m: number; d: number } | null {
  if (!value) return null
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value)
  if (!match) return null
  return { y: Number(match[1]), m: Number(match[2]), d: Number(match[3]) }
}

/** Age in whole years on `onDay` (the arrival date), else today. A typed age wins. */
function yearsOld(age: string, dob: string, onDay?: string | null): number | null {
  if (age) return Number(age)
  const born = ymdParts(dob)
  if (!born) return null
  const day = ymdParts(onDay) ?? (() => {
    const now = new Date()
    return { y: now.getFullYear(), m: now.getMonth() + 1, d: now.getDate() }
  })()
  return day.y - born.y -
    (day.m < born.m || (day.m === born.m && day.d < born.d) ? 1 : 0)
}

const filled = (value: string) => !!value.trim()

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3.5 py-2.5 text-base " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

interface Info {
  /** ID documents the property's country accepts (its localization pack). */
  id_types: string[]
  /** a help line per ID type from the pack (which copy is fine) */
  id_type_hints?: Record<string, string>
  default_nationality?: string
  /** the property asks every person for the full details (#1056) */
  full_details?: boolean
  /** asked only of a foreign guest (India: Form III); null when not asked */
  foreign_form?: {
    required: boolean
    home_nationality: string[]
    visa_types: string[]
    visa_section: string
    visa_number_label: string
    fields: ForeignField[]
  } | null
  /** how many people besides the guest this booking is for */
  max_others?: number
  /** below this age a person does not sign */
  adult_age?: number
  property: {
    property_name: string
    logo_url: string | null
    city: string
    checkin_time: string
    phone: string | null
    house_rules: string | null
    pets_policy: string | null
    children_policy: string | null
    extra_bed_policy: string | null
    id_retention: string
    privacy_contact?: string | null
    guest_retention_months?: number | null
  }
  stay: {
    reservation: string
    room_type: string
    check_in_date: string
    check_out_date: string
    nights: number
    adults: number
    children: number
    status: string
  }
  guest: {
    full_name: string
    phone: string | null
    email: string | null
    id_type: string | null
    has_id_file?: boolean
    has_address_file?: boolean
    nationality: string | null
    has_id_document: boolean
    id_document_on: string
  }
  /** the others staying, as named at booking (name and age only). A locked
   *  row was confirmed by the desk and cannot be changed here. `held` marks
   *  fields the desk already filled, so the page asks only for the rest. */
  occupants?: {
    row: string
    full_name: string
    age: number | null
    has_id: boolean
    locked: boolean
    adult?: boolean
    held?: Partial<Record<"gender" | "date_of_birth" | "nationality" | "address_line" | "city" | "country" | "signature", boolean>>
  }[]
}

interface Companion {
  /** keeps a person's own fields and signature pad when someone above is removed */
  uid: number
  row?: string
  locked: boolean
  adult: boolean | null
  held: Partial<Record<"gender" | "date_of_birth" | "nationality" | "address_line" | "city" | "country" | "signature", boolean>>
  full_name: string
  first_name: string
  last_name: string
  age: string
  id_type: string
  id_number: string
  has_id: boolean
  gender: string
  date_of_birth: string
  nationality: string
  same_address: boolean
  address_line: string
  city: string
  postcode: string
  country: string
  id_image: string
  signature: string
}

let nextUid = 0
const newCompanion = (idType: string, fullName = ""): Companion => {
  const cut = fullName.lastIndexOf(" ")
  return {
    uid: ++nextUid, locked: false, adult: null, held: {}, full_name: fullName,
    first_name: cut > 0 ? fullName.slice(0, cut) : fullName, last_name: cut > 0 ? fullName.slice(cut + 1) : "",
    age: "", id_type: idType, id_number: "", has_id: false, gender: "", date_of_birth: "", nationality: "",
    same_address: false, address_line: "", city: "", postcode: "", country: "", id_image: "", signature: "",
  }
}

const held = (o: Companion, field: keyof Companion["held"]) => !!(o.locked && o.held[field])
const hasField = (o: Companion, field: "gender" | "date_of_birth" | "nationality" | "address_line" | "city" | "country") =>
  filled(o[field]) || held(o, field)

export default function PublicCheckin() {
  const { token } = useParams()
  const { t, tn } = useT()
  // a guest's phone speaks their language: follow it until they choose
  useEffect(() => adoptGuestLanguage(), [])
  const [info, setInfo] = useState<Info | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [form, setForm] = useState({
    id_type: "", id_number: "", email: "", nationality: "",
    address_line: "", city: "", eta: "", special_requests: "",
    gender: "", date_of_birth: "", postcode: "", country: "",
  })
  const [signature, setSignature] = useState("")
  // visa and travel answers a foreign guest gives for the country's report
  const [travel, setTravel] = useState<Record<string, string>>({})
  const [addrImage, setAddrImage] = useState("") // data-URL of the address proof
  const [consent, setConsent] = useState(false)
  const [idUploaded, setIdUploaded] = useState(false)
  // everyone else staying in the room: named at booking, or added here
  const [others, setOthers] = useState<Companion[]>([])
  const setOther = (i: number, patch: Partial<Companion>) =>
    setOthers((os) => os.map((o, j) => (j === i ? { ...o, ...patch } : o)))

  useEffect(() => {
    if (!token) return
    call<Info>("kamra.public_api.precheckin_info", { token })
      .then((i) => {
        adoptUiLocale((i as unknown as { ui_locale?: { currency_symbol?: string; locale?: string } }).ui_locale)
        setPrivacyTerms((i as unknown as { ui_locale?: { privacy_authority?: string } }).ui_locale)
        setInfo(i)
        setForm((f) => ({
          ...f,
          email: i.guest.email ?? "",
          id_type: i.guest.id_type || i.id_types[0] || "",
          // blank until the guest says: never the property's own country (#1056)
          nationality: i.guest.nationality ?? "",
        }))
        // a boolean, never a URL - the guest can't be shown their own photo
        // back (Frappe refuses a Guest session any private file), so after a
        // reload this is all we can honestly say
        setIdUploaded(i.guest.has_id_document)
        setOthers((i.occupants ?? []).map((o) => ({
          ...newCompanion(i.id_types[0] ?? "", o.full_name),
          row: o.row, locked: o.locked, adult: o.adult ?? null, held: o.held ?? {},
          age: o.age != null ? String(o.age) : "", has_id: o.has_id,
        })))
        if (i.stay.status === "Submitted") setDone(true)
      })
      .catch(() => setError(t("This check-in link isn't valid. Please contact the hotel.")))
  }, [token])

  const full = !!info?.full_details
  const foreignForm = info?.foreign_form && isForeign(form.nationality, info.foreign_form.home_nationality)
    ? info.foreign_form : null
  const travelMissing = !foreignForm?.required ? [] : [
    !filled(travel.visa_type ?? "") ? t("Visa type") : null,
    !filled(travel.visa_number ?? "") ? t(foreignForm.visa_number_label) : null,
    ...foreignForm.fields.map((f) => (f.required && !filled(travel[f.key] ?? "") ? t(f.label) : null)),
  ].filter((x): x is string => !!x)
  const arrival = info?.stay.check_in_date
  const isAdult = (o: Companion) => {
    // a desk date of birth stays on the server: use the arrival-day adult flag
    if (full && held(o, "date_of_birth") && o.adult != null) return o.adult
    // with full details the date of birth decides; a typed age is ignored
    const years = yearsOld(full && o.date_of_birth ? "" : o.age, o.date_of_birth, arrival)
    return years == null || years >= (info?.adult_age ?? 18)
  }
  const companionReady = (o: Companion) => {
    if (!(o.first_name + o.last_name).trim()) return true
    const address = o.same_address || (
      hasField(o, "address_line") && hasField(o, "city") && hasField(o, "country")
    )
    return filled(o.first_name) && hasField(o, "gender") && hasField(o, "date_of_birth") &&
      hasField(o, "nationality") && address
  }
  const mainMissing = !full ? [] : [
    !filled(form.id_number) ? t("ID number") : null,
    !filled(form.gender) ? t("Gender") : null,
    !filled(form.date_of_birth) ? t("Date of birth") : null,
    !filled(form.nationality) ? t("Nationality") : null,
    !filled(form.address_line) ? t("Address") : null,
    !filled(form.city) ? t("City") : null,
    !filled(form.country) ? t("Country") : null,
  ].filter((x): x is string => !!x)
  const companionMissing = (o: Companion) => {
    if (!full || !(o.first_name + o.last_name).trim()) return [] as string[]
    return [
      !filled(o.first_name) ? t("First name") : null,
      !hasField(o, "gender") ? t("Gender") : null,
      !hasField(o, "date_of_birth") ? t("Date of birth") : null,
      !hasField(o, "nationality") ? t("Nationality") : null,
      !o.same_address && !hasField(o, "address_line") ? t("Address") : null,
      !o.same_address && !hasField(o, "city") ? t("City") : null,
      !o.same_address && !hasField(o, "country") ? t("Country") : null,
      isAdult(o) && !o.signature && !held(o, "signature")
        ? t("Signature of {name}", { name: `${o.first_name} ${o.last_name}`.trim() }) : null,
    ].filter((x): x is string => !!x)
  }
  const mainReady = !full || (
    filled(form.gender) && filled(form.date_of_birth) && filled(form.nationality) &&
    filled(form.address_line) && filled(form.city) && filled(form.country)
  )
  const detailsReady = mainReady && others.every(companionReady)
  const guestsExpected = (info?.stay.adults ?? 0) + (info?.stay.children ?? 0)
  const guestsEntered = (mainReady ? 1 : 0) + others.filter((o) =>
    (o.first_name + o.last_name).trim() && companionReady(o) &&
    (!isAdult(o) || !!o.signature || held(o, "signature"))
  ).length
  const missingNotes = [
    mainMissing.length ? `${info?.guest.full_name ?? ""}: ${mainMissing.join(", ")}` : null,
    ...others.flatMap((o) => {
      const missing = companionMissing(o)
      const name = `${o.first_name} ${o.last_name}`.trim()
      return missing.length ? [`${name}: ${missing.join(", ")}`] : []
    }),
    full && !signature ? t("Registration card - your signature") : null,
    full && !consent ? t("I accept the registration declaration.") : null,
  ].filter((x): x is string => !!x)
  // with full details on, every adult staying signs too
  const unsigned = full && others.some((o) =>
    (o.first_name + o.last_name).trim() && isAdult(o) && !o.signature && !held(o, "signature"))

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      await call("kamra.public_api.precheckin_submit", {
        token, ...form, nationality: normalizeNationality(form.nationality),
        signature, consent: consent ? 1 : 0,
        address_image: addrImage || "",
        foreign_details: foreignForm ? JSON.stringify(travel) : "",
        occupants: JSON.stringify(
          others.filter((o) => (full ? `${o.first_name}${o.last_name}` : o.full_name).trim()).map((o) => ({
            row: o.row, full_name: o.full_name.trim(), age: o.age,
            id_type: o.id_number.trim() ? o.id_type : "", id_number: o.id_number.trim(),
            ...(full && {
              first_name: o.first_name.trim(), last_name: o.last_name.trim(),
              gender: o.gender, date_of_birth: o.date_of_birth, age: "",
              nationality: normalizeNationality(o.nationality),
              same_address: o.same_address ? 1 : 0,
              ...(!o.same_address && {
                address_line: o.address_line, city: o.city, postcode: o.postcode, country: o.country,
              }),
              id_image: o.id_image, signature: isAdult(o) ? o.signature : "",
            }),
          })),
        ),
      })
      setDone(true)
    } catch {
      setError(t("Couldn't save - please check the details and try again."))
    } finally {
      setBusy(false)
    }
  }

  if (error && !info)
    return (
      <div className="flex min-h-screen items-center justify-center bg-zinc-50 px-4">
        <p className="text-zinc-500">{translate(error)}</p>
      </div>
    )
  if (!info)
    return <p className="py-20 text-center text-zinc-400">{t("Loading…")}</p>

  const { property: p, stay, guest } = info

  return (
    <div className="min-h-screen bg-zinc-50 px-4 py-8">
      <div className={full ? "mx-auto w-full min-[1080px]:w-2/3 min-[1080px]:max-w-5xl" : "mx-auto max-w-lg"}>
        <div className="mb-6 flex items-center gap-3">
          <div className="flex size-12 items-center justify-center overflow-hidden rounded-xl border border-zinc-200 bg-white shadow-sm">
            {p.logo_url ? (
              <img src={p.logo_url} alt="" className="size-full object-contain p-1" />
            ) : (
              <span className="text-lg font-bold text-brand-700">
                {p.property_name.split(" ").map((w) => w[0]).slice(0, 2).join("")}
              </span>
            )}
          </div>
          <div className="min-w-0 flex-1">
            <h1 className="text-lg font-semibold">{p.property_name}</h1>
            <p className="text-sm text-zinc-500">{t("Online check-in")} · {p.city}</p>
          </div>
          <LanguageSwitcher />
        </div>

        <div className="mb-5 rounded-xl border border-zinc-200 bg-white p-4 text-sm shadow-sm">
          <p className="font-medium">
            {guest.full_name} · {t("{type} room", { type: stay.room_type })}
          </p>
          <p className="mt-1 flex items-center gap-2 text-zinc-500">
            <CalendarDays className="size-4" aria-hidden />
            <span dir="ltr">{stay.check_in_date} → {stay.check_out_date}</span> ·{" "}
            {tn(stay.nights, "{n} night", "{n} nights")} ·{" "}
            {tn(stay.adults, "{n} adult", "{n} adults")}
            {stay.children ? ` + ${t("{n} child", { n: stay.children })}` : ""}
          </p>
          <p className="mt-1 flex items-center gap-2 text-zinc-500">
            <Clock className="size-4" aria-hidden />
            {t("Rooms ready from {time}", { time: p.checkin_time.slice(0, 5) })}
          </p>
        </div>

        {/* self-hides unless the reservation is actually Checked In - 
            stay.status here is the pre-check-in status, not the stay status */}
        {token && <GuestSelfServiceCard token={token} />}
        {token && <GuestLaundryCard token={token} />}
        {token && <GuestOrderCard token={token} />}

        {done ? (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-5 text-emerald-800">
            <p className="flex items-center gap-2 text-lg font-semibold">
              <Check className="size-5" aria-hidden />
              {t("You're checked in online")}
            </p>
            <p className="mt-1 text-sm">
              {t("Skip the paperwork at the desk - just show your ID on arrival and pick up the key. See you soon!")}
            </p>
          </div>
        ) : (
          <div className="space-y-4 rounded-xl border border-zinc-200 bg-white p-5 shadow-sm">
            <p className="text-sm text-zinc-500">
              {t("Save time at the desk - fill your details now, show the ID once on arrival.")}
            </p>
            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("ID type")}</span>
                <select className={inputCls} value={form.id_type}
                  onChange={(e) => setForm({ ...form, id_type: e.target.value })}>
                  {(info?.id_types ?? []).map((x) => <option key={x} value={x}>{t(x)}</option>)}
                </select>
              </label>
              <label className="block">
                <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("ID number")}</span>
                <input className={inputCls} value={form.id_number}
                  onChange={(e) => setForm({ ...form, id_number: e.target.value })} />
              </label>
            </div>

            {/* Optional, and it stays optional: the submit button below never
                mentions this. A guest on a locked-down phone or a bad lobby
                connection must still be able to pre-register - gating here
                would just move the queue back to the desk. */}
            <IdDocumentField
              method="kamra.public_api.precheckin_upload_id"
              params={{ token }}
              uploaded={idUploaded}
              onUploaded={() => setIdUploaded(true)}
              label={t("Add a photo of your ID (optional)")}
              hint={t("It speeds up arrival. Bring the original card either way.")}
            />
            <p className="-mt-1 text-xs text-zinc-500">
              {p.id_retention === "Verify & Discard"
                ? t("Your ID photo is used only to confirm your identity at arrival, and is permanently deleted when you check out. Only hotel staff can see it.")
                : t("Your ID photo is kept with the guest register the hotel is required by law to maintain. Only hotel staff can see it.")}
              {info?.id_type_hints?.[form.id_type] && " " + t(info.id_type_hints[form.id_type])}
            </p>

            <DocCapture
              title={t("Address proof (optional)")}
              note={t("Only if your address proof is a different document from your ID.")}
              value={addrImage}
              onChange={setAddrImage}
              onFile={fileToDataUrl}
              hasExisting={info?.guest?.has_address_file}
            />

            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Email")}</span>
                <input className={inputCls} type="email" value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })} />
              </label>
              <label className="block">
                <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Nationality")}</span>
                <input className={inputCls} value={form.nationality} list="guest-nationalities"
                  autoComplete="off" onFocus={(e) => e.target.select()}
                  onChange={(e) => setForm({ ...form, nationality: e.target.value })}
                  onBlur={(e) => setForm((f) => ({ ...f, nationality: normalizeNationality(e.target.value) }))} />
                <NationalityList id="guest-nationalities" />
              </label>
            </div>
            {foreignForm && (
              <div className="space-y-3 rounded-lg border border-zinc-200 p-3">
                <div>
                  <span className="block text-sm font-medium text-zinc-600">{t("Visa and travel")}</span>
                  <p className="text-xs text-zinc-500">
                    {foreignForm.required
                      ? t("The hotel must report every foreign guest's stay to the immigration authorities.")
                      : t("The hotel must report every foreign guest's stay to the immigration authorities. You can also give these at the desk.")}
                  </p>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <ForeignFormFields
                    fields={[
                      { key: "visa_type", label: "Visa type", required: true, options: foreignForm.visa_types },
                      { key: "visa_number", label: foreignForm.visa_number_label, required: true },
                      ...foreignForm.fields,
                    ]}
                    values={travel} markRequired={foreignForm.required}
                    inputCls={inputCls} labelCls="mb-1.5 block text-sm font-medium text-zinc-600"
                    onChange={(k, v) => setTravel((a) => ({ ...a, [k]: v }))} />
                </div>
                {travelMissing.length > 0 && (
                  <p className="text-xs text-amber-800">
                    {t("Still needed: {fields}", { fields: travelMissing.join(", ") })}
                  </p>
                )}
              </div>
            )}
            {full && (
              <div className="grid grid-cols-2 gap-3">
                <label className="block">
                  <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Gender")}</span>
                  <select className={inputCls} value={form.gender}
                    onChange={(e) => setForm({ ...form, gender: e.target.value })}>
                    <option value="">{t("Choose…")}</option>
                    {GENDERS.map((g) => <option key={g} value={g}>{t(g)}</option>)}
                  </select>
                </label>
                <label className="block">
                  <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Date of birth")}</span>
                  <input className={inputCls} type="date" value={form.date_of_birth}
                    onChange={(e) => setForm({ ...form, date_of_birth: e.target.value })} />
                </label>
              </div>
            )}
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Address")}</span>
              <input className={inputCls} value={form.address_line}
                placeholder={t("Street, area")}
                onChange={(e) => setForm({ ...form, address_line: e.target.value })} />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("City")}</span>
                <input className={inputCls} value={form.city}
                  onChange={(e) => setForm({ ...form, city: e.target.value })} />
              </label>
              {full && (
                <>
                  <label className="block">
                    <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Postal code")}</span>
                    <input className={inputCls} value={form.postcode} autoComplete="postal-code"
                      onChange={(e) => setForm({ ...form, postcode: e.target.value })} />
                  </label>
                  <label className="block">
                    <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Country")}</span>
                    <input className={inputCls} value={form.country} list="checkin-countries" autoComplete="off"
                      onChange={(e) => setForm({ ...form, country: e.target.value })} />
                  </label>
                </>
              )}
              <label className="block">
                <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Arriving around")}</span>
                <input className={inputCls} value={form.eta} placeholder={t("e.g. 14:30")}
                  onChange={(e) => setForm({ ...form, eta: e.target.value })} />
              </label>
            </div>
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Anything we should know?")}</span>
              <textarea className={inputCls} rows={2} value={form.special_requests}
                onChange={(e) => setForm({ ...form, special_requests: e.target.value })} />
            </label>
            {(p.house_rules || p.pets_policy || p.children_policy || p.extra_bed_policy) && (
              <details className="group rounded-lg border border-zinc-200 bg-zinc-50/50 p-3 text-xs">
                <summary className="flex items-center justify-between font-medium text-zinc-700 cursor-pointer select-none [&::-webkit-details-marker]:hidden">
                  <span>{t("View Hotel House Rules & Policies")}</span>
                  <span className="transition group-open:rotate-180">
                    <svg fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="16" className="size-3.5 text-zinc-500"><polyline points="6 9 12 15 18 9"></polyline></svg>
                  </span>
                </summary>
                <div className="mt-2 space-y-2 border-t border-zinc-200/60 pt-2 text-zinc-600 leading-relaxed whitespace-pre-line">
                  {p.house_rules && (
                    <div>
                      <span className="font-semibold text-zinc-700">{t("House Rules:")} </span>
                      {p.house_rules}
                    </div>
                  )}
                  {p.pets_policy && (
                    <div>
                      <span className="font-semibold text-zinc-700">{t("Pets Policy:")} </span>
                      {p.pets_policy}
                    </div>
                  )}
                  {p.children_policy && (
                    <div>
                      <span className="font-semibold text-zinc-700">{t("Children Policy:")} </span>
                      {p.children_policy}
                    </div>
                  )}
                  {p.extra_bed_policy && (
                    <div>
                      <span className="font-semibold text-zinc-700">{t("Extra Bed Policy:")} </span>
                      {p.extra_bed_policy}
                    </div>
                  )}
                </div>
              </details>
            )}

            <div className="space-y-2 rounded-lg border border-zinc-200 p-3">
              <span className="block text-sm font-medium text-zinc-600">{t("People staying with you")}</span>
              <p className="text-xs text-zinc-500">
                {full
                  ? t("Add everyone else in your room. Each person needs their name, gender, date of birth, nationality and address.")
                  : t("Add everyone else in your room. Adults need an ID number; for children, name and age are enough.")}
              </p>
              {full && (
                <p className="text-xs font-medium text-zinc-600">
                  {t("{entered} of {total} guests entered", { entered: guestsEntered, total: guestsExpected })}
                </p>
              )}
              {full && missingNotes.length > 0 && (
                <p className="text-xs text-amber-800">
                  {t("Still needed: {fields}", { fields: missingNotes.join(", ") })}
                </p>
              )}
              {others.map((o, i) => full ? (
                <div key={o.uid} className="space-y-2 rounded-lg bg-zinc-50 p-2">
                  {o.locked && Object.values(o.held).some(Boolean) && (
                    <p className="text-xs text-zinc-500">
                      {t("The hotel already has some of these details. Fill in what is still empty.")}
                    </p>
                  )}
                  <div className="grid grid-cols-2 gap-2">
                    <input className={inputCls} placeholder={t("First name")} aria-label={t("First name")} readOnly={o.locked}
                      value={o.first_name} onChange={(e) => setOther(i, { first_name: e.target.value })} />
                    <input className={inputCls} placeholder={t("Last name")} aria-label={t("Last name")} readOnly={o.locked}
                      value={o.last_name} onChange={(e) => setOther(i, { last_name: e.target.value })} />
                    {!held(o, "gender") && (
                      <select className={inputCls} aria-label={t("Gender")} value={o.gender}
                        onChange={(e) => setOther(i, { gender: e.target.value })}>
                        <option value="">{t("Gender")}</option>
                        {GENDERS.map((g) => <option key={g} value={g}>{t(g)}</option>)}
                      </select>
                    )}
                    {!held(o, "date_of_birth") && (
                      <input className={inputCls} type="date" aria-label={t("Date of birth")} title={t("Date of birth")}
                        value={o.date_of_birth} onChange={(e) => setOther(i, { date_of_birth: e.target.value })} />
                    )}
                    {!held(o, "nationality") && (
                      <input className={inputCls} placeholder={t("Nationality")} aria-label={t("Nationality")}
                        list="guest-nationalities" autoComplete="off" value={o.nationality}
                        onChange={(e) => setOther(i, { nationality: e.target.value })}
                        onBlur={(e) => setOther(i, { nationality: normalizeNationality(e.target.value) })} />
                    )}
                  </div>
                  {!(held(o, "address_line") && held(o, "city") && held(o, "country")) && (
                    <label className="flex items-center gap-2 text-sm text-zinc-600">
                      <input type="checkbox" checked={o.same_address}
                        onChange={(e) => setOther(i, { same_address: e.target.checked })} />
                      {t("Same address as the main guest")}
                    </label>
                  )}
                  {!o.same_address && !(held(o, "address_line") && held(o, "city") && held(o, "country")) && (
                    <div className="grid grid-cols-2 gap-2">
                      {!held(o, "address_line") && (
                        <input className={`${inputCls} col-span-2`} placeholder={t("Address")} aria-label={t("Address")}
                          value={o.address_line} onChange={(e) => setOther(i, { address_line: e.target.value })} />
                      )}
                      {!held(o, "city") && (
                        <input className={inputCls} placeholder={t("City")} aria-label={t("City")}
                          value={o.city} onChange={(e) => setOther(i, { city: e.target.value })} />
                      )}
                      <input className={inputCls} placeholder={t("Postal code")} aria-label={t("Postal code")}
                        value={o.postcode} onChange={(e) => setOther(i, { postcode: e.target.value })} />
                      {!held(o, "country") && (
                        <input className={inputCls} placeholder={t("Country")} aria-label={t("Country")}
                          list="checkin-countries" autoComplete="off"
                          value={o.country} onChange={(e) => setOther(i, { country: e.target.value })} />
                      )}
                    </div>
                  )}
                  <div className="grid grid-cols-2 gap-2">
                    <select className={inputCls} aria-label={t("ID type")} value={o.id_type}
                      onChange={(e) => setOther(i, { id_type: e.target.value })}>
                      {(info?.id_types ?? []).map((x) => <option key={x} value={x}>{t(x)}</option>)}
                    </select>
                    <input className={inputCls} aria-label={t("ID number")}
                      placeholder={o.has_id ? t("ID already given") : t("ID number")}
                      value={o.id_number} onChange={(e) => setOther(i, { id_number: e.target.value })} />
                  </div>
                  {!o.has_id && (
                    <DocCapture title={t("ID photo (optional)")} note="" value={o.id_image}
                      onChange={(v) => setOther(i, { id_image: v })} onFile={fileToDataUrl} />
                  )}
                  {isAdult(o) && !held(o, "signature") && (
                    <div>
                      <span className="mb-1 block text-sm font-medium text-zinc-600">
                        {t("Signature of {name}", { name: `${o.first_name} ${o.last_name}`.trim() || t("Guest") })}
                      </span>
                      <SignaturePad onChange={(v) => setOther(i, { signature: v })} />
                    </div>
                  )}
                  {!o.locked && (
                    <button type="button" className="block w-full text-right text-sm text-zinc-400 hover:text-rose-600"
                      onClick={() => setOthers((os) => os.filter((_, j) => j !== i))}>{t("Remove")}</button>
                  )}
                </div>
              ) : (
                <div key={o.uid} className="grid grid-cols-2 gap-2 rounded-lg bg-zinc-50 p-2">
                  <input className={inputCls} placeholder={t("Full name")} aria-label={t("Full name")} readOnly={o.locked}
                    value={o.full_name} onChange={(e) => setOther(i, { full_name: e.target.value })} />
                  <input className={inputCls} placeholder={t("Age")} aria-label={t("Age")} inputMode="numeric" readOnly={o.locked}
                    value={o.age} onChange={(e) => setOther(i, { age: e.target.value.replace(/\D/g, "").slice(0, 3) })} />
                  <select className={inputCls} aria-label={t("ID type")} value={o.id_type}
                    onChange={(e) => setOther(i, { id_type: e.target.value })}>
                    {(info?.id_types ?? []).map((x) => <option key={x} value={x}>{t(x)}</option>)}
                  </select>
                  <input className={inputCls} aria-label={t("ID number")}
                    placeholder={o.has_id ? t("ID already given") : t("ID number")}
                    value={o.id_number} onChange={(e) => setOther(i, { id_number: e.target.value })} />
                  {!o.locked && (
                    <button type="button" className="col-span-2 text-right text-sm text-zinc-400 hover:text-rose-600"
                      onClick={() => setOthers((os) => os.filter((_, j) => j !== i))}>{t("Remove")}</button>
                  )}
                </div>
              ))}
              {(!full || others.length < (info?.max_others ?? 0)) && (
                <button type="button" className="text-sm font-medium text-brand-700 hover:underline"
                  onClick={() => setOthers((os) => [...os, newCompanion(info?.id_types[0] ?? "")])}>
                  + {t("Add a person")}
                </button>
              )}
              <datalist id="checkin-countries">
                {COUNTRIES.map((c) => <option key={c} value={c} />)}
              </datalist>
            </div>

            <div className="rounded-lg border border-zinc-200 bg-zinc-50 p-3">
              <span className="mb-1.5 block text-sm font-medium text-zinc-600">
                {t("Registration card - your signature")}
              </span>
              {/* One instrument, widened - not a second checkbox. The notice
                  has to cover the ID photo before it's collected, but adding
                  another gate to the form whose completion rate is the whole
                  point would cost more than it protects. */}
              <p className="mb-2 text-xs text-zinc-500">
                {t("I confirm the details above are correct, agree to the hotel's registration terms and house rules, and consent to the hotel holding a copy of my ID for this stay.")}
              </p>
              <SignaturePad onChange={setSignature} />
              <label className="mt-2 flex items-start gap-2 text-xs text-zinc-600">
                <input
                  type="checkbox"
                  className="mt-0.5"
                  checked={consent}
                  onChange={(e) => setConsent(e.target.checked)}
                />
                {t("I accept the registration declaration.")}
              </label>
              <div className="mt-2">
                <PrivacyNotice propertyName={p.property_name} contact={p.privacy_contact}
                  retentionMonths={p.guest_retention_months} idRetention={p.id_retention} collectsId />
              </div>
            </div>
            {error && (
              <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
                {translate(error)}
              </div>
            )}
            <Button
              className="w-full justify-center py-2.5 text-base"
              disabled={busy || !form.id_number || !signature || !consent || unsigned || travelMissing.length > 0 || (full && !detailsReady)}
              onClick={submit}
            >
              {busy ? t("Saving…") : t("Sign & complete check-in")}
            </Button>
            <p className="text-center text-xs text-zinc-400">
              {t("Your details and signature form the guest register required by law.")}
            </p>
          </div>
        )}
      </div>
    </div>
  )
}
