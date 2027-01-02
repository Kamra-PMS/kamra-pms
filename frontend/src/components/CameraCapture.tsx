/*  Take a picture with the device camera: the guest's photo at the desk, or
    a quick shot of an ID card. Opens the camera only while this is on
    screen and stops it on close. When there is no camera, or the browser
    refuses it, it says so plainly and the desk can upload a file instead.
    Hands back a JPEG data URL. */

import { useEffect, useRef, useState, type ChangeEvent } from "react"
import { Camera, Loader2, RefreshCw, SwitchCamera, Upload, X } from "lucide-react"
import { toDownscaledDataUrl } from "../lib/imageFile"
import { useT, t as translate } from "../lib/i18n"
import { Button } from "./ui/button"


export default function CameraCapture({ title, facing = "user", onUse, onClose }: {
  title: string
  /** "user" for a face, "environment" for a document on a tablet or phone */
  facing?: "user" | "environment"
  onUse: (dataUrl: string) => void
  onClose: () => void
}) {
  const { t } = useT()
  const video = useRef<HTMLVideoElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const [mode, setMode] = useState(facing)
  const [shot, setShot] = useState<string | null>(null)
  const [camErr, setCamErr] = useState<string | null>(null)
  const [fileErr, setFileErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const dialogRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const onCloseRef = useRef(onClose)

  useEffect(() => { onCloseRef.current = onClose }, [onClose])

  useEffect(() => {
    if (shot || camErr) return
    let stream: MediaStream | null = null
    let gone = false
    if (!navigator.mediaDevices?.getUserMedia) {
      setCamErr(t("This browser cannot use a camera here. Upload a picture instead."))
      return
    }
    navigator.mediaDevices.getUserMedia({ video: { facingMode: mode, width: { ideal: 1280 } }, audio: false })
      .then((s) => {
        if (gone) { s.getTracks().forEach((tr) => tr.stop()); return }
        stream = s
        setCamErr(null)
        if (video.current) { video.current.srcObject = s; void video.current.play() }
      })
      .catch(() => setCamErr(t("No camera, or the browser blocked it. Allow the camera, or upload a picture instead.")))
    return () => { gone = true; stream?.getTracks().forEach((tr) => tr.stop()) }
  }, [mode, shot, t, camErr])

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    closeRef.current?.focus()
    // Capture-phase so Escape/Tab stay inside the camera modal and never
    // reach an underlying Sheet (e.g. the check-in sheet).
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation()
        e.preventDefault()
        onCloseRef.current()
        return
      }
      if (e.key === "Tab") {
        const nodes = Array.from(dialogRef.current?.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ) ?? []).filter((el) => el.offsetParent !== null)
        if (!nodes.length) return
        const first = nodes[0]
        const last = nodes[nodes.length - 1]
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault()
          last.focus()
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault()
          first.focus()
        }
      }
    }
    document.addEventListener("keydown", onKey, true)
    return () => {
      document.removeEventListener("keydown", onKey, true)
      previous?.focus?.()
    }
  }, [])

  function capture() {
    const v = video.current
    if (!v || !v.videoWidth) return
    const max = 1600
    const scale = Math.min(1, max / Math.max(v.videoWidth, v.videoHeight))
    const c = document.createElement("canvas")
    c.width = Math.round(v.videoWidth * scale)
    c.height = Math.round(v.videoHeight * scale)
    c.getContext("2d")?.drawImage(v, 0, 0, c.width, c.height)
    setShot(c.toDataURL("image/jpeg", 0.85))
  }

  async function pickFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    e.target.value = ""
    if (!file || busy) return
    setBusy(true)
    setFileErr(null)
    try {
      const data = await toDownscaledDataUrl(file)
      onUse(data)
    } catch (error) {
      setFileErr(error instanceof Error ? translate(error.message) : String(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div ref={dialogRef} className="fixed inset-0 z-[70] flex items-end justify-center p-3 sm:items-center" role="dialog" aria-modal="true" aria-label={translate(title)}>
      <div className="absolute inset-0 bg-black/50" onClick={onClose} aria-hidden />
      <div className="relative z-10 w-full max-w-lg overflow-hidden rounded-2xl bg-white shadow-2xl">
        <input
          ref={fileRef}
          type="file"
          accept="image/*"
          className="hidden"
          onChange={(e) => void pickFile(e)}
        />
        <div className="flex items-center justify-between border-b border-zinc-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-zinc-800">{translate(title)}</h2>
          <button ref={closeRef} type="button" onClick={onClose} aria-label={t("Close")}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700">
            <X className="size-5" />
          </button>
        </div>
        <div className="bg-zinc-900">
          {shot ? (
            <img src={shot} alt={t("Captured picture")} className="mx-auto max-h-[60vh] w-full object-contain" />
          ) : camErr ? (
            <p role="alert" className="px-4 py-16 text-center text-sm text-zinc-200">{translate(camErr)}</p>
          ) : (
            <video ref={video} playsInline muted className="mx-auto max-h-[60vh] w-full object-contain" />
          )}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
          {shot ? (
            <>
              <Button variant="outline" onClick={() => setShot(null)}>
                <RefreshCw className="size-4" />{t("Retake")}
              </Button>
              <Button onClick={() => onUse(shot)}>{t("Use this picture")}</Button>
            </>
          ) : (
            <>
              <Button variant="outline" disabled={busy} onClick={() => fileRef.current?.click()}
                title={t("Upload a saved photo from your device")}>
                {busy ? <Loader2 className="size-4 animate-spin" /> : <Upload className="size-4" />}
                {busy ? t("Uploading") : t("Upload photo")}
              </Button>
              <Button variant="outline" disabled={!!camErr}
                onClick={() => setMode((m) => (m === "user" ? "environment" : "user"))}
                title={t("Switch between the front and back camera")}>
                <SwitchCamera className="size-4" />{t("Switch camera")}
              </Button>
              <Button disabled={!!camErr} onClick={capture}>
                <Camera className="size-4" />{t("Take picture")}
              </Button>
            </>
          )}
        </div>
        {fileErr && (
          <p role="alert" className="px-4 pb-3 text-xs font-medium text-rose-600">{translate(fileErr)}</p>
        )}
      </div>
    </div>
  )
}
