/** Finding what a shortcut should press, and where the cursor belongs.
 *
 *  Screens only mark their own buttons; nothing here knows what a button does:
 *  - data-keys="in"        a window (or Today) whose shortcuts work
 *  - data-key="photo"      the button an action presses (the first usable one)
 *  - data-done             that one is finished: the next guest's comes first
 *  - data-focus            put the cursor there instead of pressing
 *  - data-ask="..."        a shortcut asks this before pressing (money, check-out)
 *  - data-unsaved          typing that leaving the step would lose
 *  - data-choices          arrows choose among the buttons inside
 *  - data-list, data-row   up and down move between rows, left and right between lists
 *  - data-esc              Esc presses this before it closes the window */

let byKeys = false
/** Is this person using the keyboard right now? The cursor is only placed for them. */
export const usingKeys = () => byKeys
export const setUsingKeys = (on: boolean) => { byKeys = on }

export const seen = (el: Element) => el.getClientRects().length > 0
const usable = (el: Element) => seen(el) && !(el as HTMLButtonElement).disabled

/** The window on top: the last one opened. */
export function topWindow(): HTMLElement | null {
  return [...document.querySelectorAll<HTMLElement>('[aria-modal="true"]')].filter(seen).at(-1) ?? null
}

const all = (root: ParentNode, css: string) => [...root.querySelectorAll<HTMLElement>(css)]

export function focusable(root: ParentNode): HTMLElement[] {
  return all(root, 'button, a[href], input:not([type="hidden"]), select, textarea, [tabindex="0"]')
    .filter((n) => usable(n) && n.tabIndex >= 0)
}

/** The button an action would press now; `waiting` when a next one exists but can't be pressed yet. */
export function find(root: ParentNode, id: string): { el?: HTMLElement; waiting?: HTMLElement } {
  const found = all(root, `[data-key~="${id}"]`).filter(seen)
  const todo = found.filter((n) => n.dataset.done === undefined)
  const el = todo.find(usable)
  if (el) return { el }
  return todo.length ? { waiting: todo[0] } : { el: found.find(usable) }
}

/** The chosen one in a set of choices, else the first. */
const choice = (set: HTMLElement) =>
  set.querySelector<HTMLElement>('[aria-pressed="true"]:not(:disabled)') ?? set.querySelector<HTMLElement>("button:not(:disabled)")

export function put(el: HTMLElement) {
  const to = el.matches("[data-choices]") ? choice(el) : el
  to?.focus()
  to?.scrollIntoView({ block: "nearest" })
}

/** The window itself, so that a plain Enter presses nothing in it. */
export function putWindow(root: HTMLElement) {
  root.tabIndex = -1
  root.style.outline = "none"
  root.focus({ preventScroll: true })
}

/** Put the cursor where work starts: the first empty box, else the choice made, else the green button.
 *  One that asks first is not left a plain Enter away. */
export function putFirst(root: HTMLElement | null) {
  if (!root) return
  const body = root.querySelector<HTMLElement>("[data-body]") ?? root
  const boxes = all(body, "input, select, textarea")
    .filter((n) => usable(n) && !["checkbox", "radio", "file", "hidden"].includes((n as HTMLInputElement).type))
  const set = all(body, "[data-choices]").find(seen)
  // a box with a key of its own is gone to when it is wanted
  const box = boxes.find((n) => !(n as HTMLInputElement).value && n.dataset.focus === undefined) ?? (set && choice(set))
  const main = find(root, "main").el
  if (!box && main?.dataset.ask) return putWindow(root)
  const to = box ?? main ?? focusable(body)[0]
  if (to) put(to)
}

/** Arrow keys inside a set of choices: the neighbour in that direction. */
export function neighbour(set: HTMLElement, from: HTMLElement, key: string): HTMLElement | undefined {
  const items = all(set, "button").filter(usable)
  const at = items.indexOf(from)
  if (at < 0) return undefined
  const flip = getComputedStyle(set).direction === "rtl"
  if (key === "ArrowLeft" || key === "ArrowRight") return items[at + ((key === "ArrowRight") !== flip ? 1 : -1)]
  const a = from.getBoundingClientRect()
  const down = key === "ArrowDown"
  const beyond = items.map((el) => ({ el, r: el.getBoundingClientRect() }))
    .filter(({ r }) => (down ? r.top >= a.bottom - 2 : r.bottom <= a.top + 2))
  const row = beyond.length && (down ? Math.min : Math.max)(...beyond.map(({ r }) => r.top))
  return beyond.filter(({ r }) => Math.abs(r.top - row) < 4)
    .sort((x, y) => Math.abs(x.r.left - a.left) - Math.abs(y.r.left - a.left))[0]?.el
}

/** Up and down a list of rows, left and right to the list beside it. */
export function rowBeside(root: ParentNode, from: HTMLElement, key: string): HTMLElement | undefined {
  const lists = all(root, "[data-list]").map((l) => all(l, "[data-row]").filter(usable)).filter((l) => l.length)
  const li = lists.findIndex((l) => l.includes(from))
  if (li < 0) return undefined
  const at = lists[li].indexOf(from)
  if (key === "ArrowDown") return lists[li][at + 1]
  if (key === "ArrowUp") return lists[li][at - 1]
  const flip = getComputedStyle(from).direction === "rtl"
  const other = lists[li + ((key === "ArrowRight") !== flip ? 1 : -1)]
  return other?.[Math.min(at, other.length - 1)]
}

export interface Question {
  /** already translated */
  title: string
  text?: string
  yes: string
  /** a stray Enter goes back instead of going on */
  safe?: boolean
  go: () => void
}

/** Ask before something a key started. False when nothing on this screen can
 *  ask (the till in focus mode has no shortcuts). */
export const askFirst = (q: Question) =>
  !window.dispatchEvent(new CustomEvent("kamra:ask", { detail: q, cancelable: true }))
