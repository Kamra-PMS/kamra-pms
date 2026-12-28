import { useEffect } from "react"
import { putFirst, topWindow, usingKeys } from "./keyboard"

/** Each time a window shows a new step, put the cursor where its work starts,
 *  for someone using the keyboard. Mouse and touch are left alone. */
export function useCursor(place: "in" | "out" | "room", step: string, ready: boolean) {
  useEffect(() => {
    if (!ready || !usingKeys()) return
    const id = window.setTimeout(() => {
      const top = topWindow()
      if (top?.dataset.keys === place) putFirst(top)
    }, 30)
    return () => window.clearTimeout(id)
  }, [place, step, ready])
}
