/*  Wake-up calls: what is still to ring (and the calls nobody answered, until
    someone has dealt with them) and the history. A missed call is red here and
    on the Phone board until it is marked handled. Backend: kamra.phones
    wakeups, add_wakeup, cancel_wakeup, mark_handled, stays_in_house. */

import { useCallback, useEffect, useState } from "react"
import { useSearchParams } from "react-router-dom"
import { Plus, Search } from "lucide-react"

import { Badge } from "../../components/ui/badge"
import { Button } from "../../components/ui/button"
import { DataTable, type Column } from "../../components/ui/data-table"
import { Sheet } from "../../components/ui/sheet"
import { useT } from "../../lib/i18n"
import { usePhonePerms } from "../../lib/phonePerms"
import { serverError } from "../../lib/resource"
import {
  ErrorNote, Field, PageHeader, Pills, WAKEUP_TONE, WakeupForm, inputCls, isOpenWakeup, phones, say, shortDate,
  useCancelWakeup, useLive, useMoment, usePhoneLabels,
} from "./shared"

interface Wakeup {
  name: string
  reservation: string
  room: string | null
  room_number: string | null
  guest_name: string | null
  wake_at: string
  repeat: string
  status: string
  attempts: number
  max_attempts: number
  next_attempt_at: string | null
  result_note: string | null
  alert: number
  source: string
  note: string | null
  owner: string
  handled_by: string | null
  handled_at: string | null
}

interface Stay {
  name: string
  guest_name: string | null
  room: string | null
  room_number: string | null
  status: string
  check_out_date: string
}

type View = "open" | "history"

const LIVE = ["Wake-up Call"]

export default function WakeupCalls() {
  const { t } = useT()
  const L = usePhoneLabels()
  const perms = usePhonePerms()
  const moment = useMoment()
  const [params, setParams] = useSearchParams()
  const view: View = params.get("view") === "history" ? "history" : "open"
  const [rows, setRows] = useState<Wakeup[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [handling, setHandling] = useState<Wakeup | null>(null)

  const load = useCallback(() => {
    phones<Wakeup[]>("wakeups", { view })
      .then((r) => {
        setRows(r)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [view])
  useLive(load, LIVE)
  const cancelling = useCancelWakeup(load)

  const columns: Column<Wakeup>[] = [
    { key: "room_number", label: t("Room"), render: (r) => <span className="font-semibold tabular-nums">{r.room_number ?? "-"}</span> },
    { key: "guest_name", label: t("Guest"), align: "left" },
    {
      key: "wake_at", label: t("Wake at"), align: "left",
      render: (r) => <span className="tabular-nums">{moment(r.wake_at)}</span>,
    },
    { key: "repeat", label: t("Repeat"), align: "left", value: (r) => say(L.repeat, r.repeat), render: (r) => say(L.repeat, r.repeat) },
    {
      key: "status", label: t("Status"), value: (r) => say(L.wakeup, r.status),
      render: (r) => <Badge tone={WAKEUP_TONE[r.status] ?? "zinc"}>{say(L.wakeup, r.status)}</Badge>,
    },
    { key: "attempts", label: t("Tries"), value: (r) => r.attempts, render: (r) => `${r.attempts}/${r.max_attempts}` },
    {
      key: "next_attempt_at", label: t("Next try"), align: "left",
      value: (r) => (isOpenWakeup(r.status) ? r.next_attempt_at : null),
      render: (r) => (isOpenWakeup(r.status) ? <span className="tabular-nums">{moment(r.next_attempt_at)}</span> : "-"),
    },
    {
      key: "result_note", label: t("Result"), align: "left",
      value: (r) => [r.result_note, r.handled_by && t("Handled by {who}", { who: r.handled_by })].filter(Boolean).join(" · "),
      render: (r) => (
        <div className="max-w-xs text-xs text-zinc-600">
          {r.result_note && <p>{r.result_note}</p>}
          {r.note && <p className="text-zinc-400">{r.note}</p>}
          {r.handled_by && (
            <p className="text-emerald-700">
              {t("Handled by {who}", { who: r.handled_by })}
              {r.handled_at && ` · ${moment(r.handled_at)}`}
            </p>
          )}
        </div>
      ),
    },
    {
      key: "owner", label: t("Set by"), align: "left",
      value: (r) => (r.source === "Desk" ? r.owner : say(L.source, r.source)),
      render: (r) => <span className="text-xs">{r.source === "Desk" ? r.owner : say(L.source, r.source)}</span>,
    },
    {
      key: "actions", label: "", noSort: true,
      render: (r) =>
        perms.handle && (r.alert || isOpenWakeup(r.status)) ? (
          <div className="flex justify-end gap-1.5">
            {r.alert ? (
              <Button className="px-2.5 py-1 text-xs" onClick={() => setHandling(r)}>
                {t("Mark handled")}
              </Button>
            ) : null}
            {isOpenWakeup(r.status) && (
              <Button
                variant="outline"
                className="px-2.5 py-1 text-xs"
                disabled={cancelling.busy === r.name}
                onClick={() => cancelling.cancel(r.name, r.room_number)}
              >
                {t("Cancel call")}
              </Button>
            )}
          </div>
        ) : null,
    },
  ]

  return (
    <div className="space-y-4">
      <PageHeader title={t("Wake-up calls")} description={t("Calls to ring a room at a set time. A call nobody answered stays red until someone has dealt with it.")}>
        {perms.handle && (
          <Button onClick={() => setAdding(true)}>
            <Plus className="size-4" aria-hidden />
            {t("Add wake-up call")}
          </Button>
        )}
      </PageHeader>

      <Pills
        value={view}
        onChange={(v) => setParams(v === "open" ? {} : { view: v }, { replace: true })}
        options={[
          { id: "open", label: t("Open") },
          { id: "history", label: t("History") },
        ]}
      />

      <ErrorNote error={error ?? cancelling.error} />

      <div className="rounded-xl border border-zinc-200 bg-white p-3 shadow-sm">
        {!rows ? (
          !error && <p className="py-8 text-center text-sm text-zinc-400">{t("Loading…")}</p>
        ) : (
          <DataTable
            id={`phones-wakeups-${view}`}
            exportName="wake-up-calls"
            columns={columns}
            rows={rows}
            rowKey={(r) => r.name}
            rowClass={(r) => (r.alert ? "bg-rose-50" : undefined)}
            empty={view === "open" ? t("No wake-up calls to make.") : t("No wake-up calls in the history yet.")}
          />
        )}
      </div>

      {adding && (
        <AddWakeup
          onClose={() => setAdding(false)}
          onSaved={() => {
            setAdding(false)
            load()
          }}
        />
      )}
      {handling && (
        <HandledSheet
          wakeup={handling}
          onClose={() => setHandling(null)}
          onDone={() => {
            setHandling(null)
            load()
          }}
        />
      )}
    </div>
  )
}

/** A stay from the house, then the time. */
function AddWakeup(props: { onClose: () => void; onSaved: () => void }) {
  const { t } = useT()
  const [query, setQuery] = useState("")
  const [stays, setStays] = useState<Stay[] | null>(null)
  const [picked, setPicked] = useState<Stay | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const timer = setTimeout(
      () =>
        phones<Stay[]>("stays_in_house", { query: query.trim() })
          .then((r) => {
            setStays(r)
            setError(null)
          })
          .catch((e) => setError(serverError(e))),
      query ? 250 : 0,
    )
    return () => clearTimeout(timer)
  }, [query])

  return (
    <Sheet title={t("Add wake-up call")} description={t("Pick the stay, then the time.")} onClose={props.onClose}>
      <div className="space-y-4">
        {picked ? (
          <>
            <div className="flex items-center justify-between gap-2 rounded-lg border border-zinc-200 px-3 py-2">
              <div className="min-w-0 text-sm">
                <p className="truncate font-medium text-zinc-900">{picked.guest_name}</p>
                <p className="text-xs text-zinc-500">
                  {picked.room_number ? t("Room {n}", { n: picked.room_number }) : t("No room yet")}
                  {" · "}
                  {t("Out {date}", { date: shortDate(picked.check_out_date) })}
                </p>
              </div>
              <Button variant="ghost" onClick={() => setPicked(null)}>
                {t("Change")}
              </Button>
            </div>
            <WakeupForm reservation={picked.name} onCancel={props.onClose} onSaved={props.onSaved} />
          </>
        ) : (
          <>
            <Field label={t("Guest")} hint={t("Type part of a guest's name or the stay number. Guests in the house and arriving are listed.")}>
              <span className="relative block">
                <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-zinc-400" aria-hidden />
                <input
                  className={`${inputCls} ps-9`}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={t("Search guests")}
                  autoFocus
                />
              </span>
            </Field>
            <ErrorNote error={error} />
            {!stays ? (
              !error && <p className="text-sm text-zinc-400">{t("Loading…")}</p>
            ) : stays.length === 0 ? (
              <p className="text-sm text-zinc-500">{t("No guest matches.")}</p>
            ) : (
              <ul className="divide-y divide-zinc-100 rounded-lg border border-zinc-200">
                {stays.map((s) => (
                  <li key={s.name}>
                    <button
                      type="button"
                      onClick={() => setPicked(s)}
                      className="flex w-full items-center justify-between gap-3 px-3 py-2 text-start hover:bg-zinc-50"
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-sm font-medium text-zinc-900">{s.guest_name}</span>
                        <span className="block text-xs text-zinc-500">
                          {s.room_number ? t("Room {n}", { n: s.room_number }) : t("No room yet")}
                          {" · "}
                          {t("Out {date}", { date: shortDate(s.check_out_date) })}
                        </span>
                      </span>
                      <Badge tone={s.status === "Checked In" ? "brand" : "sky"}>
                        {s.status === "Checked In" ? t("In house") : t("Arriving")}
                      </Badge>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </Sheet>
  )
}

/** A missed wake-up call someone has dealt with, and what they did. */
function HandledSheet(props: { wakeup: Wakeup; onClose: () => void; onDone: () => void }) {
  const { t } = useT()
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await phones("mark_handled", { wakeup: props.wakeup.name, note })
      props.onDone()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet
      title={t("Mark handled")}
      description={t("Room {n}, {guest}", { n: props.wakeup.room_number ?? "-", guest: props.wakeup.guest_name ?? "" })}
      onClose={props.onClose}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={props.onClose}>
            {t("Cancel")}
          </Button>
          <Button disabled={busy} onClick={save}>
            {busy ? t("Saving…") : t("Mark handled")}
          </Button>
        </div>
      }
    >
      <div className="space-y-4">
        <p className="text-sm text-zinc-600">
          {t("The call was not answered. Say what was done, so the next shift knows.")}
        </p>
        <Field label={t("What was done")}>
          <textarea
            className={inputCls}
            rows={3}
            maxLength={200}
            value={note}
            placeholder={t("For example: knocked on the door, the guest was up")}
            onChange={(e) => setNote(e.target.value)}
            autoFocus
          />
        </Field>
        <ErrorNote error={error} />
      </div>
    </Sheet>
  )
}
