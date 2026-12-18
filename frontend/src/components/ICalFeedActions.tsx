import { useState } from "react"

import { call } from "../lib/api"
import { serverError, type Row } from "../lib/resource"
import { Button } from "./ui/button"
import { t } from "../lib/i18n"

type SyncResult = Record<string, number | boolean | string>

const heading = "text-xs font-semibold uppercase tracking-wider text-zinc-500"

/** Kamra's calendar link to paste into the site, and a sync on demand. */
export default function ICalFeedActions({ row, reload }: { row: Row; reload: () => void }) {
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const link = String(row.export_url || "")

  async function syncNow() {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const out = await call<SyncResult>("kamra.ical.sync_now", { feed: String(row.name) })
      if (out.error) setError(String(out.error))
      else setNotice(t("Calendar read."))
      reload()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3 border-t border-zinc-200 pt-4">
      <div className={heading}>{t("Calendar sync")}</div>
      {link && (
        <div className="space-y-1 text-sm">
          <div className="text-zinc-600">{t("Paste this link into the site's import calendar box.")}</div>
          <div className="flex gap-2">
            <input readOnly value={link} className="w-full rounded-lg border border-zinc-300 bg-zinc-50 px-3 py-1.5 text-xs" />
            <Button variant="outline" onClick={() => { void navigator.clipboard.writeText(link).then(() => setNotice(t("Link copied."))) }}>
              {t("Copy")}
            </Button>
          </div>
        </div>
      )}
      {row.import_url ? (
        <Button variant="outline" disabled={busy} onClick={() => { void syncNow() }}>
          {t("Sync now")}
        </Button>
      ) : null}
      {notice && <div role="status" className="text-sm text-emerald-700">{notice}</div>}
      {error && <div role="alert" className="text-sm text-red-700">{error}</div>}
    </div>
  )
}
