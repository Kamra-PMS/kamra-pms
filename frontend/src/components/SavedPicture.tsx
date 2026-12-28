/*  A picture already saved, small enough to sit in a row of text: press it to see it full size,
    press the X to delete it. */

import { useEffect, useRef, useState } from "react"
import { ImageOff, Loader2 } from "lucide-react"
import { useT } from "../lib/i18n"
import DeletePicture from "./DeletePicture"

export default function SavedPicture({ label, fresh, load, onProfile, onDelete }: {
  /** already translated */
  label: string
  /** the picture just taken on this screen, so it need not be fetched back */
  fresh?: string
  load: () => Promise<{ data: string }>
  onProfile?: boolean
  /** left out when this person may not delete it: no X */
  onDelete?: () => Promise<unknown>
}) {
  const { t } = useT()
  const [stored, setStored] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  const [big, setBig] = useState(false)
  // the caller's function is new on every draw; the picture is fetched once
  const fetchIt = useRef(load)

  useEffect(() => {
    if (fresh) return
    let live = true
    fetchIt.current().then((r) => { if (live) setStored(r.data) }).catch(() => { if (live) setFailed(true) })
    return () => { live = false }
  }, [fresh])

  useEffect(() => {
    if (!big) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return
      e.stopPropagation()  // the panel behind closes on Escape too
      setBig(false)
    }
    window.addEventListener("keydown", onKey, true)
    return () => window.removeEventListener("keydown", onKey, true)
  }, [big])

  // an older upload may be a PDF, which has no picture to show
  const src = [fresh, stored].find((x) => x?.startsWith("data:image/"))

  return (
    <div className="relative me-2 shrink-0">
      {src ? (
        <button type="button" onClick={() => setBig(true)} title={`${label}: ${t("Open full size")}`} className="block">
          <img src={src} alt={label} className="h-10 w-14 rounded-md border border-zinc-200 object-cover" />
        </button>
      ) : (
        <div className="flex h-10 w-14 items-center justify-center rounded-md border border-zinc-200 bg-zinc-50 text-zinc-400">
          {failed || stored ? <ImageOff className="size-5" aria-hidden /> : <Loader2 className="size-5 animate-spin" aria-hidden />}
        </div>
      )}
      {onDelete && <DeletePicture label={label} onProfile={onProfile} onDelete={onDelete} />}
      {big && src && (
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true"
          aria-label={label} onClick={() => setBig(false)}>
          <img src={src} alt={label} className="max-h-full max-w-full rounded-lg object-contain" />
        </div>
      )}
    </div>
  )
}
