import { useCallback, useEffect, useRef, useState, type ReactNode } from "react"
import { Plus, RefreshCw } from "lucide-react"
import { call, getCurrentProperty, newIdempotencyKey } from "../lib/api"
import { useAuth } from "../lib/auth"
import { t, useUILanguage } from "../lib/i18n"
import { serverError } from "../lib/resource"
import { mayActOnPayout, payoutMethod, retriableSubmission, validPayoutAmount, type ManualPayout } from "../lib/manualPayout"
import { Button } from "../components/ui/button"
import { Sheet } from "../components/ui/sheet"

const field = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-100"
const statuses = ["Awaiting Approval", "Approved", "Part Paid", "Paid", "Cancelled"]
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}` }
const money = (amount: number, currency: string) => `${currency} ${amount.toLocaleString(undefined, { minimumFractionDigits: currency === "JPY" ? 0 : 2, maximumFractionDigits: currency === "JPY" ? 0 : 2 })}`
type Options = { requests: ManualPayout[]; categories: string[]; recipient_types: string[]; currencies: string[] }

function Label({ text, children }: { text: string; children: ReactNode }) {
  return <label className="block space-y-1 text-sm"><span className="font-medium text-zinc-700">{t(text)}</span>{children}</label>
}
function Status({ value }: { value: string }) {
  return <span className={`inline-block rounded-full px-2.5 py-1 text-xs font-medium ${value === "Paid" ? "bg-emerald-50 text-emerald-800" : value === "Awaiting Approval" ? "bg-amber-50 text-amber-800" : "bg-zinc-100 text-zinc-700"}`}>{t(value)}</span>
}
function Notice() {
  return <p className="rounded-lg border border-sky-200 bg-sky-50 p-3 text-sm text-sky-900">{t("Accounting pays outside PMS, then records the completed payment here. No money is transferred by this screen.")}</p>
}

export default function ManualPayouts() {
  useUILanguage()
  const { allowed } = useAuth()
  const [property, setProperty] = useState(getCurrentProperty)
  const [status, setStatus] = useState("all")
  const [data, setData] = useState<Options | null>(null)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [sheet, setSheet] = useState<"new" | string | null>(null)
  const generation = useRef(0)
  const scope = useRef(property)
  const canView = allowed("Vendor Bill", "view_payables")
  const canEnter = allowed("Vendor Bill", "enter_bills")
  useEffect(() => {
    const changed = () => {
      const next = getCurrentProperty()
      if (next === scope.current) return
      scope.current = next
      generation.current += 1
      setSheet(null); setData(null); setError(""); setNotice(""); setProperty(next)
    }
    window.addEventListener("kamra:property", changed)
    return () => { generation.current += 1; window.removeEventListener("kamra:property", changed) }
  }, [])
  const load = useCallback(async () => {
    const id = ++generation.current
    if (!canView) { setData(null); return }
    setError("")
    try {
      const next = await call<Options>(payoutMethod("list_requests"), { property, status })
      if (generation.current === id && getCurrentProperty() === property) setData(next)
    } catch (e) { if (generation.current === id && getCurrentProperty() === property) setError(serverError(e)) }
  }, [property, status, canView])
  useEffect(() => { setData(null); void load() }, [load])
  const done = (message: string) => { if (getCurrentProperty() === property) { setSheet(null); setNotice(message); void load() } }
  if (!canView) return <p className="py-4 text-sm text-zinc-500">{t("You do not have permission to view manual payouts.")}</p>
  return <section className="space-y-4" aria-label={t("Manual payouts")}>
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="text-lg font-semibold">{t("Manual payouts")}</h2><p className="text-xs text-zinc-500">{property}</p></div>
      <div className="flex flex-wrap gap-2"><Button variant="outline" onClick={() => void load()} aria-label={t("Refresh")}><RefreshCw className="size-4" /></Button>{canEnter ? <Button onClick={() => { setNotice(""); setSheet("new") }}><Plus className="size-4" />{t("Request payout")}</Button> : null}</div>
    </div>
    <Notice />
    {error ? <p role="alert" className="text-sm text-rose-700">{error}</p> : null}
    {notice ? <p role="status" className="text-sm text-emerald-800">{notice}</p> : null}
    <label className="flex items-center gap-2 text-sm">{t("Status")}<select aria-label={t("Filter payout status")} className={field + " max-w-60"} value={status} onChange={(e) => setStatus(e.target.value)}><option value="all">{t("All requests")}</option>{statuses.map((s) => <option key={s} value={s}>{t(s)}</option>)}</select></label>
    <div className="overflow-x-auto"><table className="w-full min-w-[880px] text-left text-sm"><thead className="border-b text-xs text-zinc-500"><tr><th className="p-2">{t("Request")}</th><th className="p-2">{t("Recipient")}</th><th className="p-2">{t("Category")}</th><th className="p-2 text-right">{t("Requested")}</th><th className="p-2 text-right">{t("Paid")}</th><th className="p-2 text-right">{t("Still owed")}</th><th className="p-2">{t("Status")}</th><th /></tr></thead><tbody>
      {data?.requests.map((r) => <tr key={r.name} className="border-b border-zinc-100"><td className="p-2 font-mono text-xs">{r.name}</td><td className="p-2"><span className="font-medium">{r.recipient_name}</span><span className="block text-xs text-zinc-500">{t(r.recipient_type)}</span></td><td className="p-2">{t(r.expense_category)}</td><td className="p-2 text-right tabular-nums">{money(r.total, r.currency)}</td><td className="p-2 text-right tabular-nums">{money(r.paid, r.currency)}</td><td className="p-2 text-right tabular-nums">{money(r.outstanding, r.currency)}</td><td className="p-2"><Status value={r.status} /></td><td className="p-2"><Button variant="outline" onClick={() => setSheet(r.name)}>{t("Details")}</Button></td></tr>)}
      {!data ? <tr><td colSpan={8} className="p-8 text-center text-zinc-400">{t("Loading…")}</td></tr> : !data.requests.length ? <tr><td colSpan={8} className="p-8 text-center text-zinc-500">{t("No manual payout requests here.")}</td></tr> : null}
    </tbody></table></div>
    {sheet === "new" && data ? <NewRequest key={property} property={property} options={data} onClose={() => setSheet(null)} onDone={() => done(t("Payout requested. It is waiting for another approver."))} /> : sheet ? <RequestDetail key={property + sheet} bill={sheet} property={property} onClose={() => setSheet(null)} onDone={done} /> : null}
  </section>
}

function NewRequest({ property, options, onClose, onDone }: { property: string; options: Options; onClose: () => void; onDone: () => void }) {
  const [recipientType, setRecipientType] = useState(options.recipient_types[0] || "Technician")
  const [name, setName] = useState(""); const [reason, setReason] = useState(""); const [category, setCategory] = useState(options.categories[0] || "Other")
  const [amount, setAmount] = useState(""); const [currency, setCurrency] = useState(options.currencies.includes("THB") ? "THB" : options.currencies[0] || "THB")
  const [source, setSource] = useState(""); const [sourceType, setSourceType] = useState("Folio"); const [sourceName, setSourceName] = useState(""); const [referenceOnly, setReferenceOnly] = useState(false)
  const [busy, setBusy] = useState(false); const [attempted, setAttempted] = useState(false); const [error, setError] = useState("")
  const submission = useRef(retriableSubmission<ManualPayout>(newIdempotencyKey()))
  const lock = useRef(false)
  const alive = useRef(true); useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  const guest = recipientType === "Guest"
  const submit = async () => {
    if (lock.current || getCurrentProperty() !== property) return
    if (currency === "JPY" && !Number.isInteger(Number(amount))) { setError(t("JPY amounts must be whole numbers.")); return }
    const payload = { property, recipient_type: recipientType, recipient_name: name.trim(), reason: reason.trim(), expense_category: category, amount, currency, source_reference: source.trim(), source_doctype: guest ? sourceType : null, source_name: guest ? sourceName.trim() : null, reference_only: guest ? 1 : 0 }
    if (!payload.recipient_name || !payload.reason || !payload.source_reference || !validPayoutAmount(amount, undefined, currency) || (guest && (!sourceName.trim() || !referenceOnly))) { setError(t("Complete all required fields and enter a positive amount with at most two decimals.")); return }
    lock.current = true; setBusy(true); setAttempted(true); setError("")
    try { await submission.current.run(payload, (request_key) => call(payoutMethod("create_request"), { ...payload, request_key })); if (alive.current && getCurrentProperty() === property) onDone() }
    catch (e) { if (alive.current && getCurrentProperty() === property) setError(serverError(e)) }
    finally { lock.current = false; if (alive.current) setBusy(false) }
  }
  return <Sheet title={t("Request payout")} description={property} onClose={() => { if (!lock.current) onClose() }} footer={<div className="flex justify-end gap-2"><Button variant="outline" disabled={busy} onClick={onClose}>{t("Close")}</Button><Button disabled={busy} onClick={() => void submit()}>{busy ? t("Saving…") : attempted ? t("Retry original request") : t("Submit for approval")}</Button></div>}>
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void submit() }}><Notice />
      {error ? <p role="alert" className="text-sm text-rose-700">{error}</p> : null}
      {attempted && !busy ? <p className="text-xs text-amber-800">{t("The original details are kept for a safe retry. Refresh the list before starting a different request.")}</p> : null}
      <fieldset disabled={busy || attempted} className="space-y-4">
        <Label text="Recipient type"><select className={field} value={recipientType} onChange={(e) => setRecipientType(e.target.value)}>{options.recipient_types.map((v) => <option key={v} value={v}>{t(v)}</option>)}</select></Label>
        <Label text="Recipient name"><input className={field} required maxLength={140} value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" /></Label>
        <Label text="Reason for payout"><textarea className={field} required maxLength={1000} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Label>
        <Label text="Category"><select className={field} value={category} onChange={(e) => setCategory(e.target.value)}>{options.categories.map((v) => <option key={v} value={v}>{t(v)}</option>)}</select></Label>
        <div className="grid grid-cols-2 gap-3"><Label text="Amount"><input className={field} required inputMode={currency === "JPY" ? "numeric" : "decimal"} value={amount} onChange={(e) => setAmount(e.target.value)} /></Label><Label text="Currency"><select aria-label={t("Currency")} className={field} value={currency} onChange={(e) => setCurrency(e.target.value)}>{options.currencies.map((v) => <option key={v}>{v}</option>)}</select></Label></div>
        <Label text="Supporting document reference"><input className={field} required maxLength={140} value={source} onChange={(e) => setSource(e.target.value)} /><span className="block text-xs text-zinc-500">{t("Use the invoice, work order, or refund document number. Do not enter bank account or identity document numbers.")}</span></Label>
        {guest ? <div className="space-y-3 rounded-lg border border-amber-200 bg-amber-50 p-3"><p className="text-sm text-amber-900">{t("Guest refund: reference and manual record only. Check the existing folio and deposit before requesting; this does not post another refund.")}</p><Label text="Original record type"><select className={field} value={sourceType} onChange={(e) => setSourceType(e.target.value)}><option value="Folio">{t("Folio")}</option><option value="Reservation">{t("Reservation")}</option></select></Label><Label text="Original record ID"><input className={field} required value={sourceName} onChange={(e) => setSourceName(e.target.value)} maxLength={140} /></Label><label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={referenceOnly} onChange={(e) => setReferenceOnly(e.target.checked)} />{t("I checked the original refund/deposit record. This request is a reference only and must not create a second refund posting.")}</label></div> : null}
      </fieldset>
    </form>
  </Sheet>
}

function RequestDetail({ bill, property, onClose, onDone }: { bill: string; property: string; onClose: () => void; onDone: (message: string) => void }) {
  const { allowed } = useAuth()
  const [request, setRequest] = useState<ManualPayout | null>(null); const [error, setError] = useState(""); const [busy, setBusy] = useState(false)
  const [pay, setPay] = useState(false); const [proof, setProof] = useState<string | null>(null); const [cancelReason, setCancelReason] = useState<string | null>(null)
  const alive = useRef(true); const lock = useRef(false)
  const current = () => alive.current && getCurrentProperty() === property
  useEffect(() => { alive.current = true; call<ManualPayout>(payoutMethod("detail"), { bill }).then((r) => { if (current()) setRequest(r) }).catch((e) => { if (current()) setError(serverError(e)) }); return () => { alive.current = false } }, [bill, property])
  const action = async (method: string, params: Record<string, unknown> = {}) => {
    if (lock.current || !current()) return
    lock.current = true; setBusy(true); setError("")
    try { await call(payoutMethod(method), { bill, ...params }); if (current()) onDone(t(method === "approve" ? "Payout approved." : "Payout cancelled.")) }
    catch (e) { if (current()) setError(serverError(e)) }
    finally { lock.current = false; if (current()) setBusy(false) }
  }
  const evidence = async (payment: string) => {
    if (lock.current || !current()) return
    lock.current = true; setBusy(true); setError(""); setProof(null)
    try { const r = await call<{ data: string }>(payoutMethod("evidence"), { bill, payment }); if (current() && /^data:image\/(png|jpeg);base64,/.test(r.data)) setProof(r.data) }
    catch (e) { if (current()) setError(serverError(e)) }
    finally { lock.current = false; if (current()) setBusy(false) }
  }
  if (pay && request) return <RecordPayment request={request} property={property} onClose={() => setPay(false)} onDone={() => onDone(t("External payment recorded."))} />
  return <Sheet wide title={bill} description={t("Manual payout request")} onClose={() => { if (!lock.current) onClose() }}>
    <div className="space-y-5"><Notice />{error ? <p role="alert" className="text-sm text-rose-700">{error}</p> : null}{!request ? <p>{t("Loading…")}</p> : <>
      <div className="flex flex-wrap items-center justify-between gap-3"><Status value={request.status} /><span className="text-sm text-zinc-500">{property}</span></div>
      <dl className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2"><Info label="Recipient" value={`${request.recipient_name} · ${t(request.recipient_type)}`} /><Info label="Category" value={t(request.expense_category)} /><Info label="Requested" value={money(request.total, request.currency)} /><Info label="Paid" value={money(request.paid, request.currency)} /><Info label="Still owed" value={money(request.outstanding, request.currency)} /><Info label="Supporting document reference" value={request.source_reference} /><Info label="Requested by" value={request.entered_by} /><Info label="Approved by" value={request.approved_by || "—"} /></dl>
      <div><p className="text-xs text-zinc-500">{t("Reason for payout")}</p><p className="whitespace-pre-wrap text-sm">{request.description}</p></div>
      {request.reference_only ? <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{t("Reference only — no refund posting")} · {request.source_doctype} {request.source_name}</p> : null}
      <div className="flex flex-wrap gap-2">
        {mayActOnPayout(request.status, "approve", allowed("Vendor Bill", "approve_bills") && request.can_approve === true) ? <Button disabled={busy} onClick={() => void action("approve")}>{t("Approve payout")}</Button> : null}
        {request.status === "Awaiting Approval" && !request.can_approve ? <p className="text-sm text-zinc-500">{t("Waiting for an authorized approver other than the requester.")}</p> : null}
        {mayActOnPayout(request.status, "pay", allowed("Vendor Bill", "pay_bills") && request.can_pay === true) ? <Button disabled={busy} onClick={() => setPay(true)}>{t("Record external payment")}</Button> : null}
        {mayActOnPayout(request.status, "cancel", allowed("Vendor Bill", "pay_bills") && request.can_cancel === true) && !request.paid ? <Button variant="outline" disabled={busy} onClick={() => setCancelReason("")}>{t("Cancel request")}</Button> : null}
      </div>
      {cancelReason !== null ? <div className="space-y-2 rounded-lg border p-3"><Label text="Cancellation reason"><input className={field} value={cancelReason} disabled={busy} maxLength={500} onChange={(e) => setCancelReason(e.target.value)} /></Label><div className="flex gap-2"><Button disabled={busy || !cancelReason.trim()} onClick={() => void action("cancel", { reason: cancelReason.trim() })}>{t("Confirm cancellation")}</Button><Button variant="outline" disabled={busy} onClick={() => setCancelReason(null)}>{t("Back")}</Button></div></div> : null}
      <div><h3 className="mb-2 font-semibold">{t("Recorded payments")}</h3>{!request.payments?.length ? <p className="text-sm text-zinc-500">{t("No payment recorded.")}</p> : <div className="space-y-2">{request.payments.map((p) => <div key={p.name} className="rounded-lg border border-zinc-200 p-3 text-sm"><div className="flex flex-wrap justify-between gap-2"><strong>{money(p.amount, request.currency)}</strong><span>{p.payment_date}</span></div><p>{p.mode} · {p.reference}</p><p className="text-xs text-zinc-500">{t("Recorded by")} {p.paid_by} · {p.recorded_on}</p>{p.has_evidence ? <Button variant="outline" disabled={busy} onClick={() => void evidence(p.name)}>{t("View private proof")}</Button> : null}</div>)}</div>}</div>
      {proof ? <div className="space-y-2 rounded-lg border p-3"><Button variant="outline" onClick={() => setProof(null)}>{t("Hide proof")}</Button><img alt={t("Payment proof")} className="max-h-[65vh] max-w-full object-contain" src={proof} /></div> : null}
      <div><h3 className="mb-2 font-semibold">{t("Audit history")}</h3><ol className="space-y-2 text-sm">{request.audit?.map((a, i) => <li key={i} className="border-l-2 border-zinc-200 pl-3"><span className="font-medium">{t(a.event)}</span><span className="block text-xs text-zinc-500">{a.actor} · {a.on}{a.amount !== undefined ? ` · ${money(a.amount, request.currency)}` : ""}</span></li>)}</ol></div>
    </>}</div>
  </Sheet>
}
function Info({ label, value }: { label: string; value: string }) { return <div><dt className="text-xs text-zinc-500">{t(label)}</dt><dd className="break-words font-medium">{value}</dd></div> }

function RecordPayment({ request, property, onClose, onDone }: { request: ManualPayout; property: string; onClose: () => void; onDone: () => void }) {
  const [amount, setAmount] = useState(String(request.outstanding)); const [date, setDate] = useState(today); const [mode, setMode] = useState("Bank Transfer"); const [reference, setReference] = useState("")
  const [proof, setProof] = useState(""); const [fileName, setFileName] = useState(""); const [busy, setBusy] = useState(false); const [reading, setReading] = useState(false); const [attempted, setAttempted] = useState(false); const [error, setError] = useState("")
  const lock = useRef(false); const submission = useRef(retriableSubmission<ManualPayout>(newIdempotencyKey())); const alive = useRef(true); useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  const readFile = async (file?: File) => {
    setProof(""); setFileName(""); setError("")
    if (!file) return
    if (!["image/jpeg", "image/png"].includes(file.type) || file.size > 4 * 1024 * 1024) { setError(t("Choose a JPG or PNG proof image up to 4 MB.")); return }
    setReading(true)
    try { const data = await new Promise<string>((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.onerror = () => reject(new Error("Could not read image")); reader.readAsDataURL(file) }); if (alive.current && getCurrentProperty() === property) { setProof(data); setFileName(file.name) } }
    catch { if (alive.current) setError(t("Could not read the proof image. Choose it again.")) }
    finally { if (alive.current) setReading(false) }
  }
  const submit = async () => {
    if (lock.current || reading || getCurrentProperty() !== property) return
    if (request.currency === "JPY" && !Number.isInteger(Number(amount))) { setError(t("JPY amounts must be whole numbers.")); return }
    if (!validPayoutAmount(amount, request.outstanding, request.currency) || !reference.trim() || !mode.trim() || !date || date > today() || !proof) { setError(t("Enter a valid payment within the outstanding amount, date, method, reference, and proof.")); return }
    const payload = { bill: request.name, amount, mode, reference: reference.trim(), payment_date: date, evidence_data: proof }
    lock.current = true; setBusy(true); setAttempted(true); setError("")
    try { await submission.current.run(payload, (payment_key) => call(payoutMethod("record_payment"), { ...payload, payment_key })); if (alive.current && getCurrentProperty() === property) onDone() }
    catch (e) { if (alive.current && getCurrentProperty() === property) setError(serverError(e)) }
    finally { lock.current = false; if (alive.current) setBusy(false) }
  }
  return <Sheet title={t("Record external payment")} description={request.name} onClose={() => { if (!lock.current) onClose() }} footer={<div className="flex justify-end gap-2"><Button variant="outline" disabled={busy} onClick={onClose}>{t("Back")}</Button><Button disabled={busy || reading} onClick={() => void submit()}>{busy ? t("Saving…") : attempted ? t("Retry original payment") : t("Record completed payment")}</Button></div>}>
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void submit() }}><Notice /><p className="text-sm">{t("Still owed")}: <strong>{money(request.outstanding, request.currency)}</strong></p>{error ? <p role="alert" className="text-sm text-rose-700">{error}</p> : null}{attempted && !busy ? <p className="text-xs text-amber-800">{t("The original payment details are kept for a safe retry. Check the request before recording another payment.")}</p> : null}<fieldset disabled={busy || attempted} className="space-y-4">
      <Label text="Amount"><input className={field} required inputMode={request.currency === "JPY" ? "numeric" : "decimal"} value={amount} onChange={(e) => setAmount(e.target.value)} /></Label>
      <Label text="Payment date"><input type="date" className={field} required max={today()} value={date} onChange={(e) => setDate(e.target.value)} /></Label>
      <Label text="Payment method"><select className={field} value={mode} onChange={(e) => setMode(e.target.value)}>{["Bank Transfer", "Cash", "Cheque", "Other"].map((v) => <option value={v} key={v}>{t(v)}</option>)}</select></Label>
      <Label text="External transaction reference"><input className={field} required autoComplete="off" maxLength={140} value={reference} onChange={(e) => setReference(e.target.value)} /></Label>
      <Label text="Payment proof"><input className={field} aria-label={t("Payment proof")} type="file" accept="image/jpeg,image/png" disabled={reading} onChange={(e) => void readFile(e.target.files?.[0])} /><span className="block text-xs text-zinc-500">{t("JPG or PNG, up to 4 MB. Only authorized property staff can view this proof.")}</span>{fileName ? <span className="block text-xs">{fileName}</span> : null}</Label>
    </fieldset></form>
  </Sheet>
}
