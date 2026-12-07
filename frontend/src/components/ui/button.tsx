import { cn } from "../../lib/utils"
import type { ButtonHTMLAttributes } from "react"

type Variant = "primary" | "outline" | "ghost"

const variants: Record<Variant, string> = {
  primary:
    "bg-brand-700 text-white hover:bg-[color-mix(in_srgb,var(--color-brand-700)_82%,black)] focus-visible:outline-brand-700",
  outline:
    "border border-zinc-300 bg-white text-zinc-700 hover:bg-zinc-50 focus-visible:outline-zinc-400",
  ghost: "text-zinc-600 hover:bg-zinc-100 focus-visible:outline-zinc-400",
}

export function Button({
  className,
  variant = "primary",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      className={cn(
        "pms-button",
        variant === "primary" && !/(?:^|\s)(?:[\w-]+:)*bg-/.test(className ?? "") && "pms-button-primary",
        "inline-flex min-h-11 items-center justify-center gap-1.5 whitespace-nowrap rounded-[var(--radius-pms)] px-3 py-1.5 text-sm font-medium leading-normal tracking-wide sm:min-h-9",
        "transition-colors focus-visible:outline-2 focus-visible:outline-offset-2",
        "disabled:pointer-events-none disabled:opacity-50",
        variants[variant],
        className,
      )}
      {...props}
    />
  )
}
