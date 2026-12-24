/*  An emergency call from a room, on every screen until someone acknowledges
    it. Mounted once in the app shell. The live event only says "an emergency
    call changed on this property" - no guest data travels in it - so the room,
    guest and number come from kamra.phones.emergencies, which only the people
    with the emergency permission may read. Anyone else never asks. */

import { useCallback, useEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"
import { Siren } from "lucide-react"

import { call } from "../lib/api"
import { useT, useUILanguage } from "../lib/i18n"
import { momentParts } from "../lib/localDates"
import { usePhonePerms } from "../lib/phonePerms"
import { subscribeRealtime } from "../lib/realtime"
import { serverError } from "../lib/resource"
import { playAlarm, unlockSound } from "../lib/sound"
import type { Emergency } from "../screens/phones/EmergencyCalls"

// more than this at once: the rest wait behind a link
const SHOWN = 3

export default function PhoneEmergencyAlert({ property }: { property: string }) {
  const { t } = useT()
  const { emergencies: may } = usePhonePerms()
  const [open, setOpen] = useState<Emergency[]>([])
  const announced = useRef(new Set<string>())
  // an answer for the property the desk has since left is dropped
  const current = useRef(property)
  current.current = property

  const load = useCallback(() => {
    call<Emergency[]>("kamra.phones.emergencies", { property, open_only: 1 })
      .then((rows) => {
        if (current.current !== property) return
        // a call not seen before sounds once
        if (rows.some((r) => !announced.current.has(r.name))) playAlarm("general")
        rows.forEach((r) => announced.current.add(r.name))
        setOpen(rows)
      })
      // keep what is shown: a refused read (this user may not see them) needs
      // no message, a lost connection already shows the connection banner and
      // a server fault is logged by the api layer
      .catch(() => undefined)
  }, [property])

  useEffect(() => {
    setOpen([])
    if (!may) return
    unlockSound()
    load()
    return subscribeRealtime(load, {
      filter: (e) => e.doctype === "Phone Emergency Call" && (!e.property || e.property === property),
      // an alert that waits for the next page load is no alert
      fallbackMs: 20_000,
    })
  }, [may, load, property])

  if (!may || open.length === 0) return null
  return (
    <div className="pointer-events-none fixed inset-x-0 top-0 z-[70] flex flex-col gap-2 p-3" aria-live="assertive">
      {open.slice(0, SHOWN).map((e) => (
        <Alert key={e.name} e={e} property={property} onDone={load} />
      ))}
      {open.length > SHOWN && (
        <Link
          to="/phones/emergency"
          className="pointer-events-auto mx-auto rounded-lg bg-rose-50 px-3 py-1.5 text-sm font-medium text-rose-900 shadow-lg ring-2 ring-rose-500"
        >
          {t("{n} more emergency calls", { n: open.length - SHOWN })}
        </Link>
      )}
    </div>
  )
}

function Alert({ e, property, onDone }: { e: Emergency; property: string; onDone: () => void }) {
  const { t } = useT()
  const lang = useUILanguage()
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const when = momentParts(e.started_at, lang)

  async function acknowledge() {
    setBusy(true)
    setError(null)
    try {
      await call("kamra.phones.acknowledge", { property, emergency_call: e.name, note })
      onDone()
    } catch (err) {
      setError(serverError(err))
      setBusy(false)
    }
  }

  return (
    <div
      role="alert"
      className="pointer-events-auto mx-auto flex w-full max-w-3xl flex-wrap items-center gap-x-4 gap-y-3 rounded-xl border-2 border-rose-500 bg-rose-50 p-4 text-rose-900 shadow-2xl ring-4 ring-rose-500/30"
    >
      <span className="flex size-12 shrink-0 items-center justify-center rounded-full bg-rose-600 text-white">
        <Siren className="size-7 animate-pulse" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-xs font-semibold uppercase tracking-wider">{t("Emergency call")}</p>
        <p className="text-2xl font-bold leading-tight">
          {e.room_number ? t("Room {n}", { n: e.room_number }) : t("Extension {n}", { n: e.extension ?? "?" })}
        </p>
        <p className="text-sm">
          {[e.guest_name, e.number && t("Dialled {number}", { number: e.number }), when && `${when.date}, ${when.time}`]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {error && <p className="mt-1 text-sm font-medium text-rose-700">{error}</p>}
      </div>
      <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
        <input
          value={note}
          maxLength={300}
          onChange={(ev) => setNote(ev.target.value)}
          placeholder={t("What was done (optional)")}
          aria-label={t("What was done (optional)")}
          className="min-w-0 flex-1 rounded-lg border border-rose-500/50 bg-white px-3 py-2 text-sm text-zinc-800 sm:w-56 sm:flex-none"
        />
        <button
          type="button"
          disabled={busy}
          onClick={acknowledge}
          className="rounded-lg bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-700 disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-rose-600"
        >
          {busy ? t("Saving…") : t("Acknowledge")}
        </button>
      </div>
    </div>
  )
}
