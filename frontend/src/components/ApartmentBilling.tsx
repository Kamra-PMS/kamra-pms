import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { call, serverError } from "../lib/api"
import { useT } from "../lib/i18n"
import { Button } from "./ui/button"

interface Props { lease: string; canManage?: boolean; revision?: number }
interface Plan { period_start: string; period_end: string; due_date: string; amount: string }
interface Bill { folio: string; invoice_number: string; kind: string; period_start?: string; period_end?: string; description: string; total: string; paid: string; outstanding: string }
interface Receipt { payment: string; reference: string; received_on: string; amount: string; reversed: boolean; allocations: { folio: string; amount: string }[]; existing_document_url: string }
interface Position {
  lease: string; property: string; account: string | null; linked: boolean
  can_bind: boolean; can_post: boolean; can_receive: boolean; dependency: string
  currency: string; tax_rates: string[]; payment_modes: string[]; business_date?: string
  planned_schedule: Plan[]; bills: Bill[]; receipts: Receipt[]
  revenue_categories: { charge_type: string; label: string }[]
}

const field = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50"
const requestKey = () => `apartment-billing-${crypto.randomUUID()}`
const cents = (value: string): bigint | null => {
  if (!/^\d+(\.\d{1,2})?$/.test(value)) return null
  const [whole, fraction = ""] = value.split(".")
  return BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0"))
}
const money = (value: string) => {
  const [whole, fraction = "00"] = value.split(".")
  return `${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${fraction.padEnd(2, "0")}`
}
const localToday = () => {
  const date = new Date()
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`
}

export default function ApartmentBilling(props: Props) {
  return <BillingBody key={props.lease} {...props} />
}

function BillingBody({ lease, canManage = true, revision = 0 }: Props) {
  const { t } = useT()
  const [position, setPosition] = useState<Position | null>(null)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState("")
  const [needsReload, setNeedsReload] = useState(false)
  const [account, setAccount] = useState("")
  const [bindReason, setBindReason] = useState("")
  const [payerConfirmed, setPayerConfirmed] = useState(false)
  const [period, setPeriod] = useState("")
  const [rentTax, setRentTax] = useState("")
  const [rentReason, setRentReason] = useState("")
  const [rentConfirmed, setRentConfirmed] = useState(false)
  const [description, setDescription] = useState("")
  const [category, setCategory] = useState("")
  const [chargeAmount, setChargeAmount] = useState("")
  const [chargeTax, setChargeTax] = useState("")
  const [chargeReference, setChargeReference] = useState("")
  const [chargeReason, setChargeReason] = useState("")
  const [chargeConfirmed, setChargeConfirmed] = useState(false)
  const [receivedAmount, setReceivedAmount] = useState("")
  const [mode, setMode] = useState("")
  const [receiptReference, setReceiptReference] = useState("")
  const [receivedOn, setReceivedOn] = useState(localToday())
  const [allocations, setAllocations] = useState<Record<string, string>>({})
  const [pin, setPin] = useState("")
  const [cashConfirmed, setCashConfirmed] = useState(false)
  const keys = useRef({ rent: requestKey(), charge: requestKey(), receipt: requestKey() })
  const mounted = useRef(true)
  const loadSequence = useRef(0)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])

  const reload = useCallback(async () => {
    const sequence = ++loadSequence.current
    setLoading(true); setError("")
    try {
      const result = await call<Position>("kamra.apartment_billing.billing_status", { lease })
      if (!mounted.current || sequence !== loadSequence.current) return
      if (result?.lease !== lease || typeof result.property !== "string") throw new Error("Billing response did not match the selected lease. Reload this property.")
      setPosition(result); setNeedsReload(false)
      setReceivedOn(current => current || result.business_date || localToday())
    } catch (err) {
      if (mounted.current && sequence === loadSequence.current) { setError(serverError(err)); setPosition(null) }
    } finally { if (mounted.current && sequence === loadSequence.current) setLoading(false) }
  }, [lease])
  useEffect(() => { void reload() }, [reload, revision])

  async function mutate(kind: "bind" | "rent" | "charge" | "receipt", method: string, values: Record<string, unknown>) {
    if (!canManage) return
    setBusy(kind); setError(""); setNotice("")
    try {
      const result = await call<Position>(`kamra.apartment_billing.${method}`, { lease, ...values })
      if (!mounted.current) return
      if (result?.lease !== lease || typeof result.property !== "string") throw new Error("Billing response did not match the selected lease. Reload this property.")
      setPosition(result)
      setNotice(t(kind === "receipt" ? "Recorded against the existing payment document. No bank transfer was initiated." : kind === "bind" ? "Existing payer confirmed for this lease." : "Invoice posted to the existing books. Money received is recorded separately."))
      if (kind !== "bind") keys.current[kind] = requestKey()
      if (kind === "rent") { setRentConfirmed(false); setPeriod(""); setRentReason("") }
      if (kind === "charge") { setChargeConfirmed(false); setDescription(""); setChargeAmount(""); setChargeReference(""); setChargeReason("") }
      if (kind === "receipt") { setCashConfirmed(false); setReceivedAmount(""); setReceiptReference(""); setAllocations({}); setPin("") }
    } catch (err) {
      if (mounted.current) { setError(serverError(err)); setNeedsReload(true) }
    } finally { if (mounted.current) setBusy("") }
  }

  const disabled = !!busy || needsReload || !canManage
  const selectedPlan = position?.planned_schedule.find(row => row.period_start === period)
  const receiptCents = cents(receivedAmount)
  const parts = Object.entries(allocations).filter(([, amount]) => amount && cents(amount) !== 0n)
  const allocationCents = parts.reduce<bigint | null>((sum, [, amount]) => {
    const part = cents(amount)
    return sum === null || part === null ? null : sum + part
  }, 0n)
  const allocationValid = parts.length > 0 && parts.every(([folio, amount]) => {
    const part = cents(amount), owed = cents(position?.bills.find(row => row.folio === folio)?.outstanding || "")
    return part !== null && part > 0n && owed !== null && part <= owed
  }) && receiptCents !== null && receiptCents > 0n && allocationCents === receiptCents
  const submitReceipt = (event: FormEvent) => {
    event.preventDefault()
    if (!cashConfirmed || !allocationValid || disabled) return
    void mutate("receipt", "record_receipt", {
      amount: receivedAmount, mode, reference: receiptReference, received_on: receivedOn,
      allocations: parts.map(([folio, amount]) => ({ folio, amount })),
      idempotency_key: keys.current.receipt, ...(pin ? { pin } : {}),
    })
  }

  return <section className="mt-5 rounded-xl border border-zinc-200 bg-white p-4" aria-label={t("Apartment bills and receipts")}>
    <div className="flex items-center justify-between gap-3">
      <h3 className="font-semibold">{t("Bills, money received and outstanding")}</h3>
      <Button variant="outline" disabled={!!busy || loading} onClick={() => void reload()}>{t("Reload billing")}</Button>
    </div>
    <p className="mt-2 text-sm text-zinc-600">{t("The schedule is a plan before tax. Posting creates an invoice in the existing PMS books; recording external money clears those bills. Neither action transfers money or approves an expense.")}</p>
    {loading && <p className="mt-3 text-sm">{t("Loading billing…")}</p>}
    {error && <p className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-800" role="alert">{error}</p>}
    {needsReload && <p className="mt-2 text-sm text-amber-800">{t("Reload the current books before retrying. Request keys and external references protect against duplicate posting.")}</p>}
    {notice && <p className="mt-3 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-900" role="status">{notice}</p>}
    {position && <>
      {!position.linked ? <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3">
        <p className="text-sm">{t(position.dependency)}</p>
        {canManage && position.can_bind && <form className="mt-3 grid gap-3" onSubmit={event => {
          event.preventDefault()
          if (payerConfirmed && !disabled) void mutate("bind", "bind_account", { account, reason: bindReason, confirmed_payer: 1 })
        }}>
          <label className="text-sm">{t("Existing payer account ID")}<input className={field} value={account} maxLength={140} onChange={event => { setAccount(event.target.value); setPayerConfirmed(false) }} required disabled={disabled} /></label>
          <label className="text-sm">{t("Payer confirmation reason")}<input className={field} value={bindReason} maxLength={1000} onChange={event => setBindReason(event.target.value)} required disabled={disabled} /></label>
          <label className="text-sm"><input type="checkbox" checked={payerConfirmed} onChange={event => setPayerConfirmed(event.target.checked)} disabled={disabled} /> {t("I confirmed this existing account is the tenant's payer account at this property.")}</label>
          <Button type="submit" disabled={disabled || !payerConfirmed || !account.trim() || !bindReason.trim()}>{t("Confirm existing payer")}</Button>
        </form>}
      </div> : <>
        <p className="mt-3 text-sm">{t("Confirmed payer")}: <strong>{position.account}</strong> · {position.currency}{position.business_date ? ` · ${t("Posting business date")}: ${position.business_date}` : ""}</p>
        <div className="mt-4 overflow-auto">
          <table className="w-full text-left text-sm"><thead><tr><th className="p-2">{t("Invoice")}</th><th>{t("Charge")}</th><th>{t("Billed")}</th><th>{t("Received / cleared")}</th><th>{t("Outstanding")}</th></tr></thead>
            <tbody>{position.bills.map(bill => <tr key={bill.folio} className="border-t"><td className="p-2">{bill.invoice_number || bill.folio}</td><td>{bill.description}</td><td>{money(bill.total)}</td><td>{money(bill.paid)}</td><td>{money(bill.outstanding)}</td></tr>)}</tbody>
          </table>
          {!position.bills.length && <p className="p-2 text-sm text-zinc-500">{t("No posted lease bills yet.")}</p>}
        </div>
        {canManage && position.can_post && <div className="mt-5 grid gap-5 xl:grid-cols-2">
          <form className="grid content-start gap-3 rounded-lg border p-3" onSubmit={event => {
            event.preventDefault()
            if (rentConfirmed && selectedPlan && rentTax !== "" && !disabled) void mutate("rent", "post_rent_bill", { period_start: period, gst_rate: rentTax, reason: rentReason, idempotency_key: keys.current.rent })
          }}>
            <h4 className="font-medium">{t("Post a planned rent bill")}</h4>
            <label className="text-sm">{t("Service period")}<select aria-label={t("Service period")} className={field} value={period} required disabled={disabled} onChange={event => { setPeriod(event.target.value); setRentConfirmed(false) }}><option value="">{t("Select a server-planned period")}</option>{position.planned_schedule.map(row => <option key={row.period_start} value={row.period_start} disabled={position.bills.some(bill => bill.kind === "Rent" && bill.period_start === row.period_start)}>{row.period_start} → {row.period_end} · {money(row.amount)} {position.currency}</option>)}</select></label>
            <label className="text-sm">{t("Property tax rate")}<select aria-label={t("Property tax rate")} className={field} value={rentTax} required disabled={disabled} onChange={event => { setRentTax(event.target.value); setRentConfirmed(false) }}><option value="">{t("Select tax rate")}</option>{position.tax_rates.map(rate => <option key={rate} value={rate}>{rate}%</option>)}</select></label>
            <label className="text-sm">{t("Posting reason")}<input className={field} value={rentReason} onChange={event => setRentReason(event.target.value)} maxLength={1000} required disabled={disabled} /></label>
            <label className="text-sm"><input type="checkbox" checked={rentConfirmed} onChange={event => setRentConfirmed(event.target.checked)} disabled={disabled} /> {t("Post this invoice only; no money received is recorded.")}</label>
            <Button type="submit" disabled={disabled || !rentConfirmed || !selectedPlan || rentTax === "" || !rentReason.trim()}>{t("Post rent invoice")}</Button>
          </form>
          <form className="grid gap-3 rounded-lg border p-3" onSubmit={event => {
            event.preventDefault()
            if (chargeConfirmed && !disabled && cents(chargeAmount) !== null && cents(chargeAmount)! > 0n) void mutate("charge", "post_charge", { description, charge_type: category, amount: chargeAmount, gst_rate: chargeTax, reference: chargeReference, reason: chargeReason, idempotency_key: keys.current.charge })
          }}>
            <h4 className="font-medium">{t("Post another lease charge")}</h4>
            <label className="text-sm">{t("Charge name, for example laundry or parking")}<input className={field} value={description} onChange={event => { setDescription(event.target.value); setChargeConfirmed(false) }} maxLength={140} required disabled={disabled} /></label>
            <label className="text-sm">{t("Existing revenue category")}<select aria-label={t("Existing revenue category")} className={field} value={category} required disabled={disabled} onChange={event => { setCategory(event.target.value); setChargeConfirmed(false) }}><option value="">{t("Select revenue category")}</option>{position.revenue_categories.map(row => <option key={row.charge_type} value={row.charge_type}>{t(row.label)}</option>)}</select></label>
            <div className="grid gap-3 sm:grid-cols-2"><label className="text-sm">{t("Amount before tax")}<input className={field} inputMode="decimal" value={chargeAmount} onChange={event => { setChargeAmount(event.target.value); setChargeConfirmed(false) }} required disabled={disabled} /></label><label className="text-sm">{t("Property tax rate")}<select aria-label={t("Property tax rate")} className={field} value={chargeTax} required disabled={disabled} onChange={event => { setChargeTax(event.target.value); setChargeConfirmed(false) }}><option value="">{t("Select tax rate")}</option>{position.tax_rates.map(rate => <option key={rate} value={rate}>{rate}%</option>)}</select></label></div>
            <label className="text-sm">{t("Unique charge reference")}<input className={field} value={chargeReference} onChange={event => setChargeReference(event.target.value)} maxLength={140} required disabled={disabled} /></label>
            <label className="text-sm">{t("Posting reason")}<input className={field} value={chargeReason} onChange={event => setChargeReason(event.target.value)} maxLength={1000} required disabled={disabled} /></label>
            <label className="text-sm"><input type="checkbox" checked={chargeConfirmed} onChange={event => setChargeConfirmed(event.target.checked)} disabled={disabled} /> {t("Post this charge only; collection is separate.")}</label>
            <Button type="submit" disabled={disabled || !chargeConfirmed || !description.trim() || !category || chargeTax === "" || !chargeReference.trim() || !chargeReason.trim() || !cents(chargeAmount)}>{t("Post charge invoice")}</Button>
          </form>
        </div>}
        {canManage && position.can_receive && <form className="mt-5 grid gap-3 rounded-lg border p-3" onSubmit={submitReceipt}>
          <h4 className="font-medium">{t("Record money already received outside PMS")}</h4>
          <div className="grid gap-3 sm:grid-cols-3"><label className="text-sm">{t("Actual received amount")}<input className={field} value={receivedAmount} inputMode="decimal" onChange={event => { setReceivedAmount(event.target.value); setCashConfirmed(false) }} required disabled={disabled} /></label><label className="text-sm">{t("Received by")}<select aria-label={t("Received by")} className={field} value={mode} onChange={event => setMode(event.target.value)} required disabled={disabled}><option value="">{t("Select payment mode")}</option>{position.payment_modes.map(value => <option key={value} value={value}>{t(value)}</option>)}</select></label><label className="text-sm">{t("Received date")}<input className={field} type="date" value={receivedOn} onChange={event => setReceivedOn(event.target.value)} required disabled={disabled} /></label></div>
          <label className="text-sm">{t("External receipt or bank-credit reference")}<input className={field} value={receiptReference} onChange={event => setReceiptReference(event.target.value)} maxLength={140} required disabled={disabled} /></label>
          <p className="text-sm text-zinc-600">{t("Allocate exactly the received amount across these lease bills. Partial payment is allowed; overpayment is refused.")}</p>
          {position.bills.filter(bill => (cents(bill.outstanding) || 0n) > 0n).map(bill => <label key={bill.folio} className="grid items-center gap-2 text-sm sm:grid-cols-2"><span>{bill.invoice_number || bill.folio} · {t("Outstanding")} {money(bill.outstanding)}</span><input className={field} aria-label={`${t("Allocate to")} ${bill.invoice_number || bill.folio}`} inputMode="decimal" value={allocations[bill.folio] || ""} onChange={event => { setAllocations(current => ({ ...current, [bill.folio]: event.target.value })); setCashConfirmed(false) }} disabled={disabled} /></label>)}
          <label className="text-sm">{t("Cashier PIN when required by existing policy")}<input className={field} type="password" autoComplete="off" value={pin} onChange={event => setPin(event.target.value)} disabled={disabled} /></label>
          <label className="text-sm"><input type="checkbox" checked={cashConfirmed} onChange={event => setCashConfirmed(event.target.checked)} disabled={disabled} /> {t("I verified this money was received outside PMS and the allocations match. This does not initiate or approve a transfer.")}</label>
          <Button type="submit" disabled={disabled || !allocationValid || !cashConfirmed || !mode || !receiptReference.trim() || !receivedOn}>{t("Record receipt and allocate")}</Button>
        </form>}
        {!!position.receipts.length && <div className="mt-5"><h4 className="font-medium">{t("Existing payment documents")}</h4>{position.receipts.map(receipt => <div key={receipt.payment} className="mt-2 rounded-lg bg-zinc-50 p-3 text-sm"><div className="flex flex-wrap justify-between gap-2"><span>{receipt.payment} · {receipt.received_on} · {receipt.reference} · {money(receipt.amount)} {position.currency}{receipt.reversed ? ` · ${t("Reversed in existing books")}` : ""}</span><a className="underline" href={receipt.existing_document_url} target="_blank" rel="noreferrer">{t("View existing payment document")}</a></div><p className="mt-1 text-zinc-600">{receipt.allocations.map(row => `${row.folio}: ${money(row.amount)}`).join(" · ")}</p></div>)}</div>}
      </>}
    </>}
  </section>
}
