import { useRef, useState } from "react"
import { Upload } from "lucide-react"
import { uploadFile } from "../lib/api"
import { t as translate, useUILanguage } from "../lib/i18n"

/** Thumbnail src rebuilt from a Frappe /files/ path with the name
 * URI-encoded, so pasted text never reaches <img src> as-is
 * (js/xss-through-dom). A pasted external URL saves but shows no preview. */
function filesThumb(value: string): string | null {
  const m = /^\/files\/([^/?#]+)$/.exec(value)
  if (!m) return null
  try {
    return "/files/" + encodeURIComponent(decodeURIComponent(m[1]))
  } catch {
    return null // malformed %-escape
  }
}

/** An image input that accepts an upload OR a pasted URL, with the
 * recommended size/format spelled out so galleries stay tidy. */
export default function ImageField(props: {
  label?: string
  hint: string
  value: string
  onChange: (url: string) => void
  /** Fired after a successful file upload (not paste). Use to auto-save. */
  onUploaded?: (url: string) => void
  /** Attach the File to this document field (needed for Attach Image). */
  attach?: { doctype: string; docname: string; fieldname: string }
  accept?: string
  placeholder?: string
}) {
  useUILanguage()
  const fileRef = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const thumb = filesThumb(props.value)

  const pick = async (f: File | undefined) => {
    if (!f) return
    setBusy(true)
    setErr(null)
    try {
      const url = await uploadFile(f, props.attach)
      props.onChange(url)
      props.onUploaded?.(url)
    } catch (e) {
      setErr(
        e instanceof Error && e.message
          ? translate(e.message)
          : translate("Upload failed - try a smaller file (under 2 MB)."),
      )
    } finally {
      setBusy(false)
      if (fileRef.current) fileRef.current.value = ""
    }
  }

  return (
    <div className="block">
      {props.label && (
        <span className="mb-1 block text-sm font-medium text-zinc-600">
          {translate(props.label)}
        </span>
      )}
      <div className="flex items-center gap-2">
        {thumb ? (
          <img
            src={thumb}
            alt=""
            className="size-9 shrink-0 rounded-md border border-zinc-200 bg-zinc-50 object-cover"
          />
        ) : null}
        <input
          className="min-w-0 flex-1 rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
          placeholder={(props.placeholder ? translate(props.placeholder) : translate("Upload, or paste an image URL"))}
          value={props.value}
          onChange={(e) => props.onChange(e.target.value)}
        />
        <button
          type="button"
          className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm text-zinc-700 hover:border-brand-400 disabled:opacity-50"
          disabled={busy}
          onClick={() => fileRef.current?.click()}
        >
          <Upload className="size-3.5" aria-hidden />
          {busy ? translate("Uploading…") : translate("Upload")}
        </button>
        <input
          ref={fileRef}
          type="file"
          className="hidden"
          accept={props.accept ?? "image/png,image/jpeg,image/webp"}
          onChange={(e) => pick(e.target.files?.[0])}
        />
      </div>
      {props.hint && (
        <p className="mt-1 text-xs text-zinc-400">{translate(props.hint)}</p>
      )}
      {err && <p className="mt-1 text-xs text-rose-600">{translate(err)}</p>}
    </div>
  )
}
