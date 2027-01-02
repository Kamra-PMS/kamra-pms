import { useCallback, useRef, useState } from "react"
import { Camera, Check, Loader2, RefreshCw, ScanLine, TriangleAlert, Upload } from "lucide-react"
import { call } from "../lib/api"
import { toDownscaledDataUrl } from "../lib/imageFile"
import { Button } from "./ui/button"
import { cn } from "../lib/utils"
import { t as translate, useUILanguage } from "../lib/i18n"

/* Capture a photo of a guest's ID.
 *
 * Deliberately does NOT use lib/api.ts `uploadFile()`. That helper hardcodes
 * is_private="0" and sends no doctype/docname, so whatever it uploads lands on
 * a public, guessable /files/ URL attached to nothing. That is fine for a menu
 * photo and catastrophic for an Aadhaar card. This posts a data URL to a
 * token- or role-gated Kamra endpoint that forces is_private=1 instead.
 *
 * One component, two callers: the guest's check-in page passes
 * kamra.public_api.precheckin_upload_id + a token, the desk passes
 * kamra.api.upload_id_document + a reservation. Mirrors the backend, where
 * both gates land in the same storage helper.
 *
 * Labels are passed in already translated (the parent uses t()); defaults
 * are translated here. Callers key this component by guest/booking so an
 * uploaded preview never carries over to a different guest.
 */

export function IdDocumentField({
  method, params, uploaded, onUploaded, label, hint,
  buttonLabel, replaceLabel, receivedLabel, onScan, scanOpen = false, scanControls, scanTitle,
  onCamera, cameraBusy = false, previewSrc, onPreview, onBusyChange,
}: {
  /** Whitelisted method: the guest's token endpoint or the desk's. */
  method: string
  /** Everything but `data` - a token, or a reservation. */
  params: Record<string, unknown>
  /** Server-side truth: has this booking already got one? */
  uploaded: boolean
  onUploaded: () => void
  /** Already translated by the caller (or the English default is used). */
  label?: string
  hint?: string
  buttonLabel?: string
  replaceLabel?: string
  receivedLabel?: string
  /** Optional scanner action shown beside the upload button. */
  onScan?: () => void
  scanOpen?: boolean
  scanControls?: string
  scanTitle?: string
  /** Optional direct-camera action for the ID document. */
  onCamera?: () => void
  cameraBusy?: boolean
  /** Existing server-side image to preview before a new local upload. */
  previewSrc?: string | null
  /** Called with the new data URL after a successful local upload. */
  onPreview?: (data: string) => void
  /** Tells the parent dialog when this field has an upload in flight. */
  onBusyChange?: (busy: boolean) => void
}) {
  useUILanguage()
  const fileRef = useRef<HTMLInputElement>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const pick = useCallback(async (file: File | undefined) => {
    if (!file || busy || cameraBusy) return
    setBusy(true)
    onBusyChange?.(true)
    setErr(null)
    try {
      const data = await toDownscaledDataUrl(file)
      await call(method, { ...params, data })
      // Kept only for this session: Frappe refuses a Guest session any private
      // file, so after a reload the guest sees "received", never the image.
      setPreview(data)
      onPreview?.(data)
      onUploaded()
    } catch (e) {
      setErr(e instanceof Error ? translate(e.message) : String(e))
    } finally {
      setBusy(false)
      onBusyChange?.(false)
      if (fileRef.current) fileRef.current.value = ""
    }
  }, [method, params, onUploaded, busy, cameraBusy, onBusyChange, onPreview])

  const have = uploaded || !!preview || !!previewSrc
  const shownPreview = preview || previewSrc
  const labelText = label ?? translate("Upload the ID document")
  const buttonText = buttonLabel ?? translate("Upload ID document")
  const replaceText = replaceLabel ?? translate("Replace ID document")
  const receivedText = receivedLabel ?? translate("ID document received")

  return (
    <div>
      <input
        ref={fileRef}
        type="file"
        accept="image/*"
        className="hidden"
        aria-hidden="true"
        tabIndex={-1}
        disabled={busy || cameraBusy}
        onChange={(e) => void pick(e.target.files?.[0])}
      />

      {shownPreview && (
        <img src={shownPreview} alt={translate("ID document preview")}
          className="mb-2 max-h-44 max-w-full w-auto rounded-lg border border-zinc-200 object-contain" />
      )}

      <div
        className={cn("flex flex-col gap-3 rounded-lg border p-3 sm:flex-row sm:items-center",
          have ? "border-emerald-300 bg-emerald-50/60" : "border-zinc-300 bg-white")}
      >
        <div role="status" aria-live="polite" className="flex min-w-0 flex-1 items-center gap-3">
          {have ? (
            <Check className="size-5 shrink-0 text-emerald-600" />
          ) : (
            <Upload className="size-5 shrink-0 text-zinc-400" />
          )}
          <div className="min-w-0 flex-1">
            <div className={cn("text-sm font-semibold",
              have ? "text-emerald-800" : "text-zinc-700")}>
              {have ? receivedText : labelText}
            </div>
            {hint && !have && <div className="mt-0.5 text-xs text-zinc-500">{hint}</div>}
          </div>
        </div>
        <div className="flex w-full shrink-0 flex-col gap-2 sm:w-auto sm:flex-row sm:flex-wrap">
          {onCamera && (
            <Button type="button" variant="outline" disabled={busy || cameraBusy} onClick={onCamera}
              className="w-full justify-center sm:w-auto">
              <Camera className="size-4" />
              {have ? translate("Retake ID photo") : translate("Take ID photo")}
            </Button>
          )}
          {onScan && (
            <Button type="button" variant="outline" disabled={busy || cameraBusy} onClick={onScan}
              aria-expanded={scanOpen}
              aria-controls={scanControls}
              title={scanTitle}
              className="w-full justify-center sm:w-auto">
              <ScanLine className="size-4" />
              {scanOpen ? translate("Close scanner") : translate("Scan ID")}
            </Button>
          )}
          <Button type="button" variant="outline" disabled={busy || cameraBusy}
            onClick={() => fileRef.current?.click()} className="w-full justify-center sm:w-auto">
            {busy ? <Loader2 className="size-4 animate-spin" />
              : have ? <RefreshCw className="size-4" />
                : <Upload className="size-4" />}
            {busy ? translate("Uploading") : have ? replaceText : buttonText}
          </Button>
        </div>
      </div>

      {err && (
        <div role="alert"
          className="mt-2 flex items-start gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
          <TriangleAlert className="mt-px size-3.5 shrink-0" />{err}
        </div>
      )}
    </div>
  )
}
