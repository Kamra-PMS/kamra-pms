/** The Rate calendar as an Excel sheet: export a date range, change it in
 *  Excel, import it back. The import shows every change (and every bad row)
 *  first; Apply writes them, all or none. */
import { useRef, useState } from "react"
import { Download, Upload } from "lucide-react"
import { getCurrentProperty, postRaw } from "../lib/api"
import { serverError } from "../lib/resource"
import { Button } from "./ui/button"
import { Card, CardContent } from "./ui/card"
import { useT, t as translate } from "../lib/i18n"

interface Preview {
  rows: number
  applied: boolean
  changes: { row: number; room_type: string; date: string; field: string; from: unknown; to: unknown }[]
  errors: { row: number; error: string }[]
}

const SHOWN = 200
const shown = (v: unknown) => (v === null || v === undefined || v === 0 || v === "" ? "–" : String(v))

async function send(file: File, dryRun: boolean): Promise<Preview> {
  const fd = new FormData()
  fd.append("file", file, file.name)
  fd.append("property", getCurrentProperty() ?? "")
  fd.append("dry_run", dryRun ? "1" : "0")
  const res = await postRaw("/api/method/kamra.rate_sheet.import_rate_sheet", fd)
  const body = await res.text()
  if (!res.ok) throw new Error(serverError(Object.assign(new Error(), { status: res.status, body })))
  return (JSON.parse(body) as { message: Preview }).message
}

export default function RateSheet({ from, canEdit, onApplied }: { from?: string; canEdit?: boolean; onApplied: () => void }) {
  const { t, tn } = useT()
  const [days, setDays] = useState(31)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const exportUrl = `/api/method/kamra.rate_sheet.export_rate_sheet?${new URLSearchParams({
    property: getCurrentProperty() ?? "", from_date: from ?? "", days: String(days),
  })}`

  const run = (f: File, dryRun: boolean) => {
    setBusy(true)
    setNote(null)
    send(f, dryRun)
      .then((p) => {
        setPreview(dryRun ? p : null)
        if (!dryRun) {
          setFile(null)
          setNote(p.applied ? t("Saved.") : t("Nothing was saved. Check the sheet and import it again."))
          if (p.applied) onApplied()
        }
      })
      .catch((e) => setNote(serverError(e)))
      .finally(() => setBusy(false))
  }

  return (
    <Card>
      <CardContent className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium text-zinc-900">{t("Excel")}</span>
          <select
            className="rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm"
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            aria-label={t("Days in the sheet")}
          >
            {[31, 62, 92].map((d) => (
              <option key={d} value={d}>{t("{n} days", { n: d })}</option>
            ))}
          </select>
          <a href={exportUrl} className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 px-3 py-1.5 hover:bg-zinc-50">
            <Download className="size-4" aria-hidden />
            {t("Export to Excel")}
          </a>
          {canEdit && (
            <>
              <Button variant="outline" disabled={busy} onClick={() => fileRef.current?.click()}>
                <Upload className="size-4" aria-hidden />
                {t("Import Excel")}
              </Button>
              <input
                ref={fileRef}
                type="file"
                hidden
                accept=".xlsx,.xlsm,.csv"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  e.target.value = ""
                  if (!f) return
                  setFile(f)
                  run(f, true)
                }}
              />
            </>
          )}
          {note && <span role="status" className="text-xs text-zinc-500">{translate(note)}</span>}
        </div>
        <p className="text-xs text-zinc-500">
          {t("The sheet starts on the first date shown. Change prices and restrictions in Excel, then import it: you see every change before it is saved.")}
        </p>

        {preview && file && (
          <div className="space-y-2 border-t border-zinc-100 pt-3">
            <p className="font-medium text-zinc-900">
              {tn(preview.changes.length, "{n} change", "{n} changes")} · {tn(preview.rows, "{n} row read", "{n} rows read")}
            </p>
            {preview.errors.length > 0 && (
              <ul className="space-y-1 text-rose-700">
                {preview.errors.slice(0, SHOWN).map((e) => (
                  <li key={`${e.row}-${e.error}`}>
                    {e.row ? t("Row {n}", { n: e.row }) + ": " : ""}{e.error}
                  </li>
                ))}
              </ul>
            )}
            {preview.changes.length > 0 && (
              <div className="max-h-80 overflow-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="text-start text-zinc-500">
                      <th className="px-2 py-1 text-start font-medium">{t("Row")}</th>
                      <th className="px-2 py-1 text-start font-medium">{t("Room type")}</th>
                      <th className="px-2 py-1 text-start font-medium">{t("Date")}</th>
                      <th className="px-2 py-1 text-start font-medium">{t("Change")}</th>
                      <th className="px-2 py-1 text-end font-medium">{t("Now")}</th>
                      <th className="px-2 py-1 text-end font-medium">{t("New")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {preview.changes.slice(0, SHOWN).map((c) => (
                      <tr key={`${c.row}-${c.field}`} className="border-t border-zinc-100">
                        <td className="px-2 py-1 tabular-nums">{c.row}</td>
                        <td className="px-2 py-1">{c.room_type}</td>
                        <td className="px-2 py-1 tabular-nums">{c.date}</td>
                        <td className="px-2 py-1">{t(c.field)}</td>
                        <td className="px-2 py-1 text-end tabular-nums">{shown(c.from)}</td>
                        <td className="px-2 py-1 text-end tabular-nums font-medium">{shown(c.to)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {preview.changes.length > SHOWN && (
                  <p className="pt-1 text-zinc-500">{t("Showing the first {n}.", { n: SHOWN })}</p>
                )}
              </div>
            )}
            <div className="flex gap-2">
              <Button disabled={busy || preview.errors.length > 0 || preview.changes.length === 0} onClick={() => run(file, false)}>
                {t("Apply")}
              </Button>
              <Button variant="outline" disabled={busy} onClick={() => { setPreview(null); setFile(null) }}>
                {t("Cancel")}
              </Button>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
