/*  Calls and charges: the call log with what each call cost and where it
    went (the guest's bill, or waiting for a duty manager when the bill was
    already closed). Whoever may settle calls sees full numbers and can charge
    or waive a waiting or failed call. Backend: kamra.phones calls, settle_call. */

import { useCallback, useState } from "react"

import { Badge } from "../../components/ui/badge"
import { Button } from "../../components/ui/button"
import { DataTable, type Column } from "../../components/ui/data-table"
import { Sheet } from "../../components/ui/sheet"
import { useT } from "../../lib/i18n"
import { fmtMoney, useLocale } from "../../lib/money"
import { usePhonePerms } from "../../lib/phonePerms"
import { serverError } from "../../lib/resource"
import { todayPlus } from "../../lib/stay"
import {
  CALL_TONE, ErrorNote, Field, Notice, PageHeader, inputCls, mmss, phones, say, useLive, useMoment, usePhoneLabels,
} from "./shared"

interface Call {
  name: string
  started_at: string
  extension: string | null
  room: string | null
  room_number: string | null
  guest_name: string | null
  direction: string
  number: string
  zone: string | null
  answered_seconds: number
  amount: number
  status: string
  status_note: string | null
}

const LIVE = ["Phone Call"]
const STATUSES = ["Waiting", "Failed", "To post", "Posted", "Waived", "Not charged"]
// the server shows the newest 300 calls
const LIMIT = 300

export default function PhoneCalls() {
  const { t } = useT()
  const L = usePhoneLabels()
  const perms = usePhonePerms()
  const moment = useMoment()
  useLocale()
  const [status, setStatus] = useState("")
  const [from, setFrom] = useState(todayPlus(-7))
  const [to, setTo] = useState(todayPlus(0))
  const [rows, setRows] = useState<Call[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [waiving, setWaiving] = useState<Call | null>(null)

  const load = useCallback(() => {
    phones<Call[]>("calls", { status: status || undefined, date_from: from || undefined, date_to: to || undefined })
      .then((r) => {
        setRows(r)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [status, from, to])
  useLive(load, LIVE)

  async function charge(c: Call) {
    if (!window.confirm(t("Charge {amount} for this call? It goes to the guest's bill, or to an extra bill if the guest has left.", { amount: fmtMoney(c.amount) }))) return
    setBusy(c.name)
    setError(null)
    setNotice(null)
    try {
      const out = await phones<{ ok: boolean; message: string }>("settle_call", { phone_call: c.name, action: "charge" })
      if (out.ok) setNotice(t("The call was charged."))
      else setError(t("The charge did not go through: {message}", { message: out.message || t("no reason given") }))
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(null)
    }
  }

  const columns: Column<Call>[] = [
    { key: "started_at", label: t("Time"), align: "left", render: (r) => <span className="tabular-nums">{moment(r.started_at)}</span> },
    { key: "room_number", label: t("Room"), render: (r) => <span className="font-semibold tabular-nums">{r.room_number ?? "-"}</span> },
    { key: "guest_name", label: t("Guest"), align: "left" },
    { key: "number", label: t("Number"), align: "left", render: (r) => <span className="tabular-nums">{r.number}</span> },
    { key: "zone", label: t("Zone"), align: "left", value: (r) => say(L.zone, r.zone), render: (r) => say(L.zone, r.zone) },
    { key: "answered_seconds", label: t("Duration"), align: "right", value: (r) => r.answered_seconds, render: (r) => mmss(r.answered_seconds) },
    { key: "amount", label: t("Amount"), align: "right", value: (r) => r.amount, render: (r) => fmtMoney(r.amount) },
    {
      key: "status", label: t("Status"), align: "left", value: (r) => say(L.call, r.status),
      render: (r) => (
        <div className="max-w-xs">
          <Badge tone={CALL_TONE[r.status] ?? "zinc"}>{say(L.call, r.status)}</Badge>
          {r.status_note && <p className="mt-1 text-xs text-zinc-500">{r.status_note}</p>}
        </div>
      ),
    },
    { key: "direction", label: t("Direction"), align: "left", hidden: true, value: (r) => say(L.direction, r.direction), render: (r) => say(L.direction, r.direction) },
    { key: "extension", label: t("Extension"), align: "left", hidden: true },
    {
      key: "actions", label: "", noSort: true,
      render: (r) =>
        perms.settle && (r.status === "Waiting" || r.status === "Failed") ? (
          <div className="flex justify-end gap-1.5">
            <Button className="px-2.5 py-1 text-xs" disabled={busy === r.name} onClick={() => charge(r)}>
              {t("Charge")}
            </Button>
            <Button variant="outline" className="px-2.5 py-1 text-xs" disabled={busy === r.name} onClick={() => setWaiving(r)}>
              {t("Waive")}
            </Button>
          </div>
        ) : null,
    },
  ]

  return (
    <div className="space-y-4">
      <PageHeader
        title={t("Calls and charges")}
        description={t("Calls from the rooms and what they cost. A charge whose bill was closed waits here for a decision.")}
      />

      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("Status")} className="w-52">
          <select className={inputCls} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">{t("All statuses")}</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>{say(L.call, s)}</option>
            ))}
          </select>
        </Field>
        <Field label={t("From")} className="w-44">
          <input type="date" className={inputCls} value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} />
        </Field>
        <Field label={t("To")} className="w-44">
          <input type="date" className={inputCls} value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} />
        </Field>
      </div>

      <ErrorNote error={error} />
      {notice && <Notice>{notice}</Notice>}
      {rows && rows.length >= LIMIT && (
        <Notice tone="amber">{t("The latest {n} calls are shown. Narrow the dates to see others.", { n: LIMIT })}</Notice>
      )}

      <div className="rounded-xl border border-zinc-200 bg-white p-3 shadow-sm">
        {!rows ? (
          !error && <p className="py-8 text-center text-sm text-zinc-400">{t("Loading…")}</p>
        ) : (
          <DataTable
            id="phones-calls"
            exportName="calls"
            columns={columns}
            rows={rows}
            rowKey={(r) => r.name}
            rowClass={(r) => (r.status === "Waiting" ? "bg-amber-50" : undefined)}
            empty={t("No calls match.")}
          />
        )}
      </div>

      {waiving && (
        <WaiveSheet
          call={waiving}
          onClose={() => setWaiving(null)}
          onDone={() => {
            setWaiving(null)
            setNotice(t("The call was waived."))
            load()
          }}
        />
      )}
    </div>
  )
}

/** A call the guest will not pay for: the reason is kept with it. */
function WaiveSheet(props: { call: Call; onClose: () => void; onDone: () => void }) {
  const { t } = useT()
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await phones("settle_call", { phone_call: props.call.name, action: "waive", note })
      props.onDone()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet
      title={t("Waive this call")}
      description={t("{guest}, room {n}, {amount}", {
        guest: props.call.guest_name ?? "",
        n: props.call.room_number ?? "-",
        amount: fmtMoney(props.call.amount),
      })}
      onClose={props.onClose}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={props.onClose}>
            {t("Cancel")}
          </Button>
          <Button disabled={busy || !note.trim()} onClick={save}>
            {busy ? t("Saving…") : t("Waive")}
          </Button>
        </div>
      }
    >
      <div className="space-y-4">
        <Field label={t("Why is it waived?")}>
          <textarea
            className={inputCls}
            rows={3}
            maxLength={300}
            value={note}
            placeholder={t("For example: the guest was cut off twice")}
            onChange={(e) => setNote(e.target.value)}
            autoFocus
          />
        </Field>
        <ErrorNote error={error} />
      </div>
    </Sheet>
  )
}
