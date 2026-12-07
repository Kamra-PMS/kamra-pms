import { cn } from "../../lib/utils"
import type { HTMLAttributes } from "react"

type Tone = "green" | "amber" | "rose" | "sky" | "zinc" | "indigo" | "brand"

const tones: Record<Tone, string> = {
  green: "bg-emerald-50 text-emerald-800 ring-emerald-600/10",
  amber: "bg-amber-50 text-amber-900 ring-amber-600/10",
  rose: "bg-rose-50 text-rose-800 ring-rose-600/10",
  sky: "bg-sky-50 text-sky-800 ring-sky-600/10",
  indigo: "bg-indigo-50 text-indigo-800 ring-indigo-600/10",
  zinc: "bg-zinc-100 text-zinc-700 ring-zinc-500/10",
  brand: "bg-brand-50 text-brand-700 ring-brand-600/10",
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
