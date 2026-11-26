/** A mutation keeps its original key and payload through an uncertain network retry. */
export function retriableSubmission<T>(key: string) {
  let sent: string | undefined
  let inFlight: Promise<T> | undefined
  let completed: Promise<T> | undefined
  return {
    key,
    run(payload: Record<string, unknown>, send: (key: string) => Promise<T>): Promise<T> {
      const fingerprint = JSON.stringify(payload)
      if (sent !== undefined && sent !== fingerprint)
        return Promise.reject(new Error("Retry the original submission before changing its details."))
      if (completed) return completed
      if (inFlight) return inFlight
      sent = fingerprint
      inFlight = Promise.resolve().then(() => send(key)).then((result) => {
        completed = Promise.resolve(result)
        return result
      }).finally(() => { inFlight = undefined })
      return inFlight
    },
  }
}

export function validPayoutAmount(value: string, maximum?: number, currency = "THB"): boolean {
  if (!/^\d+(\.\d{1,2})?$/.test(value)) return false
  const amount = Number(value)
  return Number.isFinite(amount) && amount > 0 && amount <= 999999999999.99
    && (currency !== "JPY" || Number.isInteger(amount)) && (maximum === undefined || amount <= maximum)
}

export function mayActOnPayout(status: string, action: "approve" | "pay" | "cancel", permitted: boolean): boolean {
  if (!permitted) return false
  if (action === "approve") return status === "Awaiting Approval"
  if (action === "pay") return status === "Approved" || status === "Part Paid"
  return status === "Awaiting Approval" || status === "Approved"
}

export type ManualPayout = {
  name: string; recipient_type: string; recipient_name: string; description: string
  expense_category: string; total: number; paid: number; outstanding: number; currency: string
  status: string; source_reference: string; source_doctype?: string; source_name?: string
  reference_only: number; entered_by: string; approved_by?: string; approved_on?: string; creation: string
  can_approve?: boolean; can_pay?: boolean; can_cancel?: boolean
  payments?: { name: string; payment_date: string; amount: number; mode: string; reference: string; paid_by: string; recorded_on: string; has_evidence: boolean }[]
  audit?: { event: string; actor: string; on: string; amount?: number }[]
}

export const payoutMethod = (method: string) => `kamra.manual_payout.${method}`
