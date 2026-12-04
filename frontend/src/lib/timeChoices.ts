/** The times a time dropdown offers: every half hour of the day, plus the
 * current value when it falls between them (a property standard of 12:15
 * must still show as chosen). Both as "HH:MM", in order.
 *
 * The booking screen used the browser's time box, which on a tablet opens a
 * clock face over the form - staff swiping to scroll kept landing on it. A
 * plain list is one tap and never covers the form.
 */
export function timeChoices(current?: string | null, stepMinutes = 30): string[] {
  const out: string[] = []
  for (let m = 0; m < 24 * 60; m += stepMinutes) {
    out.push(`${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`)
  }
  const cur = (current || "").slice(0, 5)
  if (/^([01]\d|2[0-3]):[0-5]\d$/.test(cur) && !out.includes(cur)) {
    out.push(cur)
    out.sort()
  }
  return out
}
