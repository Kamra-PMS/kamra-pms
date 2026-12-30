import type { ReactNode } from "react"
import { cn } from "../../lib/utils"

/** A room number drawn as the tag on its key: one shape wherever a stay names its room. */
export function RoomTag({ children, title }: { children?: ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex h-6 min-w-14 shrink-0 items-center gap-1.5 rounded-md border ps-1.5 pe-2 text-xs font-medium tabular-nums",
        children ? "border-zinc-300 bg-zinc-50 text-zinc-800" : "border-dashed border-zinc-300 text-zinc-500",
      )}
    >
      <span className="size-1.5 rounded-full border border-zinc-400 bg-white" aria-hidden />
      <span className="sr-only">{title}</span>
      <span aria-hidden={!!title}>{children ?? "–"}</span>
    </span>
  )
}
