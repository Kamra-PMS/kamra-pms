import { call } from "./api"

export const COUNTER_BILL_ROLES = ["Front Desk", "Finance", "Hotel Admin", "System Manager", "Administrator"]
export interface CounterIncomeCategory {
  name: string
  description: string
  charge_type: string
  revenue_group: string
  default_tax_rate: string
  gl_code?: string
}
export interface CounterIncomeCategories {
  currency: string
  tax_rates: string[]
  rows: CounterIncomeCategory[]
}
export interface CounterIncomeDraft {
  description: string
  amount: string
  income_category: string
  bill_to_name: string
  tax_rate: string
}
export interface CounterBill {
  folio: string
  folio_type: "Counter"
  property: string
  currency: string
  business_date: string
  description: string
  income_category: string
  category_label: string
  charge_type: string
  amount: string
  tax_rate: string
  tax_amount: string
  grand_total: string
  balance: string
  status: "Open"
  receipt_recorded: false
  idempotent_replay?: 1
}

export const emptyCounterIncome = (): CounterIncomeDraft => ({ description: "", amount: "", income_category: "", bill_to_name: "", tax_rate: "" })

/** The server remains authoritative for category, tax, scope and money.
 * Preserve decimal input text: no Number conversion can round a charge.
 */
export function counterIncomeIssue(draft: CounterIncomeDraft): string | null {
  if (!draft.description.trim() || draft.description.length > 140 || /[\x00-\x1f\x7f]/.test(draft.description)) return "Enter an income description of at most 140 characters without control characters."
  if (!/^(?:0|[1-9]\d{0,8})(?:\.\d{1,2})?$/.test(draft.amount) || /^0(?:\.0{1,2})?$/.test(draft.amount)) return "Enter a positive amount before tax with at most two decimal places."
  if (!draft.income_category) return "Choose an existing income category."
  if (draft.bill_to_name.length > 140 || /[\x00-\x1f\x7f]/.test(draft.bill_to_name)) return "Use a buyer name of at most 140 characters without control characters."
  if (draft.tax_rate && !/^(?:0|[1-9]\d{0,2})(?:\.\d{1,2})?$/.test(draft.tax_rate)) return "Choose a tax rate offered for this property."
  return null
}
export function counterIncomeParams(property: string, draft: CounterIncomeDraft) {
  return {
    property,
    description: draft.description.trim(),
    amount: draft.amount,
    income_category: draft.income_category,
    ...(draft.bill_to_name.trim() ? { bill_to_name: draft.bill_to_name.trim() } : {}),
    ...(draft.tax_rate ? { tax_rate: draft.tax_rate } : {}),
  }
}
export const counterIncomeKey = (property: string, draft: CounterIncomeDraft) => JSON.stringify(counterIncomeParams(property, draft))
export const counterIncomeCategories = (property: string) => call<CounterIncomeCategories>("kamra.counter_income.counter_income_categories", { property })
export const createCounterBill = (property: string, draft: CounterIncomeDraft, idempotencyKey: string) => call<CounterBill>("kamra.counter_income.create_counter_bill", { ...counterIncomeParams(property, draft), idempotency_key: idempotencyKey })
