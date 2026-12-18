import { useCallback, useEffect, useState } from "react"

import { Button } from "../../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card"
import { call } from "../../lib/api"
import { useT } from "../../lib/i18n"
import { serverError } from "../../lib/resource"

/** Settings → Email inbox: the property's own mailbox (reservations@...)
 *  in the Guest inbox. Backend: kamra.guest_email (hotel admins). The
 *  password is write-only: it is sent when typed and never read back. */

interface Status {
  connected: boolean
  email_id?: string
  imap_host?: string
  imap_port?: number | null
  imap_ssl?: boolean
  smtp_host?: string
  smtp_port?: number | null
  enabled?: boolean
  can_reply?: boolean
  failed_attempts?: number
  last_received_at?: string | null
  last_error?: { message: string; at: string } | null
}

interface Form {
  email_id: string
  imap_host: string
  imap_port: number
  imap_ssl: boolean
  smtp_host: string
  smtp_port: number
  password: string
  enabled: boolean
}

const M = "kamra.guest_email."

const toForm = (s: Status): Form => ({
  email_id: s.email_id ?? "",
  imap_host: s.imap_host ?? "",
  imap_port: s.imap_port ?? 993,
  imap_ssl: s.imap_ssl ?? true,
  smtp_host: s.smtp_host && s.smtp_host !== s.imap_host ? s.smtp_host : "",
  smtp_port: s.smtp_port ?? 587,
  password: "",
  enabled: s.enabled ?? true,
})

export function EmailInboxPage({ property }: { property: string }) {
  const { t } = useT()
  const [status, setStatus] = useState<Status | null>(null)
  const [form, setForm] = useState<Form | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null)

  const show = (s: Status) => { setStatus(s); setForm(toForm(s)) }
  const load = useCallback(() => {
    call<Status>(`${M}mailbox`, { property }).then(show, (e) => setNote({ ok: false, text: serverError(e) }))
  }, [property])
  useEffect(load, [load])

  if (!status || !form) return note ? <p className="text-sm text-rose-700">{note.text}</p> : <p className="text-sm text-zinc-500">{t("Loading…")}</p>
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => f && { ...f, [k]: v })

  async function run(method: string, params: Record<string, unknown>, after: (out: unknown) => void) {
    setBusy(true)
    setNote(null)
    try {
      after(await call(`${M}${method}`, { property, ...params }))
    } catch (e) {
      setNote({ ok: false, text: serverError(e) })
    } finally {
      setBusy(false)
    }
  }

  const save = () => run("save_mailbox", {
    email_id: form.email_id.trim(), imap_host: form.imap_host.trim(), imap_port: form.imap_port,
    imap_ssl: form.imap_ssl ? 1 : 0, smtp_host: form.smtp_host.trim(), smtp_port: form.smtp_port,
    enabled: form.enabled ? 1 : 0, ...(form.password ? { password: form.password } : {}),
  }, (s) => { show(s as Status); setNote({ ok: true, text: t("Saved. The mailbox logged in.") }) })

  const field = (k: "email_id" | "imap_host" | "smtp_host" | "password", label: string, type = "text", placeholder = "") => (
    <label className="block text-sm">
      <span className="mb-1 block text-xs font-medium text-zinc-500">{t(label)}</span>
      <input type={type} value={form[k]} placeholder={placeholder} autoComplete={type === "password" ? "new-password" : "off"}
        onChange={(e) => set(k, e.target.value)}
        className="w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm" />
    </label>
  )
  const port = (k: "imap_port" | "smtp_port", label: string) => (
    <label className="block text-sm">
      <span className="mb-1 block text-xs font-medium text-zinc-500">{t(label)}</span>
      <input type="number" min={1} max={65535} value={form[k] || ""}
        onChange={(e) => set(k, Number(e.target.value) || 0)}
        className="w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm" />
    </label>
  )

  return (
    <div className="space-y-4">
      {status.connected && (
        <Card>
          <CardHeader><CardTitle>{t("Status")}</CardTitle></CardHeader>
          <CardContent className="space-y-1 text-sm text-zinc-600">
            <p>
              {status.enabled
                ? t("Reading {email} every few minutes.", { email: status.email_id ?? "" })
                : t("Not reading {email}: it is switched off, or was switched off after failed logins.", { email: status.email_id ?? "" })}
            </p>
            <p>{status.last_received_at
              ? t("Last email received: {when}", { when: status.last_received_at })
              : t("No email received yet.")}</p>
            {status.last_error && (
              <p className="text-rose-700">{t("Last fetch error ({when}): {error}", { when: status.last_error.at, error: status.last_error.message })}</p>
            )}
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader><CardTitle>{status.connected ? t("Mailbox") : t("Connect a mailbox")}</CardTitle></CardHeader>
        <CardContent className="space-y-3 text-sm">
          <p className="text-zinc-600">
            {t("Guest emails to this address appear in the Guest inbox, linked to the guest and their stay. Replies go out from this address. For Gmail or Microsoft 365, use an app password.")}
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            {field("email_id", "Email address", "email", "reservations@yourhotel.com")}
            {field("password", status.connected ? "Password (blank keeps the saved one)" : "Password", "password")}
            {field("imap_host", "IMAP server", "text", "imap.gmail.com")}
            {port("imap_port", "IMAP port")}
            {field("smtp_host", "SMTP server (blank: same as IMAP)", "text", "smtp.gmail.com")}
            {port("smtp_port", "SMTP port")}
          </div>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={form.imap_ssl} onChange={(e) => set("imap_ssl", e.target.checked)} />
            {t("IMAP uses SSL")}
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={form.enabled} onChange={(e) => set("enabled", e.target.checked)} />
            {t("Read this mailbox into the Guest inbox")}
          </label>
          {note && <p className={note.ok ? "text-emerald-700" : "text-rose-700"}>{note.text}</p>}
          <div className="flex flex-wrap gap-2">
            <Button disabled={busy || !form.email_id.trim() || !form.imap_host.trim() || (!status.connected && !form.password)}
              onClick={() => { void save() }}>
              {status.connected ? t("Save") : t("Connect")}
            </Button>
            {status.connected && (
              <>
                <Button variant="outline" disabled={busy}
                  onClick={() => { void run("test_mailbox", {}, (o) => {
                    const r = o as { ok: boolean; error: string | null }
                    setNote(r.ok ? { ok: true, text: t("Logged in to IMAP and SMTP.") } : { ok: false, text: r.error ?? "" })
                  }) }}>
                  {t("Test connection")}
                </Button>
                <Button variant="outline" disabled={busy}
                  onClick={() => {
                    if (!confirm(t("Stop reading this mailbox? Emails already in Kamra stay."))) return
                    void run("disconnect_mailbox", {}, (s) => show(s as Status))
                  }}>
                  {t("Disconnect")}
                </Button>
              </>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
