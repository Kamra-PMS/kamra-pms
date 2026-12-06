import type { ReactNode } from "react"
import { cn } from "../../lib/utils"

/** Consistent page chrome: title, optional description, trailing actions. */
export function PageHeader({
  title,
  description,
  actions,
  className,
}: {
  title: ReactNode
  description?: ReactNode
  actions?: ReactNode
  className?: string
}) {
  return (
    <header className={cn("pms-page-header flex flex-wrap items-start justify-between gap-x-4 gap-y-3", className)}>
      <div className="min-w-0 flex-1">
        <h1 className="pms-page-header-title pms-page-title text-xl font-medium tracking-tight text-zinc-900">
          {title}
        </h1>
        {description ? (
          <p className="pms-page-header-description pms-page-description max-w-2xl text-sm text-zinc-500">
            {description}
          </p>
        ) : null}
      </div>
      {actions ? (
        <div className="pms-page-header-actions flex flex-wrap items-center gap-2">{actions}</div>
      ) : null}
    </header>
  )
}
