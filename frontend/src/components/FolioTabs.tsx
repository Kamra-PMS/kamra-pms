/*  The folio's Notes, Documents and Audit tabs (kamra.folio_tabs). Notes are
    staff notes with who wrote them and when. Documents are private files on
    the folio (a company PO, an ID), uploaded with Frappe's upload_file so
    the folio's own permissions apply. Audit is read-only history. */

import { useCallback, useEffect, useRef, useState } from "react"
import { Paperclip, Trash2 } from "lucide-react"
import { call, uploadTo } from "../lib/api"
import { deleteResource, serverError } from "../lib/resource"
import { useT } from "../lib/i18n"
import { Badge } from "./ui/badge"
import { Button } from "./ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card"

interface Tabs {
  notes: { name: string; note: string; by: string; at: string }[]
  documents: { name: string; file_name: string; file_url: string; owner: string; creation: string }[]
  audit: { at: string; by: string; what: string; detail: string; approver?: string | null; status?: string }[]
}

type Tab = "notes" | "documents" | "audit"

/** The kind of history row, from the activity log's action or the saved change. */
function kind(what: string): string {
  if (what.includes("void")) return "Void"
  if (/transfer|split|line_moved/.test(what)) return "Transfer"
  if (/payment|refund|advance/.test(what)) return "Payment"
  if (what.includes("allowance")) return "Allowance"
  if (/invoice|close_folio|credit_note|ar_/.test(what)) return "Invoice"
  if (/charge|posted/.test(what)) return "Charge"
  if (what === "status") return "Status"
  return "Other"
}

const when = (at: string) => at.slice(0, 16).replace("T", " ")

export default function FolioTabs({ folio, canEdit }: { folio: string; canEdit: boolean }) {
  const { t } = useT()
  const [tab, setTab] = useState<Tab>("notes")
  const [data, setData] = useState<Tabs | null>(null)
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const load = useCallback(() => {
    call<Tabs>("kamra.folio_tabs.folio_tabs", { folio })
      .then(setData).catch((e) => setErr(serverError(e)))
  }, [folio])
  useEffect(load, [load])

  async function run(fn: () => Promise<unknown>) {
    setBusy(true)
    setErr(null)
    try {
      await fn()
      load()
    } catch (e) {
      setErr(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  const labels: Record<Tab, string> = {
    notes: t("Notes"), documents: t("Documents"), audit: t("Audit"),
  }
  const kinds: Record<string, string> = {
    Void: t("Void"), Transfer: t("Transfer"), Payment: t("Payment"), Allowance: t("Allowance"),
    Invoice: t("Invoice"), Charge: t("Charge"), Status: t("Status"), Other: t("Other"),
  }

  return (
    <Card className="print:hidden">
      <CardHeader>
        <CardTitle>{t("Folio notes and history")}</CardTitle>
        <div className="flex gap-1 rounded-lg bg-zinc-100 p-1" role="tablist">
          {(Object.keys(labels) as Tab[]).map((k) => (
            <button key={k} role="tab" aria-selected={tab === k}
              className={`rounded-md px-3 py-1 text-sm ${tab === k ? "bg-white font-medium shadow-sm" : "text-zinc-500"}`}
              onClick={() => setTab(k)}>
              {labels[k]}
              {data && k !== "audit" && data[k].length > 0 && (
                <span className="ms-1 text-xs text-zinc-400">{data[k].length}</span>
              )}
            </button>
          ))}
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {err && <p className="text-sm text-rose-600">{err}</p>}
        {!data ? (
          <p className="text-sm text-zinc-400">{t("Loading…")}</p>
        ) : tab === "notes" ? (
          <>
            {canEdit && (
              <div className="flex flex-wrap items-end gap-2">
                <textarea
                  className="min-h-16 min-w-60 flex-1 rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
                  placeholder={t("A note for the team about this bill")}
                  aria-label={t("Note")} value={note} onChange={(e) => setNote(e.target.value)} />
                <Button disabled={busy || !note.trim()}
                  onClick={() => run(async () => {
                    await call("kamra.folio_tabs.add_folio_note", { folio, note: note.trim() })
                    setNote("")
                  })}>
                  {t("Add note")}
                </Button>
              </div>
            )}
            {data.notes.length === 0 ? (
              <p className="text-sm text-zinc-400">{t("No notes yet.")}</p>
            ) : (
              <ul className="divide-y divide-zinc-100">
                {data.notes.map((n) => (
                  <li key={n.name} className="py-2 text-sm">
                    <p className="whitespace-pre-wrap text-zinc-800">{n.note}</p>
                    <p className="mt-0.5 text-xs text-zinc-400">{n.by} · {when(n.at)}</p>
                  </li>
                ))}
              </ul>
            )}
          </>
        ) : tab === "documents" ? (
          <>
            {canEdit && (
              <div>
                <input ref={fileRef} type="file" className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    e.target.value = ""
                    if (f) void run(() => uploadTo("upload_file", f,
                      { doctype: "Folio", docname: folio, is_private: "1" }))
                  }} />
                <Button variant="outline" disabled={busy} onClick={() => fileRef.current?.click()}>
                  <Paperclip className="size-4" aria-hidden /> {t("Attach a file")}
                </Button>
                <span className="ms-2 text-xs text-zinc-400">{t("A company PO, an ID or a voucher. Kept private.")}</span>
              </div>
            )}
            {data.documents.length === 0 ? (
              <p className="text-sm text-zinc-400">{t("No documents yet.")}</p>
            ) : (
              <ul className="divide-y divide-zinc-100">
                {data.documents.map((d) => (
                  <li key={d.name} className="flex items-center justify-between gap-2 py-2 text-sm">
                    <span>
                      <a href={d.file_url} target="_blank" rel="noreferrer"
                        className="text-brand-700 underline-offset-2 hover:underline">{d.file_name}</a>
                      <span className="ms-2 text-xs text-zinc-400">{d.owner} · {when(d.creation)}</span>
                    </span>
                    {canEdit && (
                      <button className="text-zinc-400 hover:text-rose-600" disabled={busy}
                        aria-label={t("Remove {name}", { name: d.file_name })}
                        onClick={() => {
                          if (window.confirm(t("Remove {name}?", { name: d.file_name })))
                            void run(() => deleteResource("File", d.name))
                        }}>
                        <Trash2 className="size-4" aria-hidden />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </>
        ) : data.audit.length === 0 ? (
          <p className="text-sm text-zinc-400">{t("No history yet.")}</p>
        ) : (
          <ul className="divide-y divide-zinc-100">
            {data.audit.map((a, i) => (
              <li key={i} className="flex flex-wrap items-baseline gap-2 py-2 text-sm">
                <Badge tone="zinc">{kinds[kind(a.what)]}</Badge>
                <span className="flex-1 text-zinc-800">{a.detail}</span>
                <span className="text-xs text-zinc-400">
                  {a.by} · {when(a.at)}
                  {a.approver ? ` · ${t("approved by {name}", { name: a.approver })}` : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
