import type { ReactNode } from "react"
import { cn } from "../../lib/utils"

/** Label + control stack used by sheets and resource editors. */
export function Field({
  label,
  hint,
  error,
  className,
  children,
}: {
  label?: ReactNode
  hint?: ReactNode
  error?: ReactNode
  className?: string
  children: ReactNode
}) {
  return (
    <label className={cn("pms-field flex min-w-0 flex-col gap-1.5", className)}>
      {label ? (
        <span className="pms-field-label text-xs font-medium tracking-wide text-zinc-600">
          {label}
        </span>
      ) : null}
      {children}
      {hint && !error ? (
        <span className="pms-field-hint text-xs text-zinc-500">{hint}</span>
      ) : null}
      {error ? (
        <span className="pms-field-error text-xs text-rose-600">{error}</span>
      ) : null}
    </label>
  )
}
