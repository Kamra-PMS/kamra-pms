/*  What the Phones screens share: the calls to kamra.phones, who may do what,
    live updates, the words for stored values (so the translation catalogue
    sees them), dates and the small form pieces. The back end is
    kamra/phones.py; the design is docs/hotel-phones.md. */

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react"

import { Button } from "../../components/ui/button"
import { call, getCurrentProperty } from "../../lib/api"
import { t as translate, uiDateLocale, useT, useUILanguage } from "../../lib/i18n"
import { momentParts } from "../../lib/localDates"
import { subscribeRealtime } from "../../lib/realtime"
import { serverError } from "../../lib/resource"
import { isoDate, todayPlus } from "../../lib/stay"
import { cn } from "../../lib/utils"

/** One call to kamra.phones for the property on screen. */
export const phones = <T,>(method: string, params: Record<string, unknown> = {}) =>
  call<T>(`kamra.phones.${method}`, { property: getCurrentProperty(), ...params })

// --- live updates ----------------------------------------------------------

/** Load now, and again whenever one of these doctypes changes on this
 *  property (a 60 s poll when the socket is down). `doctypes` is a constant. */
export function useLive(load: () => void, doctypes: readonly string[]) {
  useEffect(() => {
    load()
    return subscribeRealtime(load, {
      filter: (e) =>
        !!e.doctype && doctypes.includes(e.doctype) && (!e.property || e.property === getCurrentProperty()),
      fallbackMs: 60_000,
    })
  }, [load, doctypes])
}

// --- stored values, in words -----------------------------------------------

/** The four call permissions, as stored (kamra.pbx LEVELS). */
export const LEVELS = ["Internal only", "Local", "National", "International"]
export const REPEATS = ["Once", "Daily until check-out"]

type Words = Record<string, string>

/** The words for every stored value. The literals live here so the
 *  translation catalogue finds them. */
export function usePhoneLabels() {
  const { t } = useT()
  return useMemo(
    () => ({
      level: {
        "Internal only": t("Internal only"),
        Local: t("Local"),
        National: t("National"),
        International: t("International"),
      } as Words,
      repeat: { Once: t("Once"), "Daily until check-out": t("Daily until check-out") } as Words,
      wakeup: {
        Pending: t("Booked"),
        Calling: t("Calling"),
        Answered: t("Answered"),
        "No answer": t("No answer"),
        Busy: t("Busy"),
        Failed: t("Failed"),
        Cancelled: t("Cancelled"),
      } as Words,
      call: {
        "Not charged": t("Not charged"),
        "To post": t("To post"),
        Posted: t("Charged"),
        Waiting: t("Waiting for a decision"),
        Waived: t("Waived"),
        Failed: t("Failed"),
      } as Words,
      direction: { Outgoing: t("Outgoing"), Incoming: t("Incoming"), Internal: t("Internal") } as Words,
      zone: {
        Fixed: t("Fixed"),
        Mobile: t("Mobile"),
        "Toll-free": t("Toll-free"),
        Premium: t("Premium"),
        "Other national": t("Other national"),
        International: t("International"),
        Unknown: t("Unknown"),
      } as Words,
      kind: { Room: t("Room"), Staff: t("Staff"), Department: t("Department") } as Words,
      ring: { "Ring all": t("Ring all"), "In order": t("In order") } as Words,
      source: { Desk: t("Front desk"), Guest: t("Guest"), Phone: t("Room phone"), API: t("Another system") } as Words,
    }),
    [t],
  )
}

export const say = (words: Words, value?: string | null) => (value ? (words[value] ?? value) : "")

export type Tone = "green" | "amber" | "rose" | "sky" | "zinc"

export const WAKEUP_TONE: Record<string, Tone> = {
  Pending: "sky",
  Calling: "amber",
  Answered: "green",
  "No answer": "amber",
  Busy: "amber",
  Failed: "rose",
  Cancelled: "zinc",
}

export const CALL_TONE: Record<string, Tone> = {
  "Not charged": "zinc",
  "To post": "sky",
  Posted: "green",
  Waiting: "amber",
  Waived: "zinc",
  Failed: "rose",
}

/** A wake-up call that is still to be made. */
export const isOpenWakeup = (status: string) => status === "Pending" || status === "Calling"

// --- dates -----------------------------------------------------------------

/** A server moment (the property's own clock) as "16 Dec, 08:30"; with
 *  `short`, just the time when it is today. */
export function useMoment() {
  const lang = useUILanguage()
  return useCallback(
    (value?: string | null, short = false) => {
      const parts = momentParts(value, lang)
      if (!parts) return ""
      if (short && (value ?? "").slice(0, 10) === isoDate(new Date())) return parts.time
      return `${parts.date}, ${parts.time}`
    },
    [lang],
  )
}

/** A calendar date ("2026-12-17") as "17 Dec". */
export const shortDate = (date?: string | null) =>
  date ? new Date(`${date.slice(0, 10)}T00:00:00`).toLocaleDateString(uiDateLocale(undefined), { day: "numeric", month: "short" }) : ""

/** Answered seconds as m:ss. */
export const mmss = (seconds: number | null | undefined) => {
  const s = Math.max(Number(seconds) || 0, 0)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`
}

// --- small pieces ----------------------------------------------------------

export const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

export function Field(props: { label: string; hint?: string; children: ReactNode; className?: string }) {
  return (
    <label className={cn("block", props.className)}>
      <span className="mb-1.5 block text-sm font-medium text-zinc-600">{props.label}</span>
      {props.children}
      {props.hint && <span className="mt-1 block text-xs text-zinc-500">{props.hint}</span>}
    </label>
  )
}

/** A line with a name on the left and its switch on the right. */
export function SwitchRow(props: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <div className="min-w-0">
        <p className="text-sm font-medium text-zinc-700">{props.label}</p>
        {props.hint && <p className="text-xs text-zinc-500">{props.hint}</p>}
      </div>
      {props.children}
    </div>
  )
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null
  return (
    <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
      {translate(error)}
    </div>
  )
}

export function Notice(props: { children: ReactNode; tone?: "green" | "amber" }) {
  return (
    <div
      role="status"
      className={cn(
        "rounded-lg border px-3 py-2 text-sm",
        props.tone === "amber"
          ? "border-amber-200 bg-amber-50 text-amber-800"
          : "border-emerald-200 bg-emerald-50 text-emerald-800",
      )}
    >
      {props.children}
    </div>
  )
}

export function PageHeader(props: { title: string; description?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold text-zinc-900">{props.title}</h1>
        {props.description && <p className="mt-0.5 text-sm text-zinc-500">{props.description}</p>}
      </div>
      {props.children && <div className="flex flex-wrap items-center gap-2">{props.children}</div>}
    </div>
  )
}

/** The pill tabs of Tickets: one view at a time. */
export function Pills<V extends string>(props: {
  value: V
  onChange: (v: V) => void
  options: { id: V; label: string }[]
}) {
  return (
    <div className="flex flex-wrap gap-1.5" role="tablist">
      {props.options.map((o) => (
        <button
          key={o.id}
          role="tab"
          aria-selected={props.value === o.id}
          onClick={() => props.onChange(o.id)}
          className={cn(
            "rounded-full border px-3 py-1 text-sm",
            props.value === o.id
              ? "border-brand-600 bg-brand-50 text-brand-700"
              : "border-zinc-200 text-zinc-600 hover:bg-zinc-50",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

/** Wake-up times are set to the five minutes, as a clock radio would be. */
const HOURS = Array.from({ length: 24 }, (_, h) => String(h).padStart(2, "0"))
const MINUTES = Array.from({ length: 12 }, (_, m) => String(m * 5).padStart(2, "0"))

/** Book a wake-up call for one stay: date and time on the property's clock,
 *  once or every day until check-out, and a note. */
export function WakeupForm(props: { reservation: string; onSaved: () => void; onCancel: () => void }) {
  const { t } = useT()
  const L = usePhoneLabels()
  const [date, setDate] = useState(todayPlus(1))
  const [hour, setHour] = useState("07")
  const [minute, setMinute] = useState("00")
  const [repeat, setRepeat] = useState(REPEATS[0])
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await phones("add_wakeup", {
        reservation: props.reservation,
        wake_at: `${date} ${hour}:${minute}:00`,
        repeat,
        note,
      })
      props.onSaved()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3 rounded-lg border border-zinc-200 bg-zinc-50 p-4">
      <div className="grid grid-cols-2 gap-3">
        <Field label={t("Date")}>
          <input type="date" className={inputCls} value={date} min={todayPlus(0)} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <div>
          <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Time")}</span>
          <div className="flex items-center gap-1.5">
            <select className={inputCls} value={hour} aria-label={t("Hour")} onChange={(e) => setHour(e.target.value)}>
              {HOURS.map((h) => (
                <option key={h} value={h}>{h}</option>
              ))}
            </select>
            <span aria-hidden>:</span>
            <select className={inputCls} value={minute} aria-label={t("Minute")} onChange={(e) => setMinute(e.target.value)}>
              {MINUTES.map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
          </div>
        </div>
      </div>
      <Field label={t("Repeat")}>
        <select className={inputCls} value={repeat} onChange={(e) => setRepeat(e.target.value)}>
          {REPEATS.map((r) => (
            <option key={r} value={r}>{say(L.repeat, r)}</option>
          ))}
        </select>
      </Field>
      <Field label={t("Note")}>
        <input
          className={inputCls}
          maxLength={200}
          value={note}
          placeholder={t("Optional")}
          onChange={(e) => setNote(e.target.value)}
        />
      </Field>
      <ErrorNote error={error} />
      <div className="flex gap-2">
        <Button disabled={busy || !date} onClick={save}>
          {busy ? t("Saving…") : t("Add wake-up call")}
        </Button>
        <Button variant="ghost" onClick={props.onCancel}>
          {t("Cancel")}
        </Button>
      </div>
    </div>
  )
}

/** Cancel a wake-up call that is still to be made, after asking. */
export function useCancelWakeup(onDone: () => void) {
  const { t } = useT()
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const cancel = async (wakeup: string, room?: string | null) => {
    if (!window.confirm(room ? t("Cancel the wake-up call for room {n}?", { n: room }) : t("Cancel this wake-up call?"))) return
    setBusy(wakeup)
    setError(null)
    try {
      await phones("cancel_wakeup", { wakeup })
      onDone()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(null)
    }
  }
  return { cancel, busy, error }
}
