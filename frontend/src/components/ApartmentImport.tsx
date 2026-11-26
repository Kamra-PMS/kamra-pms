import { useEffect, useRef, useState } from "react"
import { call, serverError } from "../lib/api"
import { useT } from "../lib/i18n"
import { downloadCsv } from "../lib/csv"
import { APARTMENT_IMPORT_FIELDS, parseApartmentImport } from "../lib/apartmentImport"
import { apartmentAmount } from "../lib/apartment"
import { Button } from "./ui/button"

interface Preview {
  property: string
  normalized_rows: Record<string, unknown>[]
  errors: { row: number | null; code: string; message: string }[]
  totals: { rows: number; deposit_total: string; opening_due_total: string }
  fingerprint: string
  can_apply: boolean
  limitations: string[]
}
interface PostedDebt { lease: string; folio: string; invoice_number: string; due_date: string | null; outstanding: string; currency: string | null; is_overdue: boolean }
interface FinancialAttention {
  available: boolean; unlinked_lease_count: number; outstanding: string | null; overdue: string | null
  unpaid_invoice_count: number | null; overdue_invoice_count: number | null
  source: string; currency: string | null; reason: string; items?: PostedDebt[] | null
}
interface Attention { property: string; as_of: string; items: { lease: string; room: string; end_date: string; status: string; kind: string }[]; unpaid_status_available: boolean; unpaid_status?: FinancialAttention | null; unpaid_status_reason: string }
interface Portal { property: string; portal_available: boolean; reason: string }
const field = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50"

/** Staff source migration and attention. No public tenant identity is inferred. */
export default function ApartmentImport({ property, canApply, currency = "", revision = 0, onApplied, onOpen }: { property: string; canApply: boolean; currency?: string; revision?: number; onApplied: () => void; onOpen: (lease: string) => void }) {
  const { t } = useT()
  const [attention, setAttention] = useState<Attention | null>(null)
  const [portal, setPortal] = useState<Portal | null>(null)
  const [rows, setRows] = useState<Record<string, unknown>[]>([])
  const [filename, setFilename] = useState("")
  const [count, setCount] = useState("")
  const [deposit, setDeposit] = useState("")
  const [due, setDue] = useState("")
  const [preview, setPreview] = useState<{ key: string; value: Preview } | null>(null)
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [needsPreview, setNeedsPreview] = useState(false)
  const live = useRef(true)
  const generation = useRef(0)
  const lock = useRef(false)
  useEffect(() => { live.current = true; return () => { live.current = false; generation.current++ } }, [])
  useEffect(() => {
    let active = true
    Promise.all([call<Attention>("kamra.apartment_portal.attention", { property }), call<Portal>("kamra.apartment_portal.capabilities", { property })])
      .then(([nextAttention, nextPortal]) => { if (active && nextAttention.property === property && nextPortal.property === property) { setAttention(nextAttention); setPortal(nextPortal) } })
      .catch((e) => { if (active) setError(serverError(e)) })
    return () => { active = false }
  }, [property, revision])
  const reconciliation = { rows: Number(count), deposit_total: deposit, opening_due_total: due }
  const key = JSON.stringify([property, rows, count, deposit, due])
  const reviewed = preview?.key === key ? preview.value : null
  const validControls = Number.isInteger(Number(count)) && Number(count) > 0 && [deposit, due].every((value) => /^\d+(\.\d{1,2})?$/.test(value))
  const financial = attention?.unpaid_status
  const financialAvailable = attention?.unpaid_status_available === true && financial?.available === true
    && financial.source === "existing_posted_city_ledger" && typeof financial.outstanding === "string" && /^\d+\.\d{2}$/.test(financial.outstanding)
    && typeof financial.overdue === "string" && /^\d+\.\d{2}$/.test(financial.overdue)
  const debtMoney = (value: string, itemCurrency?: string | null) => `${itemCurrency || financial?.currency || currency} ${apartmentAmount(value)}`.trim()
  const invalidate = () => { setChecked(false); setNeedsPreview(false) }
  async function choose(file?: File) {
    const request = ++generation.current
    setRows([]); setFilename(""); setPreview(null); setChecked(false); setError(""); setNotice("")
    if (!file) return
    if (!/\.(csv|json)$/i.test(file.name) || file.size > 1024 * 1024) { setError(t("Choose a CSV or JSON file up to 1 MiB.")); return }
    setBusy(true)
    try {
      const next = parseApartmentImport(await file.text(), file.name)
      if (live.current && request === generation.current) { setRows(next); setFilename(file.name) }
    } catch (e) { if (live.current && request === generation.current) setError(t(e instanceof Error ? e.message : "Could not read the import file.")) }
    finally { if (live.current && request === generation.current) setBusy(false) }
  }
  async function validate() {
    if (!rows.length || !validControls || lock.current) return
    lock.current = true; setBusy(true); setError(""); setNotice(""); setPreview(null); setChecked(false)
    try {
      const value = await call<Preview>("kamra.apartment_import.preview_import", { property, rows, reconciliation })
      if (live.current && value.property === property) { setPreview({ key, value }); setNeedsPreview(false) }
    } catch (e) { if (live.current) setError(serverError(e)) }
    finally { lock.current = false; if (live.current) setBusy(false) }
  }
  async function apply() {
    if (!canApply || !reviewed?.can_apply || !checked || needsPreview || lock.current) return
    lock.current = true; setBusy(true); setError(""); setNotice("")
    try {
      const result = await call<{ property: string; applied: { lease: string }[] }>("kamra.apartment_import.apply_import", { property, rows, preview_hash: reviewed.fingerprint, reconciliation })
      if (!live.current || result.property !== property) return
      setNotice(t("Applied {n} reconciled source rows.", { n: result.applied.length })); setPreview(null); setChecked(false); onApplied()
    } catch (e) { if (live.current) { setError(serverError(e)); setNeedsPreview(true); setChecked(false) } }
    finally { lock.current = false; if (live.current) setBusy(false) }
  }
  return <section className="space-y-4 rounded-xl border border-zinc-200 bg-white p-4 sm:p-5" aria-label={t("Apartment attention and import")}>
    <h2 className="font-semibold">{t("Attention and opening import")}</h2>
    {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
    {notice && <p role="status" className="text-sm text-emerald-800">{notice}</p>}
    {portal && !portal.portal_available && <p className="text-sm text-zinc-600">{t("Tenant portal is unavailable until verified tenant identity and lease-level access are configured.")}</p>}
    {attention && <div className="text-sm"><p className="text-zinc-500">{t("Staff attention as of {date}", { date: attention.as_of })}</p>{!attention.items.length ? <p className="mt-1">{t("No lease expiry or handover attention items.")}</p> : <ul className="mt-2 space-y-1">{attention.items.map((item) => <li key={item.lease} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-50 px-3 py-2"><span>{item.room} · {t(item.kind === "handover_pending" ? "Handover pending" : item.kind === "contract_expired" ? "Contract expired; room remains held" : "Contract expires within 30 days")} · {item.end_date}</span><Button type="button" variant="ghost" onClick={() => onOpen(item.lease)}>{t("Open")}</Button></li>)}</ul>}
      {financialAvailable && financial ? <section className="mt-3 space-y-2 rounded-lg bg-zinc-50 p-3" aria-label={t("Posted lease debt")}><h3 className="font-medium">{t("Posted invoices only")}</h3><dl className="grid gap-3 sm:grid-cols-2"><div><dt className="text-xs text-zinc-500">{t("Posted outstanding")}</dt><dd className="font-medium">{debtMoney(financial.outstanding!)}</dd></div><div><dt className="text-xs text-zinc-500">{t("Posted overdue")}</dt><dd className="font-medium">{debtMoney(financial.overdue!)}</dd></div></dl><p className="text-xs text-zinc-500">{t("Unposted planned rent is excluded from these debt totals.")}</p>
        {!!financial.items?.length && <div className="overflow-auto"><table className="w-full text-left text-xs"><thead><tr>{["Invoice", "Due date", "Outstanding", "Status", "Details"].map((label) => <th key={label} className="p-2 font-medium">{t(label)}</th>)}</tr></thead><tbody>{financial.items.filter((item) => /^\d+\.\d{2}$/.test(item.outstanding) && /[1-9]/.test(item.outstanding)).map((item) => <tr key={`${item.lease}:${item.folio}`} className="border-t border-zinc-200"><td className="p-2">{item.invoice_number || item.folio}</td><td className="whitespace-nowrap p-2">{item.due_date || "—"}</td><td className="whitespace-nowrap p-2">{debtMoney(item.outstanding, item.currency)}</td><td className="p-2">{t(item.is_overdue ? "Overdue" : "Unpaid")}</td><td className="p-2"><Button type="button" variant="ghost" onClick={() => onOpen(item.lease)}>{t("Open billing")}</Button></td></tr>)}</tbody></table></div>}
      </section> : <p className="mt-2 text-xs text-zinc-500">{t(attention.unpaid_status_reason || "Posted debt is unavailable. Planned rent is not treated as unpaid.")}</p>}
      {financial && Number.isInteger(financial.unlinked_lease_count) && financial.unlinked_lease_count > 0 && <p role="status" className="mt-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{t("{n} leases have no confirmed payer link. Their rent is outside posted debt totals; a zero posted balance does not mean these leases are paid.", { n: financial.unlinked_lease_count })}</p>}
    </div>}
    <details className="rounded-lg border border-zinc-200 p-3"><summary className="cursor-pointer text-sm font-medium">{t("Import existing tenancies")}</summary><div className="mt-3 space-y-3">
      <p className="text-sm text-zinc-600">{t("Use existing room IDs and stable external IDs. Reconcile source totals before applying. Opening receivables block the whole batch until a supported ledger migration exists.")}</p>
      <Button type="button" variant="outline" onClick={() => downloadCsv("apartment-opening-template", APARTMENT_IMPORT_FIELDS, [])}>{t("Download CSV template")}</Button>
      <label className="block space-y-1 text-sm"><span>{t("Source CSV or JSON")}</span><input type="file" accept=".csv,.json" className={field} disabled={busy} onChange={(e) => void choose(e.target.files?.[0])} /></label>
      {filename && <p className="text-sm">{filename} · {t("{n} source rows", { n: rows.length })}</p>}
      <div className="grid gap-3 sm:grid-cols-3"><label className="space-y-1 text-sm"><span>{t("Source row count")}</span><input className={field} type="number" min="1" max="100" step="1" value={count} disabled={busy} onChange={(e) => { setCount(e.target.value); invalidate() }} /></label><label className="space-y-1 text-sm"><span>{t("Source deposit total")}</span><input className={field} inputMode="decimal" value={deposit} disabled={busy} onChange={(e) => { setDeposit(e.target.value); invalidate() }} /></label><label className="space-y-1 text-sm"><span>{t("Source opening due total")}</span><input className={field} inputMode="decimal" value={due} disabled={busy} onChange={(e) => { setDue(e.target.value); invalidate() }} /></label></div>
      <Button type="button" disabled={busy || !rows.length || !validControls} onClick={() => void validate()}>{t("Preview and reconcile import")}</Button>
      {preview && !reviewed && <p role="status" className="text-sm text-amber-800">{t("The source or control totals changed. Preview this batch again.")}</p>}
      {reviewed && <div className="space-y-3 rounded-lg bg-zinc-50 p-3"><p className="text-sm">{t("Validated rows")}: {reviewed.totals.rows} · {t("Deposit total")}: {apartmentAmount(reviewed.totals.deposit_total)} · {t("Opening due total")}: {apartmentAmount(reviewed.totals.opening_due_total)}</p>{reviewed.errors.map((item, index) => <p role="alert" key={index} className="text-sm text-rose-800">{item.row ? `${t("Row")} ${item.row}: ` : ""}{item.message}</p>)}
        <div className="max-h-64 overflow-auto"><table className="w-full text-left text-xs"><thead><tr>{["external_id", "room", "tenant_name", "start_date", "end_date", "monthly_rent", "deposit_received", "opening_due"].map((key) => <th key={key} className="whitespace-nowrap p-2 font-medium">{key}</th>)}</tr></thead><tbody>{reviewed.normalized_rows.map((row, i) => <tr key={i} className="border-t border-zinc-200">{["external_id", "room", "tenant_name", "start_date", "end_date", "monthly_rent", "deposit_received", "opening_due"].map((key) => <td key={key} className="whitespace-nowrap p-2">{String(row[key] ?? "")}</td>)}</tr>)}</tbody></table></div>
        <ul className="list-disc space-y-1 pl-5 text-xs text-zinc-500">{reviewed.limitations.map((item) => <li key={item}>{t(item)}</li>)}</ul>{canApply ? <><label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={checked} disabled={busy || !reviewed.can_apply || needsPreview} onChange={(e) => setChecked(e.target.checked)} />{t("I reconciled these source totals and confirm that opening deposits were actually received and remain held.")}</label><Button type="button" disabled={busy || !reviewed.can_apply || !checked || needsPreview} onClick={() => void apply()}>{t("Apply reconciled opening facts")}</Button></> : <p className="text-sm text-zinc-600">{t("Finance or Hotel Admin must approve and apply this import.")}</p>}{needsPreview && <p role="status" className="text-sm text-amber-800">{t("The apply result could not be confirmed. Preview and reconcile again before retrying.")}</p>}</div>}
    </div></details>
  </section>
}
