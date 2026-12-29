import { useState } from "react"
import { Minus, Plus } from "lucide-react"

import { useT } from "../lib/i18n"
import { clampGuests, typedCount } from "../lib/occupancy"
import { cn } from "../lib/utils"

/** A whole-number box (guests, nights) that works on a tablet.
 *
 * The box may be empty while someone types, so deleting the 1 to type 2
 * works; leaving the box puts back the last good count. The − and + buttons
 * change it by one without the keyboard. `max` 0 means no upper limit.
 */
export function CountInput({
  value,
  onChange,
  min = 0,
  max = 0,
  full = false,
  className,
  inputClassName,
  "aria-label": ariaLabel,
}: {
  value: number
  onChange: (n: number) => void
  min?: number
  max?: number
  /** the room is full, whatever this box may still hold: no more with + */
  full?: boolean
  className?: string
  inputClassName?: string
  "aria-label"?: string
}) {
  const { t } = useT()
  const [draft, setDraft] = useState<string | null>(null)
  const step = (by: number) => {
    setDraft(null)
    onChange(clampGuests(value + by, min, max))
  }
  const btn =
    "flex w-9 shrink-0 items-center justify-center rounded-lg border border-zinc-300 bg-white " +
    "text-zinc-600 hover:bg-zinc-50 disabled:opacity-40"
  return (
    <div className={cn("flex w-full min-w-0 items-stretch gap-1", className)}>
      <button
        type="button"
        className={btn}
        aria-label={t("less")}
        disabled={value <= min}
        onClick={() => step(-1)}
      >
        <Minus className="size-4" />
      </button>
      <input
        type="number"
        inputMode="numeric"
        min={min}
        max={max || undefined}
        aria-label={ariaLabel}
        // narrow box: little padding and no browser spinners, so the number shows
        className={cn(
          inputClassName,
          "min-w-0 flex-1 !px-1 text-center [appearance:textfield]",
          "[&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none",
        )}
        value={draft ?? String(value)}
        onChange={(e) => {
          setDraft(e.target.value)
          const n = typedCount(e.target.value, min, max)
          if (n !== null && n !== value) onChange(n)
        }}
        onBlur={() => setDraft(null)}
      />
      <button
        type="button"
        className={btn}
        aria-label={t("more")}
        disabled={full || (max > 0 && value >= max)}
        onClick={() => step(1)}
      >
        <Plus className="size-4" />
      </button>
    </div>
  )
}
