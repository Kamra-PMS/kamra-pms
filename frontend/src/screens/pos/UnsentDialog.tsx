/**
 * Asked when Settle is pressed on an open bill with dishes the kitchen has not
 * had: send them, take payment without sending, or go back.
 */
import { useEffect } from "react"
import { Send } from "lucide-react"
import { Button } from "../../components/ui/button"
import { useT } from "../../lib/i18n"
import type { UnsentItem } from "../../lib/unsentItems"

export default function UnsentDialog({ items, busy, onSend, onSkip, onBack }: {
  items: UnsentItem[]
  busy: boolean
  onSend: () => void
  onSkip: () => void
  onBack: () => void
}) {
  const { t, tn } = useT()

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault()
        onBack()
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [onBack])

  return (
    <div
      className="fixed inset-0 z-[60] flex items-end justify-center p-3 sm:items-center"
      role="dialog"
      aria-modal="true"
      aria-labelledby="unsent-title"
    >
      <div className="absolute inset-0 bg-black/40 animate-fade-in" onClick={onBack} aria-hidden />
      <div className="relative z-10 flex max-h-full w-full max-w-md flex-col overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-2xl animate-sheet-in">
        <h2 id="unsent-title" className="border-b border-zinc-100 px-5 py-4 text-lg font-semibold text-zinc-900">
          {tn(items.reduce((sum, i) => sum + i.qty, 0),
            "{n} item not sent to the kitchen", "{n} items not sent to the kitchen")}
        </h2>
        <ul className="min-h-0 flex-1 space-y-1 overflow-y-auto px-5 py-3">
          {items.map((i) => (
            <li key={i.key} className="text-base font-medium text-zinc-700">
              <span className="tabular-nums">{i.qty}×</span> {i.name}
            </li>
          ))}
        </ul>
        <div className="space-y-2 border-t border-zinc-100 p-5">
          <Button className="h-14 w-full text-base" disabled={busy} onClick={onSend}>
            <Send className="size-5" />
            {t("Send to kitchen")}
          </Button>
          <div className="flex gap-2">
            <Button variant="outline" className="h-12 flex-1 text-base" disabled={busy} onClick={onSkip}>
              {t("Don't send")}
            </Button>
            {/* focused first: a stray Enter must neither send nor settle */}
            <Button variant="ghost" className="h-12 flex-1 text-base" autoFocus onClick={onBack}>
              {t("Back")}
            </Button>
          </div>
          <p className="text-center text-sm text-zinc-500">
            {t("Don't send charges them without sending. They cannot be sent after the bill is closed.")}
          </p>
        </div>
      </div>
    </div>
  )
}
