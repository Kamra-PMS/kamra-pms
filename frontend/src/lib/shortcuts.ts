/** Keyboard shortcuts for the front desk: which actions have keys, how a key
 * press is named, and which keys a person may choose. Pure, so the rules can
 * be checked without a browser (scripts/shortcuts-check.mjs). The keys are
 * pressed in components/Shortcuts.tsx. */

/** Where an action works: everywhere, in the window it belongs to, or ("extra",
 *  see addActions) wherever its button is on the screen. */
export type Group = "all" | "step" | "today" | "in" | "out" | "extra"

export interface Action {
  id: string
  label: string
  group: Group
  /** "Mod" is Command on a Mac and Ctrl elsewhere. */
  keys: string
  /** steps (first match) that hold this action's button, when it is not on the one showing */
  steps?: string[]
}

export const GROUPS: { id: Group; label: string }[] = [
  { id: "all", label: "Everywhere" },
  { id: "today", label: "Today" },
  { id: "step", label: "Check-in and check-out" },
  { id: "in", label: "Check-in" },
  { id: "out", label: "Check-out" },
]

export const ACTIONS: Action[] = [
  { id: "search", label: "Search a guest, room or screen", group: "all", keys: "Mod+K" },
  { id: "mykeys", label: "Open My shortcuts", group: "all", keys: "Alt+/" },
  { id: "checkin", label: "Go to arrivals, then check in", group: "today", keys: "Alt+I" },
  { id: "checkout", label: "Go to departures, then check out", group: "today", keys: "Alt+O" },
  { id: "main", label: "The green button", group: "step", keys: "Mod+Enter" },
  { id: "next", label: "Next step", group: "step", keys: "Alt+ArrowRight" },
  { id: "prev", label: "Previous step", group: "step", keys: "Alt+ArrowLeft" },
  { id: "skip", label: "Skip this step", group: "step", keys: "Alt+K" },
  { id: "photo", label: "Photograph the next ID", group: "in", keys: "Alt+P", steps: ["guest_ids"] },
  { id: "scan", label: "Scan the next ID", group: "in", keys: "Alt+S", steps: ["guest_ids"] },
  { id: "upload", label: "Add an ID photo from a file", group: "in", keys: "Alt+A", steps: ["guest_ids"] },
  { id: "face", label: "Take the next guest's photo", group: "in", keys: "Alt+T", steps: ["guest_ids"] },
  { id: "room", label: "Choose another room", group: "in", keys: "Alt+R", steps: ["assign_room"] },
  { id: "sign", label: "The guest signed the printed card", group: "in", keys: "Alt+G", steps: ["registration_card"] },
  { id: "jump", label: "Skip to check-in", group: "in", keys: "Alt+J" },
  { id: "method", label: "Choose the payment mode", group: "out", keys: "Alt+M", steps: ["settle"] },
  { id: "bill", label: "Open the bill to print", group: "out", keys: "Alt+B", steps: ["review", "invoice"] },
]

/** For an app that adds its own buttons to Kamra's screens: its actions, under a
 *  heading of their own in My shortcuts. Call it once, when the app loads. */
export function addActions(heading: string, more: Omit<Action, "group">[]) {
  GROUPS.push({ id: "extra", label: heading })
  ACTIONS.push(...more.map((a) => ({ ...a, group: "extra" as const })))
}

export type MyKeys = Record<string, string>

export const action = (id: string) => ACTIONS.find((a) => a.id === id)
export const keysOf = (mine: MyKeys, id: string) => mine[id] ?? action(id)?.keys ?? ""

/** The parts of a KeyboardEvent we read. */
export interface Press {
  key: string
  code: string
  altKey: boolean
  ctrlKey: boolean
  metaKey: boolean
  shiftKey: boolean
}

const SIGNS: Record<string, string> = { Slash: "/", Comma: ",", Period: ".", Semicolon: ";", NumpadEnter: "Enter" }

/** Name a key press ("Alt+P"), or null when it is only a modifier or is typing.
 *  The letter is the one printed on the person's own keyboard; where the
 *  keyboard gives a symbol (Option on a Mac) or another script, the key's place is used. */
export function comboOf(e: Press, mac: boolean): string | null {
  if (["Alt", "Control", "Meta", "Shift", "AltGraph", "CapsLock", "Unidentified"].includes(e.key)) return null
  // AltGr reads as Ctrl+Alt on many keyboards, and types characters
  if (!mac && e.ctrlKey && e.altKey) return null
  const placed = /^(?:Key|Digit)(.)$/.exec(e.code)?.[1] ?? SIGNS[e.code]
  let key = e.key
  if (/^[a-z0-9]$/i.test(key)) key = key.toUpperCase()
  else if (placed && (key === "Dead" || key.length === 1) && ((mac && e.altKey) || !/^[\x20-\x7e]$/.test(key))) key = placed
  else if (key === " ") key = "Space"
  // the Shift that types a sign belongs to the sign
  const shift = e.shiftKey && (key.length > 1 || /[A-Z0-9]/.test(key))
  return (e.ctrlKey || e.metaKey ? "Mod+" : "") + (e.altKey ? "Alt+" : "") + (shift ? "Shift+" : "") + key
}

const NOT_TEXT = new Set(["button", "checkbox", "color", "date", "datetime-local", "file", "image", "month", "number",
  "radio", "range", "reset", "submit", "time", "week"])

/** Does this combination belong to typing where the cursor is? On a Mac, Option
 *  types accents and signs and moves by a word with an arrow, so a text box keeps
 *  those keys for itself. A box for numbers needs none of them. */
export function forTyping(combo: string, mac: boolean,
  at: { tagName: string; type?: string; inputMode?: string; isContentEditable?: boolean } | null): boolean {
  if (!mac || !at || !/^Alt\+(Shift\+)?(.|Space|Arrow(Left|Right))$/.test(combo)) return false
  if (at.inputMode === "decimal" || at.inputMode === "numeric") return false
  return at.tagName === "TEXTAREA" || !!at.isContentEditable || (at.tagName === "INPUT" && !NOT_TEXT.has(at.type ?? ""))
}

/** What a button asks before a shortcut presses it (data-ask, data-ask-text). */
export interface Asked { ask?: string; askText?: string }

/** Is the button still asking what the person was shown, amount included? */
export const sameQuestion = (shown: Asked, now: Asked) => shown.ask === now.ask && shown.askText === now.askText

const ARROWS: Record<string, string> = { ArrowLeft: "←", ArrowRight: "→", ArrowUp: "↑", ArrowDown: "↓" }

/** How a combination is written on screen. */
export function showKeys(combo: string, mac: boolean): string {
  return combo.split("+").map((p) =>
    p === "Mod" ? (mac ? "⌘" : "Ctrl") : p === "Alt" ? (mac ? "Option" : "Alt") : ARROWS[p] ?? p).join(" + ")
}

/** On the yellow labels Alt is already held, so only the rest is shown. */
export const showBadge = (combo: string, mac: boolean) => showKeys(combo.replace(/^Alt\+/, ""), mac)

const BROWSER = new Set([
  ..."WTNQRLPFCVXZAHMSDOJUGY".split("").map((k) => `Mod+${k}`),
  "Mod+Tab", "Alt+Tab", "Alt+F4", "Alt+D", "Alt+E", "Alt+F",
  "F1", "F3", "F5", "F6", "F7", "F10", "F11", "F12",
])
/** Kamra's restaurant till already uses these. */
const TILL = new Set(["F2", "F4"])

export type Refusal = "browser" | "till" | "typing"

/** Why a combination may not be chosen, or null when it may. */
export function refusal(combo: string): Refusal | null {
  if (TILL.has(combo)) return "till"
  if (BROWSER.has(combo) || /^Mod\+(Alt\+)?(Shift\+.|\d$)/.test(combo)) return "browser"
  if (!/^(Mod|Alt)\+/.test(combo) && !/^F\d+$/.test(combo)) return "typing"
  return null
}

const inSteps = (g: Group) => g === "step" || g === "in" || g === "out"

/** Can both be pressed at the same time and place? */
export function overlap(a: Group, b: Group): boolean {
  const wide = (g: Group) => g === "all" || g === "extra"
  return a === b || wide(a) || wide(b) || (inSteps(a) && inSteps(b) && (a === "step" || b === "step"))
}

/** Actions that already answer to this combination where `id` works. */
export function clashes(mine: MyKeys, id: string, combo: string): Action[] {
  const me = action(id)
  if (!me) return []
  return ACTIONS.filter((a) => a.id !== id && keysOf(mine, a.id) === combo && overlap(a.group, me.group))
}

/** A person's keys with one changed. A key back at its default is not kept. */
export function withKeys(mine: MyKeys, id: string, combo: string): MyKeys {
  const out = { ...mine }
  if (combo === action(id)?.keys) delete out[id]
  else out[id] = combo
  return out
}

/** Give `id` the keys of the one action that has them, and that action the
 *  old keys of `id`; null when that would only move the clash elsewhere. */
export function swapped(mine: MyKeys, id: string, combo: string): MyKeys | null {
  const hit = clashes(mine, id, combo)
  if (hit.length !== 1) return null
  const next = withKeys(withKeys(mine, id, combo), hit[0].id, keysOf(mine, id))
  return clashes(next, id, combo).length || clashes(next, hit[0].id, keysOf(mine, id)).length ? null : next
}

/** Only known actions with a combination that may be used. */
export function tidyKeys(raw: unknown): MyKeys {
  if (!raw || typeof raw !== "object") return {}
  return Object.fromEntries(Object.entries(raw as Record<string, unknown>)
    .filter((e): e is [string, string] => !!action(e[0]) && typeof e[1] === "string" && !refusal(e[1])))
}

/** Which actions listen in a window ("in", "out", "room", "today", ...). */
export function listens(a: Action, place: string | null): boolean {
  if (place === "camera" || place === "ask") return false
  if (place === "room") return a.id === "main"
  if (a.group === "all" || a.group === "extra") return true
  return a.group === place || (a.group === "step" && (place === "in" || place === "out"))
}
