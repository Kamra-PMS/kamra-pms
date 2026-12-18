import { cardArgs } from "./cardNetwork"
import { isCash } from "./splitPayment"

export type GroupPayment = {
  amount: string
  mode: string
  reference?: string
  network?: string
  last4?: string
}

// An identifier belongs to one payment method, even if staff switch back.
export function changeGroupMode<T extends GroupPayment>(payment: T, mode: string) {
  return { ...payment, mode, reference: "", network: undefined, last4: undefined }
}

export function groupPaymentDetails(payment: GroupPayment) {
  const { mode, reference, network, last4 } = payment
  const ref = reference?.trim()
  return {
    ...cardArgs(mode, network, last4),
    ...(!isCash(mode) && ref ? { reference: ref } : {}),
  }
}
