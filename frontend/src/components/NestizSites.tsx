import { useState } from "react"

import { call } from "../lib/api"
import { serverError } from "../lib/resource"
import { t, useUILanguage } from "../lib/i18n"
import { Button } from "./ui/button"

type Site = {
  channel: string
  name: string
  airbnb: boolean
  credentials: { key: string; secret?: boolean }[]
  connectivity_provider?: string | null
}
type Connected = { channel: string; status: string; error?: string | null; paused?: boolean }
type Room = { listing: string; room_type: string; rates: { id: string; name?: string | null }[]; sites: Connected[] }
type Sites = { sites: Site[]; rooms: Room[] }
type Option = { id: string; title: string }

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

const STATUS: Record<string, string> = {
  authorizing: "Waiting for access",
  verifying: "Waiting for access",
  authorized: "Access given, room not chosen yet",
  connected: "On sale",
  failed: "Failed",
}

/** Nestiz has no screen of its own: its booking sites are connected here, one
 *  room type at a time. Ask the site for the property, pick which of its rooms
 *  gets each price, put it on sale. */
export default function NestizSites({ connection, refresh }: { connection: string; refresh: () => void }) {
  useUILanguage()
  const [data, setData] = useState<Sites | null>(null)
  const [listing, setListing] = useState("")
  const [channel, setChannel] = useState("")
  const [hotelId, setHotelId] = useState("")
  const [credentials, setCredentials] = useState<Record<string, string>>({})
  const [options, setOptions] = useState<Option[] | null>(null)
  const [picks, setPicks] = useState<Record<string, string>>({})
  const [allowAt, setAllowAt] = useState<string | null>(null)
  const [leaving, setLeaving] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function run(fn: () => Promise<void>) {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await fn()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
      refresh()
    }
  }
  const post = <T,>(fn: string, args: Record<string, unknown> = {}) =>
    call<T>(`kamra.channels.nestiz.${fn}`, { connection, ...args })
  const load = async () => setData(await post<Sites>("booking_sites"))
  const restart = () => {
    setOptions(null)
    setPicks({})
    setAllowAt(null)
    setNotice(null)
    setError(null)
  }

  const site = data?.sites.find((s) => s.channel === channel)
  const room = data?.rooms.find((r) => r.listing === listing)
  const siteName = (code: string) => data?.sites.find((s) => s.channel === code)?.name ?? code
  const ready = !!room && !!site && (site.airbnb || !!hotelId.trim()) && site.credentials.every((c) => credentials[c.key])

  const connect = () => run(async () => {
    const out = await post<{ options?: Option[]; authorization_url?: string }>("connect_site", {
      channel, listing, hotel_id: hotelId, credentials: site?.credentials.length ? credentials : null,
    })
    setAllowAt(out.authorization_url ?? null)
    setOptions(out.options ?? null)
    setPicks({})
  })
  const goLive = () => run(async () => {
    const out = await post<{ status?: string; error?: string | null }>("go_live", { channel, listing, rates: picks })
    await load()
    restart()
    setCredentials({})
    if (out.error) setError(out.error)
    else setNotice(t("{room} is on sale on {site}.", { room: room?.room_type ?? "", site: siteName(channel) }))
  })
  const disconnect = (from: string, code: string) => run(async () => {
    await post("disconnect_site", { channel: code, listing: from })
    setLeaving(null)
    await load()
    setNotice(t("Disconnected. {site} keeps the last prices and rooms it was sent: close them there.", { site: siteName(code) }))
  })

  return (
    <div className="space-y-3 border-t border-zinc-200 pt-4" data-testid="nestiz-sites">
      <div className="text-xs font-semibold uppercase tracking-wider text-zinc-500">{t("Booking sites")}</div>
      {!data && (
        <Button variant="outline" disabled={busy} onClick={() => { void run(load) }}>{t("Show booking sites")}</Button>
      )}
      {data && data.rooms.length === 0 && (
        <p className="text-sm text-zinc-600">{t("Create the rooms on Nestiz first.")}</p>
      )}
      {data && data.rooms.length > 0 && (
        <>
          <ul className="space-y-2 text-sm">
            {data.rooms.map((r) => (
              <li key={r.listing}>
                <div className="font-medium">{r.room_type}</div>
                {r.sites.length === 0 && <div className="text-xs text-zinc-500">{t("Not on any booking site yet")}</div>}
                {r.sites.map((s) => {
                  const key = `${r.listing}|${s.channel}`
                  return (
                    <div key={key} className="mt-1 flex flex-wrap items-center gap-2 text-xs">
                      <span>{siteName(s.channel)} · {s.paused ? t("Paused") : t(STATUS[s.status] ?? s.status)}</span>
                      {s.error && <span className="text-rose-700">{s.error}</span>}
                      {leaving === key ? (
                        <>
                          <span role="alert" className="font-semibold text-amber-900">
                            {t("Disconnect {room} from {site}?", { room: r.room_type, site: siteName(s.channel) })}
                          </span>
                          <Button disabled={busy} onClick={() => { void disconnect(r.listing, s.channel) }}>{t("Disconnect")}</Button>
                          <Button variant="ghost" disabled={busy} onClick={() => setLeaving(null)}>{t("Cancel")}</Button>
                        </>
                      ) : (
                        <Button variant="ghost" disabled={busy} onClick={() => setLeaving(key)}>{t("Disconnect")}</Button>
                      )}
                    </div>
                  )
                })}
              </li>
            ))}
          </ul>

          <div className="space-y-2 rounded-lg border border-zinc-200 p-3 text-sm">
            <div className="font-medium">{t("Connect a booking site")}</div>
            <div className="grid grid-cols-2 gap-2">
              <label className="block">
                <span className="mb-1 block text-xs font-medium text-zinc-500">{t("Room type")}</span>
                <select className={inputCls} value={listing} disabled={busy}
                  onChange={(e) => { setListing(e.target.value); restart() }}>
                  <option value="">{t("Choose…")}</option>
                  {data.rooms.map((r) => <option key={r.listing} value={r.listing}>{r.room_type}</option>)}
                </select>
              </label>
              <label className="block">
                <span className="mb-1 block text-xs font-medium text-zinc-500">{t("Booking site")}</span>
                <select className={inputCls} value={channel} disabled={busy}
                  onChange={(e) => { setChannel(e.target.value); setHotelId(""); setCredentials({}); restart() }}>
                  <option value="">{t("Choose…")}</option>
                  {data.sites.map((s) => <option key={s.channel} value={s.channel}>{s.name}</option>)}
                </select>
              </label>
              {site && !site.airbnb && (
                <label className="col-span-2 block">
                  <span className="mb-1 block text-xs font-medium text-zinc-500">{t("Your property's ID on {site}", { site: site.name })}</span>
                  <input className={inputCls} value={hotelId} disabled={busy} autoComplete="off"
                    onChange={(e) => { setHotelId(e.target.value); restart() }} />
                </label>
              )}
              {site?.credentials.map((c) => (
                <label key={c.key} className="block">
                  <span className="mb-1 block text-xs font-medium text-zinc-500">{site.name} · {c.key}</span>
                  <input className={inputCls} type={c.secret ? "password" : "text"} value={credentials[c.key] ?? ""}
                    disabled={busy} autoComplete="new-password"
                    onChange={(e) => { setCredentials({ ...credentials, [c.key]: e.target.value }); restart() }} />
                </label>
              ))}
            </div>
            {site?.connectivity_provider && (
              <p className="text-xs text-zinc-500">
                {t("First choose {provider} as the connectivity provider in your {site} account.", { provider: site.connectivity_provider, site: site.name })}
              </p>
            )}
            {allowAt && (
              <p className="text-xs text-amber-800">
                <a className="font-semibold underline" href={allowAt} target="_blank" rel="noopener noreferrer">
                  {t("Open {site} and give access", { site: siteName(channel) })}
                </a>{" "}
                {t("Then come back here and press the button again.")}
              </p>
            )}
            {!options && (
              <Button variant="outline" disabled={busy || !ready} onClick={() => { void connect() }}>{t("Find its rooms")}</Button>
            )}
            {options?.length === 0 && (
              <p className="text-xs text-amber-700">{t("{site} has no room free to connect.", { site: siteName(channel) })}</p>
            )}
            {options && options.length > 0 && room && (
              <>
                {room.rates.map((r) => (
                  <label key={r.id} className="block">
                    <span className="mb-1 block text-xs font-medium text-zinc-500">
                      {t("{rate} is sold on {site} as", { rate: r.name || t("Base price"), site: siteName(channel) })}
                    </span>
                    <select className={inputCls} value={picks[r.id] ?? ""} disabled={busy}
                      onChange={(e) => setPicks({ ...picks, [r.id]: e.target.value })}>
                      <option value="">{t("Not sold there")}</option>
                      {options.map((o) => <option key={o.id} value={o.id}>{o.title}</option>)}
                    </select>
                  </label>
                ))}
                <Button disabled={busy || !Object.values(picks).some(Boolean)} onClick={() => { void goLive() }}>
                  {t("Put on sale")}
                </Button>
              </>
            )}
          </div>
        </>
      )}
      {notice && <p className="text-xs text-emerald-700">{notice}</p>}
      {error && <p className="text-xs text-rose-600">{t(error)}</p>}
    </div>
  )
}
