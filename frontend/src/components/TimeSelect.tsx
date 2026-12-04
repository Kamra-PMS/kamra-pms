import { timeChoices } from "../lib/timeChoices"

/** A time picked from a list (every half hour) instead of the browser's
 * clock face, which on a tablet pops up over the form. */
export function TimeSelect({
  value,
  onChange,
  className,
  "aria-label": ariaLabel,
}: {
  value: string
  onChange: (v: string) => void
  className?: string
  "aria-label"?: string
}) {
  return (
    <select
      className={className}
      aria-label={ariaLabel}
      value={(value || "").slice(0, 5)}
      onChange={(e) => onChange(e.target.value)}
    >
      {!value && <option value="" />}
      {timeChoices(value).map((v) => (
        <option key={v} value={v}>
          {v}
        </option>
      ))}
    </select>
  )
}
