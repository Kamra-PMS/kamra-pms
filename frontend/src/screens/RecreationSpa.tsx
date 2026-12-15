/** Recreation (#877): each therapist's day, a therapist's treatments and
 *  working week, and a member's family and transfer. The server refuses a
 *  booking outside a therapist's hours, on a break or on a day off. */

import { useEffect, useState } from "react"
import { call, serverError } from "../lib/api"
import { uiDateLocale, useT } from "../lib/i18n"

export interface HourRow {
  kind: "Work" | "Break" | "Day off"; weekday: string | null; on_date: string | null
  starts: string | null; ends: string | null
}
export interface Treatment {
  name: string; treatment_name: string; duration: number; price: number; facility: string | null
  category: string | null; kind: string | null; includes: string[]
}
export interface Therapist { name: string; therapist_name: string; skills: string[]; hours: HourRow[] }
interface Appointment { name: string; starts_at: string; ends_at: string; who: string; room: string; status: string; treatment: string }
interface TherapistDayRow {
  therapist: string; therapist_name: string; off: boolean; hours: string[] | null; breaks: string[]
  appointments: Appointment[]
}
export interface MemberInfo {
  name: string; status: string; holder?: string | null; members?: string[]; member_ids?: string[]; company?: string | null
}
type Run = (fn: () => Promise<unknown>) => Promise<boolean>

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
/** The weekday's name in the UI language (1 Jan 2024 was a Monday). */
const dayName = (w: string) => new Date(Date.UTC(2024, 0, 1 + WEEKDAYS.indexOf(w)))
  .toLocaleDateString(uiDateLocale("en-GB"), { weekday: "long", timeZone: "UTC" })
const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
const card = "space-y-2 rounded-2xl border border-zinc-200 bg-white p-4"
const secondary = "rounded-lg border border-zinc-300 px-3 py-2 text-sm disabled:opacity-50"

/** Each therapist's day: off, working hours, breaks and appointments. */
export function TherapistDay({ property, day, onError, refresh = 0 }: {
  property: string; day: string; onError: (e: string) => void; refresh?: number
}) {
  const { t } = useT()
  const [rows, setRows] = useState<TherapistDayRow[]>([])
  useEffect(() => {
    call<TherapistDayRow[]>("kamra.recreation.therapist_day", { property, day })
      .then(setRows).catch((e) => onError(serverError(e)))
  }, [property, day, onError, refresh])
  if (!rows.length) return <p className="text-sm text-zinc-400">{t("No therapists yet.")}</p>
  return (
    <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
      {rows.map((r) => (
        <div key={r.therapist} className="rounded-2xl border border-zinc-200 bg-white p-3 text-sm">
          <div className="font-medium">{r.therapist_name}</div>
          <div className="text-xs text-zinc-500">
            {r.off ? t("Day off")
              : r.hours === null ? t("No set hours")
              : r.hours.length ? t("Works {v0}", { v0: r.hours.join(", ") }) : t("Not working today")}
            {!r.off && r.breaks.length > 0 && ` · ${t("Breaks {v0}", { v0: r.breaks.join(", ") })}`}
          </div>
          <ul className="mt-2 space-y-1">
            {r.appointments.map((a) => (
              <li key={a.name} className="rounded-lg bg-zinc-50 px-2 py-1">
                <span className="tabular-nums">{a.starts_at.slice(11, 16)}-{a.ends_at.slice(11, 16)}</span> · {a.who}
                <span className="text-zinc-500"> · {a.treatment || t("Session")} · {a.room} · {t(a.status)}</span>
              </li>
            ))}
            {!r.appointments.length && !r.off && <li className="text-zinc-400">{t("No appointments.")}</li>}
          </ul>
        </div>
      ))}
    </div>
  )
}

/** A therapist's treatments (none ticked: every one) and their week:
 *  working hours, breaks and days off. */
export function TherapistSetup({ property, therapists, treatments, run, busy }: {
  property: string; therapists: Therapist[]; treatments: Treatment[]; run: Run; busy: boolean
}) {
  const { t } = useT()
  const [pick, setPick] = useState(therapists[0]?.name ?? "")
  const th = therapists.find((x) => x.name === pick)
  const [skills, setSkills] = useState<string[]>([])
  const [hours, setHours] = useState<HourRow[]>([])
  const [row, setRow] = useState<HourRow>({ kind: "Work", weekday: null, on_date: null, starts: "09:00", ends: "17:00" })
  useEffect(() => {
    setSkills(th?.skills ?? [])
    setHours(th?.hours ?? [])
  }, [th])
  if (!th) return null
  const when = (h: HourRow) => h.on_date ?? (h.weekday ? dayName(h.weekday) : t("Every day"))
  const kindLabel = (k: HourRow["kind"]) => k === "Work" ? t("Work") : k === "Break" ? t("Break") : t("Day off")
  return (
    <div className={card + " text-sm"}>
      <h2 className="font-semibold">{t("Therapist's treatments and week")}</h2>
      <select className={inputCls} value={pick} onChange={(e) => setPick(e.target.value)} aria-label={t("Therapist")}>
        {therapists.map((x) => <option key={x.name} value={x.name}>{x.therapist_name}</option>)}
      </select>
      <fieldset className="flex flex-wrap gap-3">
        <legend className="mb-1 text-zinc-500">{t("Gives (none ticked: every treatment)")}</legend>
        {treatments.filter((x) => x.kind !== "Add-on").map((x) => (
          <label key={x.name} className="flex items-center gap-1.5">
            <input type="checkbox" checked={skills.includes(x.name)}
              onChange={(e) => setSkills((cur) => e.target.checked ? [...cur, x.name] : cur.filter((s) => s !== x.name))} />
            {x.treatment_name}
          </label>
        ))}
      </fieldset>
      <ul className="divide-y divide-zinc-100">
        {hours.map((h, i) => (
          <li key={i} className="flex items-center justify-between py-1.5">
            <span>{kindLabel(h.kind)} · {when(h)}{h.kind !== "Day off" ? ` · ${h.starts ?? "00:00"}-${h.ends ?? "24:00"}` : ""}</span>
            <button type="button" className="underline" onClick={() => setHours(hours.filter((_, j) => j !== i))}>{t("Remove")}</button>
          </li>
        ))}
        {!hours.length && <li className="py-1.5 text-zinc-400">{t("No set hours: books at any time the room is open.")}</li>}
      </ul>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
        <select className={inputCls} value={row.kind} aria-label={t("Kind")}
          onChange={(e) => setRow({ ...row, kind: e.target.value as HourRow["kind"] })}>
          {(["Work", "Break", "Day off"] as const).map((k) => <option key={k} value={k}>{kindLabel(k)}</option>)}
        </select>
        <select className={inputCls} value={row.weekday ?? ""} aria-label={t("Weekday")}
          onChange={(e) => setRow({ ...row, weekday: e.target.value || null })}>
          <option value="">{t("Every day")}</option>
          {WEEKDAYS.map((w) => <option key={w} value={w}>{dayName(w)}</option>)}
        </select>
        <input type="date" className={inputCls} value={row.on_date ?? ""} aria-label={t("One date only")}
          onChange={(e) => setRow({ ...row, on_date: e.target.value || null })} />
        {row.kind !== "Day off" && (
          <>
            <input type="time" className={inputCls} value={row.starts ?? ""} aria-label={t("From")}
              onChange={(e) => setRow({ ...row, starts: e.target.value || null })} />
            <input type="time" className={inputCls} value={row.ends ?? ""} aria-label={t("To")}
              onChange={(e) => setRow({ ...row, ends: e.target.value || null })} />
          </>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={secondary} onClick={() => setHours([...hours, row])}>{t("Add to the week")}</button>
        <button type="button" disabled={busy} className={secondary}
          onClick={() => void run(() => call("kamra.recreation.save_therapist", {
            property, name: th.name, therapist_name: th.therapist_name,
            skills: JSON.stringify(skills), hours: JSON.stringify(hours),
          }))}>
          {t("Save")}
        </button>
      </div>
    </div>
  )
}

/** Who a membership covers, plus adding and removing family members and
 *  (managers) transferring it to another customer. */
export function MemberActions({ m, customers, admin, busy, act, note }: {
  m: MemberInfo; customers: { name: string; full_name: string }[]; admin: boolean; busy: boolean
  act: (method: string, args: Record<string, unknown>) => Promise<boolean>; note: string
}) {
  const { t } = useT()
  const [person, setPerson] = useState("")
  if (m.status !== "Active" && m.status !== "Frozen") return null
  const ids = m.member_ids ?? []
  return (
    <div className="mt-1 space-y-1 text-xs text-zinc-600">
      {m.holder && <p>{t("Shared membership held by {v0}", { v0: m.holder })}</p>}
      {m.company && <p>{t("Billed to {v0}", { v0: m.company })}</p>}
      {(m.members ?? []).length > 0 && (
        <p className="flex flex-wrap gap-2">
          {t("Family")}:
          {(m.members ?? []).map((n, i) => (
            <span key={ids[i]}>
              {n}{" "}
              {!m.holder && (
                <button type="button" disabled={busy} className="underline"
                  onClick={() => void act("remove_family_member", { membership: m.name, customer: ids[i], note })}>
                  {t("Remove")}
                </button>
              )}
            </span>
          ))}
        </p>
      )}
      {!m.holder && (
        <div className="flex flex-wrap items-center gap-2">
          <select className={inputCls + " max-w-56"} value={person} onChange={(e) => setPerson(e.target.value)} aria-label={t("Customer")}>
            <option value="">{t("Another customer")}</option>
            {customers.map((c) => <option key={c.name} value={c.name}>{c.full_name}</option>)}
          </select>
          <button type="button" disabled={busy || !person} className="underline"
            onClick={() => void act("add_family_member", { membership: m.name, customer: person, note })}>
            {t("Add to family")}
          </button>
          {admin && (
            <button type="button" disabled={busy || !person} className="underline"
              onClick={() => void act("transfer_membership", { membership: m.name, customer: person, note })}>
              {t("Transfer to them")}
            </button>
          )}
        </div>
      )}
    </div>
  )
}
