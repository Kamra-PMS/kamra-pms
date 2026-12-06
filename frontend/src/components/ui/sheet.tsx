import { useEffect } from "react"
import { X } from "lucide-react"
import { Button } from "./button"
import { t as translate, useUILanguage } from "../../lib/i18n"

/**
 * Right-side drawer for create/edit forms - TravigoPMS's standard form surface.
 * Content scrolls; header and footer stay pinned.
 */
export function Sheet(props: {
  title: string
  description?: string
  onClose: () => void
  footer?: React.ReactNode
  children: React.ReactNode
  /** Wide surface (~2/3 screen) for rich detail panels. */
  wide?: boolean
}) {
  useUILanguage()
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") props.onClose()
    }
    document.addEventListener("keydown", onKey)
    document.body.style.overflow = "hidden"
    return () => {
      document.removeEventListener("keydown", onKey)
      document.body.style.overflow = ""
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true">
      <div
        className="absolute inset-0 bg-black/40 animate-fade-in"
        onClick={props.onClose}
        aria-hidden
      />
      <div
        className={
          props.wide
            ? "absolute inset-y-0 end-0 flex h-[100dvh] w-full flex-col border-s border-zinc-200 bg-white shadow-[0_0_40px_rgb(26_24_22/0.08)] animate-sheet-in md:w-2/3"
            : "absolute inset-y-0 end-0 flex h-[100dvh] w-full max-w-md flex-col border-s border-zinc-200 bg-white shadow-[0_0_40px_rgb(26_24_22/0.08)] animate-sheet-in"
        }
      >
        <div className="flex items-start justify-between gap-3 border-b border-zinc-200 px-4 py-3.5 pt-[max(0.875rem,env(safe-area-inset-top))] sm:px-6 sm:py-4">
          <div className="min-w-0 flex-1">
            <h2 className="break-words text-base font-medium tracking-tight leading-snug text-zinc-900 sm:text-lg">{props.title}</h2>
            {props.description && (
              <p className="mt-0.5 break-words text-sm text-zinc-500">
                {props.description}
              </p>
            )}
          </div>
          <Button variant="ghost" className="size-9 shrink-0 p-0" onClick={props.onClose} aria-label={translate("Close")}>
            <X className="size-5" />
          </Button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4 sm:px-6 sm:py-5">{props.children}</div>

        {props.footer && (
          <div className="border-t border-zinc-200 bg-zinc-50 px-4 py-3.5 pb-[max(0.875rem,env(safe-area-inset-bottom))] sm:px-6 sm:py-4">
            {props.footer}
          </div>
        )}
      </div>
    </div>
  )
}
