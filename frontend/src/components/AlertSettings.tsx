/*  The alert switches, one tap from the sidebar: notifications on or off,
    the notification sound on or off, and the POS and kitchen sound on its
    own. Kept on this device. "Test sound" plays the file whatever the
    switches say, which also unlocks audio in the browser. */

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { Bell, BellOff, X } from "lucide-react"
import { usePref, type Pref } from "../lib/notifications"
import { previewSound } from "../lib/sound"
import { useT, t as translate, useUILanguage } from "../lib/i18n"
import { cn } from "../lib/utils"


function Switch({ pref, title, hint, disabled }: {
  pref: Pref; title: string; hint: string; disabled?: boolean
}) {
  useUILanguage()
  const [on, set] = usePref(pref)
  return (
    <label className={cn("flex items-start gap-2.5 py-1.5", disabled && "opacity-50")}>
      <input type="checkbox" role="switch" className="mt-0.5 size-4 accent-brand-600"
        checked={on} disabled={disabled} onChange={(e) => set(e.target.checked)} />
      <span className="min-w-0">
        <span className="block text-sm font-medium text-zinc-800">{translate(title)}</span>
        <span className="block text-xs text-zinc-500">{translate(hint)}</span>
      </span>
    </label>
  )
}

export default function AlertSettings({ compact = false }: { compact?: boolean }) {
  const { t } = useT()
  const [open, setOpen] = useState(false)
  const [notify] = usePref("notify")
  const panelId = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const popover = useRef<HTMLDivElement>(null)
  const [position, setPosition] = useState({ top: 0, left: 0 })

  useLayoutEffect(() => {
    if (!compact || !open) return
    const place = () => {
      const anchor = trigger.current
      const panel = popover.current
      if (!anchor || !panel) return
      if (!anchor.getClientRects().length) {
        setOpen(false)
        return
      }
      const rect = anchor.getBoundingClientRect()
      const { width, height } = panel.getBoundingClientRect()
      const gap = 12
      const rtl = document.documentElement.dir === "rtl"
      let left = rtl ? rect.left - width - gap : rect.right + gap
      if (left < gap || left + width > window.innerWidth - gap) {
        left = rtl ? rect.right + gap : rect.left - width - gap
      }
      const next = {
        left: Math.max(gap, Math.min(left, window.innerWidth - width - gap)),
        top: Math.max(gap, Math.min(rect.bottom - height, window.innerHeight - height - gap)),
      }
      setPosition((current) => current.left === next.left && current.top === next.top ? current : next)
    }
    place()
    const observer = new ResizeObserver(place)
    if (popover.current) observer.observe(popover.current)
    if (trigger.current) observer.observe(trigger.current)
    window.addEventListener("resize", place)
    window.addEventListener("scroll", place, true)
    return () => {
      observer.disconnect()
      window.removeEventListener("resize", place)
      window.removeEventListener("scroll", place, true)
    }
  }, [compact, open])

  useEffect(() => {
    if (!compact || !open) return
    const opener = trigger.current
    let restore: "immediate" | "deferred" | "none" = "immediate"
    popover.current?.querySelector<HTMLInputElement>('input:not(:disabled)')?.focus()
    const onPointer = (event: PointerEvent) => {
      const target = event.target as Node
      if (popover.current?.contains(target) || trigger.current?.contains(target)) return
      const control = target instanceof Element && target.closest(
        'a[href], area[href], button, input, select, textarea, summary, label, [tabindex], [contenteditable]:not([contenteditable="false"]), [role="button"], [role="link"], [role="menuitem"], [role="tab"], [role="switch"], [role="checkbox"], [role="radio"]',
      )
      // Let an outside control receive the click's normal focus. A static
      // surface instead returns to the opener after pointer defaults settle.
      restore = control ? "none" : "deferred"
      setOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return
      event.preventDefault()
      setOpen(false)
    }
    document.addEventListener("pointerdown", onPointer)
    document.addEventListener("keydown", onKey)
    return () => {
      document.removeEventListener("pointerdown", onPointer)
      document.removeEventListener("keydown", onKey)
      const returnFocus = () => {
        if (!opener?.isConnected || !opener.getClientRects().length) return
        const active = document.activeElement
        if (restore === "deferred" && active !== document.body && active !== document.documentElement && active !== opener) return
        opener.focus({ preventScroll: true })
      }
      if (restore === "immediate") returnFocus()
      else if (restore === "deferred") window.requestAnimationFrame(returnFocus)
    }
  }, [compact, open])

  const settings = (
    <div
      id={panelId}
      ref={compact ? popover : undefined}
      role={compact ? "dialog" : undefined}
      aria-label={compact ? t("Alerts and sound") : undefined}
      style={compact ? position : undefined}
      className={cn(
        "rounded-xl border border-zinc-200 bg-white p-3",
        compact
          ? "pms-chrome pms-alert-settings-popover fixed z-[70] max-h-[calc(100dvh-1.5rem)] w-80 max-w-[calc(100vw-1.5rem)] overflow-y-auto shadow-xl"
          : "mb-2 shadow-sm",
      )}
    >
      {compact && (
        <div className="mb-1 flex items-center justify-between gap-2">
          <p className="text-sm font-semibold text-zinc-900">{t("Alerts and sound")}</p>
          <button type="button" onClick={() => setOpen(false)} aria-label={t("Close")}
            className="grid size-9 shrink-0 place-items-center rounded-lg text-zinc-500 hover:bg-zinc-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600">
            <X className="size-4" aria-hidden />
          </button>
        </div>
      )}
      <Switch pref="notify" title={t("Notifications")}
        hint={t("An alert on screen when a booking, ticket or laundry order comes in.")} />
      <Switch pref="sound" disabled={!notify} title={t("Notification sound")}
        hint={t("Play a sound with those alerts.")} />
      <Switch pref="pos" title={t("POS and kitchen sound")}
        hint={t("A sound for new orders at the kitchen. Separate from the rest.")} />
      <button onClick={previewSound}
        className="mt-1 text-xs font-medium text-brand-700 hover:underline">
        {t("Test sound")}
      </button>
      <p className="mt-2 text-[11px] text-zinc-400">{t("These apply to this device only.")}</p>
    </div>
  )
  return (
    <div className={cn("pms-alert-settings", !compact && "px-1")}>
      {open && (compact ? createPortal(settings, document.body) : settings)}
      <button ref={trigger} type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
        aria-controls={open ? panelId : undefined} aria-haspopup={compact ? "dialog" : undefined}
        aria-label={t("Alerts and sound")} title={compact ? t("Alerts and sound") : undefined}
        className={cn(
          "flex items-center gap-2 rounded-lg text-xs font-medium text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600",
          compact ? "size-10 justify-center" : "w-full px-1.5 py-1.5",
        )}>
        {notify ? <Bell className="size-4" aria-hidden /> : <BellOff className="size-4" aria-hidden />}
        <span className={compact ? "sr-only" : undefined}>{t("Alerts and sound")}</span>
      </button>
    </div>
  )
}
