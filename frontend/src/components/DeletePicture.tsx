/*  The X on a saved picture. It asks first: a deleted picture is gone for
    good. Sits in the corner of whatever `relative` box holds the picture.
    ConfirmDelete is the question itself, for any other button that deletes one. */

import { useEffect, useState } from "react"
import { Loader2, Trash2, X } from "lucide-react"
import { serverError } from "../lib/resource"
import { useT, t as translate } from "../lib/i18n"
import { Button } from "./ui/button"

export default function DeletePicture({ label, onProfile = false, onDelete }: {
  /** whose picture, already translated */
  label: string
  /** kept on the guest's profile, so it goes from there too */
  onProfile?: boolean
  onDelete: () => Promise<unknown>
}) {
  const { t } = useT()
  const [asking, setAsking] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setAsking(true)}
        aria-label={t("Delete picture: {name}", { name: label })} title={t("Delete picture")}
        className="absolute -end-2 -top-2 z-10 rounded-full border border-zinc-300 bg-white p-1 text-zinc-600 shadow-sm hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700">
        <X className="size-3.5" />
      </button>
      {asking && (
        <ConfirmDelete title={t("Delete this picture?")} keep={t("Keep it")} remove={t("Delete")}
          onDelete={onDelete} onClose={() => setAsking(false)}>
          <p>{label}</p>
          <p>
            {onProfile
              ? t("It is also deleted from the guest's profile. This can't be undone.")
              : t("This can't be undone.")}
          </p>
        </ConfirmDelete>
      )}
    </>
  )
}

/** Every text is already translated. */
export function ConfirmDelete({ title, keep, remove: removeLabel, children, onDelete, onClose }: {
  title: string
  keep: string
  remove: string
  children: React.ReactNode
  onDelete: () => Promise<unknown>
  onClose: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return
      e.stopPropagation()  // the panel behind closes on Escape too
      if (!busy) onClose()
    }
    window.addEventListener("keydown", onKey, true)
    return () => window.removeEventListener("keydown", onKey, true)
  }, [busy, onClose])

  async function remove() {
    setBusy(true)
    setErr(null)
    try {
      await onDelete()
      onClose()
    } catch (e) {
      setErr(serverError(e))
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-[80] flex items-center justify-center p-4" role="alertdialog" aria-modal="true"
      aria-label={title}>
      <div className="absolute inset-0 bg-black/50" onClick={() => { if (!busy) onClose() }} aria-hidden />
      <div className="relative w-full max-w-sm rounded-2xl bg-white p-4 text-start shadow-2xl">
        <h2 className="text-sm font-semibold text-zinc-900">{title}</h2>
        <div className="mt-1 space-y-1 text-sm text-zinc-600">{children}</div>
        {err && <p className="mt-2 text-xs font-medium text-rose-700">{translate(err)}</p>}
        <div className="mt-4 flex justify-end gap-2">
          <Button type="button" variant="outline" autoFocus disabled={busy} onClick={onClose}>{keep}</Button>
          <Button type="button" disabled={busy} className="!bg-rose-600 hover:!bg-rose-700" onClick={() => void remove()}>
            {busy ? <Loader2 className="size-4 animate-spin" /> : <Trash2 className="size-4" />}{removeLabel}
          </Button>
        </div>
      </div>
    </div>
  )
}
