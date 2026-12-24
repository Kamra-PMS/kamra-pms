/*  One room's phone, in a drawer over the Phone board: the guest and stay,
    what the phone may do (call permission, do not disturb, message waiting),
    the stay's wake-up calls and its calls. Every change goes through
    kamra.phones and reaches the phone system at once. */

import { useCallback, useState } from "react"
import { Link } from "react-router-dom"
import { Plus, RefreshCw } from "lucide-react"

import { Badge } from "../../components/ui/badge"
import { Button } from "../../components/ui/button"
import { Sheet } from "../../components/ui/sheet"
import { Switch } from "../../components/ui/switch"
import { useT } from "../../lib/i18n"
import { fmtAmount, useLocale } from "../../lib/money"
import { usePhonePerms } from "../../lib/phonePerms"
import { serverError } from "../../lib/resource"
import {
  CALL_TONE, ErrorNote, Field, Notice, SwitchRow, WAKEUP_TONE, WakeupForm, inputCls, isOpenWakeup, mmss, phones, say,
  useCancelWakeup, useLive, useMoment, usePhoneLabels,
} from "./shared"

interface RoomPhone {
  extension: {
    name: string
    extension: string
    room: string
    reservation: string | null
    guest_name: string | null
    call_permission: string | null
    dnd: number
    message_waiting: number
    apply_ok: number
    apply_message: string | null
    last_applied_at: string | null
    enabled: number
  }
  room_number: string
  levels: string[]
  wakeups: {
    name: string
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
  }[]
  calls: {
    name: string
    started_at: string
    number: string
    answered_seconds: number
    amount: number
    status: string
    status_note: string | null
  }[]
}

const LIVE = ["Phone Extension", "Wake-up Call", "Phone Call"]

export default function RoomPhonePanel(props: { room: string; onClose: () => void; onChanged: () => void }) {
  const { t } = useT()
  const L = usePhoneLabels()
  const perms = usePhonePerms()
  const moment = useMoment()
  useLocale()
  const [d, setD] = useState<RoomPhone | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [warning, setWarning] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState(false)

  const load = useCallback(() => {
    phones<RoomPhone>("room_phone", { room: props.room })
      .then((r) => {
        setD(r)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [props.room])
  useLive(load, LIVE)

  const changed = () => {
    load()
    props.onChanged()
  }
  const cancelling = useCancelWakeup(changed)

  /** Change the phone, then say if the phone system did not take it. */
  async function run(work: () => Promise<{ ok: boolean; message: string }>, done?: string) {
    setBusy(true)
    setError(null)
    setWarning(null)
    setNotice(null)
    try {
      const out = await work()
      if (out.ok) setNotice(done ?? null)
      else setWarning(t("Saved in Kamra, but the phone system did not take it: {message}", { message: out.message || t("no reason given") }))
      changed()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }
  const change = (values: Record<string, unknown>) =>
    run(() => phones<{ ok: boolean; message: string }>("set_room_phone", { room: props.room, ...values }))

  const ext = d?.extension
  const stay = !!ext?.reservation
  const canChange = perms.handle && stay && !busy

  return (
    <Sheet
      wide
      title={t("Room {n}", { n: d?.room_number ?? props.room.split("-").pop() ?? "" })}
      description={ext ? [ext.guest_name, t("Extension {n}", { n: ext.extension })].filter(Boolean).join(" · ") : undefined}
      onClose={props.onClose}
      footer={
        perms.handle && ext ? (
          <div className="flex justify-end">
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => run(() => phones<{ ok: boolean; message: string }>("resync_room", { room: props.room }), t("The room was sent to the phone system again."))}
            >
              <RefreshCw className="size-4" aria-hidden />
              {t("Resync this room")}
            </Button>
          </div>
        ) : undefined
      }
    >
      <div className="space-y-4">
        <ErrorNote error={error} />
        {warning && <Notice tone="amber">{warning}</Notice>}
        {notice && <Notice>{notice}</Notice>}
        {!d ? (
          !error && <p className="text-sm text-zinc-400">{t("Loading…")}</p>
        ) : (
          <>
            <section className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                {stay ? (
                  <>
                    <Badge tone="brand">{t("In house")}</Badge>
                    <Link
                      to={`/grc/${encodeURIComponent(ext!.reservation!)}`}
                      className="text-sm font-medium text-brand-700 underline underline-offset-2"
                    >
                      {t("Open stay {name}", { name: ext!.reservation! })}
                    </Link>
                  </>
                ) : (
                  <Badge tone="zinc">{t("Vacant")}</Badge>
                )}
                {!ext!.enabled && <Badge tone="amber">{t("Switched off")}</Badge>}
              </div>
              {!stay && (
                <p className="text-sm text-zinc-500">
                  {t("Nobody is in this room. Its phone only calls reception, the hotel's departments and the emergency numbers.")}
                </p>
              )}
              {ext!.last_applied_at && !ext!.apply_ok && (
                <Notice tone="amber">
                  {t("The phone system did not take this room: {message}", { message: ext!.apply_message || t("no reason given") })}
                </Notice>
              )}
            </section>

            <section className="space-y-3">
              <h3 className="text-sm font-semibold text-zinc-800">{t("What the phone may do")}</h3>
              <Field label={t("Call permission")}>
                <select
                  className={inputCls}
                  value={ext!.call_permission ?? ""}
                  disabled={!canChange}
                  onChange={(e) => change({ call_permission: e.target.value })}
                >
                  {!ext!.call_permission && <option value="" />}
                  {d.levels.map((l) => (
                    <option key={l} value={l}>{say(L.level, l)}</option>
                  ))}
                </select>
              </Field>
              <SwitchRow label={t("Do not disturb")} hint={t("The phone does not ring.")}>
                <Switch
                  on={!!ext!.dnd}
                  label={t("Do not disturb")}
                  disabled={!canChange}
                  onToggle={() => change({ dnd: ext!.dnd ? 0 : 1 })}
                />
              </SwitchRow>
              <SwitchRow label={t("Message waiting")} hint={t("The phone shows its message light.")}>
                <Switch
                  on={!!ext!.message_waiting}
                  label={t("Message waiting")}
                  disabled={!canChange}
                  onToggle={() => change({ message_waiting: ext!.message_waiting ? 0 : 1 })}
                />
              </SwitchRow>
            </section>

            <section className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-zinc-800">{t("Wake-up calls")}</h3>
                {perms.handle && stay && !adding && (
                  <Button variant="outline" onClick={() => setAdding(true)}>
                    <Plus className="size-4" aria-hidden />
                    {t("Add wake-up call")}
                  </Button>
                )}
              </div>
              {adding && stay && (
                <WakeupForm
                  reservation={ext!.reservation!}
                  onCancel={() => setAdding(false)}
                  onSaved={() => {
                    setAdding(false)
                    changed()
                  }}
                />
              )}
              <ErrorNote error={cancelling.error} />
              {d.wakeups.length === 0 ? (
                <p className="text-sm text-zinc-500">{t("No wake-up calls for this stay.")}</p>
              ) : (
                <ul className="divide-y divide-zinc-100 rounded-lg border border-zinc-200">
                  {d.wakeups.map((w) => (
                    <li key={w.name} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm">
                      <span className="font-medium tabular-nums">{moment(w.wake_at)}</span>
                      <Badge tone={WAKEUP_TONE[w.status] ?? "zinc"}>{say(L.wakeup, w.status)}</Badge>
                      <span className="text-xs text-zinc-500">
                        {say(L.repeat, w.repeat)}
                        {w.attempts > 0 && ` · ${t("{n} of {max} tries", { n: w.attempts, max: w.max_attempts })}`}
                        {w.note && ` · ${w.note}`}
                      </span>
                      {w.result_note && <span className="basis-full text-xs text-zinc-500">{w.result_note}</span>}
                      <span className="ms-auto flex items-center gap-2">
                        {w.alert ? (
                          <Link to="/phones/wakeups" className="text-xs font-medium text-rose-700 underline underline-offset-2">
                            {t("Missed: mark it handled")}
                          </Link>
                        ) : null}
                        {perms.handle && isOpenWakeup(w.status) && (
                          <Button
                            variant="ghost"
                            className="px-2 py-1 text-xs"
                            disabled={cancelling.busy === w.name}
                            onClick={() => cancelling.cancel(w.name, d.room_number)}
                          >
                            {t("Cancel call")}
                          </Button>
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="space-y-3">
              <h3 className="text-sm font-semibold text-zinc-800">{t("Calls of this stay")}</h3>
              {d.calls.length === 0 ? (
                <p className="text-sm text-zinc-500">{t("No calls yet.")}</p>
              ) : (
                <div className="overflow-x-auto rounded-lg border border-zinc-200">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-zinc-100 text-start text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                        <th className="px-3 py-2 text-start">{t("Time")}</th>
                        <th className="px-3 py-2 text-start">{t("Number")}</th>
                        <th className="px-3 py-2 text-end">{t("Duration")}</th>
                        <th className="px-3 py-2 text-end">{t("Amount")}</th>
                        <th className="px-3 py-2 text-start">{t("Status")}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-100">
                      {d.calls.map((c) => (
                        <tr key={c.name} title={c.status_note ?? undefined}>
                          <td className="px-3 py-2 tabular-nums">{moment(c.started_at)}</td>
                          <td className="px-3 py-2 tabular-nums">{c.number}</td>
                          <td className="px-3 py-2 text-end tabular-nums">{mmss(c.answered_seconds)}</td>
                          <td className="px-3 py-2 text-end tabular-nums">{fmtAmount(c.amount)}</td>
                          <td className="px-3 py-2">
                            <Badge tone={CALL_TONE[c.status] ?? "zinc"}>{say(L.call, c.status)}</Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )}
      </div>
    </Sheet>
  )
}
