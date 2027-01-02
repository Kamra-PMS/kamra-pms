import { useEffect, useState } from "react"
import PrivacyNotice, { setPrivacyTerms } from "../components/PrivacyNotice"
import { CalendarDays, Check, Clock } from "lucide-react"
import { useParams } from "react-router-dom"
import { call } from "../lib/api"
import { Button } from "../components/ui/button"
import { SignaturePad } from "../components/SignaturePad"
import { IdDocumentField } from "../components/IdDocumentField"
import NationalityList from "../components/NationalityList"
import { normalizeNationality } from "../lib/nationalities"
import { cn } from "../lib/utils"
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

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3.5 py-2.5 text-base " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

interface Info {
  /** ID documents the property's country accepts (its localization pack). */
  id_types: string[]
  /** a help line per ID type from the pack (which copy is fine) */
  id_type_hints?: Record<string, string>
  default_nationality?: string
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
   *  row was confirmed by the desk and cannot be changed here. */
  occupants?: {
    row: string; full_name: string; age: number | null
    nationality?: string | null; has_id: boolean; locked: boolean
  }[]
}

interface Companion {
  row?: string
  locked: boolean
  full_name: string
  age: string
  nationality: string
  id_type: string
  id_number: string
  has_id: boolean
}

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
  })
  const [signature, setSignature] = useState("")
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
          nationality: i.guest.nationality ?? i.default_nationality ?? "",
        }))
        // a boolean, never a URL - the guest can't be shown their own photo
        // back (Frappe refuses a Guest session any private file), so after a
        // reload this is all we can honestly say
        setIdUploaded(i.guest.has_id_document)
        setOthers((i.occupants ?? []).map((o) => ({
          row: o.row, locked: o.locked,
          full_name: o.full_name, age: o.age != null ? String(o.age) : "",
          nationality: o.nationality ?? i.guest.nationality ?? i.default_nationality ?? "",
          id_type: i.id_types[0] ?? "", id_number: "", has_id: o.has_id,
        })))
        if (i.stay.status === "Submitted") setDone(true)
      })
      .catch(() => setError(t("This check-in link isn't valid. Please contact the hotel.")))
  }, [token])

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      await call("kamra.public_api.precheckin_submit", {
        token, ...form, nationality: normalizeNationality(form.nationality),
        signature, consent: consent ? 1 : 0,
        address_image: addrImage || "",
        occupants: JSON.stringify(
          others.filter((o) => o.full_name.trim()).map((o) => ({
            row: o.row, full_name: o.full_name.trim(), age: o.age,
            nationality: normalizeNationality(o.nationality),
            id_type: o.id_number.trim() ? o.id_type : "", id_number: o.id_number.trim(),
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
      <div className="mx-auto max-w-lg">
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
              label={t("Upload your ID document (optional)")}
              buttonLabel={t("Upload ID document")}
              replaceLabel={t("Replace ID document")}
              receivedLabel={t("ID document received")}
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
                {t("Add everyone else in your room. Adults need an ID number; for children, name and age are enough.")}
              </p>
              {others.map((o, i) => (
                <div key={i} className="grid grid-cols-2 gap-2 rounded-lg bg-zinc-50 p-2">
                  <input className={inputCls} placeholder={t("Full name")} aria-label={t("Full name")} readOnly={o.locked}
                    value={o.full_name} onChange={(e) => setOther(i, { full_name: e.target.value })} />
                  <input className={inputCls} placeholder={t("Age")} aria-label={t("Age")} inputMode="numeric" readOnly={o.locked}
                    value={o.age} onChange={(e) => setOther(i, { age: e.target.value.replace(/\D/g, "").slice(0, 3) })} />
                  <input className={cn(inputCls, "col-span-2")} placeholder={t("Nationality")}
                    aria-label={t("Nationality")} value={o.nationality} list="guest-nationalities"
                    autoComplete="off" readOnly={o.locked}
                    onFocus={(e) => e.target.select()}
                    onChange={(e) => setOther(i, { nationality: e.target.value })}
                    onBlur={(e) => setOther(i, { nationality: normalizeNationality(e.target.value) })} />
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
              <button type="button" className="text-sm font-medium text-brand-700 hover:underline"
                onClick={() => setOthers((os) => [...os, {
                  locked: false, full_name: "", age: "",
                  nationality: info?.guest.nationality ?? info?.default_nationality ?? "",
                  id_type: info?.id_types[0] ?? "", id_number: "", has_id: false,
                }])}>
                + {t("Add a person")}
              </button>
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
              disabled={busy || !form.id_number || !signature || !consent}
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
