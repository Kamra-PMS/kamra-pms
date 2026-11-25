/** Which registered UI languages a picker may offer, and which code to
 * use when a saved choice was switched off. `enabled === null` means the
 * site list has not loaded yet: every known language is still offered, so
 * a slow request does not flash the list down to English. */

/** Site default UI language when nothing is saved yet. */
export const DEFAULT_UI_LANG = "th"

export function effectiveLanguage(
  saved: string | null | undefined,
  enabled: ReadonlySet<string> | null,
  known: readonly string[],
  fallbacks: readonly (string | null | undefined)[] = [],
): string {
  const knownSet = new Set(known)
  const allow = (code: string) =>
    code === "en" ||
    code === DEFAULT_UI_LANG ||
    (knownSet.has(code) && (enabled === null || enabled.has(code)))
  for (const code of [saved, ...fallbacks, DEFAULT_UI_LANG, "en"]) {
    if (code && allow(code) && knownSet.has(code)) return code
  }
  return knownSet.has(DEFAULT_UI_LANG) ? DEFAULT_UI_LANG : "en"
}

export function listedLanguages<T extends { code: string }>(
  langs: readonly T[],
  enabled: ReadonlySet<string> | null,
): T[] {
  if (enabled === null) return [...langs]
  return langs.filter(
    (lang) =>
      lang.code === "en" ||
      lang.code === DEFAULT_UI_LANG ||
      enabled.has(lang.code),
  )
}
