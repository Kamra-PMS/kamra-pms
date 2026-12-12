/*  Bill to a company: the bill goes on a company's account (Receivables)
    and the company is invoiced. A supervisor approves (their own session,
    or their user and PIN typed here). Credit control runs on the server;
    when it blocks, Finance or a Hotel Admin can override with a reason. */

import { useEffect, useState } from "react"
import { Building2 } from "lucide-react"
import { call } from "../../lib/api"
import { serverError } from "../../lib/resource"
import { useT, t as translate } from "../../lib/i18n"
import { Button } from "../../components/ui/button"

export interface CompanyBillArgs {
  account: string
  supervisor: string | null
  supervisor_pin: string | null
  credit_override_reason: string | null
}

interface Company { account: string; company_name: string; account_number: string | null }
interface Approver { user: string; full_name: string }

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

export default function CompanyBill({ property, outlet, canApprove, busy, onBill }: {
  property: string
  outlet: string
  canApprove: boolean
  busy: boolean
  /** throws the server's refusal, shown here */
  onBill: (a: CompanyBillArgs) => Promise<void>
}) {
  const { t } = useT()
  const [companies, setCompanies] = useState<Company[] | null>(null)
  const [approvers, setApprovers] = useState<Approver[] | null>(null)
  const [account, setAccount] = useState("")
  const [sup, setSup] = useState("")
  const [pin, setPin] = useState("")
  const [override, setOverride] = useState("")
  const [blocked, setBlocked] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [working, setWorking] = useState(false)

  useEffect(() => {
    call<Company[]>("kamra.pos.company_accounts", { property })
      .then((c) => { setCompanies(c); if (c.length === 1) setAccount(c[0].account) })
      .catch(() => setCompanies([]))
    if (!canApprove) {
      call<Approver[]>("kamra.pos.void_approvers", { outlet })
        .then((a) => { setApprovers(a); if (a.length === 1) setSup(a[0].user) })
        .catch(() => setApprovers([]))
    }
  }, [property, outlet, canApprove])

  const ready = account && (canApprove || (sup && pin.trim())) && (!blocked || override.trim())
  const submit = async () => {
    if (!ready || busy || working) return
    setWorking(true); setErr(null)
    try {
      await onBill({
        account,
        supervisor: canApprove ? null : sup,
        supervisor_pin: canApprove ? null : pin.trim(),
        credit_override_reason: override.trim() || null,
      })
    } catch (e) {
      const msg = serverError(e)
      if (msg.includes("CREDIT_BLOCKED")) setBlocked(true)
      setErr(msg.replace(/^CREDIT_BLOCKED:\s*/, ""))
    } finally {
      setWorking(false)
    }
  }

  return (
    <div className="space-y-1.5 rounded-xl border border-zinc-200 bg-white p-2.5">
      <div className="flex items-center gap-1.5 text-xs font-semibold text-zinc-700">
        <Building2 className="size-3.5" />
        {t("Bill to a company")}
      </div>
      {companies !== null && companies.length === 0 ? (
        <p className="text-xs text-zinc-500">
          {t("No company account is open for billing. Finance opens one in Receivables.")}
        </p>
      ) : (
        <>
          <select className={inputCls} value={account} onChange={(e) => setAccount(e.target.value)}
            aria-label={t("Company")}>
            <option value="">{companies === null ? t("Loading…") : t("Pick the company…")}</option>
            {(companies || []).map((c) => (
              <option key={c.account} value={c.account}>
                {c.company_name}{c.account_number ? ` · ${c.account_number}` : ""}
              </option>
            ))}
          </select>
          {!canApprove && (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_7rem]">
              <select className={inputCls} value={sup} onChange={(e) => setSup(e.target.value)}
                aria-label={t("Supervisor")}>
                <option value="">{approvers === null ? t("Loading…") : t("Supervisor…")}</option>
                {(approvers || []).map((a) => <option key={a.user} value={a.user}>{a.full_name}</option>)}
              </select>
              <input className={inputCls} type="password" inputMode="numeric" autoComplete="off"
                value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 8))}
                placeholder={t("Their PIN")} aria-label={t("Supervisor PIN")} />
            </div>
          )}
          {blocked && (
            <input className={inputCls} value={override} maxLength={140}
              placeholder={t("Override credit control - say why (it is logged)")}
              onChange={(e) => setOverride(e.target.value)} />
          )}
          {err && <p className="text-xs text-rose-700">{translate(err)}</p>}
          <Button variant="outline" className="h-11 w-full" disabled={busy || working || !ready}
            onClick={() => void submit()}>
            <Building2 className="size-4" />
            {t("Bill to company")}
          </Button>
          <p className="text-[11px] text-zinc-500">
            {t("A supervisor approves. The company is invoiced and pays later.")}
          </p>
        </>
      )}
    </div>
  )
}
