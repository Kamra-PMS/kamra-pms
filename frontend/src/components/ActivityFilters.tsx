import { useEffect, useState } from "react"
import { Search, X } from "lucide-react"

import { useT } from "../lib/i18n"
import { cn } from "../lib/utils"

type When = "" | "today" | "yesterday" | "week" | "month30" | "custom"

/** What the server is asked for. Dates are "YYYY-MM-DD", both included. */
export interface ActivityQuery {
  q: string
  who: string
  from: string
  to: string
}

const day = (daysAgo = 0) => {
  const d = new Date()
  d.setDate(d.getDate() - daysAgo)
  return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-")
}

function span(when: When, from: string, to: string): [string, string] {
  switch (when) {
    case "today": return [day(), day()]
    case "yesterday": return [day(1), day(1)]
    case "week": return [day(6), day()]
    case "month30": return [day(29), day()]
    case "custom": return [from, to]
    default: return ["", ""]
  }
}

const field = "rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-sm"

/** The search bar, person and date filters of the activity log.
 * `children` is the "who acted" choice, kept by the page; `onClear` resets it. */
export function ActivityFilters({ people, who, onWho, onQuery, onClear, active, children }: {
  people: { value: string; label: string }[]
  who: string
  onWho: (who: string) => void
  onQuery: (query: Omit<ActivityQuery, "who">) => void
  onClear: () => void
  /** something the page itself keeps (kind or person) is set */
  active: boolean
  children: React.ReactNode
}) {
  const { t } = useT()
  const [text, setText] = useState("")
  const [q, setQ] = useState("")
  const [when, setWhen] = useState<When>("")
  const [from, setFrom] = useState("")
  const [to, setTo] = useState("")
  const backwards = when === "custom" && !!from && !!to && from > to

  useEffect(() => {
    const timer = setTimeout(() => setQ(text.trim()), 300)
    return () => clearTimeout(timer)
  }, [text])

  useEffect(() => {
    if (backwards) return
    const [first, last] = span(when, from, to)
    onQuery({ q, from: first, to: last })
  }, [q, when, from, to, backwards, onQuery])

  const clear = () => {
    setText("")
    setQ("")
    setWhen("")
    setFrom("")
    setTo("")
    onClear()
  }

  return (
    <div className="space-y-2">
      <div className="relative max-w-2xl">
        <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-zinc-400" aria-hidden />
        <input
          type="text"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={t("Search booking, guest, room, action…")}
          aria-label={t("Search the activity log")}
          className={cn(field, "w-full py-2 ps-9 pe-9")}
        />
        {text && (
          <button type="button" onClick={() => setText("")} aria-label={t("Clear search")}
            className="absolute end-2 top-1/2 -translate-y-1/2 rounded p-1 text-zinc-400 hover:text-zinc-700">
            <X className="size-4" aria-hidden />
          </button>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {children}
        <select value={who} onChange={(e) => onWho(e.target.value)} aria-label={t("Filter by person")}
          className={cn(field, "max-w-60")}>
          <option value="">{t("Any person")}</option>
          {people.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
        </select>
        <select value={when} onChange={(e) => {
          const next = e.target.value as When
          // start the custom range from the days already on screen
          if (next === "custom") {
            const [first, last] = span(when, from, to)
            setFrom(first || day(6))
            setTo(last || day())
          }
          setWhen(next)
        }} aria-label={t("Filter by date")} className={field}>
          <option value="">{t("Any date")}</option>
          <option value="today">{t("Today")}</option>
          <option value="yesterday">{t("Yesterday")}</option>
          <option value="week">{t("Last 7 days")}</option>
          <option value="month30">{t("Last 30 days")}</option>
          <option value="custom">{t("Custom range")}</option>
        </select>
        {when === "custom" && (
          <span className="flex flex-wrap items-center gap-2 text-sm text-zinc-500">
            <input type="date" value={from} onChange={(e) => setFrom(e.target.value)}
              aria-label={t("From date")} aria-invalid={backwards} className={field} />
            {t("to")}
            <input type="date" value={to} onChange={(e) => setTo(e.target.value)}
              aria-label={t("To date")} aria-invalid={backwards} className={field} />
          </span>
        )}
        {(active || !!text || !!when) && (
          <button type="button" onClick={clear}
            className="rounded-lg px-2.5 py-1.5 text-sm text-zinc-500 hover:bg-zinc-100 hover:text-zinc-700">
            {t("Clear filters")}
          </button>
        )}
      </div>
      {backwards && (
        <p role="alert" className="text-sm text-rose-700">{t("The first date is after the last date.")}</p>
      )}
    </div>
  )
}
