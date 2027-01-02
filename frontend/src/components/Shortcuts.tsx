/*  The front desk by keyboard. One listener for the whole desk: it finds the
    button marked for an action in the window on top and presses it, so a
    greyed-out button, a permission or a server rule counts exactly as it does
    for the mouse. How screens mark their buttons: lib/keyboard.ts.

    Holding Alt (Option on a Mac) shows every key that works right now. */

import { useCallback, useEffect, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import { askFirst, find, focusable, neighbour, put, putFirst, putWindow, rowBeside, seen, setUsingKeys, topWindow, type Question } from "../lib/keyboard"
import { isMac, loadMyKeys, myKeys, useMyKeys } from "../lib/myShortcuts"
import { ACTIONS, action, comboOf, forTyping, keysOf, listens, sameQuestion, showBadge } from "../lib/shortcuts"
import { Button } from "./ui/button"
import ShortcutsPanel from "./ShortcutsPanel"

const pause = (ms: number) => new Promise((r) => window.setTimeout(r, ms))
const LEAVES = new Set(["next", "prev", "skip", "jump"])
type Badge = { id: string; text: string; x: number; y: number }

export default function Shortcuts() {
  const { t } = useT()
  const { user } = useAuth()
  const mine = useMyKeys()
  const [question, setQuestion] = useState<Question | null>(null)
  const [panel, setPanel] = useState(false)
  const [message, setMessage] = useState("")
  const [badges, setBadges] = useState<Badge[]>([])
  const back = useRef<HTMLElement | null>(null)
  const asker = useRef<HTMLElement | null>(null)

  useEffect(() => { void loadMyKeys() }, [user])

  useEffect(() => {
    if (!message) return
    const id = window.setTimeout(() => setMessage(""), 4000)
    return () => window.clearTimeout(id)
  }, [message])

  /** The place whose shortcuts work now, and where its buttons are. */
  const here = useCallback((): { root: HTMLElement; place: string | null; open: boolean } => {
    const top = topWindow()
    if (top) return { root: top, place: top.dataset.keys ?? "other", open: true }
    const page = document.querySelector<HTMLElement>("[data-keys]")
    return { root: page ?? document.body, place: page?.dataset.keys ?? null, open: false }
  }, [])

  const run = useCallback(async (id: string) => {
    setMessage("")
    if (id === "mykeys") { back.current = document.activeElement as HTMLElement; return setPanel(true) }
    if (id === "search") return void window.dispatchEvent(new Event("kamra:open-palette"))
    const { root, place } = here()

    if (id === "checkin" || id === "checkout") {
      const at = document.activeElement as HTMLElement | null
      if (at?.dataset.key === id) return at.click()
      const first = find(root, id).el
      if (!first) return setMessage(id === "checkin" ? t("No arrival to check in here.") : t("No departure to check out here."))
      put(first)
      return setMessage(t("Choose the guest with the arrows, then press Enter."))
    }

    const spot = find(root, id)
    const steps = !spot.el && !spot.waiting ? action(id)?.steps : undefined
    if (LEAVES.has(id) || steps) {
      const unsaved = root.querySelector<HTMLButtonElement>("[data-unsaved]:not(:disabled)")
      if (unsaved) {
        put(unsaved)
        return setMessage(t("Save the other guests first: press Enter."))
      }
    }
    if (steps) {
      const tab = steps.map((s) => root.querySelector<HTMLButtonElement>(`[data-step="${s}"]:not(:disabled)`)).find(Boolean)
      if (!tab) return setMessage(t("That is not part of this one."))
      if (tab.getAttribute("aria-current") !== "step") {
        tab.click()
        for (let i = 0; i < 60 && !find(root, id).el && !find(root, id).waiting; i++) await pause(25)
        if (topWindow() !== root) return
        // let the step place its cursor before ours
        await pause(40)
      }
      Object.assign(spot, find(root, id))
    }

    const { el, waiting } = spot
    if (!el && waiting) {
      const box = waiting.closest("[data-card]")?.querySelector<HTMLElement>("input")
      if (box && !(box as HTMLInputElement).value) {
        put(box)
        return setMessage(t("Type this guest's name first."))
      }
    }
    if (!el && waiting?.title) return setMessage(waiting.title) // the button says why it waits
    if (!el) return id === "main" ? putFirst(root) : setMessage(t("That can't be done here."))
    put(el)
    if (el.dataset.focus !== undefined) return
    if (el.dataset.done !== undefined) return setMessage(t("Everyone has one. Press Enter to do it again."))
    const { ask, askText } = el.dataset
    if (!ask) return el.click()
    askFirst({
      title: ask, text: askText, yes: el.textContent?.trim() || t("Yes"),
      go: () => {
        // the amount changed while the question was open: ask again, never guess
        if (!el.isConnected || (el as HTMLButtonElement).disabled || here().place !== place) return
        if (!sameQuestion({ ask, askText }, el.dataset)) return void run(id)
        el.click()
      },
    })
  }, [here, t])

  // ---- the yellow labels while Alt is held -------------------------------
  const draw = useCallback(() => {
    const { root, place } = here()
    const out: Badge[] = []
    for (const a of ACTIONS) {
      if (!listens(a, place) || forTyping(keysOf(myKeys(), a.id), isMac, document.activeElement as HTMLElement)) continue
      const el = find(root, a.id).el ?? (a.group === "all" ? document.querySelector(`[data-key~="${a.id}"]`) : null)
      if (!el || !seen(el)) continue
      const r = el.getBoundingClientRect()
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
      if (!hit || !(el.contains(hit) || hit.contains(el))) continue // scrolled away, or behind a window
      out.push({ id: a.id, text: showBadge(keysOf(myKeys(), a.id), isMac), x: r.right, y: r.top })
    }
    setBadges(out)
  }, [here])

  useEffect(() => {
    let timer = 0
    let held = false
    const hide = () => { window.clearTimeout(timer); held = false; setBadges((b) => (b.length ? [] : b)) }
    const onKey = (e: KeyboardEvent) => {
      if (e.isComposing) return
      setUsingKeys(true)
      if (e.key === "Enter" || e.key === "Escape") setMessage("")
      const { root, place, open } = here()
      const at = document.activeElement as HTMLElement | null
      const marked = place !== null && place !== "other"
      const stop = () => { e.preventDefault(); e.stopImmediatePropagation() }

      if (place === "capture") return // the panel is reading new keys
      if (e.key === "Alt") {
        if (!held && !e.repeat) { held = true; timer = window.setTimeout(draw, 180) }
        return
      }

      // a held key never presses a button twice
      if (e.repeat && open && marked && (e.key === "Enter" || (e.key === " " && at?.tagName === "BUTTON"))) return stop()

      if (e.key === "Tab" && open && marked && !e.altKey && !e.ctrlKey && !e.metaKey) {
        const list = focusable(root)
        const i = at ? list.indexOf(at) : -1
        if (!list.length) return e.preventDefault()
        if (!at || !root.contains(at)) { e.preventDefault(); return void putFirst(root) }
        if (at === root) { e.preventDefault(); return list.at(e.shiftKey ? -1 : 0)?.focus() }
        if (i >= 0 && (e.shiftKey ? i === 0 : i === list.length - 1)) {
          e.preventDefault()
          list.at(e.shiftKey ? -1 : 0)?.focus()
        }
        return
      }

      if (place === "ask") {
        if (e.key === "Escape") { stop(); return void find(root, "no").el?.click() }
        if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
          e.preventDefault()
          const list = focusable(root)
          return list[(Math.max(0, at ? list.indexOf(at) : 0) + 1) % list.length]?.focus()
        }
        if (e.ctrlKey || e.metaKey || e.altKey) stop() // only a plain Enter confirms
        return
      }

      if (e.key === "Escape" && place === "panel") {
        stop() // the window under it stays open
        setPanel(false)
        return back.current?.focus()
      }

      if (e.key === "Escape" && marked) {
        const inner = root.querySelector<HTMLElement>("[data-esc]")
        if (inner && seen(inner)) {
          stop()
          const owner = inner.closest("[data-card]")?.querySelector<HTMLElement>('[data-key~="scan"]')
          inner.click()
          owner?.focus()
        }
        return
      }

      const combo = comboOf(e, isMac)
      if (combo && forTyping(combo, isMac, at)) return
      const hit = combo && ACTIONS.find((a) => keysOf(myKeys(), a.id) === combo && listens(a, place))
      // without its button on this screen, an added action leaves the keys to whatever is typed
      const mineHere = hit && (hit.group !== "extra" || root.querySelector(`[data-key~="${hit.id}"]`) ||
        hit.steps?.some((s) => root.querySelector(`[data-step="${s}"]`)))
      if (hit && mineHere) {
        if (hit.id === "search") return hide() // the search box listens for its own keys, open or closed
        stop()
        hide()
        if (!e.repeat) void run(hit.id)
        return
      }

      if (!e.key.startsWith("Arrow") || !at || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return
      const set = at.closest<HTMLElement>("[data-choices]")
      const to = set ? neighbour(set, at, e.key) : at.matches("[data-row]") ? rowBeside(root, at, e.key) : undefined
      if (set || at.matches("[data-row]")) e.preventDefault()
      if (!to) return
      put(to)
      if (set) to.click()
    }
    const onUp = (e: KeyboardEvent) => {
      if (e.key !== "Alt") return
      if (held) e.preventDefault() // on Windows a lone Alt opens the browser's menu
      hide()
    }
    const byHand = () => setUsingKeys(false)
    const again = () => { if (held) draw() }
    window.addEventListener("keydown", onKey, true)
    window.addEventListener("keyup", onUp, true)
    window.addEventListener("blur", hide)
    window.addEventListener("pointerdown", byHand, true)
    window.addEventListener("scroll", again, true)
    return () => {
      hide()
      window.removeEventListener("keydown", onKey, true)
      window.removeEventListener("keyup", onUp, true)
      window.removeEventListener("blur", hide)
      window.removeEventListener("pointerdown", byHand, true)
      window.removeEventListener("scroll", again, true)
    }
  }, [draw, here, run, mine])

  useEffect(() => {
    const onAsk = (e: Event) => {
      e.preventDefault() // heard
      back.current = document.activeElement as HTMLElement
      asker.current = topWindow()
      setQuestion((e as CustomEvent<Question>).detail)
    }
    const onPanel = () => setPanel(true)
    window.addEventListener("kamra:ask", onAsk)
    window.addEventListener("kamra:shortcuts", onPanel)
    return () => {
      window.removeEventListener("kamra:ask", onAsk)
      window.removeEventListener("kamra:shortcuts", onPanel)
    }
  }, [])

  const closePanel = () => { setPanel(false); back.current?.focus() }

  const answer = (yes: boolean) => {
    const q = question
    setQuestion(null)
    // after "Go back" a plain Enter must not press the button that asked
    if (!yes && asker.current?.isConnected) putWindow(asker.current)
    else back.current?.focus()
    // once the question is off the screen
    if (yes && q) window.setTimeout(q.go, 0)
  }

  return (
    <>
      {createPortal(
        <>
          {/* over whatever window is open */}
          {panel && <div className="relative z-[80]"><ShortcutsPanel onClose={closePanel} /></div>}
          {question && (
            <div className="fixed inset-0 z-[90] flex items-center justify-center bg-black/50 p-4" role="alertdialog"
              aria-modal="true" aria-label={question.title} data-keys="ask">
              <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
                <h2 className="text-lg font-semibold text-zinc-900">{question.title}</h2>
                {question.text && <p className="mt-2 whitespace-pre-line text-base text-zinc-700">{question.text}</p>}
                <div className="mt-5 flex flex-wrap justify-end gap-2">
                  <Button variant="outline" className="h-11 px-5 text-base" data-key="no" autoFocus={question.safe}
                    onClick={() => answer(false)}>{t("Go back")}</Button>
                  <Button className="h-11 px-5 text-base" autoFocus={!question.safe}
                    onClick={() => answer(true)}>{question.yes}</Button>
                </div>
              </div>
            </div>
          )}
          <div role="status" className="pointer-events-none fixed bottom-6 start-6 z-[95] max-w-sm print:hidden">
            {message && <p className="rounded-xl bg-zinc-900 px-4 py-3 text-sm text-white shadow-lg">{message}</p>}
          </div>
          {badges.map((b) => (
            <span key={b.id} aria-hidden style={{ left: b.x, top: b.y }}
              className="pointer-events-none fixed z-[95] -translate-x-3/4 -translate-y-1/2 whitespace-nowrap rounded border border-amber-600 bg-amber-300 px-1.5 text-xs font-bold leading-5 text-zinc-900 print:hidden">
              {b.text}
            </span>
          ))}
        </>, document.body)}
    </>
  )
}
