/*  Phone system: how Kamra reaches the hotel's phone exchange - which
    connector, its address and login - with a test, a resync of every
    extension and the result of the last one. A blank password keeps the one
    stored. Backend: kamra.phones phone_system, save_phone_system,
    test_phone_system, and kamra.pbx resync. */

import { useCallback, useEffect, useState } from "react"
import { RefreshCw } from "lucide-react"

import { Badge } from "../../components/ui/badge"
import { Button } from "../../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card"
import { Switch } from "../../components/ui/switch"
import { useT } from "../../lib/i18n"
import { serverError } from "../../lib/resource"
import { ErrorNote, Field, Notice, PageHeader, SwitchRow, inputCls, phones, useMoment } from "./shared"

interface System {
  adapter?: string
  enabled?: number
  url?: string | null
  username?: string | null
  endpoint_options?: string | null
  last_sync_at?: string | null
  last_sync_ok?: number | null
  last_error?: string | null
  has_password?: boolean
}

interface Data {
  system: System
  adapters: { key: string; label: string }[]
  exists: boolean
  can_change_connection: boolean
}

export default function PhoneSystem() {
  const { t } = useT()
  const [data, setData] = useState<Data | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    phones<Data>("phone_system")
      .then((d) => {
        setData(d)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [])
  useEffect(load, [load])

  return (
    <div className="space-y-4">
      <PageHeader
        title={t("Phone system")}
        description={t("How Kamra reaches the hotel's phone exchange. Kamra decides what each phone may do and the exchange follows.")}
      />
      <ErrorNote error={error} />
      {!data ? (
        !error && <p className="py-10 text-center text-zinc-400">{t("Loading…")}</p>
      ) : (
        <SystemForm data={data} onChanged={load} />
      )}
    </div>
  )
}

function SystemForm({ data, onChanged }: { data: Data; onChanged: () => void }) {
  const { t } = useT()
  const moment = useMoment()
  const saved = data.system
  const [adapter, setAdapter] = useState(saved.adapter ?? data.adapters[0]?.key ?? "none")
  const [enabled, setEnabled] = useState(data.exists ? !!saved.enabled : true)
  const [url, setUrl] = useState(saved.url ?? "")
  const [username, setUsername] = useState(saved.username ?? "")
  const [password, setPassword] = useState("")
  const [options, setOptions] = useState(saved.endpoint_options ?? "")
  const [busy, setBusy] = useState<"save" | "test" | "resync" | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ text: string; tone?: "amber" } | null>(null)

  const connects = adapter !== "none"
  // the address and the phone options are IT's (System Manager)
  const itOnly = !data.can_change_connection
  const dirty =
    adapter !== (saved.adapter ?? "none") ||
    enabled !== (data.exists ? !!saved.enabled : true) ||
    url !== (saved.url ?? "") ||
    username !== (saved.username ?? "") ||
    options !== (saved.endpoint_options ?? "") ||
    !!password

  async function run(what: "save" | "test" | "resync", work: () => Promise<void>) {
    setBusy(what)
    setError(null)
    setNotice(null)
    try {
      await work()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(null)
    }
  }

  const save = () =>
    run("save", async () => {
      await phones("save_phone_system", {
        values: { adapter, enabled: enabled ? 1 : 0, url: url.trim(), username: username.trim(), password, endpoint_options: options },
      })
      setPassword("")
      setNotice({ text: t("Saved.") })
      onChanged()
    })

  const test = () =>
    run("test", async () => {
      const out = await phones<{ ok: boolean; message: string }>("test_phone_system")
      setNotice(
        out.ok
          ? { text: t("The phone system answered. {message}", { message: out.message }) }
          : { text: t("The phone system did not answer: {message}", { message: out.message || t("no reason given") }), tone: "amber" },
      )
    })

  const resync = () =>
    run("resync", async () => {
      const out = await phones<{ applied: number; failed: string[] }>("resync")
      setNotice(
        out.failed.length
          ? { text: t("Sent again, but the phone system did not take: {list}.", { list: out.failed.join(", ") }), tone: "amber" }
          : { text: t("Everything was sent to the phone system again.") },
      )
      onChanged()
    })

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <Card>
        <CardHeader>
          <CardTitle>{t("Connection")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <Field label={t("Phone system")}>
            <select className={inputCls} value={adapter} onChange={(e) => setAdapter(e.target.value)}>
              {data.adapters.map((a) => (
                <option key={a.key} value={a.key}>{t(a.label)}</option>
              ))}
            </select>
          </Field>
          {connects ? (
            <>
              <SwitchRow label={t("Connected")} hint={t("When off, Kamra keeps the records and sends nothing to the phone system.")}>
                <Switch on={enabled} label={t("Connected")} onToggle={() => setEnabled(!enabled)} />
              </SwitchRow>
              <Field
                label={t("Address")}
                hint={
                  itOnly
                    ? t("Only IT (System Manager) can change the address.")
                    : t("For Asterisk, the ARI address, for example http://192.168.1.10:8088/ari.")
                }
              >
                <input className={inputCls} value={url} disabled={itOnly} onChange={(e) => setUrl(e.target.value)} />
              </Field>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label={t("User")}>
                  <input className={inputCls} autoComplete="off" value={username} onChange={(e) => setUsername(e.target.value)} />
                </Field>
                <Field
                  label={t("Password")}
                  hint={saved.has_password ? t("A password is stored. Leave this empty to keep it.") : undefined}
                >
                  <input
                    className={inputCls}
                    type="password"
                    autoComplete="new-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </Field>
              </div>
              <Field
                label={t("Phone options")}
                hint={
                  itOnly
                    ? t("Only IT (System Manager) can change the phone options.")
                    : t("One option per line, for example allow=opus,ulaw. Kamra sets the context itself. Empty uses the connector's own defaults.")
                }
              >
                <textarea
                  className={`${inputCls} font-mono text-xs`}
                  rows={5}
                  value={options}
                  disabled={itOnly}
                  onChange={(e) => setOptions(e.target.value)}
                />
              </Field>
            </>
          ) : (
            <p className="text-sm text-zinc-500">
              {t("No phone system is connected. Kamra keeps the room records and wake-up calls but sends nothing to a phone.")}
            </p>
          )}
          <ErrorNote error={error} />
          {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
          <div className="flex flex-wrap gap-2">
            <Button disabled={!!busy || !dirty} onClick={save}>
              {busy === "save" ? t("Saving…") : t("Save")}
            </Button>
            <Button
              variant="outline"
              disabled={!!busy || dirty || !connects || !data.exists}
              title={dirty ? t("Save your changes first.") : undefined}
              onClick={test}
            >
              {busy === "test" ? t("Testing…") : t("Test connection")}
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("Last resync")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {saved.last_sync_at ? (
            <>
              <p className="flex flex-wrap items-center gap-2">
                <span className="tabular-nums">{moment(saved.last_sync_at)}</span>
                <Badge tone={saved.last_sync_ok ? "green" : "rose"}>{saved.last_sync_ok ? t("All applied") : t("With errors")}</Badge>
              </p>
              {saved.last_error && (
                <p className="whitespace-pre-wrap rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                  {saved.last_error}
                </p>
              )}
            </>
          ) : (
            <p className="text-zinc-500">{t("Not resynced yet.")}</p>
          )}
          <p className="text-xs text-zinc-500">
            {t("A resync gives the phone system every room, staff and department number again. Kamra is the master copy.")}
          </p>
          <Button
            variant="outline"
            disabled={!!busy || dirty || !connects || !data.exists || !saved.enabled}
            title={dirty ? t("Save your changes first.") : undefined}
            onClick={resync}
          >
            <RefreshCw className={busy === "resync" ? "size-4 animate-spin" : "size-4"} aria-hidden />
            {busy === "resync" ? t("Sending…") : t("Resync all")}
          </Button>
        </CardContent>
      </Card>
    </div>
  )
}
