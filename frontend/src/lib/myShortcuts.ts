/** This person's shortcuts: kept on the server with their login, so they are
 * the same on every computer. */

import { useSyncExternalStore } from "react"
import { call } from "./api"
import { comboOf, keysOf, showKeys, tidyKeys, type MyKeys } from "./shortcuts"

export const isMac = /Mac|iP(hone|ad|od)/.test(navigator.platform)

let mine: MyKeys = {}
const watchers = new Set<() => void>()

function put(next: MyKeys) {
  mine = next
  watchers.forEach((w) => w())
}

export const myKeys = () => mine

export function useMyKeys(): MyKeys {
  return useSyncExternalStore((w) => {
    watchers.add(w)
    return () => watchers.delete(w)
  }, myKeys)
}

/** "⌘ + K", "Alt + P": this person's keys for an action, as written. */
export const keysText = (id: string) => showKeys(keysOf(mine, id), isMac)

export const pressed = (e: KeyboardEvent, id: string) => comboOf(e, isMac) === keysOf(mine, id)

/** Kamra's own keys until the person's arrive, and if they can't be read. */
export async function loadMyKeys() {
  put({})
  try {
    put(tidyKeys(await call("kamra.keyboard_shortcuts.get_my_shortcuts")))
  } catch {
    /* an older server, or offline: the built-in keys work */
  }
}

/** Shown at once; put back if the server refuses. */
export async function saveMyKeys(next: MyKeys) {
  const before = mine
  put(next)
  try {
    put(tidyKeys(await call("kamra.keyboard_shortcuts.save_my_shortcuts", { shortcuts: next })))
  } catch (e) {
    put(before)
    throw e
  }
}
