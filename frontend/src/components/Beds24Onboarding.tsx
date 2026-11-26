import { useEffect, useId, useState } from "react"
import { call } from "../lib/api"
import { useAuth } from "../lib/auth"
import { serverError, type Row } from "../lib/resource"
import { t, useUILanguage } from "../lib/i18n"
import { Button } from "./ui/button"

type Mapping = {
  name: string
  room_type: string
  external_room_id: string
  external_rate_id: string
  rate_plan: string
}
type Context = {
  connection: string
  property: string
  property_name: string
  beds24_property_id: string
  currency: string
  mappings: Mapping[]
  mock_only: true
  provider_at_ota: "Beds24"
}
type Request = {
  channel: "Agoda" | "Booking.com"
  hotel_id: string
  contact_name: string
  contact_email: string
  contact_phone: string
  mapping_ids: string[]
  mapping_notes: string
}
type Preview = {
  mock_only: true
  delivered: false
  persisted: false
  status: "mock_preview" | "mock_submitted"
  preview_id: string
  receipt?: string
  mail: { to: string[]; cc: string[]; bcc: string[]; subject: string; body: string }
}

const initial: Request = {
  channel: "Agoda", hotel_id: "", contact_name: "", contact_email: "",
  contact_phone: "", mapping_ids: [], mapping_notes: "",
}
const inputClass = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm focus:outline-2 focus:outline-brand-600 disabled:bg-zinc-50"
const guides = {
  Agoda: "https://wiki.beds24.com/index.php/Agoda.com",
  "Booking.com": "https://wiki.beds24.com/index.php/PMSs:_How_to_connect_to_Beds24_and_use_Booking.com_via_API_V2",
}

function checkedPreview(value: Preview): Preview {
  if (value.mock_only !== true || value.delivered !== false || value.persisted !== false
    || value.mail?.to?.length !== 1 || value.mail.to[0] !== "operations@example.invalid"
    || value.mail.cc.length !== 0 || value.mail.bcc.length !== 0) {
    throw new Error("The mock onboarding response was invalid.")
  }
  return value
}

/** An intentionally non-deliverable onboarding rehearsal, tied to a saved connection.
 * No endpoint in this component sends mail or changes Beds24/OTA settings. */
export default function Beds24Onboarding({ row }: { row: Row }) {
  useUILanguage()
  const { allowed } = useAuth()
  const canConfigure = allowed("Channel Manager Connection", "configure", ["System Manager", "Hotel Admin"])
  const id = useId()
  const connection = String(row.name)
  const [context, setContext] = useState<Context | null>(null)
  const [draft, setDraft] = useState<Request>(initial)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!canConfigure) return
    let current = true
    setContext(null)
    setPreview(null)
    setError(null)
    setDraft(initial)
    call<Context>("kamra.beds24_onboarding.onboarding_context", { connection })
      .then((value) => {
        if (!current) return
        if (value.mock_only !== true || value.connection !== connection) {
          throw new Error("The mock onboarding context was invalid.")
        }
        setContext(value)
        setDraft({ ...initial, mapping_ids: value.mappings.map((mapping) => mapping.name) })
      })
      .catch((e) => { if (current) setError(serverError(e)) })
    return () => { current = false }
  }, [connection, row.external_property_id, canConfigure])

  function change<K extends keyof Request>(key: K, value: Request[K]) {
    setDraft((old) => ({ ...old, [key]: value }))
    setPreview(null)
    setError(null)
  }

  async function run(submit: boolean) {
    if (busy || !context || (submit && !preview)) return
    setBusy(true)
    setError(null)
    try {
      const result = await call<Preview>(
        `kamra.beds24_onboarding.${submit ? "submit_mock_onboarding" : "preview_onboarding"}`,
        { connection, payload: draft, ...(submit ? { preview_id: preview?.preview_id } : {}) },
      )
      setPreview(checkedPreview(result))
    } catch (e) {
      setError(serverError(e))
      setPreview(null)
    } finally {
      setBusy(false)
    }
  }

  if (!canConfigure) return null

  return <section aria-label={t("MOCK OTA onboarding")} className="space-y-3 rounded-lg border border-amber-200 bg-amber-50/30 p-3">
    <h3 className="text-xs font-semibold uppercase tracking-wider text-amber-800">{t("MOCK OTA onboarding")}</h3>
    <p className="text-xs leading-relaxed text-zinc-600">{t("Rehearse an Agoda or Booking.com onboarding request. Preview and mock submission do not send email, save a request or change any channel settings.")}</p>
    <p className="text-xs leading-relaxed text-zinc-600">{t("The hotel's connectivity provider at the OTA remains Beds24. Hotel authorization and OTA room/rate mapping require a separate setup process; the API adapter does not provision OTA connections.")}</p>
    {error && <p role="alert" className="text-sm text-rose-700">{t(error)}</p>}
    {!context && !error && <p role="status" className="text-xs text-zinc-500">{t("Loading saved connection and mappings…")}</p>}
    {context && <>
      <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
        <dt className="text-zinc-500">{t("Saved connection")}</dt><dd>{context.connection}</dd>
        <dt className="text-zinc-500">{t("Property")}</dt><dd>{context.property_name} · {context.property}</dd>
        <dt className="text-zinc-500">{t("Beds24 property ID")}</dt><dd>{context.beds24_property_id}</dd>
        <dt className="text-zinc-500">{t("Currency")}</dt><dd>{context.currency}</dd>
      </dl>
      <fieldset disabled={busy} className="space-y-3 disabled:opacity-60">
        <div>
          <label htmlFor={`${id}-channel`} className="mb-1 block text-xs font-medium">{t("OTA channel")}</label>
          <select id={`${id}-channel`} className={inputClass} value={draft.channel} onChange={(e) => change("channel", e.target.value as Request["channel"])}>
            <option>Agoda</option><option>Booking.com</option>
          </select>
        </div>
        <div>
          <label htmlFor={`${id}-hotel`} className="mb-1 block text-xs font-medium">{t("OTA hotel ID")}</label>
          <input id={`${id}-hotel`} className={inputClass} value={draft.hotel_id} inputMode="numeric" maxLength={20} onChange={(e) => change("hotel_id", e.target.value)} />
        </div>
        <div>
          <label htmlFor={`${id}-name`} className="mb-1 block text-xs font-medium">{t("Business contact name")}</label>
          <input id={`${id}-name`} className={inputClass} value={draft.contact_name} autoComplete="off" maxLength={140} onChange={(e) => change("contact_name", e.target.value)} />
        </div>
        <div>
          <label htmlFor={`${id}-email`} className="mb-1 block text-xs font-medium">{t("Business contact email")}</label>
          <input id={`${id}-email`} type="email" className={inputClass} value={draft.contact_email} autoComplete="off" maxLength={254} onChange={(e) => change("contact_email", e.target.value)} />
        </div>
        <div>
          <label htmlFor={`${id}-phone`} className="mb-1 block text-xs font-medium">{t("Business contact phone (optional)")}</label>
          <input id={`${id}-phone`} type="tel" className={inputClass} value={draft.contact_phone} autoComplete="off" maxLength={40} onChange={(e) => change("contact_phone", e.target.value)} />
        </div>
        <fieldset className="space-y-1.5">
          <legend className="mb-1 text-xs font-medium">{t("Existing Kamra → Beds24 mappings (context only)")}</legend>
          {context.mappings.length === 0 && <p className="text-xs text-amber-800">{t("No mappings saved. Room and rate mapping will need separate review.")}</p>}
          {context.mappings.map((mapping) => <label key={mapping.name} className="flex items-start gap-2 text-xs">
            <input type="checkbox" className="mt-0.5" checked={draft.mapping_ids.includes(mapping.name)} onChange={(e) => change("mapping_ids", e.target.checked ? [...draft.mapping_ids, mapping.name] : draft.mapping_ids.filter((name) => name !== mapping.name))} />
            <span>{mapping.room_type} → {mapping.external_room_id} · {mapping.external_rate_id || t("No daily-price mapping")} · {mapping.rate_plan || t("Room base price")}</span>
          </label>)}
        </fieldset>
        <div>
          <label htmlFor={`${id}-notes`} className="mb-1 block text-xs font-medium">{t("Room/rate mapping notes (optional)")}</label>
          <textarea id={`${id}-notes`} rows={3} className={inputClass} value={draft.mapping_notes} maxLength={4000} onChange={(e) => change("mapping_notes", e.target.value)} />
          <p className="mt-1 text-xs text-zinc-500">{t("Use test business details. Do not enter passwords, API tokens, guest or payment information.")}</p>
        </div>
      </fieldset>
      <a className="inline-block text-xs text-brand-700 underline" href={guides[draft.channel]} target="_blank" rel="noreferrer">{t("Official Beds24 setup guide")}</a>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" disabled={busy} onClick={() => { void run(false) }}>{t("Preview MOCK request")}</Button>
        <Button type="button" disabled={busy || !preview || preview.status === "mock_submitted"} onClick={() => { void run(true) }}>{t("Submit MOCK only")}</Button>
      </div>
      {preview && <div role="status" className="space-y-2 rounded-lg border border-zinc-200 bg-white p-3 text-xs">
        <p className="font-medium text-amber-800">{preview.status === "mock_submitted" ? t("Mock submitted locally; no email sent and no request saved.") : t("Mock preview; no email sent.")}</p>
        {preview.receipt && <p>{t("Mock receipt")}: {preview.receipt}</p>}
        <p>{t("MOCK recipient")}: {preview.mail.to.join(", ")}</p>
        <p>{t("Subject")}: {preview.mail.subject}</p>
        <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words font-sans leading-relaxed">{preview.mail.body}</pre>
      </div>}
    </>}
  </section>
}
