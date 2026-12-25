/** What's new: a short guided tour the first time each staff user opens
 *  Kamra after an update. A release adds its tour to TOURS (oldest first);
 *  each step can open a screen (`to`), point at an element carrying
 *  `data-tour="<target>"`, and need a permission (hidden from users who lack
 *  it). The server remembers per user which tours were finished or skipped
 *  (kamra.whats_new), so it shows once on any device. "Show again later"
 *  hides it until the next sign-in or tab. */

import { useCallback, useEffect, useLayoutEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { call } from "../lib/api"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"

export interface TourStep {
  title: string
  body: string
  to?: string
  target?: string
  perm?: [string, string]
}
export interface Tour { id: string; title: string; steps: TourStep[] }

// Marks tour text as English source for i18n:extract; it is translated with
// t() when shown, in the user's language at that moment.
const translate = (s: string) => s

export const TOURS: Tour[] = [
  {
    id: "2.8-experiences",
    title: translate("What's new: experience bookings"),
    steps: [
      { title: translate("Experience bookings"),
        body: translate("Tours, excursions, classes and transfers that run at set times now have their own screen, next to Recreation. Recreation has not changed."),
        target: "nav-experience-desk", perm: ["Experience Booking", "read"] },
      { title: translate("Add a session"),
        body: translate("Pick an experience, a date and time and the number of places. Tick weekdays to repeat it until a date."),
        to: "/experience-desk?tab=schedule", target: "experience-add-session",
        perm: ["Experience Session", "create"] },
      { title: translate("Book a guest and charge the room"),
        body: translate("Press Book on a session. Choose an in-house guest and it goes on their room bill when they check in to the experience. A walk-in pays at the desk."),
        to: "/experience-desk?tab=today", target: "experience-book",
        perm: ["Experience Booking", "create"] },
      { title: translate("Your price list is where it was"),
        body: translate("The Experiences price list is still under Revenue, and also on the Catalogue tab here. An experience with no sessions still sells as an add-on, as before."),
        to: "/experience-desk?tab=catalogue", target: "experience-catalogue",
        perm: ["Experience", "read"] },
    ],
  },
]

const LATER_KEY = "kamra.tour.later"

/** Steps of the first unseen tour this user may use. */
export function pickTour(tours: Tour[], unseen: string[], allowed: (dt: string, pt: string) => boolean): Tour | null {
  for (const tour of tours) {
    if (!unseen.includes(tour.id)) continue
    const steps = tour.steps.filter((s) => !s.perm || allowed(s.perm[0], s.perm[1]))
    if (steps.length) return { ...tour, steps }
  }
  return null
}

export default function WhatsNewTour() {
  const { t } = useT()
  const { status, allowed } = useAuth()
  const navigate = useNavigate()
  const [tour, setTour] = useState<Tour | null>(null)
  const [i, setI] = useState(0)
  const [box, setBox] = useState<DOMRect | null>(null)

  useEffect(() => {
    if (status !== "authed") return
    const later = sessionStorage.getItem(LATER_KEY)?.split(",") ?? []
    call<string[]>("kamra.whats_new.unseen_tours", { tours: JSON.stringify(TOURS.map((x) => x.id)) })
      .then((unseen) => setTour(pickTour(TOURS, unseen.filter((id) => !later.includes(id)), allowed)))
      .catch(() => setTour(null))
  }, [status, allowed])

  const step = tour?.steps[i]
  useEffect(() => { if (step?.to) navigate(step.to) }, [step, navigate])
  useLayoutEffect(() => {
    if (!step?.target) { setBox(null); return }
    // the screen may still be loading: look for the element for a moment
    let tries = 0
    const find = () => {
      const el = document.querySelector<HTMLElement>(`[data-tour="${step.target}"]`)
      const r = el?.getBoundingClientRect()
      if (el && r && r.width > 0) {
        el.scrollIntoView({ block: "center", behavior: "smooth" })
        setTimeout(() => setBox(el.getBoundingClientRect()), 250)
      } else if (++tries < 20) {
        timer = setTimeout(find, 150)
      } else {
        setBox(null) // hidden here (e.g. the side menu on a phone): no highlight
      }
    }
    let timer = setTimeout(find, 50)
    return () => clearTimeout(timer)
  }, [step])

  const done = useCallback(() => {
    if (tour) call("kamra.whats_new.tour_done", { tour: tour.id }).catch(() => {})
    setTour(null)
  }, [tour])
  const later = useCallback(() => {
    if (tour) {
      const ids = sessionStorage.getItem(LATER_KEY)?.split(",") ?? []
      sessionStorage.setItem(LATER_KEY, [...ids, tour.id].join(","))
    }
    setTour(null)
  }, [tour])
  // Esc: the same as "Show again later"
  useEffect(() => {
    if (!tour) return
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") later() }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [tour, later])

  if (!tour || !step) return null
  const last = i === tour.steps.length - 1
  const pad = 6
  return (
    <div className="fixed inset-0 z-[70] print:hidden" role="dialog" aria-modal="true" aria-labelledby="tour-title">
      {box ? (
        <div className="pointer-events-none fixed rounded-xl ring-4 ring-brand-500 transition-all"
          style={{ top: box.top - pad, left: box.left - pad, width: box.width + pad * 2, height: box.height + pad * 2,
                   boxShadow: "0 0 0 9999px rgba(24,24,27,0.55)" }} />
      ) : (
        <div className="fixed inset-0 bg-zinc-900/55" />
      )}
      <div className="fixed inset-x-3 bottom-3 mx-auto max-w-md space-y-3 rounded-2xl bg-white p-4 shadow-xl sm:bottom-6">
        <div className="text-xs font-medium uppercase tracking-wide text-brand-700">
          {t(tour.title)} · {i + 1}/{tour.steps.length}
        </div>
        <h2 id="tour-title" className="text-base font-semibold text-zinc-900">{t(step.title)}</h2>
        <p className="text-sm text-zinc-600">{t(step.body)}</p>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="text-sm text-zinc-500 underline" onClick={done}>{t("Skip")}</button>
          <button type="button" className="text-sm text-zinc-500 underline" onClick={later}>{t("Show again later")}</button>
          <span className="flex-1" />
          {i > 0 && (
            <button type="button" className="rounded-lg border border-zinc-300 px-3 py-2 text-sm" onClick={() => setI(i - 1)}>{t("Back")}</button>
          )}
          <button type="button" className="rounded-lg bg-zinc-900 px-3 py-2 text-sm text-white" autoFocus
            onClick={() => (last ? done() : setI(i + 1))}>{last ? t("Done") : t("Next")}</button>
        </div>
      </div>
    </div>
  )
}
