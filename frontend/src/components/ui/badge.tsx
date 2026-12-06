import { cn } from "../../lib/utils"
import type { HTMLAttributes } from "react"

type Tone = "green" | "amber" | "rose" | "sky" | "zinc" | "indigo" | "brand"

const tones: Record<Tone, string> = {
  green: "bg-emerald-50 text-emerald-700 ring-emerald-600/15",
  amber: "bg-amber-50 text-amber-800 ring-amber-600/15",
  rose: "bg-rose-50 text-rose-700 ring-rose-600/15",
  sky: "bg-sky-50 text-sky-700 ring-sky-600/15",
  indigo: "bg-indigo-50 text-indigo-700 ring-indigo-600/15",
  zinc: "bg-zinc-100 text-zinc-600 ring-zinc-500/15",
  brand: "bg-brand-50 text-brand-700 ring-brand-600/15",
}

export function Badge({
  className,
  tone = "zinc",
  ...props
}: HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return (
    <span
      className={cn(
        "pms-badge inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium tracking-wide ring-1 ring-inset",
        tones[tone],
        className,
      )}
      {...props}
    />
  )
}
