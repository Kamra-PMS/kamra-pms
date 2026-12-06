import { useEffect, useRef, useState } from "react"
import { ChevronDown } from "lucide-react"
import { NavLink, useLocation } from "react-router-dom"
import type { AppDef, AppNavItem } from "../lib/apps"
import { useT } from "../lib/i18n"
import { cn } from "../lib/utils"

type NavGroup = { app: AppDef; items: AppNavItem[] }
const destination = (item: AppNavItem) => item.to ?? item.href ?? ""

/** Receives permission-filtered apps. Deduplicate only after those checks so
 * an inaccessible copy never hides a destination available in another app. */
export function navigationGroups(apps: AppDef[]) {
  const front = apps.find((app) => app.id === "front-desk")
  const pinned = ["/", "/tape", "/reservations"].flatMap((to) => {
    const item = front?.items.find((item) => item.to === to)
    return item && front ? [{ item, app: front }] : []
  })
  const seen = new Set(pinned.map(({ item }) => destination(item)))
  const groups: NavGroup[] = apps.flatMap((app) => {
    const items = app.items.filter((item) => {
      const key = destination(item)
      if (!key || seen.has(key)) return false
      seen.add(key)
      return true
    })
    return items.length ? [{ app, items }] : []
  })
  return { pinned, groups }
}

export default function PmsNavigation({ apps, collapsed = false, mobile = false }: {
  apps: AppDef[]; collapsed?: boolean; mobile?: boolean
}) {
  const { t } = useT()
  const { pathname } = useLocation()
  const { pinned, groups } = navigationGroups(apps)
  const [open, setOpen] = useState<string | null>(null)
  const [flyout, setFlyout] = useState(false)
  const [top, setTop] = useState(72)
  const root = useRef<HTMLElement>(null)
  const trigger = useRef<HTMLButtonElement | null>(null)
  const panel = useRef<HTMLDivElement>(null)
  const prefix = mobile ? "mobile" : "desktop"
  const owner = groups.flatMap(({ app, items }) => items.map((item) => ({ app, item })))
    .filter(({ item }) => item.to && (pathname === item.to || pathname.startsWith(item.to + "/")))
    .sort((a, b) => b.item.to!.length - a.item.to!.length)[0]?.app.id
    ?? (pathname.startsWith("/settings/") && groups.some(({ app }) => app.id === "admin") ? "admin" : null)
  // Depend on the route/its owner, not fresh app arrays or open state. A user
  // can explore another group without the current route pulling it back.
  useEffect(() => { setOpen(owner); setFlyout(false) }, [pathname, owner])
  useEffect(() => { if (!collapsed) setFlyout(false) }, [collapsed])
  useEffect(() => {
    if (!flyout) return
    panel.current?.querySelector<HTMLAnchorElement>("a[href]")?.focus()
    const down = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node) && !panel.current?.contains(event.target as Node)) setFlyout(false)
    }
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") { setFlyout(false); trigger.current?.focus() }
    }
    document.addEventListener("pointerdown", down)
    document.addEventListener("keydown", key)
    return () => { document.removeEventListener("pointerdown", down); document.removeEventListener("keydown", key) }
  }, [flyout, open])

  const renderItem = (item: AppNavItem, app: AppDef, iconOnly = false) => {
    const content = <><item.icon className="size-4 shrink-0" aria-hidden />
      <span className={iconOnly ? "pms-nav-tooltip" : "min-w-0 truncate"}>{t(item.label)}</span>
      {item.featured && !iconOnly && <span className="ms-auto rounded-full bg-brand-50 px-1.5 text-[10px] text-brand-700">{t("AI")}</span>}</>
    const base = cn("pms-nav-link relative flex min-h-10 items-center gap-2.5 rounded-[var(--radius-pms)] px-3 py-2 text-sm font-medium outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-700", iconOnly && "justify-center px-0")
    return item.href ? <a key={destination(item)} href={item.href} target="_blank" rel="noreferrer" aria-label={t(item.label)}
      className={cn(base, "text-zinc-600 hover:bg-zinc-100")}>{content}</a> :
      <NavLink key={destination(item)} to={item.to!} end={item.to === "/"} state={{ app: app.id }}
        aria-label={t(item.label)} onClick={() => { setFlyout(false); if (collapsed) trigger.current?.focus() }}
        className={({ isActive }) => cn(base, isActive ? "bg-brand-50 text-brand-700" : "text-zinc-600 hover:bg-zinc-100")}>{content}</NavLink>
  }
  const renderItems = (group: NavGroup) => group.items.map((item, index) => <div key={destination(item)}>
    {item.group && item.group !== group.items[index - 1]?.group && <p className="px-3 pb-1 pt-3 text-xs font-medium text-zinc-500">{t(item.group)}</p>}
    {renderItem(item, group.app)}
  </div>)
  const current = groups.find(({ app }) => app.id === open)
  return <nav ref={root} aria-label={t("Navigation")} className="pms-navigation space-y-4">
    <div className="space-y-1">{pinned.map(({ item, app }) => renderItem(item, app, collapsed))}</div>
    <div className="space-y-1">
      {groups.map((group) => {
        const expanded = open === group.app.id && (!collapsed || flyout)
        const id = `pms-${prefix}-${group.app.id}-items`
        return <div key={group.app.id}>
          <button type="button" data-nav-group={group.app.id} data-active={owner === group.app.id} aria-label={t(group.app.name)} aria-expanded={expanded} aria-controls={id}
            onClick={(event) => {
              trigger.current = event.currentTarget
              setTop(Math.max(12, Math.min(event.currentTarget.getBoundingClientRect().top, window.innerHeight - 240)))
              setOpen(expanded ? null : group.app.id)
              if (collapsed) setFlyout(!expanded)
            }}
            className={cn("pms-nav-group relative flex min-h-10 w-full items-center gap-2.5 rounded-[var(--radius-pms)] px-3 py-2 text-start text-sm font-medium outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-700", owner === group.app.id ? "text-brand-700" : "text-zinc-600", "hover:bg-zinc-100", collapsed && "justify-center px-0")}
          >
            <group.app.icon className="size-4 shrink-0" aria-hidden />
            <span className={collapsed ? "pms-nav-tooltip" : "min-w-0 flex-1 truncate"}>{t(group.app.name)}</span>
            {!collapsed && <ChevronDown className={cn("size-3.5 shrink-0 transition-transform", expanded && "rotate-180")} aria-hidden />}
          </button>
          {!collapsed && expanded && <div id={id} className="ms-5 mt-1 space-y-0.5 border-s border-zinc-200 ps-2">{renderItems(group)}</div>}
        </div>
      })}
    </div>
    {collapsed && flyout && current && <div ref={panel} id={`pms-${prefix}-${current.app.id}-items`}
      className="pms-chrome pms-nav-flyout fixed z-50 max-h-[calc(100dvh-1.5rem)] w-64 overflow-y-auto rounded-[0.875rem] border border-zinc-200 bg-white p-2"
      style={{ top, insetInlineStart: "5rem", maxHeight: `calc(100dvh - ${top + 12}px)` }}>
      <p className="px-3 py-2 text-sm font-medium tracking-tight text-zinc-900">{t(current.app.name)}</p>
      {renderItems(current)}
    </div>}
  </nav>
}
