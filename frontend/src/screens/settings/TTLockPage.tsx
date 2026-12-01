import { useEffect, useState } from "react"
import { call, getCurrentProperty } from "../../lib/api"
import { useT } from "../../lib/i18n"
import { Button } from "../../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card"

type Mapping = { room: string; lock_id: string; verified: boolean }
type ConfiguredFields = {
  client_id?: boolean; client_secret?: boolean; access_token?: boolean; refresh_token?: boolean
}
type Settings = {
  company: string; property: string; enabled: boolean; region: string; connection_exists: boolean; account_ref: string; service_user: string
  token_expires_ms: string; mappings: Mapping[]; site_enabled: boolean
  guest_bridge_installed: boolean; credentials_configured: boolean; configured_fields?: ConfiguredFields
  rooms: { name: string; room_number: string }[]
  states: { reservation: string; room: string; status: string; delivery_status: string }[]
}
const inputClass = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900"

export default function TTLockPage({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void }) {
  const { t } = useT()
  const property = getCurrentProperty()
  const [data, setData] = useState<Settings | null>(null)
  const [clientId, setClientId] = useState("")
  const [clientSecret, setClientSecret] = useState("")
  const [token, setToken] = useState("")
  const [refreshToken, setRefreshToken] = useState("")
  const [busy, setBusy] = useState(false)
  const [resetting, setResetting] = useState("")
  const [notice, setNotice] = useState("")
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let current = true
    setData(null); setClientId(""); setClientSecret(""); setToken(""); setRefreshToken(""); setNotice("")
    onDirtyChange?.(false)
    call<Settings>("kamra.ttlock_settings.get_settings", { property })
      .then((value) => { if (current) setData(value) })
      .catch(() => { if (current) setNotice(t("TTLock settings are unavailable. Check your property and IT permissions.")) })
    return () => { current = false }
  }, [property, revision])
  const change = (patch: Partial<Settings>) => { setData((d) => d ? { ...d, ...patch } : d); onDirtyChange?.(true) }
  const save = async () => {
    if (!data || data.property !== property) return
    setBusy(true); setNotice("")
    try {
      await call("kamra.ttlock_settings.save_settings", { property, settings: {
        enabled: data.enabled ? 1 : 0, region: data.region, account_ref: data.account_ref, service_user: data.service_user,
        token_expires_ms: data.token_expires_ms, mappings: data.mappings,
        ...(clientId ? { client_id: clientId } : {}),
        ...(clientSecret ? { client_secret: clientSecret } : {}),
        ...(token ? { access_token: token } : {}),
        ...(refreshToken ? { refresh_token: refreshToken } : {}),
      } })
      setClientId(""); setClientSecret(""); setToken(""); setRefreshToken(""); onDirtyChange?.(false); setRevision((r) => r + 1)
    } catch {
      // Never echo request/provider exceptions that could contain credentials.
      setNotice(t("Settings were not saved. Check the company, room mapping and service scope; outstanding credentials prevent mapping changes."))
    } finally { setBusy(false) }
  }
  const resetPin = async (reservation: string) => {
    if (!data || data.property !== property) return
    setResetting(reservation); setNotice("")
    try {
      await call("kamra.ttlock.staff_reset_guest_pin", { property, reservation })
      setRevision((r) => r + 1)
    } catch {
      setNotice(t("PIN reset could not be queued. Check reservation status and TTLock connection."))
    } finally { setResetting("") }
  }
  if (!data) return <p role="status">{notice || t("Loading TTLock settings...")}</p>
  return <div className="space-y-4">
    <Card><CardHeader><CardTitle>TTLock Cloud API</CardTitle></CardHeader><CardContent className="space-y-4">
      <p className="text-sm">{t("Timed guest PINs for this property. Mobile eKeys are not included.")}</p>
      <p className="text-sm text-zinc-600">{data.company} / {data.property}</p>
      {!data.guest_bridge_installed && <p role="status" className="text-sm text-amber-800">{t("Verified guest identity and delivery are not configured. Guest PIN delivery is blocked.")}</p>}
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={data.enabled} onChange={(e) => change({ enabled: e.target.checked })} />{t("Enable this property's connection")}</label>
      <label className="block text-sm">{t("Integration source")}<select className={inputClass} value={data.region} disabled={data.connection_exists} onChange={(e) => change({ region: e.target.value })}><option value="EU">{t("TTLock App / Open Platform (EU)")}</option><option value="TTHOTEL-EU">{t("TTHotel integration (EU)")}</option></select></label>
      <label className="block text-sm">{t("Confirmed TTLock account reference (EU region)")}<input className={inputClass} value={data.account_ref} onChange={(e) => change({ account_ref: e.target.value })} autoComplete="off" /></label>
      <label className="block text-sm">{t("PMS service account for PIN delivery")}<input className={inputClass} value={data.service_user} onChange={(e) => change({ service_user: e.target.value })} autoComplete="off" /></label>
      <p className="text-xs text-zinc-500">{t("Use a dedicated service account with guest.pin_delivery scope and this property. A service account alone does not verify the guest.")}</p>
      <label className="block text-sm">{t("Client ID (write only)")}<input className={inputClass} type="password" value={clientId} placeholder={data.configured_fields?.client_id ? "********" : ""} onChange={(e) => { setClientId(e.target.value); onDirtyChange?.(true) }} autoComplete="new-password" /></label>
      <label className="block text-sm">{t("Client secret (write only)")}<input className={inputClass} type="password" value={clientSecret} placeholder={data.configured_fields?.client_secret ? "********" : ""} onChange={(e) => { setClientSecret(e.target.value); onDirtyChange?.(true) }} autoComplete="new-password" /></label>
      <label className="block text-sm">{t("Access token (write only)")}<input className={inputClass} type="password" value={token} placeholder={data.configured_fields?.access_token || data.credentials_configured ? "********" : ""} onChange={(e) => { setToken(e.target.value); onDirtyChange?.(true) }} autoComplete="new-password" /></label>
      <label className="block text-sm">{t("Refresh token (write only, optional)")}<input className={inputClass} type="password" value={refreshToken} placeholder={data.configured_fields?.refresh_token ? "********" : ""} onChange={(e) => { setRefreshToken(e.target.value); onDirtyChange?.(true) }} autoComplete="new-password" /></label>
      <p className="text-xs text-zinc-500">{data.credentials_configured ? t("A token is stored. Leave secret fields blank to keep it.") : t("No token is stored. Credentials are never returned by this page.")}</p>
      <label className="block text-sm">{t("Access-token expiry (epoch milliseconds)")}<input className={inputClass} inputMode="numeric" value={data.token_expires_ms} onChange={(e) => change({ token_expires_ms: e.target.value })} /></label>
    </CardContent></Card>
    <Card><CardHeader><CardTitle>{t("Room and lock mapping")}</CardTitle></CardHeader><CardContent className="space-y-3">
      <p className="text-sm text-zinc-600">{t("Verify ownership, timed PIN support, lock clock and an online gateway or Wi-Fi connection for every lock before enabling it.")}</p>
      {data.mappings.map((m, i) => <div key={i} className="grid gap-2 rounded-lg border p-3 sm:grid-cols-2">
        <label className="text-sm">{t("Room")}<select className={inputClass} value={m.room} onChange={(e) => change({ mappings: data.mappings.map((r, n) => n === i ? { ...r, room: e.target.value } : r) })}><option value="">{t("Select room")}</option>{data.rooms.map((room) => <option key={room.name} value={room.name}>{room.room_number}</option>)}</select></label>
        <label className="text-sm">{t("TTLock lock ID")}<input className={inputClass} inputMode="numeric" value={m.lock_id} onChange={(e) => change({ mappings: data.mappings.map((r, n) => n === i ? { ...r, lock_id: e.target.value } : r) })} /></label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={m.verified} onChange={(e) => change({ mappings: data.mappings.map((r, n) => n === i ? { ...r, verified: e.target.checked } : r) })} />{t("Lock prerequisites verified")}</label>
        <Button variant="outline" onClick={() => change({ mappings: data.mappings.filter((_, n) => n !== i) })}>{t("Remove")}</Button>
      </div>)}
      <Button variant="outline" onClick={() => change({ mappings: [...data.mappings, { room: "", lock_id: "", verified: false }] })}>{t("Add room mapping")}</Button>
    </CardContent></Card>
    {notice && <p role="alert" className="text-sm text-amber-800">{notice}</p>}
    <Button disabled={busy || data.property !== property} onClick={save}>{busy ? t("Saving...") : t("Save TTLock settings")}</Button>
    <Card><CardHeader><CardTitle>{t("Recent PIN operations")}</CardTitle></CardHeader><CardContent>
      <p className="mb-3 text-sm text-zinc-600">{t("Queued or unknown does not mean access was granted or revoked. Unknown outcomes need reconciliation before retrying.")}</p>
      <div className="overflow-x-auto overscroll-x-contain"><table className="w-full min-w-[30rem] text-left text-sm"><thead><tr><th>{t("Reservation")}</th><th>{t("Room")}</th><th>{t("Status")}</th><th>{t("Delivery")}</th><th>{t("Action")}</th></tr></thead><tbody>{data.states.map((row, i) => <tr key={i}><td>{row.reservation}</td><td>{row.room}</td><td>{t(row.status)}</td><td>{row.delivery_status ? t(row.delivery_status) : "—"}</td><td>{(row.status === "Active" || row.status === "Failed") && <Button variant="outline" disabled={resetting === row.reservation} onClick={() => resetPin(row.reservation)}>{resetting === row.reservation ? t("Resetting...") : t("Reset PIN")}</Button>}</td></tr>)}</tbody></table></div>
    </CardContent></Card>
  </div>
}
