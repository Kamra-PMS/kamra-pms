/*  One function, end to end.

    The sheet a banquet manager lives in: who and when, what they're
    buying, what it costs after the haggling, what's still open, what's
    been paid, and the paper that comes out the other end.

    Every line carries a chargeable flag. Turn it off and the item stays
    on the event order and the pack list - somebody still has to carry the
    podium - but it drops off the quote and out of the tax. */

import { useCallback, useEffect, useMemo, useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import {
  ArrowLeft,
  BadgeIndianRupee,
  CalendarClock,
  CheckSquare,
  Copy,
  FileSignature,
  FileText,
  Gift,
  Handshake,
  Mail,
  Package,
  Plus,
  Printer,
  Receipt,
  ShieldCheck,
  Trash2,
  Users,
} from "lucide-react"

import {
  banquet,
  type BanquetCatalogue,
  type FunctionItem,
  type FunctionSheet,
  type FunctionStatus,
  type LinkableGroup,
  type OpenItem,
  type PaymentTerm,
  type ReceiptDocument,
} from "../lib/api"
import { listResource, serverError, type Row } from "../lib/resource"
import { useAuth } from "../lib/auth"
import { Button } from "../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card"
import { Sheet } from "../components/ui/sheet"
import { chargesTax, sellsAlcohol, taxLabel } from "../lib/money"
import {
  daysAway,
  Empty,
  ErrorNote,
  EVENT_TYPES,
  Field,
  inputCls,
  inr,
  ITEM_TYPES,
  NEXT,
  payModes,
  Select,
  SESSIONS,
  SETUP_STYLES,
  SOURCES,
  PackagePrice,
  StatusPill,
  today,
  UOMS,
} from "./banquet/shared"
import { Steps, stepsFor, type StepId } from "./banquet/Steps"
import Economics from "./banquet/Economics"
import MenuComposer from "./banquet/MenuComposer"
import { t as translate, tn, useUILanguage } from "../lib/i18n"

export default function BanquetFunction() {
  useUILanguage()
  const { name = "" } = useParams()
  const navigate = useNavigate()
  const [fn, setFn] = useState<FunctionSheet | null>(null)
  const [cat, setCat] = useState<BanquetCatalogue | null>(null)
  const [step, setStep] = useState<StepId>("enquiry")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    banquet
      .sheet(name)
      .then(setFn)
      .catch((e) => setError(serverError(e)))
  }, [name])
  useEffect(load, [load])
  const loadCat = useCallback(() => {
    banquet.catalogue().then(setCat).catch(() => {})
  }, [])
  useEffect(loadCat, [loadCat])

  const act = useCallback(
    async (
      work: () => Promise<unknown>,
      // When the storekeeper is looking at a sheet, the failure belongs
      // there. Otherwise it stays on this page.
      reportError?: (message: string | null) => void,
    ) => {
      setBusy(true)
      setError(null)
      reportError?.(null)
      try {
        await work()
        load()
      } catch (e) {
        const message = serverError(e)
        if (reportError) reportError(message)
        else setError(message)
      } finally {
        setBusy(false)
      }
    },
    [load],
  )

  if (!fn) return <Empty>{translate(error) ?? translate("Loading…")}</Empty>

  const away = daysAway(fn.event_date)
  const steps = stepsFor(fn)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <nav aria-label={translate("Breadcrumb")} className="mb-1">
            <ol className="flex items-center gap-1.5 text-xs text-zinc-400">
              <li>
                <button
                  onClick={() => navigate("/banquet")}
                  className="inline-flex items-center gap-1 hover:text-zinc-700"
                >
                  <ArrowLeft className="size-3.5" />{translate("Banquets")}</button>
              </li>
              <li aria-hidden>/</li>
              <li className="font-mono">{fn.name}</li>
              <li aria-hidden>/</li>
              <li className="text-zinc-600">
                {translate(steps.find((x) => x.id === step)?.label)}
              </li>
            </ol>
          </nav>
          <h1 className="flex flex-wrap items-center gap-2 text-lg font-semibold">
            {fn.customer_name}
            <StatusPill status={fn.status} />
            <span className="font-mono text-xs font-normal text-zinc-400">
              {fn.name}
            </span>
          </h1>
          <p className="mt-0.5 text-sm text-zinc-500">
            {translate(fn.event_type)}
            {fn.event_name ? ` · ${fn.event_name}` : ""} · {fn.venue} ·{" "}
            {fn.event_date}
            {fn.end_date && fn.end_date !== fn.event_date
              ? ` → ${fn.end_date}`
              : ""}
            {fn.start_time
              ? ` · ${fn.start_time.slice(0, 5)}-${(fn.end_time ?? "").slice(0, 5)}`
              : ""}
            {away >= 0 && fn.status !== "Completed" && (
              <span className="text-zinc-400">
                {" "}{translate("· in ")}{away}{translate(" day")}{away === 1 ? "" : translate("s")}
              </span>
            )}
          </p>
        </div>
        <StatusActions
          fn={fn}
          busy={busy}
          act={act}
          onCloseOut={() => setStep("close")}
        />
      </div>

      <ErrorNote error={error} />

      {fn.next_actions.length > 0 && (
        <ul className="space-y-1 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
          {fn.next_actions.map((a, i) => (
            <li
              key={i}
              className={
                "text-sm " +
                (a.urgency === "high" ? "text-amber-900" : "text-amber-700")
              }
            >
              {translate(a.message)}
            </li>
          ))}
        </ul>
      )}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Money label={translate("Quote")} value={fn.grand_total} sub={translate(`v${fn.quote_version || 0}`)} />
        <Money
          label={translate("Received")}
          value={fn.advance_received}
          sub={tn(fn.receipts.length, "{n} receipt", "{n} receipts")}
        />
        <Money
          label={translate("Balance")}
          value={fn.balance_due}
          tone={fn.balance_due > 0 ? "text-rose-700" : "text-emerald-700"}
        />
        {/* Claiming 100% because nothing has been costed is the most
            flattering possible lie - say "not costed yet" instead. */}
        <Money
          label={translate("Margin")}
          value={fn.total_cost ? fn.gross_margin : null}
          sub={
            (fn.total_cost
              ? translate("{v0}% after {v1} cost", { v0: String(fn.margin_percent), v1: String(inr(fn.net_cost)) })
              : translate("nothing costed yet - see Cost & margin"))
          }
          tone={
            !fn.total_cost
              ? "text-zinc-300"
              : fn.margin_percent >= 35
                ? "text-emerald-700"
                : "text-amber-700"
          }
        />
      </div>

      <Steps steps={steps} current={step} onPick={setStep} />

      {step === "enquiry" && <DetailTab fn={fn} busy={busy} act={act} />}
      {step === "quote" && (
        <ItemsTab fn={fn} cat={cat} busy={busy} act={act} onCatalogue={loadCat} />
      )}
      {step === "margin" && <Economics fn={fn} busy={busy} act={act} />}
      {step === "money" && <MoneyTab fn={fn} busy={busy} act={act} />}
      {step === "documents" && <PaperTab fn={fn} busy={busy} act={act} />}
      {step === "close" && (
        <CloseOutCard fn={fn} busy={busy} act={act} onCount={() => setStep("margin")} />
      )}

      {(fn.status === "Enquiry" || fn.status === "Tentative" || fn.status === "Confirmed") && (
        <TastingCard fn={fn} busy={busy} act={act} />
      )}
      {(fn.status === "Tentative" || fn.status === "Confirmed") && (
        <OpsCard fn={fn} busy={busy} act={act} />
      )}
      {(fn.status === "Confirmed" || fn.status === "Completed") && (
        <ChecklistPanel fn={fn.name} busy={busy} act={act} />
      )}
    </div>
  )
}

type Act = (work: () => Promise<unknown>) => Promise<void>

function Money({
  label,
  value,
  sub,
  tone = "",
}: {
  label: string
  /** null when the number isn't known yet - shown as a dash, never as a
   *  confident zero or a flattering percentage. */
  value: number | null
  sub?: string
  tone?: string
}) {
  useUILanguage()
  return (
    <div className="rounded-xl border border-zinc-200 bg-white px-4 py-3">
      <p className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">
        {translate(label)}
      </p>
      <p className={"mt-1 text-xl font-semibold tabular-nums " + tone}>
        {value === null ? "-" : inr(value)}
      </p>
      {sub && <p className="mt-0.5 text-xs text-zinc-400">{translate(sub)}</p>}
    </div>
  )
}

/* ── moving the function along ────────────────────────────────────────── */

// who may reopen a closed function - mirrors kamra.banquet.REOPEN_ROLES
const REOPEN_ROLES = [
  "Revenue Manager",
  "Finance",
  "Hotel Admin",
  "System Manager",
  "Administrator",
]

function StatusActions({
  fn,
  busy,
  act,
  onCloseOut,
}: {
  fn: FunctionSheet
  busy: boolean
  act: Act
  /** Close out is a step (covers, damage, deposit), not a status jump */
  onCloseOut: () => void
}) {
  useUILanguage()
  const { allowed } = useAuth()
  const canReopen = allowed("Venue Booking", "reopen_function", REOPEN_ROLES)
  const [reopening, setReopening] = useState(false)
  const [reopenWhy, setReopenWhy] = useState("")
  const [ask, setAsk] = useState<FunctionStatus | null>(null)
  const [reason, setReason] = useState("")
  const [guest, setGuest] = useState(false)
  const [outcome, setOutcome] = useState<
    "Confirmed" | "Changes Requested" | "Declined"
  >("Confirmed")
  const [channel, setChannel] = useState("Phone")
  const [notes, setNotes] = useState("")
  const [alsoConfirm, setAlsoConfirm] = useState(true)
  const options = NEXT[fn.status]
  const canRecordGuest =
    fn.status === "Enquiry" || fn.status === "Tentative"

  return (
    <div className="flex flex-wrap items-center gap-2">
      {canRecordGuest && (
        <Button
          variant="outline"
          disabled={busy}
          onClick={() => setGuest(true)}
          title={
            (fn.customer_confirm_outcome
              ? translate("Guest {v0} via {v1} on {v2}", { v0: String(fn.customer_confirm_outcome), v1: String(fn.customer_confirm_channel), v2: String(fn.customer_confirmed_on) })
              : translate("Record how the guest replied"))
          }
        >
          <Handshake className="size-4" />
          {fn.customer_confirm_outcome
            ? translate("Guest: {v0}", { v0: String(fn.customer_confirm_outcome) })
            : translate("Guest response")}
        </Button>
      )}
      {options.map((s) => (
        <Button
          key={s}
          variant={s === "Confirmed" ? "primary" : "outline"}
          disabled={busy}
          onClick={() =>
            s === "Cancelled" || s === "Lost"
              ? setAsk(s)
              : act(() => banquet.setStatus(fn.name, s))
          }
        >
          {s === "Confirmed"
            ? translate("Confirm")
            : s === "Enquiry"
              ? translate("Reopen")
              : translate(s)}
        </Button>
      ))}
      {fn.status === "Confirmed" && (
        <Button variant="outline" disabled={busy} onClick={onCloseOut}>{translate("Close out")}</Button>
      )}
      {fn.status === "Completed" && canReopen && (
        <Button
          variant="outline"
          disabled={busy}
          onClick={() => setReopening(true)}
          title={translate("Back to Confirmed so the sheet can be corrected")}
        >{translate("Reopen")}</Button>
      )}
      {reopening && (
        <Sheet
          title={translate("Reopen this function")}
          description={translate("It goes back to Confirmed so the sheet can be corrected. Receipts, refunds and damages already recorded stay as they are; closing it again only re-counts the covers. The reason goes on the activity log.")}
          onClose={() => setReopening(false)}
          footer={
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setReopening(false)}>{translate("Back")}</Button>
              <Button
                disabled={busy || !reopenWhy.trim()}
                onClick={async () => {
                  await act(() => banquet.reopen(fn.name, reopenWhy))
                  setReopening(false)
                  setReopenWhy("")
                }}
              >{translate("Reopen")}</Button>
            </div>
          }
        >
          <Field label={translate("Why reopen it?")} hint={translate("Required")}>
            <textarea
              rows={3}
              className={inputCls}
              placeholder={translate("Customer disputes the cover count; recounting from the gate list")}
              value={reopenWhy}
              onChange={(e) => setReopenWhy(e.target.value)}
            />
          </Field>
        </Sheet>
      )}
      {ask && (
        <Sheet
          title={(ask === "Lost" ? translate("Mark this lost") : translate("Cancel this function"))}
          description={translate("The reason is what makes the pipeline worth reading later.")}
          onClose={() => setAsk(null)}
          footer={
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setAsk(null)}>{translate("Back")}</Button>
              <Button
                disabled={busy || !reason.trim()}
                onClick={async () => {
                  await act(() => banquet.setStatus(fn.name, ask, reason))
                  setAsk(null)
                  setReason("")
                }}
              >
                {ask === "Lost" ? translate("Mark lost") : translate("Cancel it")}
              </Button>
            </div>
          }
        >
          <Field label={translate("What happened?")}>
            <textarea
              rows={4}
              className={inputCls}
              placeholder={translate("Went to a competitor on price / date moved / event called off…")}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
        </Sheet>
      )}
      {guest && (
        <Sheet
          title={translate("Guest response")}
          description={translate("They confirmed by phone, email, or WhatsApp - record it here. No guest portal.")}
          onClose={() => setGuest(false)}
          footer={
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setGuest(false)}>{translate("Back")}</Button>
              <Button
                disabled={busy}
                onClick={async () => {
                  await act(() =>
                    banquet.recordGuestResponse(fn.name, outcome, {
                      channel,
                      notes: notes.trim() || undefined,
                      confirmStatus:
                        outcome === "Confirmed" && alsoConfirm,
                    }),
                  )
                  setGuest(false)
                  setNotes("")
                }}
              >{translate("Save response")}</Button>
            </div>
          }
        >
          <div className="space-y-3">
            <Field label={translate("Outcome")}>
              <Select
                value={outcome}
                onChange={(v) =>
                  setOutcome(
                    v as "Confirmed" | "Changes Requested" | "Declined",
                  )
                }
                options={["Confirmed", "Changes Requested", "Declined"]}
              />
            </Field>
            <Field label={translate("Heard via")}>
              <Select
                value={channel}
                onChange={setChannel}
                options={["Phone", "Email", "WhatsApp"]}
              />
            </Field>
            <Field label={translate("Notes")}>
              <textarea
                rows={3}
                className={inputCls}
                placeholder={translate("Optional - what they said…")}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </Field>
            {outcome === "Confirmed" &&
              (fn.status === "Enquiry" || fn.status === "Tentative") && (
                <label className="flex items-start gap-2 text-sm text-zinc-600">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={alsoConfirm}
                    onChange={(e) => setAlsoConfirm(e.target.checked)}
                  />
                  <span>{translate("Also move the function to Confirmed (creates department checklists and notifies Finance, HK, F&B, Sales).")}</span>
                </label>
              )}
          </div>
        </Sheet>
      )}
    </div>
  )
}

/* ── the function itself ──────────────────────────────────────────────── */

/** The group booking this function rides with: its bill can then go onto
 *  the group's master folio (Money -> Post to the bill). Same-property
 *  groups only; the server refuses a change once the function is billed. */
function GroupLinkField({
  fn,
  busy,
  act,
}: {
  fn: FunctionSheet
  busy: boolean
  act: Act
}) {
  useUILanguage()
  const [groups, setGroups] = useState<LinkableGroup[] | null>(null)
  const [pick, setPick] = useState(fn.group_booking ?? "")

  useEffect(() => {
    setPick(fn.group_booking ?? "")
  }, [fn.group_booking])
  useEffect(() => {
    let live = true
    banquet
      .linkableGroups(fn.name)
      .then((g) => live && setGroups(g))
      .catch(() => live && setGroups([]))
    return () => {
      live = false
    }
  }, [fn.name, fn.group_booking])

  const locked = !!fn.posted_to_folio || fn.status === "Completed"
  const changed = (pick || null) !== (fn.group_booking || null)

  return (
    <Field
      label={translate("Group booking")}
      hint={
        (fn.group_detail
          ? `${fn.group_detail.check_in_date} → ${fn.group_detail.check_out_date} · ${fn.group_detail.status}`
          : translate("Tie it to the group staying for the event to bill both on one master folio"))
      }
    >
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label={translate("Group booking")}
          className={inputCls + " min-w-0 flex-1"}
          disabled={busy || locked || groups === null}
          value={pick}
          onChange={(e) => setPick(e.target.value)}
        >
          <option value="">
            {groups === null
              ? translate("Loading groups…")
              : groups.length
                ? translate("Not tied to a group")
                : translate("No groups around this date")}
          </option>
          {(groups ?? []).map((g) => (
            <option key={g.name} value={g.name} disabled={g.taken}>
              {g.group_name} · {g.check_in_date} → {g.check_out_date}
              {g.taken ? translate(" (tied to another function)") : ""}
            </option>
          ))}
        </select>
        {changed && (
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => act(() => banquet.linkGroup(fn.name, pick || null))}
          >
            {pick ? translate("Tie to group") : translate("Untie")}
          </Button>
        )}
        {fn.group_detail && !changed && (
          <Link
            className="text-xs font-medium text-brand-700 hover:underline"
            to="/groups"
          >{translate("Open groups")}</Link>
        )}
      </div>
    </Field>
  )
}

function DetailTab({
  fn,
  busy,
  act,
}: {
  fn: FunctionSheet
  busy: boolean
  act: Act
}) {
  useUILanguage()
  const [draft, setDraft] = useState<Record<string, unknown>>({})
  const [rooms, setRooms] = useState<Row[]>([])
  const dirty = Object.keys(draft).length > 0
  const get = <T,>(k: keyof FunctionSheet, fallback: T) =>
    (draft[k as string] ?? fn[k] ?? fallback) as T
  const set = (k: string, v: unknown) => setDraft((d) => ({ ...d, [k]: v }))

  useEffect(() => {
    setDraft({})
  }, [fn])

  useEffect(() => {
    listResource("Room", {
      fields: ["name", "room_number", "room_type"],
      // only the rooms of the hotel the function is in
      filters: [["property", "=", fn.property]],
      orderBy: "room_number asc",
      limit: 1000,
    })
      .then(setRooms)
      .catch(() => {})
  }, [fn.property])

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>
              <span className="inline-flex items-center gap-1.5">
                <CalendarClock className="size-4" />{translate("When & how the room is set")}</span>
            </CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2">
            <Field label={translate("Event name")} className="sm:col-span-2">
              <input
                className={inputCls}
                placeholder={translate("Sharma-Verma reception")}
                value={get("event_name", "")}
                onChange={(e) => set("event_name", e.target.value)}
              />
            </Field>
            <Field label={translate("Event type")}>
              <Select
                value={get("event_type", "Other")}
                onChange={(v) => set("event_type", v)}
                options={EVENT_TYPES}
              />
            </Field>
            <Field label={translate("Setup style")}>
              <Select
                value={get("setup_style", "Round Table")}
                onChange={(v) => set("setup_style", v)}
                options={SETUP_STYLES}
              />
            </Field>
            <Field label={translate("Date")}>
              <input
                type="date"
                className={inputCls}
                value={get("event_date", "")}
                onChange={(e) => set("event_date", e.target.value)}
              />
            </Field>
            <Field label={translate("Ends")} hint={translate("Blank for a single day")}>
              <input
                type="date"
                className={inputCls}
                value={get("end_date", "")}
                onChange={(e) => set("end_date", e.target.value || null)}
              />
            </Field>
            <Field
              label={translate("Session")}
              hint={translate("Halls sell by the session; pick Custom Hours to state your own")}
            >
              <Select
                value={get<string>("session", "Evening")}
                onChange={(v) => set("session", v)}
                options={SESSIONS}
              />
            </Field>
            <Field label={translate("From")}>
              <input
                type="time"
                className={inputCls}
                disabled={get<string>("session", "Evening") !== "Custom Hours"}
                value={String(get("start_time", "")).slice(0, 5)}
                onChange={(e) => set("start_time", e.target.value || null)}
              />
            </Field>
            <Field
              label={translate("To")}
              hint={
                (fn.billable_hours
                  ? translate("{v0} billable hours", { v0: String(fn.billable_hours) })
                  : undefined)
              }
            >
              <input
                type="time"
                className={inputCls}
                value={String(get("end_time", "")).slice(0, 5)}
                onChange={(e) => set("end_time", e.target.value || null)}
              />
            </Field>
            <Field label={translate("Decorator can start")} hint={translate("Setup access")}>
              <input
                type="datetime-local"
                className={inputCls}
                value={String(get("setup_from", "")).replace(" ", "T").slice(0, 16)}
                onChange={(e) => set("setup_from", e.target.value || null)}
              />
            </Field>
            <Field label={translate("Cleared by")}>
              <input
                type="datetime-local"
                className={inputCls}
                value={String(get("teardown_by", "")).replace(" ", "T").slice(0, 16)}
                onChange={(e) => set("teardown_by", e.target.value || null)}
              />
            </Field>
            <Field label={translate("Setup notes")} className="sm:col-span-2">
              <textarea
                rows={2}
                className={inputCls}
                placeholder={translate("Stage 20×12 at the north end, dance floor centre, buffet along the east wall…")}
                value={get("setup_notes", "")}
                onChange={(e) => set("setup_notes", e.target.value)}
              />
            </Field>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>
              <span className="inline-flex items-center gap-1.5">
                <Users className="size-4" />{translate("Pax & the customer")}</span>
            </CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2">
            <Field label={translate("Expected pax")} hint={translate("The working number")}>
              <input
                type="number"
                className={inputCls}
                value={get("attendees", 0)}
                onChange={(e) => set("attendees", Number(e.target.value) || 0)}
              />
            </Field>
            <Field
              label={translate("Guaranteed pax")}
              hint={translate("The minimum they pay for - menus bill on this")}
            >
              <input
                type="number"
                className={inputCls}
                value={get("pax_guaranteed", 0)}
                onChange={(e) =>
                  set("pax_guaranteed", Number(e.target.value) || 0)
                }
              />
            </Field>
            <Field label={translate("Actual pax")} hint={translate("Counted on the day")}>
              <input
                type="number"
                className={inputCls}
                value={get("pax_actual", 0)}
                onChange={(e) => set("pax_actual", Number(e.target.value) || 0)}
              />
            </Field>
            <Field label={translate("Billing on")} hint={translate("{v0} pax", { v0: String(fn.billable_pax) })}>
              <Select
                value={get("rate_basis", "Per Pax")}
                onChange={(v) => set("rate_basis", v)}
                options={["Per Pax", "Per Plate", "Lump Sum", "Per Hour"]}
              />
            </Field>
            <Field label={translate("Contact name")}>
              <input
                className={inputCls}
                value={get("customer_name", "")}
                onChange={(e) => set("customer_name", e.target.value)}
              />
            </Field>
            <Field label={translate("Phone")}>
              <input
                className={inputCls}
                value={get("customer_phone", "")}
                onChange={(e) => set("customer_phone", e.target.value)}
              />
            </Field>
            <Field label={translate("Email")}>
              <input
                className={inputCls}
                value={get("customer_email", "")}
                onChange={(e) => set("customer_email", e.target.value)}
              />
            </Field>
            <Field label={translate("Came from")}>
              <Select
                value={get("source", "Phone")}
                onChange={(v) => set("source", v)}
                options={SOURCES}
              />
            </Field>
            <Field label={translate("Next follow-up")}>
              <input
                type="date"
                className={inputCls}
                value={get("follow_up_date", "")}
                onChange={(e) => set("follow_up_date", e.target.value || null)}
              />
            </Field>
            {fn.status === "Tentative" && (
              <Field
                label={translate("Hold expires")}
                hint={translate("After this the hall is sellable again")}
              >
                <input
                  type="date"
                  className={inputCls}
                  value={get("tentative_until", "")}
                  onChange={(e) =>
                    set("tentative_until", e.target.value || null)
                  }
                />
              </Field>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>{translate("Billing & ")}{taxLabel()}</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2">
            <Field
              label={translate("Invoice name")}
              hint={translate("If the legal name differs from the contact")}
            >
              <input
                className={inputCls}
                value={get("billing_name", "")}
                onChange={(e) => set("billing_name", e.target.value)}
              />
            </Field>
            <Field label={translate("{v0} number", { v0: String(taxLabel()) })}>
              <input
                className={inputCls}
                placeholder="29AABCU9603R1ZM"
                value={get("gstin", "")}
                onChange={(e) => set("gstin", e.target.value.toUpperCase())}
              />
            </Field>
            <Field
              label={translate("Place of supply")}
              hint={translate("Decides CGST+SGST vs IGST")}
            >
              <input
                className={inputCls}
                placeholder="Karnataka"
                value={get("place_of_supply", "")}
                onChange={(e) => set("place_of_supply", e.target.value)}
              />
            </Field>
            <Field label={translate("Billing address")} className="sm:col-span-2">
              <textarea
                rows={2}
                className={inputCls}
                value={get("billing_address", "")}
                onChange={(e) => set("billing_address", e.target.value)}
              />
            </Field>
            <div className="sm:col-span-2">
              <GroupLinkField fn={fn} busy={busy} act={act} />
            </div>
          </CardContent>
        </Card>

        <GreenRoomCard fn={fn} rooms={rooms} busy={busy} act={act} />
        <ContractCard fn={fn} busy={busy} act={act} />

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>{translate("Notes")}</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 lg:grid-cols-3">
            <Field label={translate("What they asked for")} hint={translate("In the customer's words")}>
              <textarea
                rows={4}
                className={inputCls}
                value={get("requirements", "")}
                onChange={(e) => set("requirements", e.target.value)}
              />
            </Field>
            <Field
              label={translate("Event order notes")}
              hint={translate("Prints for the banquet, kitchen and AV teams")}
            >
              <textarea
                rows={4}
                className={inputCls}
                value={get("beo_notes", "")}
                onChange={(e) => set("beo_notes", e.target.value)}
              />
            </Field>
            <Field label={translate("Internal")} hint={translate("Never printed on anything they see")}>
              <textarea
                rows={4}
                className={inputCls}
                value={get("internal_notes", "")}
                onChange={(e) => set("internal_notes", e.target.value)}
              />
            </Field>
          </CardContent>
        </Card>
      </div>

      {dirty && (
        <div className="sticky bottom-4 flex items-center justify-between gap-3 rounded-xl border border-brand-200 bg-brand-50 px-4 py-3">
          <span className="text-sm text-brand-900">
            {Object.keys(draft).length}{translate(" unsaved change")}{Object.keys(draft).length === 1 ? "" : translate("s")}
          </span>
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => setDraft({})}>{translate("Discard")}</Button>
            <Button
              disabled={busy}
              onClick={() => act(() => banquet.update(fn.name, draft))}
            >{translate("Save")}</Button>
          </div>
        </div>
      )}
    </div>
  )
}

/** The signed copy came back - by hand, post or a photo on WhatsApp. The
 *  desk marks it signed (when, who signed) and keeps the scan. No
 *  e-signature service. */
function ContractCard({ fn, busy, act }: { fn: FunctionSheet; busy: boolean; act: Act }) {
  useUILanguage()
  const [on, setOn] = useState(fn.contract_signed_on ?? today())
  const [by, setBy] = useState(fn.contract_signed_by ?? "")
  const [file, setFile] = useState<File | null>(null)
  useEffect(() => {
    setOn(fn.contract_signed_on ?? today())
    setBy(fn.contract_signed_by ?? "")
    setFile(null)
  }, [fn])

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <span className="inline-flex items-center gap-1.5">
            <FileSignature className="size-4" />{translate("Signed contract")}</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {fn.contract_signed_on ? (
          <p className="text-sm text-emerald-700">
            {translate("Signed on {date}", { date: fn.contract_signed_on })}
            {fn.contract_signed_by ? translate(" by {name}", { name: fn.contract_signed_by }) : ""}
            {fn.contract_recorded_by && (
              <span className="text-xs text-zinc-400">
                {" "}{translate("(recorded by {user})", { user: fn.contract_recorded_by })}
              </span>
            )}
          </p>
        ) : (
          <p className="text-xs text-zinc-400">{translate("Print the contract from Documents. When the signed copy comes back, mark it here and attach the scan.")}</p>
        )}
        {fn.contract_file && (
          <a
            href={fn.contract_file}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-sm font-medium text-brand-700 hover:underline"
          >
            <FileText className="size-4" />{translate("Open the signed copy")}</a>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={translate("Signed on")}>
            <input
              type="date"
              className={inputCls}
              max={today()}
              value={on}
              onChange={(e) => setOn(e.target.value)}
            />
          </Field>
          <Field label={translate("Signed by")} hint={translate("Who signed for the customer")}>
            <input className={inputCls} value={by} onChange={(e) => setBy(e.target.value)} />
          </Field>
          <Field label={translate("Scan or photo")} className="sm:col-span-2">
            <input
              type="file"
              accept=".pdf,image/*"
              className="text-sm"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </Field>
        </div>
        <div className="flex justify-end gap-2">
          {fn.contract_signed_on && (
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => act(() => banquet.recordContract(fn.name, { signed: 0 }))}
            >{translate("Not signed")}</Button>
          )}
          <Button
            disabled={busy}
            onClick={() =>
              act(() => banquet.recordContract(fn.name, { signed_on: on, signed_by: by }, file))
            }
          >{fn.contract_signed_on ? translate("Update") : translate("Mark signed")}</Button>
        </div>
      </CardContent>
    </Card>
  )
}

function GreenRoomCard({
  fn,
  rooms,
  busy,
  act,
}: {
  fn: FunctionSheet
  rooms: Row[]
  busy: boolean
  act: Act
}) {
  useUILanguage()
  const [room, setRoom] = useState(fn.green_room ?? "")
  const [comp, setComp] = useState(Boolean(fn.green_room_complimentary))
  const [rate, setRate] = useState("")
  useEffect(() => {
    setRoom(fn.green_room ?? "")
    setComp(Boolean(fn.green_room_complimentary))
  }, [fn])

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <span className="inline-flex items-center gap-1.5">
            <Gift className="size-4" />{translate("Green room")}</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-xs text-zinc-400">{translate("The changing room for the wedding party. Assigning one puts a room block on it, so it genuinely leaves the sellable inventory rather than living on a note.")}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={translate("Room")}>
            <select
              className={inputCls}
              value={room}
              onChange={(e) => setRoom(e.target.value)}
            >
              <option value="">{translate("None held")}</option>
              {rooms.map((r) => (
                <option key={r.name} value={r.name}>
                  {String(r.room_number)} · {String(r.room_type ?? "")}
                </option>
              ))}
            </select>
          </Field>
          <Field label={translate("How it bills")}>
            <select
              className={inputCls}
              value={comp ? "comp" : "charge"}
              onChange={(e) => setComp(e.target.value === "comp")}
            >
              <option value="comp">{translate("Complimentary (house use)")}</option>
              <option value="charge">{translate("Charged as accommodation")}</option>
            </select>
          </Field>
          {!comp && (
            <Field label={translate("Rate")}>
              <input
                type="number"
                className={inputCls}
                value={rate}
                onChange={(e) => setRate(e.target.value)}
              />
            </Field>
          )}
        </div>
        <div className="flex items-center justify-between">
          {fn.green_room_block ? (
            <span className="text-xs text-emerald-700">{translate("Held out of sale (")}{fn.green_room_block})
            </span>
          ) : (
            <span className="text-xs text-zinc-400">{translate("Nothing held")}</span>
          )}
          <Button
            variant="outline"
            disabled={busy}
            onClick={() =>
              act(() =>
                banquet.assignGreenRoom(fn.name, {
                  room: room || null,
                  complimentary: comp ? 1 : 0,
                  rate: Number(rate) || 0,
                }),
              )
            }
          >
            {room ? translate("Hold it") : translate("Release")}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

/* ── the line items ───────────────────────────────────────────────────── */

function ItemsTab({
  fn,
  cat,
  busy,
  act,
  onCatalogue,
}: {
  fn: FunctionSheet
  cat: BanquetCatalogue | null
  busy: boolean
  act: Act
  onCatalogue: () => void
}) {
  useUILanguage()
  const [lines, setLines] = useState<FunctionItem[]>(fn.items)
  const [picker, setPicker] = useState<"menu" | "service" | null>(null)
  const [packages, setPackages] = useState(false)
  const [reuse, setReuse] = useState(false)
  const [composing, setComposing] = useState<string | null>(null)
  const [discount, setDiscount] = useState(String(fn.discount_amount || ""))
  const [serviceCharge, setServiceCharge] = useState(
    String(fn.service_charge_percent || ""),
  )
  useEffect(() => {
    setLines(fn.items)
    setDiscount(String(fn.discount_amount || ""))
    setServiceCharge(String(fn.service_charge_percent || ""))
  }, [fn])

  const edit = (i: number, patch: Partial<FunctionItem>) =>
    setLines((ls) => ls.map((l, x) => (x === i ? { ...l, ...patch } : l)))

  const dirty = useMemo(
    () => JSON.stringify(lines) !== JSON.stringify(fn.items),
    [lines, fn.items],
  )
  const discountDirty = Number(discount || 0) !== Number(fn.discount_amount || 0)
  const serviceDirty =
    Number(serviceCharge || 0) !== Number(fn.service_charge_percent || 0)

  // what the quote would say if the open items all landed
  const openImpact = fn.open_item_impact

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>{translate("What they're buying")}</CardTitle>
          <div className="flex flex-wrap gap-2">
            {(cat?.packages?.length ?? 0) > 0 && (
              <Button variant="outline" onClick={() => setPackages(true)}>
                <Package className="size-4" />{translate("Package")}</Button>
            )}
            <Button variant="outline" onClick={() => setPicker("menu")}>
              <Plus className="size-4" />{translate("Menu")}</Button>
            <Button variant="outline" onClick={() => setPicker("service")}>
              <Plus className="size-4" />{translate("Service")}</Button>
            <Button
              variant="outline"
              onClick={() =>
                setLines((ls) => [
                  ...ls,
                  {
                    name: `new-${ls.length}-${Date.now()}`,
                    item_type: "Other",
                    item_name: "",
                    banquet_menu: null,
                    service_item: null,
                    description: null,
                    qty: 1,
                    uom: "Lot",
                    list_rate: 0,
                    rate: 0,
                    chargeable: 1,
                    is_alcohol: 0,
                    on_pack_list: 0,
                    rates_include_tax: 0,
                    tax_exempt: 0,
                    amount: 0,
                    net_amount: 0,
                    gst_rate: 0,
                    gst_amount: 0,
                    total: 0,
                    notes: null,
                  },
                ])
              }
            >
              <Plus className="size-4" />{translate("Blank line")}</Button>
            <Button variant="outline" onClick={() => setReuse(true)}>
              <Copy className="size-4" />{translate("Save for reuse")}</Button>
          </div>
        </CardHeader>
        <CardContent>
          {lines.length === 0 ? (
            <Empty>{translate("Nothing on the quote yet - add the menu and the extras.")}</Empty>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-zinc-200 text-left text-[11px] uppercase tracking-wider text-zinc-400">
                    <th className="w-36 py-2 pr-2 font-medium">{translate("Type")}</th>
                    <th className="min-w-56 py-2 pr-2 font-medium">{translate("Item")}</th>
                    <th className="w-20 py-2 pr-2 text-right font-medium">{translate("Qty")}</th>
                    <th className="w-24 py-2 pr-2 font-medium">{translate("Per")}</th>
                    <th className="w-24 py-2 pr-2 text-right font-medium">{translate("Rack")}</th>
                    <th className="w-28 py-2 pr-2 text-right font-medium">{translate("Agreed")}</th>
                    <th className="w-16 py-2 pr-2 text-center font-medium">{translate("Charge")}</th>
                    {chargesTax() && (
                    <th className="w-20 py-2 pr-2 text-right font-medium">
                      {taxLabel()} %
                    </th>
                    )}
                    <th className="w-28 py-2 pr-2 text-right font-medium">{translate("Amount")}</th>
                    <th className="w-8 py-2" />
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => (
                    <tr
                      key={l.name}
                      className={
                        "border-b border-zinc-100 " +
                        (l.chargeable ? "" : "bg-zinc-50/60")
                      }
                    >
                      <td className="py-1.5 pr-2">
                        <select
                          className={inputCls + " !py-1"}
                          value={l.item_type}
                          onChange={(e) =>
                            edit(i, { item_type: e.target.value })
                          }
                        >
                          {ITEM_TYPES.filter((it) => it !== "Alcohol" || sellsAlcohol()).map((t) => (
                            <option key={t} value={t}>{translate(t)}</option>
                          ))}
                        </select>
                      </td>
                      <td className="py-1.5 pr-2">
                        <input
                          className={inputCls + " !py-1"}
                          value={l.item_name}
                          placeholder={translate("What is it?")}
                          onChange={(e) =>
                            edit(i, { item_name: e.target.value })
                          }
                        />
                        {l.banquet_menu && (
                          <button
                            className="mt-0.5 block text-[11px] font-medium text-brand-700 hover:underline"
                            onClick={() => setComposing(l.banquet_menu)}
                          >
                            {fn.selections?.some(
                              (x) => x.banquet_menu === l.banquet_menu,
                            )
                              ? translate("menu chosen · edit dishes")
                              : translate("choose the dishes →")}
                          </button>
                        )}
                      </td>
                      <td className="py-1.5 pr-2">
                        <input
                          type="number"
                          className={inputCls + " !py-1 text-right"}
                          value={l.qty}
                          onChange={(e) =>
                            edit(i, { qty: Number(e.target.value) })
                          }
                        />
                      </td>
                      <td className="py-1.5 pr-2">
                        <select
                          className={inputCls + " !py-1"}
                          value={l.uom}
                          onChange={(e) => edit(i, { uom: e.target.value })}
                        >
                          {UOMS.map((u) => (
                            <option key={u} value={u}>{translate(u)}</option>
                          ))}
                        </select>
                      </td>
                      <td className="py-1.5 pr-2 text-right text-xs tabular-nums text-zinc-400">
                        {l.list_rate ? inr(l.list_rate) : "-"}
                      </td>
                      <td className="py-1.5 pr-2">
                        <input
                          type="number"
                          className={inputCls + " !py-1 text-right"}
                          value={l.rate}
                          onChange={(e) =>
                            edit(i, { rate: Number(e.target.value) })
                          }
                        />
                      </td>
                      <td className="py-1.5 pr-2 text-center">
                        <input
                          type="checkbox"
                          className="size-4 accent-brand-600"
                          checked={Boolean(l.chargeable)}
                          title={
                            (l.chargeable
                              ? translate("Billed")
                              : translate("Complimentary - still on the event order and pack list"))
                          }
                          onChange={(e) =>
                            edit(i, { chargeable: e.target.checked ? 1 : 0 })
                          }
                        />
                      </td>
                      {chargesTax() && (
                      <td className="py-1.5 pr-2">
                        {l.chargeable ? (
                          <div>
                          <input
                            type="number"
                            className={inputCls + " !py-1 text-right"}
                            title={
                              (l.tax_exempt
                                ? translate("Zero-rated on purpose")
                                : translate("0 marks the line exempt; blank re-derives the rate for a {v0} line", { v0: String(l.item_type) }))
                            }
                            value={l.tax_exempt ? 0 : l.gst_rate || ""}
                            // 0 is a deliberate exemption, not a blank - without
                            // the flag the server would re-derive the rate for
                            // this kind of item and quietly tax it again
                            onChange={(e) => {
                              const n = Number(e.target.value)
                              edit(i, {
                                gst_rate: n,
                                tax_exempt: e.target.value !== "" && n === 0 ? 1 : 0,
                              })
                            }}
                          />
                          <label
                            className="mt-0.5 flex items-center justify-end gap-1 text-[11px] text-zinc-500"
                            title={translate("Agreed rate already includes tax")}
                          >
                            <input
                              type="checkbox"
                              className="size-3 accent-brand-600"
                              checked={Boolean(l.rates_include_tax)}
                              onChange={(e) =>
                                edit(i, { rates_include_tax: e.target.checked ? 1 : 0 })
                              }
                            />
                            {translate("incl.")}
                          </label>
                          </div>
                        ) : (
                          <span className="block text-right text-zinc-400">-</span>
                        )}
                      </td>
                      )}
                      <td className="py-1.5 pr-2 text-right tabular-nums">
                        {l.chargeable ? (
                          inr(l.net_amount || l.amount)
                        ) : (
                          <span className="text-zinc-400">
                            {inr(l.qty * l.rate)}{translate(" free")}</span>
                        )}
                      </td>
                      <td className="py-1.5 text-right">
                        <button
                          className="text-zinc-300 hover:text-rose-600"
                          onClick={() =>
                            setLines((ls) => ls.filter((_, x) => x !== i))
                          }
                          aria-label={translate("Remove line")}
                        >
                          <Trash2 className="size-4" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="mt-4 flex flex-wrap items-end justify-between gap-4">
            <div className="flex flex-wrap items-end gap-3">
              <Field label={translate("Discount on the whole quote")}>
                <input
                  type="number"
                  className={inputCls + " !w-40"}
                  value={discount}
                  onChange={(e) => setDiscount(e.target.value)}
                />
              </Field>
              <Field
                label={translate("Service charge %")}
                hint={translate("On the food and the people serving it, not the hall")}
              >
                <input
                  type="number"
                  className={inputCls + " !w-28"}
                  value={serviceCharge}
                  onChange={(e) => setServiceCharge(e.target.value)}
                />
              </Field>
              <p className="max-w-64 pb-2 text-xs text-zinc-400">{translate("The discount spreads pro-rata across the lines, so each keeps its own ")}{taxLabel()}{translate(" rate.")}</p>
            </div>
            <div className="min-w-56 space-y-1 text-sm">
              <Row label={translate("Subtotal")} value={inr(fn.subtotal)} />
              {fn.discount_amount > 0 && (
                <Row
                  label={translate("Less discount")}
                  value={"-" + inr(fn.discount_amount)}
                  tone="text-amber-700"
                />
              )}
              {fn.service_charge > 0 && (
                <Row
                  label={translate("Service charge {v0}%", { v0: String(fn.service_charge_percent) })}
                  value={inr(fn.service_charge)}
                />
              )}
              {Number(fn.tax_amount) !== 0 && <Row label={translate("Taxable")} value={inr(fn.taxable_amount)} />}
              {Number(fn.tax_amount) !== 0 && <Row label={translate(taxLabel())} value={inr(fn.tax_amount)} />}
              <Row
                label={translate("Grand total")}
                value={inr(fn.grand_total)}
                tone="font-semibold border-t border-zinc-200 pt-1"
              />
              {fn.non_chargeable_value > 0 && (
                <Row
                  label={translate("Complimentary")}
                  value={inr(fn.non_chargeable_value)}
                  tone="text-zinc-400"
                />
              )}
              {openImpact !== 0 && (
                <Row
                  label={translate("If open items land")}
                  value={inr(fn.grand_total + openImpact)}
                  tone="text-zinc-400"
                />
              )}
            </div>
          </div>

          {(dirty || discountDirty || serviceDirty) && (
            <div className="mt-4 flex justify-end gap-2">
              <Button
                variant="outline"
                onClick={() => {
                  setLines(fn.items)
                  setDiscount(String(fn.discount_amount || ""))
                  setServiceCharge(String(fn.service_charge_percent || ""))
                }}
              >{translate("Discard")}</Button>
              <Button
                disabled={busy}
                onClick={() =>
                  act(async () => {
                    if (dirty)
                      await banquet.saveItems(
                        fn.name,
                        lines.filter((l) => l.item_name.trim()),
                      )
                    if (serviceDirty)
                      await banquet.update(fn.name, {
                        service_charge_percent: Number(serviceCharge) || 0,
                      })
                    if (discountDirty)
                      await banquet.negotiate(fn.name, {
                        discount_amount: Number(discount) || 0,
                      })
                  })
                }
              >{translate("Save & reprice")}</Button>
            </div>
          )}
        </CardContent>
      </Card>

      <OpenItemsCard fn={fn} busy={busy} act={act} />
      <RevisionsCard fn={fn} />

      {composing && (
        <MenuComposer
          fn={fn.name}
          menu={composing}
          pax={fn.billable_pax}
          onClose={() => setComposing(null)}
          onSaved={() => act(async () => {})}
        />
      )}

      {packages && cat && (
        <PackagePicker
          cat={cat}
          onClose={() => setPackages(false)}
          onPick={async (id) => {
            await act(() => banquet.applyPackage(fn.name, id))
            setPackages(false)
          }}
        />
      )}

      {reuse && (
        <ReuseSheet
          fn={fn}
          onClose={() => setReuse(false)}
          onSaved={() => {
            setReuse(false)
            onCatalogue()
          }}
        />
      )}

      {picker && cat && (
        <CataloguePicker
          kind={picker}
          cat={cat}
          onClose={() => setPicker(null)}
          onPick={async (id, chargeable) => {
            await act(() =>
              picker === "menu"
                ? banquet.addMenu(fn.name, id, { chargeable })
                : banquet.addService(fn.name, id, { chargeable }),
            )
            setPicker(null)
          }}
        />
      )}
    </div>
  )
}

function Row({
  label,
  value,
  tone = "",
}: {
  label: string
  value: string
  tone?: string
}) {
  useUILanguage()
  return (
    <div className={"flex justify-between gap-6 " + tone}>
      <span className="text-zinc-500">{translate(label)}</span>
      <span className="tabular-nums">{value}</span>
    </div>
  )
}

function PackagePicker({
  cat,
  onClose,
  onPick,
}: {
  cat: BanquetCatalogue
  onClose: () => void
  onPick: (id: string) => void
}) {
  useUILanguage()
  return (
    <Sheet
      title={translate("Apply a package")}
      description={translate("Its lines go on the sheet as ordinary lines - edit or remove them after.")}
      onClose={onClose}
      wide
    >
      <ul className="space-y-2">
        {cat.packages.map((p) => (
          <li key={p.name} className="rounded-lg border border-zinc-200 px-3 py-2">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="font-medium">{p.package_name}</p>
                <p className="text-xs text-zinc-500">
                  {p.lines.map((l) => l.item_name).join(" · ")}
                </p>
                {p.description && (
                  <p className="mt-0.5 text-xs text-zinc-400">{p.description}</p>
                )}
              </div>
              <div className="shrink-0 text-right">
                <PackagePrice p={p} />
                <Button className="mt-1 !px-2 !py-1 !text-xs" onClick={() => onPick(p.name)}>
                  {translate("Apply")}
                </Button>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </Sheet>
  )
}

/** Keep what this sheet sells (a package) or how it is set up (a template)
 *  for the next one. Saving under an existing name replaces it. */
function ReuseSheet({
  fn,
  onClose,
  onSaved,
}: {
  fn: FunctionSheet
  onClose: () => void
  onSaved: () => void
}) {
  useUILanguage()
  const [name, setName] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)

  async function save(kind: "package" | "template") {
    if (!name.trim()) return setError(translate("Give it a name."))
    setBusy(true)
    setError(null)
    try {
      if (kind === "package") await banquet.savePackage(fn.name, name.trim())
      else await banquet.saveTemplate(fn.name, name.trim())
      setDone(kind === "package"
        ? translate("Saved as a package. Find it under Package on any function.")
        : translate("Saved as a template. Pick it when you open a new enquiry."))
      onSaved()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet
      title={translate("Save for reuse")}
      description={translate("The hall rental is left out - the next function takes its own hall.")}
      onClose={onClose}
      footer={
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="outline" disabled={busy} onClick={() => save("package")}>
            {translate("Save as package")}
          </Button>
          <Button disabled={busy} onClick={() => save("template")}>
            {translate("Save as template")}
          </Button>
        </div>
      }
    >
      <ErrorNote error={error} />
      {done && <p className="mb-3 text-sm text-emerald-700">{done}</p>}
      <Field label={translate("Name")} hint={translate("For example: Wedding 300 pax")}>
        <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <ul className="mt-3 space-y-1 text-xs text-zinc-500">
        <li>{translate("Package: the menus, services and extras with their rates. Sales applies it to a sheet in one step.")}</li>
        <li>{translate("Template: those lines plus the timings, setup, notes and checklist tasks. A new enquiry can start from it.")}</li>
      </ul>
    </Sheet>
  )
}

function CataloguePicker({
  kind,
  cat,
  onClose,
  onPick,
}: {
  kind: "menu" | "service"
  cat: BanquetCatalogue
  onClose: () => void
  onPick: (id: string, chargeable: number) => void
}) {
  useUILanguage()
  const [q, setQ] = useState("")
  const list =
    kind === "menu"
      ? cat.menus.filter((m) =>
          (m.menu_name + m.meal_period + (m.cuisine ?? ""))
            .toLowerCase()
            .includes(q.toLowerCase()),
        )
      : cat.services.filter((s) =>
          (s.item_name + s.category).toLowerCase().includes(q.toLowerCase()),
        )

  return (
    <Sheet
      title={(kind === "menu" ? translate("Add a menu package") : translate("Add a service"))}
      description={
        (kind === "menu"
          ? translate("Priced per plate. The quantity follows the guaranteed pax.")
          : translate("Projectors, LED walls, DJ, podium, stage, decor, bar. Add it free to give it away."))
      }
      onClose={onClose}
      wide
    >
      <input
        className={inputCls + " mb-3"}
        placeholder={translate("Search…")}
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      {list.length === 0 ? (
        <Empty>{translate("Nothing in the catalogue yet - build it under Banquet Catalogue.")}</Empty>
      ) : (
        <ul className="space-y-2">
          {list.map((item) => {
            const isMenu = "rate_per_pax" in item
            const rate = isMenu ? item.rate_per_pax : item.rate
            return (
              <li
                key={item.name}
                className="rounded-lg border border-zinc-200 px-3 py-2"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="font-medium">
                      {isMenu ? item.menu_name : item.item_name}
                    </p>
                    <p className="text-xs text-zinc-400">
                      {isMenu
                        ? `${item.meal_period} · ${item.food_type} · ${item.service_style}` +
                          (item.min_pax ? translate(" · min {v0} pax", { v0: String(item.min_pax) }) : "")
                        : `${item.category} · ${item.uom}` +
                          (item.chargeable ? "" : translate(" · normally free"))}
                    </p>
                    {isMenu && item.courses.length > 0 && (
                      <p className="mt-1 line-clamp-2 text-xs text-zinc-500">
                        {item.courses
                          .map((c) => `${c.course}: ${c.dishes ?? ""}`)
                          .join(" · ")}
                      </p>
                    )}
                  </div>
                  <div className="shrink-0 text-right">
                    <p className="tabular-nums">{inr(rate)}</p>
                    <div className="mt-1 flex gap-1">
                      <Button
                        className="!px-2 !py-1 !text-xs"
                        onClick={() => onPick(item.name, 1)}
                      >{translate("Add")}</Button>
                      <Button
                        variant="outline"
                        className="!px-2 !py-1 !text-xs"
                        onClick={() => onPick(item.name, 0)}
                        title={translate("Goes on the event order and pack list, not the quote")}
                      >{translate("No charge")}</Button>
                    </div>
                  </div>
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </Sheet>
  )
}

function OpenItemsCard({
  fn,
  busy,
  act,
}: {
  fn: FunctionSheet
  busy: boolean
  act: Act
}) {
  useUILanguage()
  const [rows, setRows] = useState<Partial<OpenItem>[]>(fn.open_items)
  useEffect(() => setRows(fn.open_items), [fn])
  const dirty = JSON.stringify(rows) !== JSON.stringify(fn.open_items)
  const edit = (i: number, patch: Partial<OpenItem>) =>
    setRows((rs) => rs.map((r, x) => (x === i ? { ...r, ...patch } : r)))

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <span className="inline-flex items-center gap-1.5">
            <Handshake className="size-4" />{translate("Open items")}</span>
        </CardTitle>
        <Button
          variant="outline"
          onClick={() =>
            setRows((rs) => [
              ...rs,
              {
                title: "",
                owner_side: "Hotel",
                status: "Open",
                price_impact: 0,
              },
            ])
          }
        >
          <Plus className="size-4" />{translate("Add")}</Button>
      </CardHeader>
      <CardContent>
        <p className="mb-3 text-xs text-zinc-400">{translate("What's still unsettled while the price is being agreed - and what agreeing it would do to the quote.")}</p>
        {rows.length === 0 ? (
          <Empty>{translate("Nothing outstanding.")}</Empty>
        ) : (
          <div className="space-y-2">
            {rows.map((r, i) => (
              <div
                key={i}
                className="grid gap-2 rounded-lg border border-zinc-200 px-3 py-2 sm:grid-cols-[1fr_auto_auto_auto_auto]"
              >
                <input
                  className={inputCls}
                  placeholder={translate("Sangeet stage - who pays?")}
                  value={r.title ?? ""}
                  onChange={(e) => edit(i, { title: e.target.value })}
                />
                <select
                  className={inputCls + " sm:!w-28"}
                  value={r.owner_side ?? "Hotel"}
                  onChange={(e) =>
                    edit(i, { owner_side: e.target.value as "Hotel" | "Client" })
                  }
                >
                  <option value={"Hotel"}>{translate("Hotel")}</option>
                  <option value={"Client"}>{translate("Client")}</option>
                </select>
                <input
                  type="date"
                  className={inputCls + " sm:!w-36"}
                  value={r.due_date ?? ""}
                  onChange={(e) => edit(i, { due_date: e.target.value || null })}
                />
                <input
                  type="number"
                  className={inputCls + " sm:!w-28 text-right"}
                  placeholder={translate("Impact")}
                  value={r.price_impact ?? 0}
                  onChange={(e) =>
                    edit(i, { price_impact: Number(e.target.value) })
                  }
                />
                <select
                  className={inputCls + " sm:!w-28"}
                  value={r.status ?? "Open"}
                  onChange={(e) =>
                    edit(i, {
                      status: e.target.value as OpenItem["status"],
                    })
                  }
                >
                  <option value={"Open"}>{translate("Open")}</option>
                  <option value={"Agreed"}>{translate("Agreed")}</option>
                  <option value={"Dropped"}>{translate("Dropped")}</option>
                </select>
              </div>
            ))}
          </div>
        )}
        {dirty && (
          <div className="mt-3 flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRows(fn.open_items)}>{translate("Discard")}</Button>
            <Button
              disabled={busy}
              onClick={() =>
                act(() =>
                  banquet.saveOpenItems(
                    fn.name,
                    rows.filter((r) => (r.title ?? "").trim()),
                  ),
                )
              }
            >{translate("Save")}</Button>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function RevisionsCard({ fn }: { fn: FunctionSheet }) {
  useUILanguage()
  if (fn.revisions.length === 0) return null
  return (
    <Card>
      <CardHeader>
        <CardTitle>{translate("How the price moved")}</CardTitle>
      </CardHeader>
      <CardContent>
        <ol className="space-y-2">
          {[...fn.revisions].reverse().map((r) => (
            <li key={r.name} className="flex items-start gap-3 text-sm">
              <span className="mt-0.5 rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-xs text-zinc-500">
                v{r.version}
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-zinc-700">{r.change_note}</p>
                <p className="text-xs text-zinc-400">
                  {String(r.revised_on).slice(0, 16)} · {r.revised_by} ·{" "}
                  {r.pax}{translate(" pax")}</p>
              </div>
              <span className="shrink-0 tabular-nums">{inr(r.grand_total)}</span>
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  )
}

/* ── terms, receipts, settlement ──────────────────────────────────────── */

function MoneyTab({
  fn,
  busy,
  act,
}: {
  fn: FunctionSheet
  busy: boolean
  act: Act
}) {
  useUILanguage()
  const [terms, setTerms] = useState<Partial<PaymentTerm>[]>(fn.payment_terms)
  const [note, setNote] = useState(fn.payment_terms_note ?? "")
  const [receipt, setReceipt] = useState<{
    amount: string
    mode: string
    kind: string
    reference: string
    settle_term: string
  } | null>(null)
  const [receiptDoc, setReceiptDoc] = useState<string | null>(null)
  useEffect(() => {
    setTerms(fn.payment_terms)
    setNote(fn.payment_terms_note ?? "")
  }, [fn])

  const dirty =
    JSON.stringify(terms) !== JSON.stringify(fn.payment_terms) ||
    note !== (fn.payment_terms_note ?? "")
  const edit = (i: number, patch: Partial<PaymentTerm>) =>
    setTerms((ts) => ts.map((t, x) => (x === i ? { ...t, ...patch } : t)))
  const scheduled = terms.reduce((s, t) => s + Number(t.amount || 0), 0)

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>{translate("Payment terms")}</CardTitle>
          <div className="flex gap-2">
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => act(() => banquet.defaultPaymentTerms(fn.name))}
            >{translate("Use the usual schedule")}</Button>
            <Button
              variant="outline"
              onClick={() =>
                setTerms((ts) => [
                  ...ts,
                  { milestone: "", percent: 0, amount: 0, status: "Pending" },
                ])
              }
            >
              <Plus className="size-4" />{translate("Add")}</Button>
          </div>
        </CardHeader>
        <CardContent>
          {terms.length === 0 ? (
            <Empty>{translate("No schedule yet - the usual one is an advance, a call before the date, and the rest on completion.")}</Empty>
          ) : (
            <div className="space-y-2">
              {terms.map((t, i) => (
                <div
                  key={i}
                  className="grid gap-2 rounded-lg border border-zinc-200 px-3 py-2 sm:grid-cols-[1fr_auto_auto_auto_auto_auto]"
                >
                  <input
                    className={inputCls}
                    placeholder={translate("Booking advance")}
                    value={t.milestone ?? ""}
                    onChange={(e) => edit(i, { milestone: e.target.value })}
                  />
                  <input
                    type="date"
                    className={inputCls + " sm:!w-36"}
                    value={t.due_date ?? ""}
                    onChange={(e) =>
                      edit(i, { due_date: e.target.value || null })
                    }
                  />
                  <input
                    type="number"
                    className={inputCls + " sm:!w-20 text-right"}
                    placeholder="%"
                    value={t.percent ?? ""}
                    onChange={(e) =>
                      edit(i, { percent: Number(e.target.value), amount: 0 })
                    }
                  />
                  <input
                    type="number"
                    className={inputCls + " sm:!w-32 text-right"}
                    placeholder={translate("Amount")}
                    value={t.amount ?? ""}
                    onChange={(e) => edit(i, { amount: Number(e.target.value) })}
                  />
                  <select
                    className={
                      inputCls +
                      " sm:!w-28 " +
                      (t.status === "Overdue" ? "!text-rose-700" : "")
                    }
                    value={t.status ?? "Pending"}
                    onChange={(e) =>
                      edit(i, { status: e.target.value as PaymentTerm["status"] })
                    }
                  >
                    <option value={"Pending"}>{translate("Pending")}</option>
                    <option value={"Overdue"}>{translate("Overdue")}</option>
                    <option value={"Received"}>{translate("Received")}</option>
                    <option value={"Waived"}>{translate("Waived")}</option>
                  </select>
                  {/* a one-off gateway link the guest pays this milestone by */}
                  {t.name && !dirty && t.status !== "Received" && t.status !== "Waived" ? (
                    <Button
                      variant="outline"
                      disabled={busy}
                      title={t.guest_reminded_on ? translate("Guest last reminded {v0}", { v0: t.guest_reminded_on }) : undefined}
                      onClick={() => act(() => banquet.sendPaymentLink(fn.name, t.name as string, ["email", "whatsapp"]))}
                    >{t.payment_link_url ? translate("Resend pay link") : translate("Send pay link")}</Button>
                  ) : <span />}
                </div>
              ))}
              <p className="pt-1 text-xs text-zinc-400">{translate("Scheduled ")}{inr(scheduled)}{translate(" of ")}{inr(fn.grand_total)}
                {Math.abs(scheduled - fn.grand_total) > 1 && (
                  <span className="text-amber-700">
                    {" "}
                    · {inr(Math.abs(scheduled - fn.grand_total))}{" "}
                    {scheduled > fn.grand_total ? translate("over") : translate("unscheduled")}
                  </span>
                )}
              </p>
            </div>
          )}
          <Field
            label={translate("Terms & policy")}
            hint={translate("Cancellation, retention, taxes-extra wording - prints on the contract")}
            className="mt-3"
          >
            <textarea
              rows={3}
              className={inputCls}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </Field>
          {dirty && (
            <div className="mt-3 flex justify-end gap-2">
              <Button
                variant="outline"
                onClick={() => {
                  setTerms(fn.payment_terms)
                  setNote(fn.payment_terms_note ?? "")
                }}
              >{translate("Discard")}</Button>
              <Button
                disabled={busy}
                onClick={() =>
                  act(() =>
                    banquet.setPaymentTerms(
                      fn.name,
                      terms.filter((t) => (t.milestone ?? "").trim()),
                      note,
                    ),
                  )
                }
              >{translate("Save terms")}</Button>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>
            <span className="inline-flex items-center gap-1.5">
              <Receipt className="size-4" />{translate("Receipts")}</span>
          </CardTitle>
          <Button
            onClick={() =>
              setReceipt({
                amount: "",
                mode: "Bank Transfer",
                kind: "Advance",
                reference: "",
                settle_term: "",
              })
            }
          >
            <Plus className="size-4" />{translate("Record money in")}</Button>
        </CardHeader>
        <CardContent>
          {fn.receipts.length === 0 ? (
            <Empty>{translate("Nothing received yet.")}</Empty>
          ) : (
            <table className="w-full text-sm">
              <tbody>
                {fn.receipts.map((r) => (
                  <tr key={r.name} className="group border-b border-zinc-100">
                    <td className="py-2 tabular-nums text-zinc-500">
                      {r.receipt_date}
                    </td>
                    <td className="py-2">
                      {translate(r.kind)}
                      {r.kind === "Security Deposit" && (
                        <span className="ml-1.5 rounded bg-violet-50 px-1.5 py-0.5 text-[10px] font-medium text-violet-700">{translate("held")}</span>
                      )}
                    </td>
                    <td className="py-2 text-zinc-500">{translate(r.mode)}</td>
                    <td className="py-2 text-zinc-400">{r.reference}</td>
                    <td
                      className={
                        "py-2 text-right tabular-nums " +
                        (r.kind === "Refund" ? "text-rose-700" : "")
                      }
                    >
                      {r.kind === "Refund" ? "-" : ""}
                      {inr(r.amount)}
                    </td>
                    <td className="w-8 py-2 text-right">
                      {/* every advance a banquet office takes needs a piece
                          of paper against it */}
                      <button
                        title={translate("Print this receipt")}
                        aria-label={translate("Print this receipt")}
                        className="text-zinc-300 opacity-0 transition-opacity hover:text-brand-700 group-hover:opacity-100"
                        onClick={() => setReceiptDoc(r.name)}
                      >
                        <Printer className="size-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="mt-3 flex justify-end gap-6 text-sm">
            <Row label={translate("Received")} value={inr(fn.advance_received)} />
            <Row
              label={translate("Balance")}
              value={inr(fn.balance_due)}
              tone={fn.balance_due > 0 ? "text-rose-700" : "text-emerald-700"}
            />
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>
            <span className="inline-flex items-center gap-1.5">
              <BadgeIndianRupee className="size-4" />{translate("Settlement")}</span>
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {fn.posted_to_folio ? (
            <p className="text-sm text-emerald-700">{translate("Billed to folio")}{" "}
              <Link
                className="font-medium hover:underline"
                to={`/billing/${encodeURIComponent(fn.folio ?? "")}`}
              >
                {fn.folio}
              </Link>
              .
            </p>
          ) : (
            <>
              <p className="text-sm text-zinc-500">
                {fn.group_detail
                  ? translate("Posts to {v0}'s master folio - one bill for the rooms and the function.", { v0: String(fn.group_detail.group_name) })
                  : translate("Tie this function to a group booking to bill it onto the group's master folio.")}
              </p>
              <p className="text-sm text-zinc-500">{translate("The service charge and the money already received go on the bill too. Security deposits stay off it.")}</p>
              <GroupLinkField fn={fn} busy={busy} act={act} />
              <Button
                disabled={busy || !fn.group_booking || fn.status === "Enquiry"}
                onClick={() => act(() => banquet.postToFolio(fn.name))}
              >{translate("Post to the bill")}</Button>
            </>
          )}
        </CardContent>
      </Card>

      {receiptDoc && (
        <ReceiptPrint
          fn={fn.name}
          receipt={receiptDoc}
          onClose={() => setReceiptDoc(null)}
        />
      )}

      {receipt && (
        <Sheet
          title={translate("Record money in")}
          onClose={() => setReceipt(null)}
          footer={
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setReceipt(null)}>{translate("Cancel")}</Button>
              <Button
                disabled={busy || !Number(receipt.amount)}
                onClick={async () => {
                  await act(() =>
                    banquet.recordReceipt(fn.name, {
                      amount: Number(receipt.amount),
                      mode: receipt.mode,
                      kind: receipt.kind,
                      reference: receipt.reference || null,
                      settle_term: receipt.settle_term || null,
                    }),
                  )
                  setReceipt(null)
                }}
              >{translate("Record it")}</Button>
            </div>
          }
        >
          <div className="space-y-3">
            <Field label={translate("Amount")}>
              <input
                type="number"
                className={inputCls}
                value={receipt.amount}
                onChange={(e) =>
                  setReceipt({ ...receipt, amount: e.target.value })
                }
              />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label={translate("What is it")}>
                <Select
                  value={receipt.kind}
                  onChange={(v) => setReceipt({ ...receipt, kind: v })}
                  options={["Advance", "Payment", "Security Deposit", "Refund"]}
                />
              </Field>
              <Field label={translate("How")}>
                <Select
                  value={receipt.mode}
                  onChange={(v) => setReceipt({ ...receipt, mode: v })}
                  options={payModes()}
                />
              </Field>
            </div>
            <Field label={translate("Reference")} hint={translate("Transfer ref, cheque number, card slip")}>
              <input
                className={inputCls}
                value={receipt.reference}
                onChange={(e) =>
                  setReceipt({ ...receipt, reference: e.target.value })
                }
              />
            </Field>
            {fn.payment_terms.some((t) => t.status !== "Received") && (
              <Field label={translate("Ticks off which milestone")}>
                <select
                  className={inputCls}
                  value={receipt.settle_term}
                  onChange={(e) =>
                    setReceipt({ ...receipt, settle_term: e.target.value })
                  }
                >
                  <option value="">{translate("None")}</option>
                  {fn.payment_terms
                    .filter((t) => t.status !== "Received")
                    .map((t) => (
                      <option key={t.name} value={t.name}>
                        {t.milestone} · {inr(t.amount)}
                      </option>
                    ))}
                </select>
              </Field>
            )}
          </div>
        </Sheet>
      )}
    </div>
  )
}

/* ── handing the hall back ────────────────────────────────────────────── */

/** The last ritual of a function, and the one that usually happens on a
 *  WhatsApp message and a scrap of paper: walk the room, count what
 *  actually turned up, note what got broken, take that off the deposit and
 *  give the rest back. Doing it in one motion means the deduction carries
 *  a reason and the refund is a real ledger line. */
function CloseOutCard({
  fn,
  busy,
  act,
  onCount,
}: {
  fn: FunctionSheet
  busy: boolean
  act: Act
  onCount?: () => void
}) {
  useUILanguage()
  const [open, setOpen] = useState(false)
  const [pax, setPax] = useState(String(fn.pax_actual || fn.pax_guaranteed || ""))
  const [damage, setDamage] = useState("")
  const [note, setNote] = useState("")
  const [refund, setRefund] = useState(true)
  const [mode, setMode] = useState("Bank Transfer")

  const held = fn.deposit_held || 0
  // reopened after a close-out: the money settled then stands, closing
  // again only re-counts the covers
  const reopened = Boolean(fn.closed_out_on) && fn.status === "Confirmed"
  const willRefund =
    refund && !reopened ? Math.max(0, held - (Number(damage) || 0)) : 0
  const done = Boolean(fn.closed_out_on) && !reopened

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <span className="inline-flex items-center gap-1.5">
            <ShieldCheck className="size-4" />{translate("Deposit & close-out")}</span>
        </CardTitle>
        <div className="flex gap-2">
          {onCount && (
            <Button variant="outline" onClick={onCount}>{translate("Count what was served")}</Button>
          )}
          {fn.status === "Confirmed" && (
            <Button onClick={() => setOpen(true)}>
              {reopened ? translate("Close it again") : translate("Close out the function")}
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-3">
          <Money label={translate("Deposit held")} value={held} tone="text-violet-700" />
          <Money
            label={translate("Damages")}
            value={fn.damage_amount}
            sub={translate(fn.damage_note ?? undefined)}
            tone={fn.damage_amount ? "text-rose-700" : "text-zinc-400"}
          />
          <Money
            label={translate("Returned")}
            value={fn.deposit_refunded}
            tone="text-emerald-700"
          />
        </div>
        {reopened ? (
          <p className="text-sm text-amber-700">{translate("Reopened after its close-out on")}{" "}
            {String(fn.closed_out_on).slice(0, 16).replace("T", " ")}{translate(". Correct the sheet, then close it again.")}</p>
        ) : done ? (
          <p className="text-sm text-emerald-700">{translate("Closed out ")}{String(fn.closed_out_on).slice(0, 16).replace("T", " ")}
            {fn.closed_out_by ? translate(" by {v0}", { v0: String(fn.closed_out_by) }) : ""}.
          </p>
        ) : (
          <p className="text-xs text-zinc-400">{translate("A security deposit is held money, not payment - it never nets against the bill. Record it as a Security Deposit receipt, then close out to return what's left after damages.")}</p>
        )}
      </CardContent>

      {open && (
        <Sheet
          title={translate("Close out the function")}
          description={translate("Walk the room, count the covers, note the damage. One motion.")}
          onClose={() => setOpen(false)}
          footer={
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setOpen(false)}>{translate("Not yet")}</Button>
              <Button
                disabled={busy || (!!Number(damage) && !note.trim())}
                onClick={async () => {
                  await act(() =>
                    banquet.closeOut(fn.name, {
                      pax_actual: Number(pax) || null,
                      damage_amount: reopened ? 0 : Number(damage) || 0,
                      damage_note: reopened ? null : note || null,
                      refund_deposit: refund && !reopened ? 1 : 0,
                      refund_mode: mode,
                    }),
                  )
                  setOpen(false)
                }}
              >{translate("Close it out")}</Button>
            </div>
          }
        >
          <div className="space-y-4">
            <Field
              label={translate("Covers actually served")}
              hint={translate("Guaranteed {v0}. The bill uses whichever is higher.", { v0: String(fn.pax_guaranteed || 0) })}
            >
              <input
                type="number"
                className={inputCls}
                value={pax}
                onChange={(e) => setPax(e.target.value)}
              />
            </Field>

            {reopened ? (
              <p className="rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-800">{translate("The deposit and damages were settled at the first close-out. Closing again records the covers only - bill anything further as a line on the function.")}</p>
            ) : (
              <>
            <div className="rounded-xl border border-zinc-200 p-3">
              <p className="mb-2 text-sm font-medium">{translate("Anything broken?")}</p>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label={translate("Deduct from the deposit")}>
                  <input
                    type="number"
                    className={inputCls}
                    placeholder="0"
                    value={damage}
                    onChange={(e) => setDamage(e.target.value)}
                  />
                </Field>
                <Field label={translate("Return the rest by")}>
                  <Select value={mode} onChange={setMode} options={payModes()} />
                </Field>
              </div>
              {!!Number(damage) && (
                <Field
                  label={translate("What was damaged")}
                  hint={translate("Required - a deduction the customer can't see the reason for is a dispute waiting")}
                  className="mt-2"
                >
                  <textarea
                    rows={2}
                    className={inputCls}
                    placeholder={translate("Two chairs and a table lamp in the pre-function area")}
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                  />
                </Field>
              )}
            </div>

            <label className="flex items-start gap-2">
              <input
                type="checkbox"
                className="mt-0.5 size-4 accent-brand-600"
                checked={refund}
                onChange={(e) => setRefund(e.target.checked)}
              />
              <span>
                <span className="block text-sm font-medium text-zinc-700">{translate("Return the deposit balance now")}</span>
                <span className="block text-xs text-zinc-400">{translate("Recorded as a refund on the function's ledger.")}</span>
              </span>
            </label>

            <div className="space-y-1 rounded-xl bg-zinc-50 px-4 py-3 text-sm">
              <Row label={translate("Deposit held")} value={inr(held)} />
              {!!Number(damage) && (
                <Row
                  label={translate("Less damages")}
                  value={"-" + inr(Number(damage))}
                  tone="text-rose-700"
                />
              )}
              <Row
                label={translate("Returning")}
                value={inr(willRefund)}
                tone="font-semibold border-t border-zinc-200 pt-1"
              />
              {!!Number(damage) && (
                <p className="pt-2 text-xs text-zinc-500">{translate("The ")}{inr(Number(damage))}{translate(" deducted goes on the bill as a damage-recovery line - it's the hotel's money now, not a deposit.")}</p>
              )}
            </div>
              </>
            )}
          </div>
        </Sheet>
      )}
    </Card>
  )
}

/* ── the paper ────────────────────────────────────────────────────────── */

function PaperTab({
  fn,
  busy,
  act,
}: {
  fn: FunctionSheet
  busy: boolean
  act: Act
}) {
  useUILanguage()
  const docs: {
    kind: string
    title: string
    blurb: string
    ready: boolean
    why?: string
  }[] = [
    {
      kind: "quote",
      title: "Quotation",
      blurb: "What it costs, line by line, with the terms.",
      ready: fn.items.length > 0,
      why: "Put some lines on it first.",
    },
    {
      kind: "contract",
      title: "Contract",
      blurb: "The quote, the schedule, the policy and the signature blocks.",
      ready: fn.items.length > 0,
      why: "Put some lines on it first.",
    },
    {
      kind: "beo",
      title: "Event order (BEO)",
      blurb: "The running sheet the banquet, kitchen and AV teams work from.",
      ready: fn.status === "Confirmed" || fn.status === "Completed",
      why: "Only a confirmed function gets an event order.",
    },
    {
      kind: "pack_list",
      title: "Pack list",
      blurb: "What physically has to reach the hall, and by when.",
      ready: fn.items.some((i) => i.on_pack_list),
      why: "No line is marked as something to carry yet.",
    },
    {
      kind: "invoice",
      title: "Invoice",
      blurb: "The bill against what's already been received.",
      ready: fn.status === "Confirmed" || fn.status === "Completed",
      why: "Confirm the function first.",
    },
  ]

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {docs.map((d) => (
          <Card key={d.kind}>
            <CardContent>
              <p className="flex items-center gap-1.5 font-medium">
                <FileText className="size-4 text-zinc-400" />
                {translate(d.title)}
              </p>
              <p className="mt-1 min-h-10 text-xs text-zinc-400">{translate(d.blurb)}</p>
              {d.ready ? (
                <Link
                  to={`/banquet/${encodeURIComponent(fn.name)}/${d.kind}`}
                  className="mt-2 inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700"
                >{translate("action|Open")}</Link>
              ) : (
                <p className="mt-2 text-xs text-amber-700">{translate(d.why)}</p>
              )}
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{translate("Issue")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-3">
          <Button
            disabled={busy || fn.items.length === 0}
            onClick={() => act(() => banquet.generateQuote(fn.name))}
          >{translate("Stamp quote v")}{(fn.quote_version || 0) + 1}
          </Button>
          <Button
            variant="outline"
            disabled={
              busy ||
              !(fn.quote_version > 0) ||
              !(fn.customer_email || "").trim()
            }
            title={
              (!(fn.customer_email || "").trim()
                ? translate("Add a customer email on the Enquiry step first")
                : translate("Email the stamped quotation to the guest"))
            }
            onClick={() =>
              act(() => banquet.sendQuotation(fn.name, ["email"]))
            }
          >
            <Mail className="size-4" />{translate("Email to guest")}</Button>
          <Button
            variant="outline"
            disabled={
              busy ||
              !(fn.quote_version > 0) ||
              !(fn.customer_phone || "").trim()
            }
            title={
              (!(fn.customer_phone || "").trim()
                ? translate("Add a customer phone on the Enquiry step first")
                : translate("WhatsApp the quotation summary to the guest"))
            }
            onClick={() =>
              act(() => banquet.sendQuotation(fn.name, ["whatsapp"]))
            }
          >{translate("WhatsApp guest")}</Button>
          <Button
            variant="outline"
            disabled={busy || (fn.status !== "Confirmed" && fn.status !== "Completed")}
            onClick={() => act(() => banquet.generateBeo(fn.name))}
          >
            {fn.beo_number ? translate("Reissue event order") : translate("Issue event order")}
          </Button>
          <div className="basis-full text-xs text-zinc-400">
            {fn.quote_sent_on
              ? translate("Quote v{v0} issued {v1}{v2}.", { v0: String(fn.quote_version), v1: String(fn.quote_sent_on), v2: String(fn.quote_valid_till ? `, valid till ${fn.quote_valid_till}` : "") })
              : translate("No quote issued yet.")}
            {fn.quote_emailed_on
              ? translate(" Sent to guest {v0}.", { v0: String(String(fn.quote_emailed_on).slice(0, 16)) })
              : fn.quote_version > 0
                ? translate(" Not emailed yet.")
                : ""}
            {fn.customer_confirm_outcome
              ? translate(" Guest {v0} via {v1} on {v2}.", { v0: String(fn.customer_confirm_outcome.toLowerCase()), v1: String(fn.customer_confirm_channel), v2: String(fn.customer_confirmed_on) })
              : ""}
            {fn.beo_number && translate(" Event order {v0}.", { v0: String(fn.beo_number) })}
          </div>
        </CardContent>
      </Card>
    </div>
  )
}

/* ── department checklist (on Confirm) ─────────────────────────────────── */

function ChecklistPanel({
  fn,
  busy,
  act,
}: {
  fn: string
  busy: boolean
  act: Act
}) {
  useUILanguage()
  const [board, setBoard] = useState<{
    open: number
    done: number
    total: number
    departments: {
      department: string
      tasks: {
        name: string
        department: string
        title: string
        due_date: string | null
        status: string
        completed_on: string | null
        completed_by: string | null
      }[]
    }[]
  } | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    banquet
      .functionTasks(fn)
      .then(setBoard)
      .catch((e) => setError(serverError(e)))
  }, [fn])

  useEffect(load, [load])

  if (error) return <ErrorNote error={error} />
  if (!board) return null
  if (board.total === 0) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>
            <span className="inline-flex items-center gap-1.5">
              <CheckSquare className="size-4" />{translate("Department checklist")}</span>
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-zinc-500">{translate("No checklist tasks yet. Confirming a function creates Sales, Finance, Housekeeping and F&B tasks from property templates.")}</p>
        </CardContent>
      </Card>
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <span className="inline-flex items-center gap-1.5">
            <CheckSquare className="size-4" />{translate("Department checklist")}<span className="ml-2 font-mono text-xs font-normal text-zinc-400">
              {board.done}/{board.total}{translate(" done · ")}{board.open}{translate(" open")}</span>
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {board.departments.map((dept) => (
          <div key={dept.department}>
            <p className="mb-2 text-[11px] font-medium uppercase tracking-wider text-zinc-400">
              {translate(dept.department)}
            </p>
            <ul className="space-y-1.5">
              {dept.tasks.map((t) => (
                <li
                  key={t.name}
                  className="flex flex-wrap items-center gap-2 rounded-lg border border-zinc-100 px-3 py-2"
                >
                  <button
                    type="button"
                    disabled={busy}
                    className={
                      "flex size-5 shrink-0 items-center justify-center rounded border text-xs " +
                      (t.status === "Done"
                        ? "border-emerald-600 bg-emerald-600 text-white"
                        : "border-zinc-300 bg-white text-transparent hover:border-brand-500")
                    }
                    aria-label={
                      (t.status === "Done" ? translate("Mark open") : translate("Mark done"))
                    }
                    onClick={() =>
                      act(async () => {
                        await banquet.completeFunctionTask(
                          t.name,
                          t.status !== "Done",
                        )
                        load()
                      })
                    }
                  >
                    ✓
                  </button>
                  <span
                    className={
                      "min-w-0 flex-1 text-sm " +
                      (t.status === "Done"
                        ? "text-zinc-400 line-through"
                        : "text-zinc-800")
                    }
                  >
                    {translate(t.title)}
                  </span>
                  {t.due_date && (
                    <span className="text-xs text-zinc-400">{translate("due ")}{t.due_date}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

/* ── the receipt ──────────────────────────────────────────────────────── */

/** A receipt the customer can keep. A banquet office takes money weeks or
 *  months before the event, and "we've got your advance" is not a document - 
 *  this is. Printed straight from the drawer so there's no extra journey. */
function ReceiptPrint({
  fn,
  receipt,
  onClose,
}: {
  fn: string
  receipt: string
  onClose: () => void
}) {
  useUILanguage()
  const [doc, setDoc] = useState<ReceiptDocument | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    banquet
      .receiptDocument(fn, receipt)
      .then(setDoc)
      .catch((e) => setError(serverError(e)))
  }, [fn, receipt])

  return (
    <Sheet
      title={translate("Receipt")}
      description={translate("Print it, or send the PDF straight from the print dialog.")}
      onClose={onClose}
      wide
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>{translate("Close")}</Button>
          <Button disabled={!doc} onClick={() => window.print()}>
            <Printer className="size-4" />{translate("Print")}</Button>
        </div>
      }
    >
      <ErrorNote error={error} />
      {!doc ? (
        <Empty>{translate("Loading…")}</Empty>
      ) : (
        <article className="mx-auto max-w-xl rounded-xl border border-zinc-200 px-8 py-6 text-sm print:border-0">
          <header className="border-b border-zinc-200 pb-3 text-center">
            <h1 className="text-base font-semibold">
              {doc.property.property_name ?? doc.property.legal_name}
            </h1>
            <p className="mt-0.5 text-xs text-zinc-500">
              {[doc.property.address_line, doc.property.city]
                .filter(Boolean)
                .join(", ")}
              {doc.property.phone ? ` · ${doc.property.phone}` : ""}
            </p>
            <p className="mt-3 text-xs font-semibold uppercase tracking-[0.25em] text-zinc-400">
              {translate(doc.header.title)}
            </p>
          </header>

          <dl className="mt-4 grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
            {(
              [
                ["Receipt no", doc.header.receipt_no.slice(-10)],
                ["Date", doc.header.date],
                ["Function", String(doc.event.function ?? "")],
                ["Customer", String(doc.customer.name ?? "")],
                ["Event", String(doc.event.event_name || doc.event.event_type || "")],
                [
                  "Hall / session",
                  `${doc.event.venue ?? ""} · ${doc.event.session ?? ""}`,
                ],
                ["Function date", String(doc.event.event_date ?? "")],
                ["Received by", doc.receipt.received_by ?? ""],
              ] as [string, string][]
            )
              .filter(([, v]) => v && v.trim() && v.trim() !== "·")
              .map(([k, v]) => (
                <div key={k} className="flex gap-2">
                  <dt className="w-28 shrink-0 text-zinc-400">{translate(k)}</dt>
                  <dd className="font-medium">{v}</dd>
                </div>
              ))}
          </dl>

          <div className="mt-5 rounded-lg bg-zinc-50 px-4 py-3">
            <div className="flex items-baseline justify-between">
              <div>
                <p className="text-xs uppercase tracking-wider text-zinc-400">
                  {translate(doc.receipt.kind)} · {translate(doc.receipt.mode)}
                </p>
                {doc.receipt.reference && (
                  <p className="text-xs text-zinc-500">
                    {doc.receipt.reference}
                  </p>
                )}
              </div>
              <p className="text-2xl font-semibold tabular-nums">
                {inr(doc.receipt.amount)}
              </p>
            </div>
            <p className="mt-2 text-xs italic text-zinc-500">
              {doc.header.amount_in_words}
            </p>
          </div>

          <dl className="mt-4 space-y-1 text-xs">
            <RunLine label={translate("Function total")} value={doc.running.grand_total} />
            <RunLine label={translate("Received to date")} value={doc.running.received} />
            {doc.running.deposit_held > 0 && (
              <RunLine
                label={translate("Refundable deposit held")}
                value={doc.running.deposit_held}
              />
            )}
            <RunLine
              label={translate("Balance due")}
              value={doc.running.balance_due}
              bold
            />
          </dl>

          <div className="mt-10 grid grid-cols-2 gap-12">
            <div className="text-center">
              <div className="h-10 border-b border-zinc-400" />
              <p className="mt-1 text-[11px] text-zinc-400">{translate("Customer")}</p>
            </div>
            <div className="text-center">
              <div className="h-10 border-b border-zinc-400" />
              <p className="mt-1 text-[11px] text-zinc-400">{translate("For ")}{doc.property.property_name}
              </p>
            </div>
          </div>
        </article>
      )}
    </Sheet>
  )
}

function RunLine({
  label,
  value,
  bold,
}: {
  label: string
  value: number
  bold?: boolean
}) {
  useUILanguage()
  return (
    <div
      className={
        "flex justify-between " +
        (bold ? "border-t border-zinc-200 pt-1 font-semibold" : "text-zinc-500")
      }
    >
      <dt>{translate(label)}</dt>
      <dd className="tabular-nums">{inr(value)}</dd>
    </div>
  )
}

/* ── food tasting (#67) ───────────────────────────────────────────────── */

/** Book the tasting: the guest gets the menu and a calendar invite, the
 *  chef and the sales owner an alert. Afterwards, what they thought. */
function TastingCard({ fn, busy, act }: { fn: FunctionSheet; busy: boolean; act: Act }) {
  useUILanguage()
  const [when, setWhen] = useState((fn.tasting_on ?? "").slice(0, 16).replace(" ", "T"))
  const [pax, setPax] = useState(String(fn.tasting_pax ?? ""))
  const [notes, setNotes] = useState(fn.tasting_notes ?? "")
  const status = fn.tasting_status || ""
  return (
    <Card>
      <CardHeader>
        <CardTitle>{translate("Food tasting")}</CardTitle>
        {status ? <span className="text-xs text-zinc-500">{translate(status)}
          {fn.tasting_invited_on ? ` · ${translate("guest invited {v0}", { v0: fn.tasting_invited_on.slice(0, 16) })}` : ""}</span> : null}
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label={translate("When")}>
            <input type="datetime-local" className={inputCls} value={when} onChange={(e) => setWhen(e.target.value)} />
          </Field>
          <Field label={translate("People tasting")}>
            <input type="number" min={1} className={inputCls} value={pax} onChange={(e) => setPax(e.target.value)} />
          </Field>
          <Field label={translate("Notes")} hint={translate("What they liked or want changed")}>
            <input className={inputCls} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
        </div>
        <div className="flex flex-wrap justify-end gap-2">
          {status === "Scheduled" ? (
            <Button variant="outline" disabled={busy}
              onClick={() => act(() => banquet.recordTasting(fn.name, "Done", notes))}>{translate("Tasting done")}</Button>
          ) : null}
          {status !== "Done" && status !== "Waived" ? (
            <Button variant="ghost" disabled={busy}
              onClick={() => act(() => banquet.recordTasting(fn.name, "Waived", notes))}>{translate("No tasting")}</Button>
          ) : null}
          <Button disabled={busy || !when}
            onClick={() => act(() => banquet.scheduleTasting(fn.name, when.replace("T", " ") + ":00", {
              pax: Number(pax) || undefined, notes,
            }))}>{status === "Scheduled" ? translate("Reschedule and tell the guest") : translate("Book and invite the guest")}</Button>
        </div>
      </CardContent>
    </Card>
  )
}

/* ── engineering & HR brief (#67) ─────────────────────────────────────── */

const OPS_FIELDS = ["wifi_ssid", "wifi_password", "speed_test_mbps", "av_notes",
  "staff_male", "staff_female", "bar_setup"] as const

function OpsCard({ fn, busy, act }: { fn: FunctionSheet; busy: boolean; act: Act }) {
  useUILanguage()
  const initial = () => Object.fromEntries(OPS_FIELDS.map((k) => [k, fn[k] ?? ""])) as Record<string, string | number>
  const [v, setV] = useState(initial)
  const dirty = OPS_FIELDS.some((k) => String(v[k] ?? "") !== String(fn[k] ?? ""))
  const set = (k: string) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value })
  return (
    <Card>
      <CardHeader><CardTitle>{translate("Engineering & HR")}</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label={translate("WiFi network")}><input className={inputCls} value={v.wifi_ssid} onChange={set("wifi_ssid")} /></Field>
          <Field label={translate("WiFi password / coupons")}><input className={inputCls} value={v.wifi_password} onChange={set("wifi_password")} /></Field>
          <Field label={translate("Speed test (Mbps)")}><input type="number" min={0} className={inputCls} value={v.speed_test_mbps} onChange={set("speed_test_mbps")} /></Field>
          <Field label={translate("Extra staff (male)")}><input type="number" min={0} className={inputCls} value={v.staff_male} onChange={set("staff_male")} /></Field>
          <Field label={translate("Extra staff (female)")}><input type="number" min={0} className={inputCls} value={v.staff_female} onChange={set("staff_female")} /></Field>
          <Field label={translate("Bar setup")}>
            <select className={inputCls} value={v.bar_setup} onChange={set("bar_setup")}>
              <option value="">-</option>
              <option value="No">{translate("No")}</option>
              <option value="Yes">{translate("Yes")}</option>
            </select>
          </Field>
        </div>
        <Field label={translate("AV & engineering notes")} hint={translate("AC set point, projector and HDMI check, microphones")}>
          <textarea rows={2} className={inputCls} value={v.av_notes} onChange={set("av_notes")} />
        </Field>
        {dirty ? (
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setV(initial())}>{translate("Discard")}</Button>
            <Button disabled={busy} onClick={() => act(() => banquet.update(fn.name, Object.fromEntries(
              OPS_FIELDS.map((k) => [k, ["speed_test_mbps", "staff_male", "staff_female"].includes(k)
                ? (v[k] === "" ? null : Number(v[k])) : (v[k] || null)]))))}>{translate("Save")}</Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}
