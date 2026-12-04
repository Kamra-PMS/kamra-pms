import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react"
import { CheckCircle2, Download, Landmark, RefreshCw } from "lucide-react"
import { getCurrentProperty } from "../lib/api"
import { useAuth } from "../lib/auth"
import { downloadCsv } from "../lib/csv"
import { t, useUILanguage } from "../lib/i18n"
import { Button } from "../components/ui/button"
import { Card, CardContent, CardHeader } from "../components/ui/card"
import {
  actionKeys, allocate, createClaim, dailyClose, downloadContent, exportClose,
  financeError, importStatement, listClaims, listStatements, MUTATION_ROLES,
  previewClaim, READ_ROLES, reviewImport, statementRowMatches, templateFor, uploadStatement,
  type AllocationInput, type AllocationKind, type Claim, type ClaimInput,
  type ClaimPreview, type CloseReport, type StatementImport, type StatementKind,
  type StatementRow, type Statements,
} from "../lib/hotelFinance"

const field = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50"
const EMPTY: Statements = { imports: [], rows: [], allocations: [] }
const initialClaim: ClaimInput = { folio: "", collection_mode: "Agoda Collect", gross_amount: "", commission_amount: "0.00", commission_mode: "Deducted", source_ref: "", evidence: "", vendor: "" }
const blankAllocation: AllocationInput = { claim: "", bank_row: "", statement_rows: [], amount: "", kind: "Payout", note: "" }
const TABS = ["Daily close", "OTA claims", "Statements", "Match and review"] as const
type Tab = typeof TABS[number]
const money = (value: string | number | undefined, currency: string) => `${currency} ${value ?? "0.00"}`
const pending = (status: string) => status === "Pending Review" || status === "Pending review"

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="block space-y-1 text-sm"><span className="font-medium text-zinc-700">{t(label)}</span>{children}</label>
}
function Status({ value }: { value: string }) {
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-xs ${/Matched|Approved|Settled|^Paid$/.test(value) ? "bg-emerald-50 text-emerald-800" : /Rejected/.test(value) ? "bg-rose-50 text-rose-700" : "bg-amber-50 text-amber-800"}`}>{t(value || "Open")}</span>
}
function Table({ headers, children }: { headers: string[]; children: ReactNode }) {
  return <div className="pms-table-wrap overflow-x-auto"><table className="pms-table w-full text-left text-sm"><thead><tr className="border-b border-zinc-200 text-xs text-zinc-500">{headers.map((h) => <th key={h} className="whitespace-nowrap px-3 py-2 font-medium">{t(h)}</th>)}</tr></thead><tbody className="divide-y divide-zinc-100 [&_td]:px-3 [&_td]:py-3 [&_td]:align-top">{children}</tbody></table></div>
}
function Empty({ text }: { text: string }) {
  return <p className="px-3 py-6 text-sm text-zinc-500">{t(text)}</p>
}

export default function HotelFinance() {
  useUILanguage()
  const property = getCurrentProperty()
  const { allowed } = useAuth()
  const canRead = allowed("OTA Finance Claim", "read", READ_ROLES)
  const canWrite = allowed("OTA Finance Claim", "create_claim", MUTATION_ROLES)
  const canReadStatements = ["OTA Statement Import", "OTA Statement Row", "OTA Finance Allocation"].every((doctype) => allowed(doctype, "read", READ_ROLES))
  const canReport = canReadStatements && allowed("City Ledger Entry", "view_financials", READ_ROLES)
  const canExport = canReadStatements && allowed("Folio Ledger Entry", "export_books", MUTATION_ROLES)
  const [tab, setTab] = useState<Tab>("Daily close")
  const [date, setDate] = useState("")
  const [revision, refresh] = useState(0)
  const [claims, setClaims] = useState<Claim[]>([])
  const [statements, setStatements] = useState<Statements>(EMPTY)
  const [report, setReport] = useState<CloseReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [claim, setClaim] = useState<ClaimInput>({ ...initialClaim })
  const [preview, setPreview] = useState<ClaimPreview | null>(null)
  const [kind, setKind] = useState<StatementKind>("Agoda")
  const [file, setFile] = useState<File | null>(null)
  const [uploaded, setUploaded] = useState("")
  const [reviewNotes, setReviewNotes] = useState<Record<string, string>>({})
  const [allocation, setAllocation] = useState<AllocationInput>({ ...blankAllocation })
  const [rowFilter, setRowFilter] = useState("all")
  const loadSequence = useRef(0)
  const mounted = useRef(true)
  const keys = useRef(actionKeys())
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])

  useEffect(() => {
    const sequence = ++loadSequence.current
    setLoading(true)
    setReport(null)
    setClaims([])
    setStatements(EMPTY)
    setError("")
    if (!canRead) { setLoading(false); return }
    Promise.allSettled([listClaims(property), canReadStatements ? listStatements(property) : Promise.resolve(EMPTY), canReport ? dailyClose(property, date) : Promise.resolve(null)])
      .then(([claimResult, statementResult, closeResult]) => {
        if (sequence !== loadSequence.current || property !== getCurrentProperty()) return
        const errors: string[] = []
        if (claimResult.status === "fulfilled") setClaims(claimResult.value.rows)
        else errors.push(`${t("OTA claims")}: ${financeError(claimResult.reason)}`)
        if (statementResult.status === "fulfilled") setStatements(statementResult.value)
        else errors.push(`${t("Statements")}: ${financeError(statementResult.reason)}`)
        if (closeResult.status === "fulfilled") setReport(closeResult.value)
        else errors.push(`${t("Daily close")}: ${financeError(closeResult.reason)}`)
        setError(errors.join(" · "))
      })
      .finally(() => { if (sequence === loadSequence.current) setLoading(false) })
    return () => { ++loadSequence.current }
  }, [property, date, revision, canRead, canReadStatements, canReport])

  async function run(label: string, operation: () => Promise<void>) {
    if (busy || loading) return
    setBusy(label)
    setError("")
    setNotice("")
    try { await operation() }
    catch (e) { if (mounted.current && property === getCurrentProperty()) setError(financeError(e)) }
    finally { if (mounted.current && property === getCurrentProperty()) setBusy("") }
  }
  function done(message: string) {
    if (!mounted.current || property !== getCurrentProperty()) return
    setNotice(t(message))
    refresh((v) => v + 1)
  }
  async function inspectClaim() {
    const requested = claim.folio
    await run("preview", async () => {
      const value = await previewClaim(property, requested)
      if (!mounted.current || property !== getCurrentProperty()) return
      setPreview(value)
      setClaim((old) => old.folio !== requested ? old : {
        ...old, source_ref: value.source_ref || old.source_ref,
        gross_amount: value.gross_amount || old.gross_amount,
        collection_mode: value.suggested_collection_mode || value.collection_mode || old.collection_mode,
        commission_mode: (value.suggested_collection_mode || value.collection_mode) === "Property Collect" ? "Separate" : old.commission_mode,
      })
    })
  }
  function submitClaim(event: FormEvent) {
    event.preventDefault()
    void run("claim", async () => {
      const payload = { property, ...claim }
      await createClaim(property, claim, keys.current.for(payload))
      keys.current.done(payload)
      setClaim({ ...initialClaim })
      setPreview(null)
      done("OTA claim recorded. Expected payout remains separate from money received.")
    })
  }
  function submitImport(event: FormEvent) {
    event.preventDefault()
    if (!file) return
    void run("import", async () => {
      const reference = uploaded || await uploadStatement(property, file)
      if (!mounted.current || property !== getCurrentProperty()) return
      setUploaded(reference)
      const payload = { property, kind, file: reference, template: templateFor(kind) }
      const result = await importStatement(property, kind, reference, keys.current.for(payload))
      keys.current.done(payload)
      done(result.duplicate ? "This statement was already imported. No rows were added." : "Statement imported for review. No receipt has been posted.")
    })
  }
  function submitAllocation(event: FormEvent) {
    event.preventDefault()
    void run("allocate", async () => {
      const payload = { property, ...allocation }
      await allocate(property, allocation, keys.current.for(payload))
      keys.current.done(payload)
      setAllocation({ ...blankAllocation })
      done("Reviewed allocation recorded with its ledger reference.")
    })
  }
  async function review(item: StatementImport, approve: boolean) {
    await run("review", async () => {
      await reviewImport(property, item.name, approve, reviewNotes[item.name] || "")
      done(approve ? "Statement approved for matching." : "Statement rejected. Its rows remain visible for audit.")
    })
  }
  async function download(format: "csv" | "json") {
    await run("export", async () => {
      const result = await exportClose(property, date, format)
      if (mounted.current && property === getCurrentProperty()) downloadContent(result.filename, result.mime_type, result.content)
    })
  }
  function template(value: StatementKind) {
    const headers = value === "Agoda"
      ? ["row_id", "batch_ref", "booking_ref", "posting_date", "currency", "kind", "amount"]
      : ["row_id", "bank_ref", "posting_date", "currency", "direction", "amount"]
    downloadCsv(templateFor(value), headers, [])
  }
  const currency = report?.currency || claims[0]?.currency || ""
  const importsByName = new Map(statements.imports.map((item) => [item.name, item]))
  const approved = (row: StatementRow) => importsByName.get(row.statement_import)?.status === "Approved"
  const selectedClaim = claims.find((item) => item.name === allocation.claim)
  const needsBank = allocation.kind === "Payout" || allocation.kind === "Refund"
  const evidenceRows = statements.rows.filter((row) => row.kind === "Agoda" && approved(row) && row.status !== "Matched" && row.entry_kind === allocation.kind && (!selectedClaim || row.booking_ref === selectedClaim.source_ref))
  const bankRows = statements.rows.filter((row) => row.kind === "Bank" && approved(row) && row.status !== "Matched" && row.entry_kind === (allocation.kind === "Refund" ? "Debit" : "Credit"))
  const visibleRows = statements.rows.filter((row) => statementRowMatches(row, rowFilter))
  const disabled = !!busy || loading

  if (!canRead) return <p className="py-10 text-sm text-zinc-500">{t("You do not have access to hotel finance. Ask your manager to review your permissions.")}</p>
  return <div className="w-full space-y-5">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div><p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-400">{t("Finance · Books")}</p><h1 className="flex items-center gap-2 text-2xl font-semibold"><Landmark className="size-6" />{t("Hotel Finance")}</h1><p className="mt-1 text-sm text-zinc-500">{t("OTA receivables, reviewed statement matching and daily close.")}</p></div>
      <Button variant="outline" disabled={disabled} onClick={() => refresh((v) => v + 1)}><RefreshCw className="size-4" />{t("Refresh")}</Button>
    </header>
    <div className="rounded-xl border border-sky-200 bg-sky-50 p-4 text-sm text-sky-950"><strong>{property}</strong><p className="mt-1">{t("Expected Agoda payout is a receivable. Importing a statement does not record money received; an approved allocation links bank evidence to the existing ledger.")}</p><p className="mt-1 text-xs">{t("Manual CSV templates only. Official Agoda statement compatibility is unverified. Amounts use the property's home currency with two decimal places.")}</p></div>
    {error && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">{t(error)}</p>}
    {notice && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>}
    <nav aria-label={t("Hotel finance sections")} className="flex flex-wrap gap-1 rounded-xl border border-zinc-200 bg-white p-1">{TABS.map((value) => <button type="button" key={value} aria-current={tab === value ? "page" : undefined} className={`rounded-lg px-3 py-2 text-sm ${tab === value ? "bg-zinc-900 text-white" : "text-zinc-600 hover:bg-zinc-50"}`} onClick={() => setTab(value)}>{t(value)}</button>)}</nav>
    {loading && <p className="text-sm text-zinc-500" role="status">{t("Loading finance records…")}</p>}

    {tab === "Daily close" && !canReport && <p className="text-sm text-zinc-500">{t("Your role can review OTA records. Financial report access is required to view daily close.")}</p>}
    {tab === "Daily close" && canReport && <>
      <Card><CardContent className="flex flex-wrap items-end gap-3 pt-4"><Field label="Business date"><input aria-label={t("Business date")} type="date" className={field} value={date || report?.business_date || ""} disabled={!!busy} onChange={(e) => { setDate(e.target.value); setNotice("") }} /></Field><Button variant="outline" disabled={disabled || !date} onClick={() => setDate("")}>{t("Current business date")}</Button><span className="grow" />{canExport && <><Button variant="outline" disabled={disabled || !report} onClick={() => void download("csv")}><Download className="size-4" />{t("Export close CSV")}</Button><Button variant="outline" disabled={disabled || !report} onClick={() => void download("json")}>{t("Export audit JSON")}</Button></>}</CardContent></Card>
      {report && <>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">{[
          ["Posted sales", report.totals.sales], ["Expected OTA created", report.totals.ota_expected_created], ["OTA receivable at close", report.totals.ota_ar_closing], ["Matched bank receipts", report.totals.ota_bank_received], ["Matched bank refunds", report.totals.ota_refunds], ["Unmatched bank evidence", report.totals.bank_unmatched],
        ].map(([label, value]) => <div key={String(label)} className="rounded-xl border border-zinc-200 bg-white p-4"><p className="text-xs text-zinc-500">{t(String(label))}</p><p className="mt-1 text-lg font-semibold tabular-nums">{money(value, report.currency)}</p></div>)}</div>
        {report.sales?.basis && <p className="text-xs text-zinc-500">{t("Sales basis")}: {t(report.sales.basis)}</p>}
        <Card><CardHeader><h2 className="font-semibold">{t("Close controls")}</h2><p className="text-xs text-zinc-500">{report.business_date} · {t("Generated by")} {report.generated_by} · {report.generated_at}</p></CardHeader><CardContent className="space-y-3"><div className="grid gap-2 text-sm sm:grid-cols-3"><p>{t("Opening OTA AR")}: <strong>{money(report.totals.ota_ar_opening, report.currency)}</strong></p><p>{t("OTA AR debits")}: <strong>{money(report.totals.ota_ar_debits, report.currency)}</strong></p><p>{t("OTA AR credits")}: <strong>{money(report.totals.ota_ar_credits, report.currency)}</strong></p><p>{t("Adjustments")}: <strong>{money(report.totals.ota_adjustments, report.currency)}</strong></p><p>{t("Offsets")}: <strong>{money(report.totals.ota_offsets, report.currency)}</strong></p><p>{t("Imports awaiting review")}: <strong>{report.totals.imports_pending ?? 0}</strong></p></div>{report.checks.map((check) => <p className={check.ok ? "text-sm text-emerald-800" : "text-sm text-amber-900"} key={check.key}>{check.ok ? "✓ " : "! "}{t(check.detail || check.key)}</p>)}<p className="break-all font-mono text-[11px] text-zinc-500">{t("Source digest")}: {report.source_digest}</p><p className="text-xs text-zinc-500">{t("Open items include sources recorded through the selected business date. Daily movements use the selected date only.")}</p><p className="text-xs text-zinc-500">{t("This is a report for manual accounting review. Downloading it does not transmit accounting entries.")}</p></CardContent></Card>
        <Card><CardHeader><h2 className="font-semibold">{t("Recorded receipts by method")}</h2><p className="text-xs text-zinc-500">{t("Noncash OTA transfers remain outside receipts. Matched OTA bank evidence is shown separately above.")}</p>{report.cashier.legacy_gate && <p className="text-xs text-amber-800">{t(report.cashier.legacy_gate)}</p>}</CardHeader><Table headers={["Method", "Receipts", "Refunds", "Net", "Entries"]}>{report.cashier.by_mode.map((row) => <tr key={row.mode}><td>{t(row.mode)}</td><td>{money(row.receipts, report.currency)}</td><td>{money(row.refunds, report.currency)}</td><td>{money(row.net, report.currency)}</td><td>{row.count}</td></tr>)}</Table>{!report.cashier.by_mode.length && <Empty text="No recorded receipts for this business date." />}</Card>
        {report.counter && <Card><CardHeader><h2 className="font-semibold">{t("Counter income sources")}</h2><p className="text-xs text-zinc-500">{t("These counter bills and receipts already contribute to sales and cashier totals above. They are listed here for review and are not added again.")}</p></CardHeader><Table headers={["Bill / description", "Income category", "Total", "Recorded receipts", "Still owed", "Status"]}>{report.counter.folios.map((item) => <tr key={item.name}><td><p className="text-xs font-mono">{item.name}</p><p>{item.description}</p><p className="text-xs text-zinc-500">{item.business_date}</p></td><td>{item.category_name}<p className="text-xs text-zinc-500">{item.transaction_code} · {item.gl_code}</p></td><td>{money(item.grand_total, report.currency)}</td><td>{money(item.paid_amount, report.currency)}</td><td>{money(item.balance, report.currency)}</td><td><Status value={item.payment_status} /></td></tr>)}</Table>{!report.counter.folios.length && <Empty text="No counter bills through this business date." />}<CardContent className="space-y-3"><details className="text-sm"><summary className="cursor-pointer font-medium">{t("Counter charge evidence")}</summary><Table headers={["Source", "Bill", "Description / category", "Before tax", "Tax", "Total"]}>{report.counter.charges.map((item) => <tr key={item.name}><td className="max-w-xs break-all font-mono text-xs">{item.name}<p>{item.ledger_refs.join(", ")}</p></td><td className="text-xs">{item.folio}<p className="text-zinc-500">{item.posting_date}</p></td><td>{item.description}<p className="text-xs text-zinc-500">{item.category_name} · {item.transaction_code}</p></td><td>{money(item.amount, report.currency)}</td><td>{money(item.tax_amount, report.currency)}</td><td>{money(item.total, report.currency)}</td></tr>)}</Table></details><details className="text-sm"><summary className="cursor-pointer font-medium">{t("Counter receipt evidence")}</summary><Table headers={["Source", "Bill", "Business date", "Method", "Amount", "Reference"]}>{report.counter.payments.map((item) => <tr key={item.name}><td className="font-mono text-xs">{item.source_doctype}: {item.name}</td><td className="text-xs">{item.folio}</td><td>{item.business_date}</td><td>{t(item.mode)}</td><td>{money(item.amount, report.currency)}</td><td className="max-w-xs break-all text-xs">{item.reference}</td></tr>)}</Table></details></CardContent></Card>}
        <Card><CardHeader><h2 className="font-semibold">{t("Ledger sources for this date")}</h2></CardHeader><Table headers={["Entry", "Folio", "Ledger", "Debit", "Credit", "Source"]}>{report.journal.map((row) => <tr key={row.name}><td className="font-mono text-xs">{row.name}</td><td>{row.folio}</td><td>{t(row.ledger)}</td><td>{money(row.debit, report.currency)}</td><td>{money(row.credit, report.currency)}</td><td className="max-w-xs break-all text-xs">{row.source_doctype}: {row.source_name}</td></tr>)}</Table>{!report.journal.length && <Empty text="No ledger entries for this business date." />}</Card>
      </>}
    </>}

    {tab === "OTA claims" && <>
      {canWrite && <Card><CardHeader><h2 className="font-semibold">{t("Record OTA collection terms")}</h2><p className="text-sm text-zinc-500">{t("Inspect a posted Agoda accommodation folio first. The source reference must match the reservation. Extra charges or previously settled folios require separate review.")}</p></CardHeader><CardContent><form onSubmit={submitClaim} className="space-y-4"><div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3"><Field label="Folio ID"><input required aria-label={t("Folio ID")} className={field} value={claim.folio} onChange={(e) => { setClaim({ ...claim, folio: e.target.value }); setPreview(null) }} /></Field><div className="flex items-end"><Button type="button" variant="outline" disabled={disabled || !claim.folio.trim()} onClick={() => void inspectClaim()}>{t("Inspect source folio")}</Button></div><Field label="Agoda booking reference"><input required aria-label={t("Agoda booking reference")} className={field} value={claim.source_ref} onChange={(e) => setClaim({ ...claim, source_ref: e.target.value })} /></Field><Field label="Who collects from the guest?"><select aria-label={t("Who collects from the guest?")} className={field} value={claim.collection_mode} onChange={(e) => setClaim({ ...claim, collection_mode: e.target.value as ClaimInput["collection_mode"], commission_mode: e.target.value === "Property Collect" ? "Separate" : "Deducted" })}><option value="Agoda Collect">{t("Agoda Collect")}</option><option value="Property Collect">{t("Property Collect")}</option></select></Field><Field label="Posted accommodation gross"><input required aria-label={t("Posted accommodation gross")} inputMode="decimal" pattern="\d+(\.\d{1,2})?" className={field} value={claim.gross_amount} onChange={(e) => setClaim({ ...claim, gross_amount: e.target.value })} /></Field><Field label="Commission treatment"><select aria-label={t("Commission treatment")} className={field} value={claim.commission_mode} onChange={(e) => setClaim({ ...claim, commission_mode: e.target.value as ClaimInput["commission_mode"] })}>{claim.collection_mode === "Agoda Collect" && <option value="Deducted">{t("Deducted")}</option>}<option value="Separate">{t("Separate")}</option><option value="None">{t("None")}</option></select></Field><Field label="Commission amount"><input required aria-label={t("Commission amount")} inputMode="decimal" pattern="\d+(\.\d{1,2})?" className={field} value={claim.commission_amount} onChange={(e) => setClaim({ ...claim, commission_amount: e.target.value })} /></Field>{claim.commission_mode === "Separate" && <Field label="Existing commission vendor ID"><input aria-label={t("Existing commission vendor ID")} className={field} value={claim.vendor} onChange={(e) => setClaim({ ...claim, vendor: e.target.value })} /></Field>}</div>{preview && <div className="rounded-lg border border-zinc-200 bg-zinc-50 p-3 text-sm"><p>{preview.reservation} · {preview.currency} {preview.gross_amount} · {preview.suggested_collection_mode || preview.collection_mode}</p>{(preview.reason || preview.eligibility) && <p className="mt-1 text-zinc-600">{t(preview.reason || preview.eligibility || "")}</p>}{preview.existing_claim && <p>{t("Existing claim")}: {preview.existing_claim}</p>}</div>}<Field label="Collection and commission evidence"><textarea required aria-label={t("Collection and commission evidence")} rows={3} className={field} value={claim.evidence} onChange={(e) => setClaim({ ...claim, evidence: e.target.value })} placeholder={t("Record the verified collection terms and where they were checked.")} /></Field><p className="text-xs text-zinc-500">{claim.collection_mode === "Agoda Collect" ? t("Agoda Collect moves the supported guest balance to OTA AR. Deducted commission reduces expected payout without creating another payable.") : t("Property Collect leaves the guest balance to be collected by the property. Separate commission creates a supplier bill awaiting the existing approval process.")}</p><Button type="submit" disabled={disabled || !!preview?.existing_claim || preview?.eligible === false}>{t("Record claim")}</Button></form></CardContent></Card>}
      <Card><CardHeader><h2 className="font-semibold">{t("OTA claims · current property")}</h2></CardHeader><Table headers={["Claim / source", "Collection", "Gross / commission", "Expected payout", "Status / payable"]}>{claims.map((item) => <tr key={item.name}><td><p className="font-medium">{item.name}</p><p className="mt-1 text-xs text-zinc-500">{item.folio} · {item.source_ref} · {item.business_date}</p><details className="mt-2 text-xs text-zinc-500"><summary className="cursor-pointer">{t("Evidence and source references")}</summary><p className="mt-1 whitespace-pre-wrap break-words">{item.evidence}</p><p className="mt-1 break-all">{Array.isArray(item.ledger_refs) ? item.ledger_refs.join(", ") : item.ledger_refs}</p><p>{item.posted_by} · {item.posted_at}</p></details></td><td>{t(item.collection_mode)}<p className="text-xs text-zinc-500">{t(item.commission_mode)}</p></td><td>{money(item.gross_amount, item.currency)}<p className="text-xs text-zinc-500">{money(item.commission_amount, item.currency)}</p></td><td className="tabular-nums">{money(item.expected_amount, item.currency)}{item.outstanding_amount !== undefined && <p className="mt-1 text-xs text-zinc-500">{t("Still receivable")}: {money(item.outstanding_amount, item.currency)}</p>}{item.bank_allocated_amount !== undefined && <p className="text-xs text-zinc-500">{t("Matched bank")}: {money(item.bank_allocated_amount, item.currency)}</p>}</td><td><Status value={item.status} />{item.vendor_bill && <p className="mt-1 text-xs">{t("Payable")}: {item.vendor_bill}</p>}</td></tr>)}</Table>{!claims.length && <Empty text="No OTA claims have been recorded for this property." />}</Card>
    </>}

    {(tab === "Statements" || tab === "Match and review") && !canReadStatements && <p className="text-sm text-zinc-500">{t("Statement access is required to review or match private financial evidence.")}</p>}
    {tab === "Statements" && canReadStatements && <>
      <Card><CardHeader><h2 className="font-semibold">{t("Import a manual statement")}</h2><p className="text-sm text-zinc-500">{t("Copy verified source values into the matching template. Other bank and Agoda layouts are blocked until their schema is verified.")}</p></CardHeader><CardContent className="space-y-4"><div className="flex flex-wrap gap-2"><Button variant="outline" onClick={() => template("Agoda")}><Download className="size-4" />{t("Agoda manual template")}</Button><Button variant="outline" onClick={() => template("Bank")}><Download className="size-4" />{t("Bank manual template")}</Button></div><p className="text-xs text-zinc-500">{t("Agoda: Payout is positive, Refund is negative, and Adjustment / Offset may be signed. Commission rows are review evidence. Bank: positive amount plus Credit or Debit direction. Dates use YYYY-MM-DD; currency uses its three-letter code.")}</p>{canWrite && <form onSubmit={submitImport} className="grid items-end gap-3 sm:grid-cols-3"><Field label="Statement type"><select aria-label={t("Statement type")} className={field} value={kind} onChange={(e) => { setKind(e.target.value as StatementKind); setUploaded("") }}><option value="Agoda">Agoda</option><option value="Bank">{t("Bank")}</option></select></Field><Field label="Private CSV file"><input required aria-label={t("Private CSV file")} type="file" accept=".csv,text/csv" disabled={disabled} className={field} onChange={(e) => { setFile(e.target.files?.[0] || null); setUploaded("") }} /></Field><Button type="submit" disabled={disabled || !file}>{t("Upload privately and import")}</Button><p className="text-xs text-zinc-500 sm:col-span-3">{templateFor(kind)} · {t("UTF-8 CSV, at most 1 MB and 2,000 rows. Imported rows wait for review. The original file is stored privately for this property.")}</p></form>}</CardContent></Card>
      <Card><CardHeader><h2 className="font-semibold">{t("Import review")}</h2></CardHeader><Table headers={["Import", "Type / template", "Rows", "Status", "Review"]}>{statements.imports.map((item) => <tr key={item.name}><td className="max-w-xs break-all text-xs">{item.name}{item.imported_by && <p className="mt-1 text-zinc-500">{item.imported_by} · {item.imported_at}</p>}</td><td>{item.kind}<p className="text-xs text-zinc-500">{item.template}</p></td><td>{item.row_count}</td><td><Status value={item.status} /></td><td>{canWrite && pending(item.status) ? <div className="min-w-60 space-y-2"><textarea aria-label={t("Review note for {v0}", { v0: item.name })} className={field} rows={2} value={reviewNotes[item.name] || ""} onChange={(e) => setReviewNotes({ ...reviewNotes, [item.name]: e.target.value })} placeholder={t("Record what you checked or why you rejected it.")} /><div className="flex gap-2"><Button disabled={disabled || !reviewNotes[item.name]?.trim()} onClick={() => void review(item, true)}>{t("Approve statement")}</Button><Button variant="outline" disabled={disabled || !reviewNotes[item.name]?.trim()} onClick={() => void review(item, false)}>{t("Reject")}</Button></div></div> : <p className="max-w-sm whitespace-pre-wrap text-xs">{item.review_note}{item.reviewed_by && <span className="mt-1 block text-zinc-500">{item.reviewed_by} · {item.reviewed_at}</span>}</p>}</td></tr>)}</Table>{!statements.imports.length && <Empty text="No statements have been imported for this property." />}</Card>
      <Card><CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2"><h2 className="font-semibold">{t("Statement rows and remaining amounts")}</h2><select aria-label={t("Filter statement rows")} className={field + " sm:max-w-52"} value={rowFilter} onChange={(e) => setRowFilter(e.target.value)}><option value="all">{t("All rows")}</option>{["Unmatched", "Partial", "Matched", "Batch", "Review", "Rejected", "Adjustment", "Refund", "Offset", "Commission"].map((value) => <option key={value} value={value}>{t(value)}</option>)}</select></CardHeader><Table headers={["Source / date", "Kind", "Batch / booking", "Amount", "Allocated / remaining", "Status"]}>{visibleRows.map((row) => <tr key={row.name}><td className="max-w-xs break-all"><p className="font-mono text-xs">{row.name}</p><p className="text-xs text-zinc-500">{row.source_ref} · {row.posting_date}</p></td><td>{row.kind} · {t(row.entry_kind)}</td><td>{row.batch_ref || row.source_ref || "—"}<p className="text-xs text-zinc-500">{row.booking_ref || "—"}</p>{row.kind === "Bank" && row.batch && <p className="mt-1"><span className="inline-flex rounded-full bg-sky-50 px-2 py-0.5 text-xs text-sky-800">{t("Batch: {claims} claims · {allocations} allocations", { claims: row.claim_count ?? 0, allocations: row.allocation_count ?? 0 })}</span></p>}</td><td className="whitespace-nowrap tabular-nums">{money(row.signed_amount, row.currency)}</td><td className="whitespace-nowrap text-xs tabular-nums">{money(row.allocated_amount, row.currency)}<p className="text-zinc-500">{money(row.remaining_amount, row.currency)}</p></td><td><Status value={row.status} /></td></tr>)}</Table>{!visibleRows.length && <Empty text="No statement rows match this filter." />}</Card>
    </>}

    {tab === "Match and review" && canReadStatements && <>
      {canWrite && <Card><CardHeader><h2 className="font-semibold">{t("Confirm an allocation")}</h2><p className="text-sm text-zinc-500">{t("Use approved evidence only. A bank transfer can fund several claims through separate allocations. Each row keeps its unallocated remainder visible.")}</p></CardHeader><CardContent><form onSubmit={submitAllocation} className="space-y-4"><div className="grid gap-3 sm:grid-cols-2"><Field label="Allocation kind"><select aria-label={t("Allocation kind")} className={field} value={allocation.kind} onChange={(e) => setAllocation({ ...allocation, kind: e.target.value as AllocationKind, bank_row: "", statement_rows: [], amount: "" })}>{["Payout", "Refund", "Adjustment", "Offset"].map((value) => <option key={value} value={value}>{t(value)}</option>)}</select></Field><Field label="OTA claim"><select required aria-label={t("OTA claim")} className={field} value={allocation.claim} onChange={(e) => setAllocation({ ...allocation, claim: e.target.value, statement_rows: [] })}><option value="">{t("Choose a claim")}</option>{claims.filter((item) => item.collection_mode === "Agoda Collect").map((item) => <option key={item.name} value={item.name}>{item.source_ref} · {item.name} · {money(item.expected_amount, item.currency)}</option>)}</select></Field>{needsBank && <Field label="Approved bank row"><select required aria-label={t("Approved bank row")} className={field} value={allocation.bank_row} onChange={(e) => setAllocation({ ...allocation, bank_row: e.target.value })}><option value="">{t("Choose bank evidence")}</option>{bankRows.map((row) => <option key={row.name} value={row.name}>{row.row_id} · {row.source_ref || row.batch_ref} · {money(row.remaining_amount, row.currency)} · {row.posting_date}</option>)}</select></Field>}<Field label="Amount to allocate"><input required aria-label={t("Amount to allocate")} className={field} inputMode="decimal" pattern={needsBank ? "\\d+(\\.\\d{1,2})?" : "-?\\d+(\\.\\d{1,2})?"} value={allocation.amount} onChange={(e) => setAllocation({ ...allocation, amount: e.target.value })} /></Field></div>{selectedClaim && <p className="text-sm text-zinc-600">{t("Still receivable")}: <strong>{money(selectedClaim.outstanding_amount ?? selectedClaim.outstanding ?? selectedClaim.expected_amount, selectedClaim.currency)}</strong> · {t("Matched bank")}: {money(selectedClaim.bank_allocated_amount, selectedClaim.currency)}</p>}{!needsBank && <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{t("Adjustment and offset use signed statement evidence and change OTA AR without recording cash. A positive adjustment increases the receivable; a positive offset reduces it. Negative amounts reverse those effects. Use the verified statement sign.")}</p>}<fieldset className="space-y-2 rounded-lg border border-zinc-200 p-3"><legend className="px-1 text-sm font-medium">{t("Approved Agoda evidence for this booking")}</legend>{evidenceRows.map((row) => { const chosen = allocation.statement_rows.find((item) => item.row === row.name); return <div key={row.name} className="flex flex-wrap items-center gap-2"><label className="flex min-w-0 grow items-center gap-2 text-sm"><input type="checkbox" disabled={disabled} checked={!!chosen} onChange={(e) => setAllocation({ ...allocation, statement_rows: e.target.checked ? [...allocation.statement_rows, { row: row.name, amount: row.remaining_amount.replace(/^-/, "") }] : allocation.statement_rows.filter((item) => item.row !== row.name) })} /><span className="break-all">{row.row_id} · {row.batch_ref} · {t("Source amount")}: {money(row.signed_amount, row.currency)} · {t("Remaining")}: {money(row.remaining_amount, row.currency)}</span></label>{chosen && <input required aria-label={t("Evidence allocation for {v0}", { v0: row.row_id })} className={field + " max-w-36"} inputMode="decimal" pattern="\d+(\.\d{1,2})?" value={chosen.amount} onChange={(e) => setAllocation({ ...allocation, statement_rows: allocation.statement_rows.map((item) => item.row === row.name ? { ...item, amount: e.target.value } : item) })} />}</div> })}{!evidenceRows.length && <p className="text-sm text-zinc-500">{t("Choose a claim and approve matching statement evidence first. No eligible rows are available for this kind.")}</p>}</fieldset><Field label="Allocation review note"><textarea required aria-label={t("Allocation review note")} rows={3} className={field} value={allocation.note} onChange={(e) => setAllocation({ ...allocation, note: e.target.value })} placeholder={t("Explain the bank / OTA match or the verified adjustment reason.")} /></Field><p className="text-xs text-zinc-500">{needsBank ? t("Payout reduces OTA AR; refund reverses a previously received amount. This records reviewed evidence and does not move money.") : t("The server checks source signs, booking references, currency and remaining capacity before posting.")}</p><Button type="submit" disabled={disabled || !allocation.statement_rows.length}><CheckCircle2 className="size-4" />{t("Confirm reviewed allocation")}</Button></form></CardContent></Card>}
      <Card><CardHeader><h2 className="font-semibold">{t("Allocation audit trail")}</h2></CardHeader><Table headers={["Allocation / date", "Claim", "Kind / amount", "Bank / Agoda evidence", "Review / ledger"]}>{statements.allocations.map((item) => <tr key={item.name}><td className="text-xs">{item.name}<p className="text-zinc-500">{item.business_date}</p></td><td className="text-xs">{item.claim}</td><td>{t(item.kind)}<p className="tabular-nums">{money(item.amount, item.currency || currency)}</p>{item.ledger_effect !== undefined && <p className="mt-1 text-xs text-zinc-500">{t("AR reduction")}: {money(item.ledger_effect, item.currency || currency)}</p>}{item.cash_amount !== undefined && <p className="text-xs text-zinc-500">{t("Matched bank")}: {money(item.cash_amount, item.currency || currency)}</p>}</td><td className="max-w-xs break-all text-xs">{item.bank_row || t("Noncash")}<p className="mt-1 text-zinc-500">{typeof item.statement_rows === "string" ? evidenceNames(item.statement_rows) : item.statement_rows.map((row) => `${row.row}: ${row.amount}`).join(", ")}</p></td><td className="max-w-sm whitespace-pre-wrap break-words text-xs">{item.note}<p className="mt-1 font-mono text-zinc-500">{item.ledger_ref}</p><p className="text-zinc-500">{item.posted_by} · {item.posted_at}</p></td></tr>)}</Table>{!statements.allocations.length && <Empty text="No allocations have been confirmed for this property." />}</Card>
    </>}
  </div>
}

function evidenceNames(value: string): string {
  try { return (JSON.parse(value) as { row: string; amount: string }[]).map((row) => `${row.row}: ${row.amount}`).join(", ") }
  catch { return value }
}
