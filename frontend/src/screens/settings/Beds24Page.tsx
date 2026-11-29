import { useEffect, useId, useState } from "react"
import { Link } from "react-router-dom"
import { KeyRound, ShieldCheck } from "lucide-react"
import { call, getCurrentProperty } from "../../lib/api"
import { useAuth } from "../../lib/auth"
import { useT } from "../../lib/i18n"
import { createResource, listResource, serverError, updateResource, type Row } from "../../lib/resource"
import { BEDS24_CONNECTION_FIELDS, beds24SettingsDraft, beds24SettingsPayload, emptyBeds24Settings, isBeds24ITAdmin, type Beds24SettingsDraft } from "../../lib/beds24Settings"
import ChannelConnectionActions from "../../components/ChannelConnectionActions"
import { Badge } from "../../components/ui/badge"
import { Button } from "../../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card"

const inputClass = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm focus:outline-2 focus:outline-brand-600 disabled:bg-zinc-50 disabled:text-zinc-500"

type CredentialStatus = Record<"beds24_refresh_token" | "api_key" | "webhook_secret", boolean>
const MASK = "*****"

/** IT-only credential setup. Hotel staff use the separate Sales Channels screen. */
export default function Beds24Page({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void }) {
  const { roles } = useAuth()
  const { t } = useT()
  if (!isBeds24ITAdmin(roles)) return <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">{t("Only an IT administrator can manage Beds24 credentials.")}</p>
  return <Beds24Setup onDirtyChange={onDirtyChange} />
}

function Beds24Setup({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void }) {
  const { t } = useT()
  const id = useId()
  const property = getCurrentProperty()
  const [propertyRow, setPropertyRow] = useState<Row | null>(null)
  const [connections, setConnections] = useState<Row[]>([])
  const [selected, setSelected] = useState("")
  const [draft, setDraft] = useState(emptyBeds24Settings)
  const [dirty, setDirty] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [revision, setRevision] = useState(0)
  const [credStatus, setCredStatus] = useState<CredentialStatus | null>(null)
  const saved = connections.find((row) => row.name === selected)
  const company = String(propertyRow?.company ?? "")

  useEffect(() => { onDirtyChange?.(dirty) }, [dirty, onDirtyChange])
  useEffect(() => () => { onDirtyChange?.(false) }, [onDirtyChange])
  useEffect(() => {
    let current = true
    setLoading(true); setError(null); setDirty(false)
    setDraft(emptyBeds24Settings()); setConnections([]); setPropertyRow(null)
    Promise.all([
      listResource("Property", { fields: ["name", "property_name", "company", "timezone", "currency"], filters: [["name", "=", property]], limit: 1 }),
      listResource("Channel Manager Connection", { fields: BEDS24_CONNECTION_FIELDS, filters: [["property", "=", property], ["provider", "=", "Beds24"]], limit: 100 }),
    ]).then(([properties, rows]) => {
      if (!current) return
      setPropertyRow(properties[0] ?? null); setConnections(rows)
      setSelected((old) => rows.some((row) => row.name === old) ? old : rows[0]?.name ?? "")
    }).catch((e) => { if (current) setError(serverError(e)) })
      .finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  }, [property, revision])
  useEffect(() => {
    setDraft(saved ? beds24SettingsDraft(saved) : emptyBeds24Settings())
    setDirty(false)
  }, [saved])
  useEffect(() => {
    let current = true
    setCredStatus(null)
    if (!selected) return
    call<CredentialStatus>("kamra.beds24_setup.credential_status", { connection: selected })
      .then((status) => { if (current) setCredStatus(status) })
      .catch((e) => { if (current) setError(serverError(e)) })
    return () => { current = false }
  }, [selected, revision])

  function change<K extends keyof Beds24SettingsDraft>(field: K, value: Beds24SettingsDraft[K]) {
    setDraft((old) => ({ ...old, [field]: value })); setDirty(true); setNotice(null)
  }

  async function save(e: React.FormEvent) {
    e.preventDefault()
    if (!company || !propertyRow || busy) return
    setBusy(true); setError(null); setNotice(null)
    try {
      const payload = beds24SettingsPayload(draft, property, company)
      if (selected) await updateResource("Channel Manager Connection", selected, payload)
      else await createResource("Channel Manager Connection", payload)
      // Forget entered secrets immediately after a successful save.
      setDraft((old) => ({ ...old, api_key: "", beds24_refresh_token: "", webhook_secret: "" }))
      setDirty(false); setRevision((old) => old + 1)
      setNotice(t("Beds24 settings saved. Run the read-only check before enabling synchronization."))
    } catch (e) { setError(serverError(e)) }
    finally { setBusy(false) }
  }

  const textField = (field: "external_property_id" | "beds24_timezone" | "beds24_poll_start", label: string, hint?: string) => <label className="block" htmlFor={`${id}-${field}`}>
    <span className="mb-1 block text-sm font-medium text-zinc-700">{t(label)}</span>
    <input id={`${id}-${field}`} className={inputClass} value={draft[field]} disabled={busy || (field === "external_property_id" && Boolean(saved))} required={field === "external_property_id"} autoComplete="off" onChange={(e) => change(field, e.target.value)} />
    {hint && <span className="mt-1 block text-xs leading-relaxed text-zinc-500">{t(hint)}</span>}
  </label>

  return <div className="space-y-5">
    <div className="flex flex-wrap items-center gap-2">
      <Badge tone="brand"><ShieldCheck className="me-1 size-3" aria-hidden />{t("IT administrator")}</Badge>
      <Badge>{t("Channel Manager + API")}</Badge>
      <Link to="/sales-channels" className="ms-auto text-sm text-brand-700 underline">{t("Hotel OTA requests and status")}</Link>
    </div>
    <p className="text-sm leading-relaxed text-zinc-600">{t("Connect TravigoPMS to Beds24 for room mappings, rates, availability and reservations. Each OTA needs separate hotel authorization and mapping in Beds24.")}</p>
    {loading && <p role="status" className="py-4 text-sm text-zinc-500">{t("Loading Beds24 settings…")}</p>}
    {error && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">{t(error)}</p>}
    {notice && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">{notice}</p>}
    {!loading && <>
      <Card><CardHeader><CardTitle>{t("Property and company")}</CardTitle></CardHeader><CardContent className="space-y-4">
        <dl className="grid gap-3 text-sm sm:grid-cols-3">
          <div><dt className="text-xs text-zinc-500">{t("Property")}</dt><dd className="mt-1 break-words font-medium">{String(propertyRow?.property_name ?? property)}</dd></div>
          <div><dt className="text-xs text-zinc-500">{t("Company")}</dt><dd className="mt-1 break-words font-medium">{company || t("No company assigned")}</dd></div>
          <div><dt className="text-xs text-zinc-500">{t("Local currency / timezone")}</dt><dd className="mt-1 break-words">{String(propertyRow?.currency ?? "—")} · {String(propertyRow?.timezone ?? "—")}</dd></div>
        </dl>
        {!company && <p className="text-sm text-amber-800">{t("Assign this property's company before adding Beds24 credentials.")}</p>}
        <label className="block" htmlFor={`${id}-connection`}><span className="mb-1 block text-sm font-medium text-zinc-700">{t("Saved connection")}</span>
          <select id={`${id}-connection`} className={inputClass} value={selected} disabled={busy} onChange={(e) => {
            if (dirty && !confirm(t("Leave without saving your changes?"))) return
            setSelected(e.target.value); setError(null); setNotice(null)
          }}><option value="">{t("New Beds24 connection")}</option>{connections.map((row) => <option key={row.name} value={row.name}>{row.name} · {String(row.external_property_id)}</option>)}</select>
        </label>
        <p className="text-xs text-zinc-500">{t("Credentials belong to this property, company and Beds24 property ID. A saved binding cannot be moved to another property.")}</p>
      </CardContent></Card>
      <form onSubmit={(e) => { void save(e) }} className="space-y-5" autoComplete="off">
        <Card><CardHeader><CardTitle className="flex items-center gap-2"><KeyRound className="size-4" aria-hidden />{t("Connection and credentials")}</CardTitle></CardHeader><CardContent className="space-y-4">
          <p className="text-xs text-zinc-500">{t("The official Beds24 API endpoint is fixed. Stored secrets are never displayed; leave a password field blank to keep its saved value.")}</p>
          <div className="grid gap-4 sm:grid-cols-2">
            {textField("external_property_id", "Beds24 property ID")}
            {textField("beds24_timezone", "Beds24 property timezone", "Confirm the IANA timezone in Beds24; it must match the local property.")}
            {([ ["beds24_refresh_token", "Beds24 refresh token"], ["api_key", "Beds24 read-only token (optional)"], ["webhook_secret", "Webhook secret"] ] as const).map(([field, label]) => {
              const isSaved = Boolean(credStatus?.[field])
              return <label key={field} htmlFor={`${id}-${field}`} className="block">
                <span className="mb-1 block text-sm font-medium text-zinc-700">{t(label)}</span>
                <input id={`${id}-${field}`} type="password" className={inputClass} value={draft[field]} placeholder={isSaved ? MASK : undefined} autoComplete="new-password" disabled={busy} spellCheck={false} onChange={(e) => change(field, e.target.value)} />
                {selected && credStatus && <span className={`mt-1 block text-xs ${isSaved ? "text-emerald-700" : "text-zinc-500"}`}>{isSaved ? t("Saved. Leave blank to keep the saved value.") : t("Not set yet.")}</span>}
              </label>
            })}
          </div>
          <p className="text-xs leading-relaxed text-zinc-500">{t("Use the narrowest Beds24 permissions needed: property and booking reads, and inventory writes only when publishing is required. A read-only token cannot publish rates or availability.")}</p>
        </CardContent></Card>
        <Card><CardHeader><CardTitle>{t("Synchronization controls")}</CardTitle></CardHeader><CardContent className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            {textField("beds24_poll_start", "Initial booking sync from (UTC)", "YYYY-MM-DD HH:mm:ss (UTC). Reconcile booking history before enabling inbound synchronization.")}
            <label className="block" htmlFor={`${id}-days`}><span className="mb-1 block text-sm font-medium text-zinc-700">{t("Days to push")}</span><input id={`${id}-days`} type="number" min={1} max={730} required className={inputClass} value={draft.sync_days} disabled={busy} onChange={(e) => change("sync_days", Number(e.target.value))} /></label>
          </div>
          {([ ["active", "Enable this connection"], ["beds24_inventory_verified", "Publish availability after inventory test"], ["beds24_inbound_enabled", "Receive Beds24 bookings"] ] as const).map(([field, label]) => <label key={field} className="flex items-start gap-3 text-sm"><input type="checkbox" className="mt-0.5 size-4 accent-brand-600" checked={Boolean(draft[field])} disabled={busy} onChange={(e) => change(field, e.target.checked ? 1 : 0)} /><span>{t(label)}</span></label>)}
          <p className="text-xs leading-relaxed text-zinc-500">{t("New connections start with synchronization off. Verify room/rate mappings and test booking/cancellation inventory before enabling these controls.")}</p>
          <Button type="submit" disabled={busy || !company || !propertyRow || !dirty}>{busy ? t("Saving…") : t("Save Beds24 settings")}</Button>
        </CardContent></Card>
      </form>
      {saved && <Card><CardHeader><CardTitle>{t("Connection status and checks")}</CardTitle><Badge tone={Number(saved.active) ? "green" : "zinc"}>{Number(saved.active) ? t("Enabled") : t("Disabled")}</Badge></CardHeader><CardContent className="space-y-3">
        <dl className="grid gap-3 text-sm sm:grid-cols-3"><div><dt className="text-xs text-zinc-500">{t("Currency confirmed by preflight")}</dt><dd>{String(saved.beds24_currency || "—")}</dd></div><div><dt className="text-xs text-zinc-500">{t("Last push")}</dt><dd>{String(saved.last_push || "—")}</dd></div><div><dt className="text-xs text-zinc-500">{t("Result")}</dt><dd>{String(saved.last_push_status || "—")}</dd></div></dl>
        {dirty ? <p className="text-sm text-amber-800">{t("Save your changes before running connection actions.")}</p> : <ChannelConnectionActions row={saved} reload={() => setRevision((old) => old + 1)} />}
        <Link className="inline-block text-sm text-brand-700 underline" to="/ota-mappings">{t("Review room and rate mappings")}</Link>
      </CardContent></Card>}
    </>}
  </div>
}
