import { useEffect, useRef, useState, type ReactNode } from "react"
import { Info } from "lucide-react"
import { useT } from "../lib/i18n"
import { getLang } from "../lib/dir"
import { cn } from "../lib/utils"


const DOCS = "https://kamrapms.com/docs"
// pages the docs site has in Spanish and Arabic (TRANSLATED in
// docs-site/.vitepress/config.mts)
const TRANSLATED = new Set([
  "why-kamra", "how-it-works", "features", "user-guide", "faq", "settings",
  "reports", "rooms", "front-desk", "reservations", "operations", "billing",
  "night-audit", "revenue", "housekeeping", "fnb", "banquets", "booking-engine",
])

/** A docs link in the reader's language when that page is translated.
 *  An #anchor is dropped there: translated headings have other slugs. */
export function docsUrl(doc: string): string {
  const lang = getLang()
  const [page] = doc.split("#")
  return lang !== "en" && TRANSLATED.has(page) ? `${DOCS}/${lang}/${page}` : `${DOCS}/${doc}`
}

/** A small (i) that explains a choice in place, with a link to the docs.
 *  `doc` is a docs page name ("fnb" -> kamrapms.com/docs/fnb). Click or
 *  keyboard to open; Esc or a click elsewhere closes it. */
export function InfoTip({
  children,
  doc,
  label,
  className,
}: {
  children: ReactNode
  doc?: string
  label?: string
  className?: string
}) {
  const { t } = useT()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLSpanElement>(null)

  useEffect(() => {
    if (!open) return
    const away = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false)
    }
    // Esc closes this note only, not the dialog it sits in
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return
      e.stopPropagation()
      setOpen(false)
    }
    document.addEventListener("mousedown", away)
    document.addEventListener("keydown", esc, true)
    return () => {
      document.removeEventListener("mousedown", away)
      document.removeEventListener("keydown", esc, true)
    }
  }, [open])

  return (
    <span ref={ref} className={cn("relative inline-flex align-middle", className)}>
      <button
        type="button"
        aria-label={(label ? t(label) : t("More information"))}
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="rounded-full text-zinc-400 hover:text-brand-700 focus-visible:text-brand-700 focus-visible:outline-2 focus-visible:outline-brand-600"
      >
        <Info className="size-4" aria-hidden />
      </button>
      {open && (
        <span
          role="note"
          className="absolute start-0 top-6 z-30 w-72 rounded-lg border border-zinc-200 bg-white p-3 text-start text-xs font-normal normal-case leading-relaxed tracking-normal text-zinc-600 shadow-lg"
        >
          {children}
          {doc && (
            <a
              href={docsUrl(doc)}
              target="_blank"
              rel="noreferrer"
              className="mt-2 block font-medium text-brand-700 hover:underline"
            >
              {t("Read the guide")} →
            </a>
          )}
        </span>
      )}
    </span>
  )
}
