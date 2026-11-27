export type Theme = "light" | "dark" | "system" | "hybrid"

const KEY = "kamra-theme"
const listeners = new Set<() => void>()

export const getTheme = (): Theme => {
  const t = localStorage.getItem(KEY)
  return t === "dark" || t === "system" || t === "hybrid" ? t : "light"
}

const resolve = (t: Theme) =>
  t === "system"
    ? window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light"
    : t

/** Keep the Appearance select and account toggle in sync, including OS changes. */
export function subscribeTheme(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export const isDarkTheme = () => document.documentElement.classList.contains("dark")

export function applyTheme(t: Theme) {
  document.documentElement.classList.toggle("dark", resolve(t) === "dark")
  document.documentElement.classList.toggle("hybrid", t === "hybrid")
  listeners.forEach((listener) => listener())
}

export function setTheme(t: Theme) {
  localStorage.setItem(KEY, t)
  applyTheme(t)
}

/** Call once at boot: applies the stored theme and follows OS changes
 * while in "system" mode. */
export function initTheme() {
  applyTheme(getTheme())
  window
    .matchMedia("(prefers-color-scheme: dark)")
    .addEventListener("change", () => {
      if (getTheme() === "system") applyTheme("system")
    })
}
