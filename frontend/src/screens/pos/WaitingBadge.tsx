import { cn } from "../../lib/utils"
import { useT } from "../../lib/i18n"

/** Items added to this bill that still wait on this till, not sent or added. */
export default function WaitingBadge({ n, className }: { n: number; className?: string }) {
  const { t } = useT()
  if (!n) return null
  return (
    <span className={cn("shrink-0 rounded-full bg-rose-600 px-1.5 py-0.5 text-[10px] font-bold tabular-nums text-white", className)}>
      {t("{n} not sent", { n })}
    </span>
  )
}
