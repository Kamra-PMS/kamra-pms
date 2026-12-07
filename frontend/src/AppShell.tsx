import { lazy, Suspense, useEffect, useRef, useState, useSyncExternalStore } from "react"
import {
  ChevronDown,
  Globe,
  IndianRupee,
  KeyRound,
  LayoutGrid,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Moon,
  Plus,
  Search,
  Settings as SettingsIcon,
  Sun,
  UserRound,
  X,
} from "lucide-react"
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom"
import ErrorBoundary from "./components/ErrorBoundary"
import SetupNag from "./components/SetupNag"
import { Avatar } from "./components/ui/avatar"
import { Button } from "./components/ui/button"
import {
  appForPath,
  useConnectedApps,
  itemVisible,
  visibleApps,
  type AppDef,
} from "./lib/apps"
import PmsNavigation from "./components/PmsNavigation"
import ConnectedAppIcon from "./components/ConnectedAppIcon"
import {
  call,
  enabledModules,
  getCurrentProperty,
  myProperties,
  setCurrentProperty,
  type PropertyRow,
} from "./lib/api"
import { asset } from "./lib/asset"
import { useAuth } from "./lib/auth"
import { subscribeRealtime } from "./lib/realtime"
import { getTheme, isDarkTheme, setTheme, subscribeTheme } from "./lib/theme"
import { setLang } from "./lib/dir"
import { useOfferedLanguages, useT } from "./lib/i18n"
import { loadLocale } from "./lib/money"
import { cn } from "./lib/utils"
import { useKiosk } from "./lib/kiosk"
import { getSiteInfo, versionLabel } from "./lib/siteInfo"
import AlertSettings from "./components/AlertSettings"
import NotificationHost from "./components/NotificationHost"
import NotificationBell from "./components/NotificationBell"


// On-demand UI kept out of the entry chunk: the booking dialog opens on
// request; the palette and help panel load right after the shell paints.
const BookingDialog = lazy(() =>
  import("./components/BookingDialog").then((m) => ({ default: m.BookingDialog })),
)
const CommandPalette = lazy(() =>
  import("./components/CommandPalette").then((m) => ({ default: m.CommandPalette })),
)
const HelpPanel = lazy(() => import("./components/HelpPanel"))

export interface BookingInitial {
  room_type?: string
  /** a specific room (a vacant tape chart cell); used while room_type matches */
  room?: string
  room_number?: string
  date?: string
  guest?: string
  guest_name?: string
  phone?: string
  stays?: number
  adults?: number
  children?: number
  walkIn?: boolean
}

export interface ShellContext {
  refreshKey: number
  canBook: boolean
  openBooking: (initial: BookingInitial) => void
  /** The property's enabled_modules (empty = all; undefined while loading) -
   *  the same filter the sidebar and MCP apply. */
  modules?: string[]
}

// fallback for Reservation: Handle Stays (kamra.api.create_booking / walk_in)
const BOOKING_ROLES = [
  "Front Desk",
  "Kamra Agent",
  "Hotel Admin",
  "System Manager",
  "Administrator",
]

function SearchShortcut() {
  const { t } = useT()
  const isMac = /Mac|iP(hone|ad|od)/.test(navigator.platform)
  const combo = isMac ? "⌘K" : "Ctrl+K"
  return (
    <button
      onClick={() => window.dispatchEvent(new Event("kamra:open-palette"))}
      title={t("Search: find a guest or booking, or jump anywhere - press {combo}", { combo: isMac ? "⌘ Command" : "Ctrl" + " + K" })}
      aria-label={t("Open search")}
      className="flex w-full items-center gap-2 rounded-lg border border-zinc-200 bg-zinc-50/70 px-3 py-2 text-sm text-zinc-400 hover:bg-zinc-100 hover:text-zinc-600"
    >
      <Search className="size-4 shrink-0" aria-hidden />
      <span className="truncate whitespace-nowrap">{t("Search guests, bookings, screens, settings…")}</span>
      <kbd className="ml-auto hidden rounded border border-zinc-200 bg-white px-1.5 py-0.5 text-[10px] font-semibold text-zinc-500 md:inline">
        {combo}
      </kbd>
    </button>
  )
}

/** Account menu: theme, profile, settings, sign out — keeps the top bar quiet. */
function AccountMenu({
  user,
  onSignOut,
  onBooking,
}: {
  user: string
  onSignOut: () => void
  onBooking?: () => void
}) {
  const { t, lang } = useT()
  const langs = useOfferedLanguages()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const theme = useSyncExternalStore(subscribeTheme, getTheme)
  const dark = useSyncExternalStore(subscribeTheme, isDarkTheme)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false)
    }
    window.addEventListener("mousedown", onDown)
    window.addEventListener("keydown", onKey)
    return () => {
      window.removeEventListener("mousedown", onDown)
      window.removeEventListener("keydown", onKey)
    }
  }, [open])

  const go = (to: string) => {
    setOpen(false)
    navigate(to)
  }

  const itemCls =
    "flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-sm text-zinc-700 hover:bg-zinc-50"

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={t("Account menu")}
        aria-expanded={open}
        aria-haspopup="menu"
        title={user}
        className="inline-flex h-9 max-w-[11rem] items-center gap-1 rounded-lg px-1 py-1 text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 sm:gap-1.5 sm:px-1.5"
      >
        <Avatar name={user} className="size-7 text-[10px]" />
        <span className="hidden min-w-0 truncate text-xs font-medium lg:inline">
          {user}
        </span>
        <ChevronDown className="hidden size-3.5 shrink-0 text-zinc-400 lg:inline" aria-hidden />
      </button>
      {open && (
        <div
          role="menu"
          className="absolute end-0 top-10 z-50 max-h-[75dvh] w-56 max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded-lg border border-zinc-200 bg-white p-1.5 shadow-lg ring-1 ring-black/5"
        >
          <p className="truncate px-2.5 py-1.5 text-xs font-medium text-zinc-500">
            {user}
          </p>
          <div className="my-1 border-t border-zinc-100" />
          <div className="flex items-center gap-2 px-2.5 py-1.5 md:hidden">
            <Globe className="size-4 shrink-0 text-zinc-500" aria-hidden />
            <select
              aria-label={t("Language")}
              value={lang}
              onChange={(e) => setLang(e.target.value)}
              className="min-w-0 flex-1 rounded-md border border-zinc-200 bg-white px-2 py-2 text-base text-zinc-800 outline-none focus:border-brand-600"
            >
              {langs.map((l) => (
                <option key={l.code} value={l.code}>
                  {l.nativeLabel}
                </option>
              ))}
            </select>
          </div>
          <div className="my-1 border-t border-zinc-100 md:hidden" />
          {onBooking && <button type="button" role="menuitem" className={cn(itemCls, "pms-booking-menu-item")}
            onClick={() => { setOpen(false); onBooking() }}>
            <Plus className="size-4 shrink-0 text-zinc-500" aria-hidden />{t("New booking")}
          </button>}
          <button
            type="button"
            role="menuitem"
            className={itemCls}
            onClick={() => {
              setTheme(dark ? "light" : "dark")
            }}
          >
            {dark ? (
              <Sun className="size-4 shrink-0 text-zinc-500" aria-hidden />
            ) : (
              <Moon className="size-4 shrink-0 text-zinc-500" aria-hidden />
            )}
            <span className="min-w-0 flex-1 text-start">
              {dark ? t("Switch to light mode") : t("Switch to dark mode")}
            </span>
            {theme === "system" ? (
              <span className="text-[10px] text-zinc-400">{t("System")}</span>
            ) : null}
          </button>
          <button
            type="button"
            role="menuitem"
            className={itemCls}
            onClick={() => go("/settings/appearance")}
          >
            <UserRound className="size-4 shrink-0 text-zinc-500" aria-hidden />
            {t("Profile")}
          </button>
          <button
            type="button"
            role="menuitem"
            className={itemCls}
            onClick={() => go("/settings/general")}
          >
            <SettingsIcon className="size-4 shrink-0 text-zinc-500" aria-hidden />
            {t("Settings")}
          </button>
          <button
            type="button"
            role="menuitem"
            className={itemCls}
            onClick={() => go("/update-password")}
          >
            <KeyRound className="size-4 shrink-0 text-zinc-500" aria-hidden />
            {t("Change password")}
          </button>
          <div className="my-1 border-t border-zinc-100" />
          <button
            type="button"
            role="menuitem"
            className={itemCls}
            onClick={() => {
              setOpen(false)
              onSignOut()
            }}
          >
            <LogOut className="size-4 shrink-0 text-zinc-500" aria-hidden />
            {t("Sign out")}
          </button>
        </div>
      )}
    </div>
  )
}

/** Language beside the account menu: switches every screen at once. */
function LanguageToggle() {
  const { t, lang } = useT()
  const langs = useOfferedLanguages()
  return (
    <label
      title={t("Language")}
      className="hidden items-center gap-1 rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 md:flex"
    >
      <Globe className="size-4 shrink-0" aria-hidden />
      <select
        aria-label={t("Language")}
        value={lang}
        onChange={(e) => setLang(e.target.value)}
        className="max-w-[6rem] cursor-pointer bg-transparent text-xs outline-none"
      >
        {langs.map((l) => (
          <option key={l.code} value={l.code}>
            {l.nativeLabel}
          </option>
        ))}
      </select>
    </label>
  )
}

/** App switcher in the top bar: quiet grid, one accent for the current app. */
function AppSwitcher({ apps, current }: { apps: AppDef[]; current: AppDef }) {
  const { t } = useT()
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()
  const ref = useRef<HTMLDivElement>(null)
  const connected = useConnectedApps()

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false)
    }
    window.addEventListener("mousedown", onDown)
    window.addEventListener("keydown", onKey)
    return () => {
      window.removeEventListener("mousedown", onDown)
      window.removeEventListener("keydown", onKey)
    }
  }, [open])

  const go = (app: AppDef) => {
    setOpen(false)
    const first = app.items.find((i) => i.to)
    if (first?.to) navigate(first.to, { state: { app: app.id } })
  }

  return (
    <div className="relative shrink-0" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={t("Switch app")}
        title={t("Switch app")}
        className="flex size-9 items-center justify-center rounded-md text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800 sm:size-8"
      >
        <LayoutGrid className="size-4" strokeWidth={1.75} aria-hidden />
      </button>
      {open && (
        <div className="fixed inset-x-3 top-14 z-50 max-h-[75dvh] overflow-y-auto rounded-lg border border-zinc-200 bg-white p-1.5 shadow-lg ring-1 ring-black/5 sm:absolute sm:inset-x-auto sm:start-0 sm:top-10 sm:w-64">
          <div className="grid grid-cols-3 gap-0.5">
            {apps.map((app) => {
              const active = app.id === current.id
              return (
                <button
                  key={app.id}
                  onClick={() => go(app)}
                  className={cn(
                    "flex flex-col items-center gap-1.5 rounded-md px-1.5 py-2.5 text-center transition-colors",
                    active ? "bg-zinc-100" : "hover:bg-zinc-50",
                  )}
                >
                  <span
                    className={cn(
                      "flex size-9 items-center justify-center rounded-md border",
                      active
                        ? "border-brand-200 bg-brand-50 text-brand-700"
                        : "border-zinc-200 bg-white text-zinc-600",
                    )}
                  >
                    <app.icon className="size-4" strokeWidth={1.75} aria-hidden />
                  </span>
                  <span
                    className={cn(
                      "text-[11px] font-medium leading-tight",
                      active ? "text-zinc-900" : "text-zinc-600",
                    )}
                  >
                    {t(app.name)}
                  </span>
                </button>
              )
            })}
          </div>
          {connected.length > 0 && (
            <div className="mt-1 grid grid-cols-3 gap-0.5 border-t border-zinc-100 pt-1">
              {connected.map((app) => (
                <a
                  key={app.app_id}
                  href={app.url}
                  target="_blank"
                  rel="noreferrer"
                  onClick={() => setOpen(false)}
                  className="flex flex-col items-center gap-1.5 rounded-md px-1.5 py-2.5 text-center transition-colors hover:bg-zinc-50"
                >
                  <span className="flex size-9 items-center justify-center rounded-md border border-zinc-200 bg-white text-zinc-600">
                    <ConnectedAppIcon src={app.icon} />
                  </span>
                  <span className="text-[11px] font-medium leading-tight text-zinc-600">
                    {app.name}
                  </span>
                </a>
              ))}
            </div>
          )}
          <NavLink
            to="/apps"
            onClick={() => setOpen(false)}
            className="mt-1 block rounded-md px-3 py-2 text-center text-xs font-medium text-zinc-500 hover:bg-zinc-50 hover:text-zinc-800"
          >
            {t("View all apps")}
          </NavLink>
        </div>
      )}
    </div>
  )
}

export default function AppShell() {
  const { user, roles, can, allowed, signOut } = useAuth()
  const { t } = useT()
  const location = useLocation()
  const navigate = useNavigate()
  const [booking, setBooking] = useState<BookingInitial | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)
  const [properties, setProperties] = useState<PropertyRow[]>([])
  const [property, setProperty] = useState(getCurrentProperty())
  const [demoMode, setDemoMode] = useState(false)
  const [build, setBuild] = useState<string | null>(null)
  // co-branding: the hotel's name and logo on top, TravigoPMS kept beneath
  const [brand, setBrand] = useState<{ name: string | null; logo: string | null }>({ name: null, logo: null })
  const [navOpen, setNavOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try { return localStorage.getItem("kamra-sidebar-collapsed") === "true" } catch { return false }
  })
  const mobileOpener = useRef<HTMLButtonElement>(null)
  const mobileDrawer = useRef<HTMLDivElement>(null)
  const appContent = useRef<HTMLDivElement>(null)
  function toggleSidebar() {
    setSidebarCollapsed((previous) => {
      try { localStorage.setItem("kamra-sidebar-collapsed", String(!previous)) } catch { /* private window */ }
      return !previous
    })
  }

  useEffect(() => {
    getSiteInfo().then((info) => {
      setBuild(versionLabel(info))
      setBrand({ name: info.brand_name ?? null, logo: info.brand_logo ?? null })
      document.title = info.brand_name ? `${info.brand_name} · TravigoPMS` : "TravigoPMS"
    })
  }, [])

  // Phone drawer: close when the route changes (tap a nav link).
  useEffect(() => {
    setNavOpen(false)
  }, [location.pathname])

  useEffect(() => {
    if (!navOpen) return
    const drawer = mobileDrawer.current, opener = mobileOpener.current, content = appContent.current
    const previousOverflow = document.body.style.overflow, previousInert = content?.inert ?? false
    if (content) content.inert = true
    document.body.style.overflow = "hidden"
    const focusable = () => Array.from(drawer?.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex="0"]',
    ) ?? []).filter((element) => element.getClientRects().length > 0)
    focusable()[0]?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.preventDefault(); setNavOpen(false) }
      if (event.key === "Tab") {
        const elements = focusable(), first = elements[0], last = elements[elements.length - 1]
        if (event.shiftKey && (document.activeElement === first || !drawer?.contains(document.activeElement))) { event.preventDefault(); last?.focus() }
        else if (!event.shiftKey && (document.activeElement === last || !drawer?.contains(document.activeElement))) { event.preventDefault(); first?.focus() }
      }
    }
    const media = window.matchMedia("(min-width: 640px)")
    const resize = () => { if (media.matches) setNavOpen(false) }
    document.addEventListener("keydown", onKey)
    media.addEventListener("change", resize)
    return () => {
      document.removeEventListener("keydown", onKey)
      media.removeEventListener("change", resize)
      document.body.style.overflow = previousOverflow
      if (content) content.inert = previousInert
      if (opener?.getClientRects().length) opener.focus()
    }
  }, [navOpen])

  useEffect(() => {
    myProperties().then((props) => {
      setProperties(props)
      if (props.length === 0) {
        // Fresh install / Frappe Cloud: force setup wizard, not empty Desk.
        if (
          location.pathname !== "/setup" &&
          !location.pathname.startsWith("/setup/")
        ) {
          navigate("/setup", { replace: true })
        }
        return
      }
      if (!props.some((p) => p.name === getCurrentProperty())) {
        setCurrentProperty(props[0].name)
        setProperty(props[0].name)
      }
    })
    call<{ demo_mode: boolean }>("kamra.public_api.site_info")
      .then((info) => setDemoMode(info.demo_mode))
      .catch(() => setDemoMode(false))
  }, [location.pathname, navigate])

  useEffect(() => subscribeRealtime(() => setRefreshKey((k) => k + 1)), [])

  // currency symbol + number locale follow the property's country pack
  useEffect(() => {
    loadLocale().then(() => setRefreshKey((k) => k + 1))
  }, [property])

  function switchProperty(name: string) {
    setCurrentProperty(name)
    setProperty(name)
  }
  // a screen can switch the property too (the owner view on a phone)
  useEffect(() => {
    const on = (e: Event) => setProperty((e as CustomEvent<string>).detail)
    window.addEventListener("kamra:property", on)
    return () => window.removeEventListener("kamra:property", on)
  }, [])

  // which parts of the product this property runs - undefined until it
  // answers, so nothing flashes in and then disappears
  const [modules, setModules] = useState<string[] | undefined>(undefined)
  useEffect(() => {
    const load = () =>
      enabledModules()
        .then(setModules)
        .catch(() => setModules(undefined))
    load()
    // Settings → Modules switches one on or off without a reload
    window.addEventListener("kamra:modules-changed", load)
    return () => window.removeEventListener("kamra:modules-changed", load)
  }, [property])

  const apps = visibleApps(roles, modules, can)
  // the app the desk was last in, kept across reloads of a shared page
  const lastApp = useRef<string | undefined>(
    (() => {
      try {
        return sessionStorage.getItem("kamra:app") ?? undefined
      } catch {
        return undefined
      }
    })(),
  )
  // the switcher / launcher / palette name the app they open (state.app)
  const routeApp = appForPath(
    location.pathname, apps,
    (location.state as { app?: string } | null)?.app ?? lastApp.current,
  )
  const currentApp = apps.some((a) => a.id === routeApp.id) ? routeApp : apps[0]
  useEffect(() => {
    if (!currentApp) return
    lastApp.current = currentApp.id
    try {
      sessionStorage.setItem("kamra:app", currentApp.id)
    } catch {
      /* private window: the app still follows the page */
    }
  }, [currentApp])
  const floor = location.pathname === "/pos" || location.pathname === "/kitchen"
  const { on: kiosk } = useKiosk()
  const canBook = allowed("Reservation", "handle_stays", BOOKING_ROLES)

  const navApps = apps.map((app) => ({ ...app, items: app.items.filter((item) => itemVisible(item, roles, can)) }))
  const pageItem = navApps.flatMap((app) => app.items)
    .filter((item) => item.to && (location.pathname === item.to || (item.to !== "/" && location.pathname.startsWith(item.to + "/"))))
    .sort((a, b) => b.to!.length - a.to!.length)[0]

  const navBrand = (compact = false) => (
    <NavLink to="/" end aria-label={t("Home")} className={cn("pms-brand flex min-w-0 items-center gap-2 rounded-[var(--radius-pms)] outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-700", compact ? "justify-center" : !brand.logo && "flex-col items-start gap-0")}>
      {brand.logo ? <img src={brand.logo} alt="" className="size-8 shrink-0 object-contain" aria-hidden /> : null}
      {!brand.logo && <span className={cn("pms-brand-default inline-flex items-center rounded-md", compact ? "w-10" : "w-48 max-w-full")}>
        <img src={asset(compact ? "travigo-pms-symbol.png" : "travigo-pms-logo.png")} alt="Travigo PMS" width={compact ? 408 : 2048} height={compact ? 303 : 682} className="h-auto w-full object-contain" />
      </span>}
      {brand.name ? <span className={cn("pms-brand-name", compact ? "sr-only" : "min-w-0 leading-tight")}>
        <span className="block truncate text-sm font-medium tracking-tight text-zinc-900">{brand.name}</span>
        <span className="block text-[10px] font-medium tracking-[0.16em] text-brand-700">TRAVIGO PMS</span>
      </span> : null}
    </NavLink>
  )
  const navFooter = (compact = false) => <div className="mt-auto pt-5">
    <AlertSettings compact={compact} />
    {build && !compact ? <p className="px-2.5 pt-2 text-[11px] text-zinc-500" title={t("The TravigoPMS version this site is running")}>TravigoPMS v{build}</p> : null}
  </div>

  return (
    // Floor pages (POS / Kitchen) get a bounded frame at lg+ so only pane
    // content scrolls; everything else keeps normal page flow.
    <div className={cn("flex min-h-[100dvh] flex-col", floor && "lg:h-[100dvh]")}>
      <NotificationHost />
      {demoMode && !kiosk && (
        <div className="bg-amber-500 px-3 py-1.5 text-center text-xs font-medium text-amber-950 sm:px-4">
          {t("Shared playground, not your hotel. Data is wiped every night.")}
          {" "}
          <a
            href="https://kamrapms.com"
            className="underline underline-offset-2 hover:text-black"
          >
            {t("Get your own TravigoPMS →")}
          </a>
        </div>
      )}
      {!kiosk && !demoMode && <SetupNag />}
      <div className="flex min-h-0 flex-1">
      {!kiosk && (
      <aside data-testid="pms-desktop-sidebar" data-collapsed={sidebarCollapsed} inert={navOpen}
        className={cn("pms-chrome pms-sidebar hidden shrink-0 flex-col border-e border-zinc-200 bg-white px-3 py-4 sm:sticky sm:top-0 sm:flex sm:h-[100dvh] sm:overflow-y-auto sm:overscroll-contain", sidebarCollapsed ? "w-[4.5rem]" : "w-56")}>
        <div className={cn("pms-sidebar-brand mb-4 flex min-h-10 items-center", sidebarCollapsed && "justify-center")}>{navBrand(sidebarCollapsed)}</div>
        <PmsNavigation apps={navApps} collapsed={sidebarCollapsed} />
        {navFooter(sidebarCollapsed)}
      </aside>
      )}

      {/* Phone: same nav as the sticky aside, in a left drawer (aside is sm+ only). */}
      {!kiosk && navOpen && (
        <div ref={mobileDrawer} data-testid="pms-mobile-drawer" className="fixed inset-0 z-50 sm:hidden" role="dialog" aria-modal="true" aria-label={t("Navigation")}>
          <div
            className="absolute inset-0 bg-black/40 animate-fade-in"
            onClick={() => setNavOpen(false)}
            aria-hidden
          />
          <aside className="pms-chrome absolute inset-y-0 start-0 flex h-[100dvh] w-64 max-w-[85vw] flex-col border-e border-zinc-200 bg-white px-3 py-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] pt-[max(1.25rem,env(safe-area-inset-top))] shadow-2xl animate-fade-in">
            <div className="mb-5 flex items-center justify-between gap-2">
              <div className="min-w-0 flex-1">{navBrand()}</div>
              <button
                type="button"
                className="grid size-9 shrink-0 place-items-center rounded-lg text-zinc-500 hover:bg-zinc-100"
                aria-label={t("Close")}
                onClick={() => setNavOpen(false)}
              >
                <X className="size-5" aria-hidden />
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain"><PmsNavigation apps={navApps} mobile /></div>
            {navFooter()}
          </aside>
        </div>
      )}

      <div ref={appContent} className="pms-content flex min-w-0 flex-1 flex-col">
        {!kiosk && (
        <header className="pms-chrome pms-topbar sticky top-0 z-40 flex min-w-0 items-center gap-1 border-b border-zinc-200 bg-white/90 px-2 py-2 pt-[max(0.5rem,env(safe-area-inset-top))] backdrop-blur sm:gap-2 sm:px-4 sm:py-2.5">
          <button
            ref={mobileOpener} data-testid="pms-mobile-menu-toggle"
            type="button"
            className="grid size-9 shrink-0 place-items-center rounded-[var(--radius-pms)] text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800 sm:hidden"
            aria-label={t("Open menu")}
            title={t("Open menu")}
            aria-expanded={navOpen}
            onClick={() => setNavOpen(true)}
          >
            <Menu className="size-5" strokeWidth={1.75} aria-hidden />
          </button>
          <button type="button" data-testid="pms-sidebar-toggle" onClick={toggleSidebar}
            aria-label={t(sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar")}
            title={t(sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar")} aria-expanded={!sidebarCollapsed}
            className="hidden size-9 shrink-0 items-center justify-center rounded-[var(--radius-pms)] text-zinc-600 hover:bg-zinc-100 focus-visible:outline-2 focus-visible:outline-brand-700 sm:inline-flex">
            {sidebarCollapsed ? <PanelLeftOpen className="size-4" aria-hidden /> : <PanelLeftClose className="size-4" aria-hidden />}
          </button>
          <span className="pms-header-page hidden min-w-0 truncate text-sm font-medium tracking-tight text-zinc-900 sm:block">{t(pageItem?.label ?? currentApp?.name ?? "Today")}</span>
          <AppSwitcher apps={apps} current={currentApp ?? apps[0]} />
          {properties.length > 1 ? (
            <select
              className="min-w-0 flex-1 truncate rounded-lg border border-zinc-200 bg-white px-2 py-1.5 text-base font-medium focus:outline-2 focus:outline-brand-600 sm:max-w-[11rem] sm:flex-initial sm:px-2.5 sm:text-sm md:max-w-[13rem] lg:max-w-xs"
              value={property}
              onChange={(e) => switchProperty(e.target.value)}
              aria-label={t("Property")}
            >
              {properties.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.property_name}
                  {p.city ? ` · ${p.city}` : ""}
                </option>
              ))}
            </select>
          ) : (
            <span className="min-w-0 flex-1 truncate text-sm font-medium text-zinc-600 sm:flex-initial">
              {properties[0]?.property_name ?? ""}
            </span>
          )}
          <div className="pms-header-search hidden min-w-0 flex-1 justify-center px-2 sm:flex">
            <div className="hidden w-full max-w-md lg:block">
              <SearchShortcut />
            </div>
            <button
              type="button"
              onClick={() => window.dispatchEvent(new Event("kamra:open-palette"))}
              aria-label={t("Open search")}
              title={t("Open search")}
              className="ms-auto grid size-9 place-items-center rounded-lg text-zinc-500 hover:bg-zinc-100 lg:hidden"
            >
              <Search className="size-4" aria-hidden />
            </button>
          </div>
          <div className="flex shrink-0 items-center gap-0.5 sm:gap-2.5">
            <button
              type="button"
              onClick={() => window.dispatchEvent(new Event("kamra:open-palette"))}
              aria-label={t("Open search")}
              title={t("Open search")}
              className="grid size-9 place-items-center rounded-lg text-zinc-500 hover:bg-zinc-100 sm:hidden"
            >
              <Search className="size-4" aria-hidden />
            </button>
            <NotificationBell property={property} />
            <LanguageToggle />
            {user ? <AccountMenu user={user} onSignOut={signOut} onBooking={canBook ? () => setBooking({}) : undefined} /> : null}
            {canBook && (
              <Button
                className="pms-global-booking size-9 px-0 md:size-auto md:px-3"
                onClick={() => setBooking({})}
                aria-label={t("New booking")}
              >
                <Plus className="size-4" aria-hidden />
                <span className="hidden md:inline">{t("New booking")}</span>
              </Button>
            )}
          </div>
        </header>
        )}

        <main
          key={property}
          className={
            floor
              ? cn(
                  "pms-main pms-main-floor max-w-none",
                  kiosk
                    ? "h-[100dvh] overflow-hidden p-0"
                    : "min-h-[calc(100dvh-3.5rem)] overflow-auto p-3 lg:min-h-0 lg:flex-1 lg:overflow-hidden",
                )
              : "pms-main w-full max-w-none px-3 py-4 pb-[max(1.5rem,env(safe-area-inset-bottom))] sm:px-4 sm:py-6 lg:px-6"
          }
        >
          <ErrorBoundary>
          <Outlet
            context={
              {
                refreshKey,
                canBook,
                modules,
                openBooking: (initial) => {
                  if (canBook) setBooking(initial)
                },
              } satisfies ShellContext
            }
          />
          </ErrorBoundary>
        </main>
      </div>

      {/* Never float over the till / kitchen pass in focus mode. */}
      {!kiosk && (
        <Suspense fallback={null}>
          <HelpPanel />
          <CommandPalette />
        </Suspense>
      )}

      {booking && canBook && (
        <Suspense fallback={null}>
          <ErrorBoundary>
            <BookingDialog
              initial={booking}
              onClose={() => setBooking(null)}
              onBooked={() => setRefreshKey((k) => k + 1)}
            />
          </ErrorBoundary>
        </Suspense>
      )}

      <span className="hidden">
        <IndianRupee className="size-3" aria-hidden />
      </span>
    </div>
    </div>
  )
}
