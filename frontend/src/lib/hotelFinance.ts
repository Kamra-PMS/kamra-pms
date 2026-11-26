import { call, newIdempotencyKey, postRaw, serverError } from "./api"

export type CollectionMode = "Agoda Collect" | "Property Collect"
export type CommissionMode = "Deducted" | "Separate" | "None"
export type AllocationKind = "Payout" | "Refund" | "Adjustment" | "Offset"
export type StatementKind = "Agoda" | "Bank"

// Amounts stay decimal strings from input to server and from server to export.
// JavaScript floating-point arithmetic never determines a posting or capacity.
export interface Claim {
  name: string; property: string; reservation: string; folio: string; channel: string
  currency: string; collection_mode: CollectionMode; commission_mode: CommissionMode
  gross_amount: string; commission_amount: string; expected_amount: string
  source_ref: string; evidence: string; vendor_bill?: string; business_date: string
  status: string; ledger_refs?: string | string[]; charge_refs?: string | string[]
  posted_by?: string; posted_at?: string; allocated_amount?: string; outstanding?: string; outstanding_amount?: string; bank_allocated_amount?: string; noncash_adjustment_amount?: string
}
export interface ClaimPreview {
  folio: string; source_ref?: string; gross_amount?: string; currency?: string
  collection_mode?: CollectionMode; suggested_collection_mode?: CollectionMode
  eligible?: boolean; eligibility?: string; reason?: string; existing_claim?: string
  reservation?: string
}
export interface StatementImport {
  name: string; kind: StatementKind; template: string; status: string; row_count: number
  review_note?: string; reviewed_by?: string; reviewed_at?: string
  file?: string; source_hash?: string; imported_by?: string; imported_at?: string
}
export interface StatementRow {
  name: string; statement_import: string; kind: StatementKind; row_id: string
  batch_ref?: string; bank_ref?: string; booking_ref?: string; posting_date: string
  currency: string; entry_kind: string; signed_amount: string; allocated_amount: string
  remaining_amount: string; status: string; review_status?: string; source_ref: string
  batch?: boolean; claim_count?: number; allocation_count?: number
}
export interface Allocation {
  name: string; claim: string; status?: "Posted"; currency?: string; bank_row?: string; statement_rows: string | { row: string; amount: string }[]
  amount: string; kind: AllocationKind; ledger_effect?: string; cash_amount?: string
  business_date: string; note: string; ledger_ref?: string; posted_by?: string; posted_at?: string
}
export interface Statements {
  imports: StatementImport[]; rows: StatementRow[]; allocations: Allocation[]
}
export interface CloseReport {
  property: string; business_date: string; currency: string; version: number
  generated_at: string; generated_by: string; source_digest: string
  totals: Record<string, string | number>
  counter?: {
    basis: string
    charges: { name: string; folio: string; posting_date: string; business_date: string; description: string; category_name: string; transaction_code: string; gl_code: string; amount: string; tax_amount: string; total: string; ledger_refs: string[] }[]
    payments: { name: string; folio: string; business_date: string; mode: string; kind: string; amount: string; reference: string; source_doctype: string }[]
    folios: { name: string; business_date: string; description: string; category_name: string; transaction_code: string; gl_code: string; grand_total: string; paid_amount: string; balance: string; payment_status: string; charge_refs: string[]; payment_refs: string[] }[]
  }
  sales?: { basis: string; amounts: Record<string, string> }
  scope?: { day?: string; asof?: string; cash?: string }
  claims: Claim[]
  statement_rows: StatementRow[]
  allocations: Allocation[]
  journal: { name: string; business_date: string; folio: string; ledger: string; debit: string; credit: string; source_doctype?: string; source_name?: string }[]
  cashier: { net: string; by_mode: { mode: string; receipts: string; refunds: string; net: string; count: number }[]; source_refs: string[]; excluded_noncash?: unknown[]; legacy_gate?: string; basis?: string }
  checks: { key: string; ok: boolean; detail: string }[]
}
export interface ClaimInput {
  folio: string; collection_mode: CollectionMode; gross_amount: string
  commission_amount: string; commission_mode: CommissionMode; source_ref: string
  evidence: string; vendor?: string
}
export interface AllocationInput {
  claim: string; bank_row?: string; statement_rows: { row: string; amount: string }[]
  amount: string; kind: AllocationKind; note: string
}
export const MUTATION_ROLES = ["Finance", "Hotel Admin", "System Manager", "Administrator"]
export const READ_ROLES = MUTATION_ROLES
export const templateFor = (kind: StatementKind) => kind === "Agoda" ? "travigo-agoda-v1" : "travigo-bank-v1"
export function statementRowMatches(row: StatementRow, filter: string): boolean {
  if (filter === "all") return true
  if (filter === "Batch") return row.kind === "Bank" && row.batch === true
  return row.status === filter || row.entry_kind === filter
}
export const listClaims = (property: string) => call<{ rows: Claim[] }>("kamra.ota_finance.list_claims", { property })
export const previewClaim = (property: string, folio: string) => call<ClaimPreview>("kamra.ota_finance.preview_claim", { property, folio })
export const createClaim = (property: string, input: ClaimInput, key: string) => call<Claim>("kamra.ota_finance.create_claim", { property, ...input, idempotency_key: key })
export const listStatements = (property: string) => call<Statements>("kamra.ota_finance_reconciliation.list_statements", { property })
export const importStatement = (property: string, kind: StatementKind, file: string, key: string) => call<{ name: string; status: string; row_count: number; duplicate: boolean }>("kamra.ota_finance_reconciliation.import_statement", { property, kind, file, template: templateFor(kind), idempotency_key: key })
export const reviewImport = (property: string, statementImport: string, approve: boolean, note: string) => call("kamra.ota_finance_reconciliation.review_import", { property, statement_import: statementImport, approve: approve ? 1 : 0, note })
export const allocate = (property: string, input: AllocationInput, key: string) => call<Allocation>("kamra.ota_finance_reconciliation.allocate", { property, ...input, statement_rows: JSON.stringify(input.statement_rows), idempotency_key: key })
export const dailyClose = (property: string, businessDate: string) => call<CloseReport>("kamra.hotel_finance_reports.daily_close", { property, business_date: businessDate || undefined })
export const exportClose = (property: string, businessDate: string, format: "csv" | "json") => call<{ filename: string; mime_type: string; content: string; source_digest: string }>("kamra.hotel_finance_reports.export_close", { property, business_date: businessDate || undefined, format })

class FinanceInputError extends Error {}

export async function uploadStatement(property: string, file: File): Promise<string> {
  if (file.size > 1024 * 1024) throw new FinanceInputError("Choose a CSV file no larger than 1 MB.")
  if (!/\.csv$/i.test(file.name)) throw new FinanceInputError("Choose a UTF-8 CSV file using the manual template.")
  const form = new FormData()
  form.append("property", property)
  form.append("file", file, file.name)
  const result = await postRaw("/api/method/kamra.ota_finance_reconciliation.upload_statement", form)
  if (!result.ok) throw Object.assign(new Error(), { status: result.status, body: await result.text() })
  const data = await result.json() as { message?: { file?: string } }
  if (!data.message?.file) throw new FinanceInputError("The private upload did not return a file reference.")
  return data.message.file
}

export function financeError(error: unknown): string {
  // Local validation errors have deliberate public messages; server errors use
  // the existing sanitizer, so raw tracebacks never appear in the workflow.
  return error instanceof FinanceInputError ? error.message : serverError(error)
}
export function downloadContent(filename: string, type: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const anchor = document.createElement("a")
  anchor.href = url
  anchor.download = filename.replace(/[\\/\x00-\x1f]/g, "_")
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
export function actionKeys() {
  const keys = new Map<string, string>()
  return {
    for: (payload: unknown) => {
      const body = JSON.stringify(payload)
      if (!keys.has(body)) keys.set(body, newIdempotencyKey())
      return keys.get(body)!
    },
    done: (payload: unknown) => keys.delete(JSON.stringify(payload)),
  }
}
