/** Synthetic action contracts for real payout components; no browser, HTTP or money movement. */
import assert from "node:assert/strict"
import fs from "node:fs"
import { createRequire } from "node:module"
import ts from "typescript"
const require = createRequire(import.meta.url)
const Button = () => null
let actor, states, cursor, calls
const translate = (value, params = {}) => value.replace(/\{([^}]+)\}/g, (_, key) => String(params[key] ?? key))
const api = { getCurrentProperty: () => "SYNTHETIC-HOTEL", newIdempotencyKey: () => "SYNTHETIC-KEY", call: async (method, params) => {
  calls.push({ method, params })
  if (method.endsWith("vendor_bills")) return { bills: [] }
  if (method.endsWith("vendors")) return { vendors: [], categories: [] }
  if (method.endsWith("payables_aging")) return { totals: {} }
  return {}
} }
const react = { useCallback: (fn) => fn, useEffect: () => {}, useMemo: (fn) => fn(), useRef: (value) => ({ current: value }),
  useState: (initial) => { const index = cursor++; return [Object.hasOwn(states, index) ? states[index] : typeof initial === "function" ? initial() : initial, () => {}] } }
const auth = { useAuth: () => ({ roles: actor.roles, allowed: (doctype, permission) => actor.can?.[doctype]?.includes(permission) === true }) }
function load(file, extra = "") {
  const source = fs.readFileSync(new URL(file, import.meta.url), "utf8") + extra
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText
  const exports = {}
  const modules = { react, "react/jsx-runtime": require("react/jsx-runtime"), "lucide-react": { Plus: () => null, RefreshCw: () => null },
    "../lib/api": api, "../lib/auth": auth, "../lib/i18n": { t: translate, useUILanguage: () => {} },
    "../lib/resource": { serverError: String }, "../lib/money": { fmtMoney: String, taxLabel: () => "Tax", taxRates: () => [], useLocale: () => {} },
    "../components/ui/button": { Button }, "../components/ui/card": { Card: () => null, CardContent: () => null, CardHeader: () => null },
    "../components/ui/sheet": { Sheet: () => null }, "./ManualPayouts": { default: () => null }, "../lib/manualPayout": helpers }
  new Function("require", "exports", code)((name) => { assert.ok(Object.hasOwn(modules, name), `Unexpected dependency ${name}`); return modules[name] }, exports)
  return exports
}
function flatten(node) {
  if (Array.isArray(node)) return node.flatMap(flatten)
  if (!node || typeof node !== "object") return []
  return [node, ...flatten(node.props?.children)]
}
function label(node) { return Array.isArray(node) ? node.map(label).join("") : typeof node === "string" || typeof node === "number" ? String(node) : node?.props ? label(node.props.children) : "" }
function buttons(tree, text) { return flatten(tree).filter((node) => node.type === Button && label(node) === text) }
function render(component, identity, values, props = {}) { actor = identity; states = values; cursor = 0; calls = []; return component(props) }
const helperSource = fs.readFileSync(new URL("../src/lib/manualPayout.ts", import.meta.url), "utf8")
const helperCode = ts.transpileModule(helperSource, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
const helpers = {}; new Function("exports", helperCode)(helpers)
const { default: Payables } = load("../src/screens/Payables.tsx")
const { __RequestDetail: Detail } = load("../src/screens/ManualPayouts.tsx", "\nexport { RequestDetail as __RequestDetail }\n")
const finance = { roles: ["Finance"], can: { "Vendor Bill": ["view_payables", "approve_bills"] } }
const bill = { name: "VB-SYNTHETIC-SUPPLIER", vendor_name: "Synthetic supplier", expense_category: "Other", bill_date: "2026-01-01", due_date: "2026-01-02", status: "Awaiting Approval", total: 100, outstanding: 100, paid: 0 }
const supplierStates = (status = bill.status) => ["bills", "open", [{ ...bill, status }], [], [], null, null, null, null]
let tree = render(Payables, finance, supplierStates())
assert.equal(buttons(tree, "Approve").length, 1, "Finance with approve_bills sees the normal supplier approval action")
buttons(tree, "Approve")[0].props.onClick(); await new Promise(setImmediate)
assert.deepEqual(calls[0], { method: "kamra.payables.approve_vendor_bill", params: { bill: bill.name } }, "Supplier approval keeps the normal governed API")
for (const identity of [{ roles: ["Finance"], can: { "Vendor Bill": ["view_payables"] } }, { roles: ["Front Desk"], can: { "Housekeeping Task": ["approve_work_orders"] } }]) {
  tree = render(Payables, identity, supplierStates()); assert.equal(buttons(tree, "Approve").length, 0); assert.equal(calls.length, 0)
}
for (const status of ["Approved", "Part Paid", "Paid", "Cancelled"]) assert.equal(buttons(render(Payables, finance, supplierStates(status)), "Approve").length, 0, `No approval action for ${status}`)
const request = { ...bill, recipient_name: "Synthetic technician", recipient_type: "Technician", currency: "THB", description: "Synthetic repair", source_reference: "SYNTH-WORK-1", entered_by: "other@example.invalid", can_approve: true, payments: [], audit: [] }
const props = { bill: bill.name, property: "SYNTHETIC-HOTEL", onClose: () => {}, onDone: () => {} }
const detailStates = (overrides = {}) => [{ ...request, ...overrides }, "", false, false, null, null]
for (const [identity, values] of [[{ roles: ["Front Desk"], can: { "Housekeeping Task": ["approve_work_orders"], "Vendor Bill": ["view_payables"] } }, detailStates()], [finance, detailStates({ can_approve: false })]]) {
  tree = render(Detail, identity, values, props); assert.equal(buttons(tree, "Approve payout").length, 0); assert.equal(calls.length, 0)
}
tree = render(Detail, finance, detailStates(), props); assert.equal(buttons(tree, "Approve payout").length, 1)
buttons(tree, "Approve payout")[0].props.onClick(); await new Promise(setImmediate)
assert.deepEqual(calls[0], { method: "kamra.manual_payout.approve", params: { bill: bill.name } })
assert.equal(buttons(render(Detail, finance, detailStates({ status: "Approved" }), props), "Approve payout").length, 0)
for (const value of ["0", "-1", "NaN", "1.001", "1e3"]) assert.equal(helpers.validPayoutAmount(value), false)
assert.equal(helpers.validPayoutAmount("1.25", 10, "JPY"), false); assert.equal(helpers.validPayoutAmount("11", 10), false); assert.equal(helpers.validPayoutAmount("10.00", 10), true)
const submission = helpers.retriableSubmission("SYNTHETIC-RETRY"); let sends = 0, resolve
const send = () => { sends++; return new Promise((done) => { resolve = done }) }
const one = submission.run({ amount: "10" }, send), two = submission.run({ amount: "10" }, send)
assert.equal(one, two); await Promise.resolve(); assert.equal(sends, 1)
resolve({ ok: true }); await one; assert.deepEqual(await submission.run({ amount: "10" }, send), { ok: true }); assert.equal(sends, 1)
await assert.rejects(submission.run({ amount: "11" }, send), /original submission/)
console.log("manual-payout-contract-check: actual supplier/manual action capability gates, governed API invocation, operation-only denial, state guards and retry identity passed (synthetic React fixtures; no browser/layout claim)")
