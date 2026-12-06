import { cn } from "../../lib/utils"
import type { HTMLAttributes } from "react"

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "pms-card rounded-[0.875rem] border border-zinc-200 bg-white shadow-[var(--shadow-pms)]",
        className,
      )}
      {...props}
    />
  )
}

export function CardHeader({
  className,
  ...props
}: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn("pms-card-header flex flex-wrap items-center justify-between gap-x-4 gap-y-2.5 px-4 pt-4 last:pb-4 sm:px-5", className)}
      {...props}
    />
  )
}

export function CardTitle({
  className,
  ...props
}: HTMLAttributes<HTMLHeadingElement>) {
  return (
    <h2
      className={cn(
        "pms-card-title text-sm font-medium tracking-tight text-zinc-800",
        className,
      )}
      {...props}
    />
  )
}

export function CardContent({
  className,
  ...props
}: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("pms-card-content px-4 py-4 sm:px-5", className)} {...props} />
}
