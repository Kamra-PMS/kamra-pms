import { useEffect, useRef } from "react"
import { useT } from "../lib/i18n"

declare global {
  interface Window {
    turnstile?: {
      render: (el: HTMLElement, opts: Record<string, unknown>) => string
      reset: (id?: string) => void
      remove: (id?: string) => void
    }
  }
}

const SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"

function loadTurnstile(): Promise<void> {
  if (window.turnstile) return Promise.resolve()
  const existing = document.querySelector<HTMLScriptElement>(`script[src="${SCRIPT}"]`)
  if (existing) {
    return new Promise((resolve, reject) => {
      existing.addEventListener("load", () => resolve())
      existing.addEventListener("error", () => reject(new Error("turnstile")))
    })
  }
  return new Promise((resolve, reject) => {
    const script = document.createElement("script")
    script.src = SCRIPT
    script.async = true
    script.defer = true
    script.onload = () => resolve()
    script.onerror = () => reject(new Error("turnstile"))
    document.head.appendChild(script)
  })
}

export function BotCheck(props: {
  siteKey: string
  mode: string
  resetKey: number
  onToken: (token: string) => void
  onExpire: () => void
}) {
  const { t } = useT()
  const host = useRef<HTMLDivElement>(null)
  const widget = useRef<string | null>(null)

  useEffect(() => {
    let cancelled = false
    props.onToken("")
    loadTurnstile().then(() => {
      if (cancelled || !host.current || !window.turnstile) return
      if (widget.current) window.turnstile.remove(widget.current)
      host.current.innerHTML = ""
      widget.current = window.turnstile.render(host.current, {
        sitekey: props.siteKey,
        action: "booking",
        appearance: props.mode === "Invisible" ? "interaction-only" : "always",
        callback: (token: string) => props.onToken(token),
        "expired-callback": () => {
          props.onToken("")
          props.onExpire()
          if (widget.current) window.turnstile?.reset(widget.current)
        },
        "error-callback": () => {
          props.onToken("")
          props.onExpire()
        },
      })
    }).catch(() => {
      props.onToken("")
      props.onExpire()
    })
    return () => {
      cancelled = true
      if (widget.current) window.turnstile?.remove(widget.current)
      widget.current = null
    }
    // resetKey remounts the widget after a failed booking
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.siteKey, props.mode, props.resetKey])

  return (
    <div className="flex flex-col items-center gap-1">
      <div ref={host} />
      <p className="text-center text-xs text-zinc-400">
        {t("This check keeps automated bookings off the calendar.")}
      </p>
    </div>
  )
}
