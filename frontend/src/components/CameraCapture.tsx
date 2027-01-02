/*  Take a picture with the device camera: the guest's photo at the desk, or
    a quick shot of an ID card. Opens the camera only while this is on
    screen and stops it on close. When there is no camera, or the browser
    refuses it, it says so plainly and the desk can upload a file instead.
    With `crop`, a box over the picture offers to keep only that part: dragged
    by hand, or by keyboard (C opens it, arrows move it, + and - resize it).
    The box for an ID is remembered on this computer, because a desk's camera
    and the spot for the card stay put; a face photo's box never is.
    Hands back a JPEG data URL. */

import { useEffect, useRef, useState, type PointerEvent } from "react"
import { Camera, Crop, RefreshCw, SwitchCamera, Undo2, X } from "lucide-react"
import { useT, t as translate } from "../lib/i18n"
import { cn } from "../lib/utils"
import { bigEnough, boxBetween, cardBox, cropPixels, moveBox, pointOn, scaleBox, stretchBox, type CropBox, type Point } from "../lib/crop"
import { rememberBox, savedBox } from "../lib/cropMemory"
import { Button } from "./ui/button"

const Key = ({ children }: { children: string }) => (
  <kbd aria-hidden className="ms-1 hidden rounded border border-current/30 px-1 text-[10px] font-semibold opacity-80 md:inline">{children}</kbd>
)

interface Picture { url: string; width: number; height: number }

/** Draw a picture, or part of one, into a JPEG of its own. */
function toPicture(from: CanvasImageSource, x: number, y: number, width: number, height: number): Picture {
  const c = document.createElement("canvas")
  c.width = width
  c.height = height
  c.getContext("2d")?.drawImage(from, x, y, width, height, 0, 0, width, height)
  return { url: c.toDataURL("image/jpeg", 0.9), width, height }
}

export default function CameraCapture({ title, facing = "user", crop, onUse, onClose }: {
  title: string
  /** "user" for a face, "environment" for a document on a tablet or phone */
  facing?: "user" | "environment"
  /** let the desk crop the picture before using it: an ID card, or a face */
  crop?: "id" | "photo"
  onUse: (dataUrl: string) => void
  onClose: () => void
}) {
  const { t } = useT()
  const video = useRef<HTMLVideoElement>(null)
  const [mode, setMode] = useState(facing)
  const [shot, setShot] = useState<Picture | null>(null)
  /** the picture as taken, kept while a cropped one is on screen */
  const [whole, setWhole] = useState<Picture | null>(null)
  const image = useRef<HTMLImageElement>(null)
  const dragFrom = useRef<Point | null>(null)
  const [box, setBox] = useState<CropBox | null>(null)
  /** the drag was let go: ask whether to crop */
  const [asking, setAsking] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const root = useRef<HTMLDivElement>(null)

  // keys belong to the camera while it is open; then the cursor goes back
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null
    root.current?.focus()
    return () => before?.focus()
  }, [])

  useEffect(() => {
    if (shot) return
    let stream: MediaStream | null = null
    let gone = false
    if (!navigator.mediaDevices?.getUserMedia) {
      setErr(t("This browser cannot use a camera here. Upload a picture instead."))
      return
    }
    navigator.mediaDevices.getUserMedia({ video: { facingMode: mode, width: { ideal: 1280 } }, audio: false })
      .then((s) => {
        if (gone) { s.getTracks().forEach((tr) => tr.stop()); return }
        stream = s
        setErr(null)
        if (video.current) { video.current.srcObject = s; void video.current.play() }
      })
      .catch(() => setErr(t("No camera, or the browser blocked it. Allow the camera, or upload a picture instead.")))
    return () => { gone = true; stream?.getTracks().forEach((tr) => tr.stop()) }
  }, [mode, shot, t])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation()  // the check-in panel behind closes on Escape too
        if (box) dropBox()
        else onClose()
        return
      }
      if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return
      const on = document.activeElement
      const onButton = on?.tagName === "BUTTON" && root.current?.contains(on)
      const does = keyDoes(e)
      if (!does || (onButton && (e.key === "Enter" || e.key === " "))) return
      e.preventDefault()
      e.stopPropagation()
      does()
      // the pressed button may be gone: keep the keys here
      root.current?.focus()
    }
    window.addEventListener("keydown", onKey, true)
    return () => window.removeEventListener("keydown", onKey, true)
  })

  /** What a key does right now, or nothing. */
  function keyDoes(e: KeyboardEvent): (() => void) | undefined {
    if (box && crop) {
      const step = e.repeat ? 0.02 : 0.01
      const by = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key]
      const to = by ? (e.shiftKey ? stretchBox : moveBox)(box, by[0], by[1])
        : e.key === "+" || e.key === "=" ? scaleBox(box, 1.03)
          : e.key === "-" || e.key === "_" ? scaleBox(box, 1 / 1.03) : null
      if (to) return () => setBox(to)
    }
    if (e.repeat) return undefined
    const key = e.key.toLowerCase()
    if (key === "enter") return box ? (asking ? cropToBox : undefined) : shot ? () => onUse(shot.url) : err ? undefined : capture
    if (!shot || box) return undefined
    if (key === "c" && crop && !whole) return openBox
    if (key === "u" && whole) return undoCrop
    if (key === "r") return retake
    return undefined
  }

  function openBox() {
    if (!shot) return
    setBox((crop === "id" ? savedBox() : null) ?? cardBox(shot.width, shot.height))
    setAsking(true)
  }

  function undoCrop() {
    setShot(whole)
    setWhole(null)
  }

  function capture() {
    const v = video.current
    if (!v || !v.videoWidth) return
    setShot(toPicture(v, 0, 0, v.videoWidth, v.videoHeight))
  }

  function dropBox() {
    dragFrom.current = null
    setBox(null)
    setAsking(false)
  }

  function startDrag(e: PointerEvent<HTMLDivElement>) {
    if (!crop || !e.isPrimary || e.button !== 0) return
    e.preventDefault()
    e.currentTarget.setPointerCapture(e.pointerId)
    dragFrom.current = pointOn(e.currentTarget.getBoundingClientRect(), e.clientX, e.clientY)
    setBox(null)
    setAsking(false)
  }

  function drag(e: PointerEvent<HTMLDivElement>) {
    if (!dragFrom.current || !e.isPrimary) return
    setBox(boxBetween(dragFrom.current, pointOn(e.currentTarget.getBoundingClientRect(), e.clientX, e.clientY)))
  }

  function endDrag(e: PointerEvent<HTMLDivElement>) {
    if (!dragFrom.current || !e.isPrimary) return
    const b = boxBetween(dragFrom.current, pointOn(e.currentTarget.getBoundingClientRect(), e.clientX, e.clientY))
    if (!bigEnough(b)) return dropBox()
    dragFrom.current = null
    setBox(b)
    setAsking(true)
  }

  function cropToBox() {
    if (!shot || !box || !image.current) return
    // a second crop is measured on the cropped picture: not where the card lies
    if (crop === "id" && !whole) rememberBox(box)
    const p = cropPixels(box, shot.width, shot.height)
    setWhole(whole ?? shot)
    setShot(toPicture(image.current, p.x, p.y, p.w, p.h))
    dropBox()
  }

  function retake() {
    dropBox()
    setWhole(null)
    setShot(null)
  }

  return (
    <div className="fixed inset-0 z-[70] flex items-end justify-center p-3 outline-none sm:items-center" role="dialog" aria-modal="true" aria-label={translate(title)}
      data-keys="camera" ref={root} tabIndex={-1}>
      <div className="absolute inset-0 bg-black/50" onClick={onClose} aria-hidden />
      <div className="relative z-10 w-full max-w-lg overflow-hidden rounded-2xl bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-zinc-800">{translate(title)}</h2>
          <button type="button" onClick={onClose} aria-label={t("Close")}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700">
            <X className="size-5" />
          </button>
        </div>
        <div className="bg-zinc-900">
          {shot ? (
            <div className={cn("relative mx-auto select-none overflow-hidden", crop && "cursor-crosshair touch-none")}
              style={{ aspectRatio: `${shot.width} / ${shot.height}`,
                width: `min(100%, calc(60vh * ${shot.width / shot.height}))` }}
              onPointerDown={startDrag} onPointerMove={drag} onPointerUp={endDrag} onPointerCancel={dropBox}>
              <img ref={image} src={shot.url} alt={t("Captured picture")} draggable={false} className="size-full" />
              {box && (
                <div aria-hidden className="pointer-events-none absolute border-2 border-white shadow-[0_0_0_9999px_rgb(0_0_0/0.55)]"
                  style={{ left: `${box.x * 100}%`, top: `${box.y * 100}%`,
                    width: `${box.w * 100}%`, height: `${box.h * 100}%` }} />
              )}
            </div>
          ) : err ? (
            <p className="px-4 py-16 text-center text-sm text-zinc-200">{translate(err)}</p>
          ) : (
            <video ref={video} playsInline muted className="mx-auto max-h-[60vh] w-full object-contain" />
          )}
        </div>
        {crop && shot && (
          <p role="status" className={cn("px-4 pt-3 text-sm", asking ? "font-semibold text-zinc-800" : "text-zinc-500")}>
            {asking ? t("Crop the picture to this box?") : t("To crop, drag a box over the part to keep.")}
            <span className="hidden font-normal text-zinc-500 md:inline">
              {" "}{asking ? t("Arrows move it, + and − resize it, Shift + arrows move one side.") : whole ? "" : t("Or press C.")}
            </span>
          </p>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
          {shot && asking ? (
            <>
              <Button variant="outline" onClick={dropBox}>{t("Don't crop")}<Key>Esc</Key></Button>
              <Button onClick={cropToBox}><Crop className="size-4" />{t("Crop")}<Key>Enter</Key></Button>
            </>
          ) : shot ? (
            <>
              <span className="flex flex-wrap gap-2">
                <Button variant="outline" onClick={retake}>
                  <RefreshCw className="size-4" />{t("Retake")}<Key>R</Key>
                </Button>
                {whole && (
                  <Button variant="outline" onClick={undoCrop}>
                    <Undo2 className="size-4" />{t("Undo crop")}<Key>U</Key>
                  </Button>
                )}
              </span>
              <Button onClick={() => onUse(shot.url)}>{t("Use this picture")}<Key>Enter</Key></Button>
            </>
          ) : (
            <>
              <Button variant="outline" disabled={!!err}
                onClick={() => setMode((m) => (m === "user" ? "environment" : "user"))}
                title={t("Switch between the front and back camera")}>
                <SwitchCamera className="size-4" />{t("Switch camera")}
              </Button>
              <Button disabled={!!err} onClick={capture}>
                <Camera className="size-4" />{t("Take picture")}<Key>Enter</Key>
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
