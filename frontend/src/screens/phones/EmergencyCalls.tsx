/*  Emergency calls: every call to an emergency number, who has acknowledged
    it and what was done. An unacknowledged one also shows as an alert on
    every screen (components/PhoneEmergencyAlert). Backend: kamra.phones
    emergencies, acknowledge. */

import { useCallback, useState } from "react"
import { useSearchParams } from "react-router-dom"

import { Badge } from "../../components/ui/badge"
import { Button } from "../../components/ui/button"
import { DataTable, type Column } from "../../components/ui/data-table"
import { Sheet } from "../../components/ui/sheet"
import { useT } from "../../lib/i18n"
import { serverError } from "../../lib/resource"
import { ErrorNote, Field, PageHeader, Pills, inputCls, phones, useLive, useMoment } from "./shared"

export interface Emergency {
  name: string
  started_at: string
  extension: string | null
  room: string | null
  room_number: string | null
  reservation: string | null
  guest_name: string | null
  number: string | null
  acknowledged_by: string | null
  acknowledged_at: string | null
  note: string | null
}

const LIVE = ["Phone Emergency Call"]

export default function EmergencyCalls() {
  const { t } = useT()
  const moment = useMoment()
  const [params, setParams] = useSearchParams()
  const view = params.get("view") === "all" ? "all" : "open"
  const [rows, setRows] = useState<Emergency[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [acknowledging, setAcknowledging] = useState<Emergency | null>(null)

  const load = useCallback(() => {
    phones<Emergency[]>("emergencies", { open_only: view === "open" ? 1 : 0 })
      .then((r) => {
        setRows(r)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [view])
  useLive(load, LIVE)

  const columns: Column<Emergency>[] = [
    { key: "started_at", label: t("Time"), align: "left", render: (r) => <span className="tabular-nums">{moment(r.started_at)}</span> },
    { key: "room_number", label: t("Room"), render: (r) => <span className="font-semibold tabular-nums">{r.room_number ?? r.extension ?? "-"}</span> },
    { key: "guest_name", label: t("Guest"), align: "left" },
    { key: "number", label: t("Number dialled"), align: "left", render: (r) => <span className="tabular-nums">{r.number ?? "-"}</span> },
    {
      key: "acknowledged_by", label: t("Acknowledged by"), align: "left",
      render: (r) =>
        r.acknowledged_by ? (
          <div className="text-xs">
            <p className="text-sm">{r.acknowledged_by}</p>
            <p className="tabular-nums text-zinc-500">{moment(r.acknowledged_at)}</p>
          </div>
        ) : (
          <Badge tone="rose">{t("Not acknowledged")}</Badge>
        ),
    },
    { key: "note", label: t("What was done"), align: "left", render: (r) => <span className="text-xs text-zinc-600">{r.note}</span> },
    {
      key: "actions", label: "", noSort: true,
      render: (r) =>
        r.acknowledged_by ? null : (
          <div className="flex justify-end">
            <Button className="px-2.5 py-1 text-xs" onClick={() => setAcknowledging(r)}>
              {t("Acknowledge")}
            </Button>
          </div>
        ),
    },
  ]

  return (
    <div className="space-y-4">
      <PageHeader
        title={t("Emergency calls")}
        description={t("Calls to an emergency number. The desk is alerted at once, and the alert stays until someone acknowledges it.")}
      />

      <Pills
        value={view}
        onChange={(v) => setParams(v === "open" ? {} : { view: v }, { replace: true })}
        options={[
          { id: "open", label: t("Not acknowledged") },
          { id: "all", label: t("All") },
        ]}
      />

      <ErrorNote error={error} />

      <div className="rounded-xl border border-zinc-200 bg-white p-3 shadow-sm">
        {!rows ? (
          !error && <p className="py-8 text-center text-sm text-zinc-400">{t("Loading…")}</p>
        ) : (
          <DataTable
            id="phones-emergency"
            exportName="emergency-calls"
            columns={columns}
            rows={rows}
            rowKey={(r) => r.name}
            rowClass={(r) => (r.acknowledged_by ? undefined : "bg-rose-50")}
            empty={view === "open" ? t("No emergency call is waiting.") : t("No emergency calls yet.")}
          />
        )}
      </div>

      {acknowledging && (
        <AcknowledgeSheet
          call={acknowledging}
          onClose={() => setAcknowledging(null)}
          onDone={() => {
            setAcknowledging(null)
            load()
          }}
        />
      )}
    </div>
  )
}

/** Say what was done about the call, and take it off every screen. */
function AcknowledgeSheet(props: { call: Emergency; onClose: () => void; onDone: () => void }) {
  const { t } = useT()
  const moment = useMoment()
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await phones("acknowledge", { emergency_call: props.call.name, note })
      props.onDone()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet
      title={t("Acknowledge emergency call")}
      description={[
        props.call.room_number ? t("Room {n}", { n: props.call.room_number }) : null,
        props.call.guest_name,
        moment(props.call.started_at),
      ].filter(Boolean).join(" · ")}
      onClose={props.onClose}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={props.onClose}>
            {t("Cancel")}
          </Button>
          <Button disabled={busy} onClick={save}>
            {busy ? t("Saving…") : t("Acknowledge")}
          </Button>
        </div>
      }
    >
      <div className="space-y-4">
        <Field label={t("What was done")}>
          <textarea
            className={inputCls}
            rows={3}
            maxLength={300}
            value={note}
            placeholder={t("For example: staff sent to the room, the guest is safe")}
            onChange={(e) => setNote(e.target.value)}
            autoFocus
          />
        </Field>
        <ErrorNote error={error} />
      </div>
    </Sheet>
  )
}
