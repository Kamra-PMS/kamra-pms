import { Fragment, lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type FocusEvent, type MouseEvent as ReactMouseEvent } from "react"
import {
  ChevronDown,
  ChevronRight,
  DoorOpen,
  HelpCircle,
  Globe,
  IndianRupee,
  Keyboard,
  KeyRound,
  LayoutGrid,
  LockKeyhole,
  ExternalLink,
  LogOut,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Search,
  Settings as SettingsIcon,
  Sun,
  UserRound,
  X,
} from "lucide-react"
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom"
import UpdateNag from "./components/UpdateNag"
import AutopayBanner from "./components/AutopayBanner"
import ErrorBoundary from "./components/ErrorBoundary"
import SetupNag from "./components/SetupNag"
import WhatsNewTour from "./components/WhatsNewTour"
import { Avatar } from "./components/ui/avatar"
import { Button } from "./components/ui/button"
import {
  appForPath,
  GROUP_ICONS,
  inSimple,
  itemVisible,
  everydayItems,
  useConnectedApps,
  visibleApps,
  type AppDef,
  type AppNavItem,
} from "./lib/apps"
import {
  enabledModules,
  hotelMode,
  getCurrentProperty,
  myProperties,
  setCurrentProperty,
  type PropertyRow,
  signInOptions,
} from "./lib/api"
import { asset } from "./lib/asset"
import { useAuth } from "./lib/auth"
import { subscribeRealtime } from "./lib/realtime"
import { getTheme, setTheme } from "./lib/theme"
import { setLang } from "./lib/dir"
import { useOfferedLanguages, useT } from "./lib/i18n"
import { locale, loadLocale } from "./lib/money"
import { cn } from "./lib/utils"
import { useKiosk } from "./lib/kiosk"
import { getSiteInfo, versionLabel } from "./lib/siteInfo"
import AlertSettings from "./components/AlertSettings"
import NotificationHost from "./components/NotificationHost"
import PhoneEmergencyAlert from "./components/PhoneEmergencyAlert"
import NotificationBell from "./components/NotificationBell"
import CashierPinDialog from "./components/CashierPinDialog"
import { useCashierAuth } from "./lib/cashierAuth"
import { keysText, useMyKeys } from "./lib/myShortcuts"


// On-demand UI kept out of the entry chunk: the booking dialog opens on
// request; the palette and help panel load right after the shell paints.
const BookingDialog = lazy(() =>
  import("./components/BookingDialog").then((m) => ({ default: m.BookingDialog })),
)
const CommandPalette = lazy(() =>
  import("./components/CommandPalette").then((m) => ({ default: m.CommandPalette })),
)
const Shortcuts = lazy(() => import("./components/Shortcuts"))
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
  /** nights asked for (an enquiry being booked) */
  nights?: number
  /** booking this Room Enquiry: linked to the booking once it is saved */
  enquiry?: string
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
  useMyKeys()
  const combo = keysText("search")
  return (
    <button
      onClick={() => window.dispatchEvent(new Event("kamra:open-palette"))}
      title={t("Search: find a guest or booking, or jump anywhere - press {combo}", { combo })}
      aria-label={t("Open search")}
      data-key="search"
      className="flex w-full items-center gap-2 rounded-lg border border-zinc-200 bg-zinc-50/70 px-3 py-2 text-sm text-zinc-500 hover:bg-zinc-100 hover:text-zinc-700"
    >
      <Search className="size-4 shrink-0" aria-hidden />
      <span className="truncate whitespace-nowrap">{t("Search")}</span>
      <kbd className="ms-auto hidden rounded border border-zinc-200 bg-white px-1.5 py-0.5 text-[11px] font-medium text-zinc-500 md:inline">
        {combo}
      </kbd>
    </button>
  )
}

/** Account menu: theme, profile, settings, sign out — keeps the top bar quiet. */
function AccountMenu({
  user,
  onSignOut,
}: {
  user: string
  onSignOut: () => void
}) {
  const { t } = useT()
  useMyKeys()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const { status: pinStatus, refresh: refreshPinStatus } = useCashierAuth()
  const [settingPin, setSettingPin] = useState(false)
  const [passwords, setPasswords] = useState(true)
  useEffect(() => {
    signInOptions().then((o) => setPasswords(o.password_login))
  }, [])
  const [dark, setDark] = useState(() =>
    document.documentElement.classList.contains("dark"),
  )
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
        className="inline-flex max-w-[11rem] items-center gap-1.5 rounded-lg px-1.5 py-1 text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"
      >
        <Avatar name={user} className="size-7 text-[10px]" />
        <span className="hidden min-w-0 truncate text-xs font-medium sm:inline">
          {user}
        </span>
        <ChevronDown className="hidden size-3.5 shrink-0 text-zinc-400 sm:block" aria-hidden />
      </button>
      {open && (
        <div
          role="menu"
          className="absolute end-0 top-10 z-50 w-56 rounded-lg border border-zinc-200 bg-white p-1.5 shadow-lg ring-1 ring-black/5"
        >
          <p className="truncate px-2.5 py-1.5 text-xs font-medium text-zinc-500">
            {user}
          </p>
          <div className="my-1 border-t border-zinc-100" />
          <button
            type="button"
            role="menuitem"
            className={itemCls}
            onClick={() => {
              setTheme(dark ? "light" : "dark")
              setDark(!dark)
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
            {getTheme() === "system" ? (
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
            onClick={() => {
              setOpen(false)
              window.dispatchEvent(new Event("kamra:shortcuts"))
            }}
          >
            <Keyboard className="size-4 shrink-0 text-zinc-500" aria-hidden />
            <span className="min-w-0 flex-1 text-start">{t("My shortcuts")}</span>
            <span className="hidden text-[10px] text-zinc-400 sm:inline">{keysText("mykeys")}</span>
          </button>
          {passwords && (
            <button
              type="button"
              role="menuitem"
              className={itemCls}
              onClick={() => go("/update-password")}
            >
              <KeyRound className="size-4 shrink-0 text-zinc-500" aria-hidden />
              {t("Change password")}
            </button>
          )}
          {pinStatus?.approves && (
            <button
              type="button"
              role="menuitem"
              className={itemCls}
              onClick={() => {
                setOpen(false)
                setSettingPin(true)
              }}
            >
              <LockKeyhole className="size-4 shrink-0 text-zinc-500" aria-hidden />
              {t("Set my cashier PIN")}
            </button>
          )}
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
      {settingPin && (
        <CashierPinDialog onClose={() => setSettingPin(false)}
          onSaved={() => { setSettingPin(false); void refreshPinStatus() }} />
      )}
    </div>
  )
}

/** Language beside the account menu: switches every screen at once. */
function LanguageToggle({ row = false }: { row?: boolean }) {
  const { t, lang } = useT()
  const langs = useOfferedLanguages()
  return (
    <label
      title={t("Language")}
      className={cn("relative shrink-0 items-center rounded-lg py-1.5 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-700", row ? "flex gap-2 px-2.5" : "hidden gap-1 px-1.5 sm:flex")}
    >
      <Globe className="size-4 shrink-0" aria-hidden />
      <select
        aria-label={t("Language")}
        value={lang}
        onChange={(e) => setLang(e.target.value)}
        className={cn("cursor-pointer bg-transparent text-xs outline-none", row ? "min-w-0 flex-1 font-medium" : "max-w-[6rem]")}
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

/** The side menu shrunk to icons, on this device. Tablets start that way. */
const RAIL_KEY = "kamra:rail"
function savedRail(): boolean {
  try {
    const v = localStorage.getItem(RAIL_KEY)
    if (v !== null) return v === "1"
  } catch {
    /* private window */
  }
  return window.innerWidth < 1024
}

const MODULES_KEY = "kamra:modules:"
function savedModules(property: string): string[] | undefined {
  try {
    const v = JSON.parse(localStorage.getItem(MODULES_KEY + property) || "null")
    return Array.isArray(v) ? v : undefined
  } catch {
    return undefined
  }
}

const MODE_KEY = "kamra:mode:"
function savedSimple(property: string): boolean {
  try {
    return localStorage.getItem(MODE_KEY + property) === "Simple"
  } catch {
    return false
  }
}

/** The phone's bottom bar, in this order; the Menu button is always last. */
const BAR_PAGES = ["/", "/reservations", "/calendar", "/housekeeping-board"]

/** The name of the rail icon under the mouse or the keyboard focus, beside it.
 *  Fixed to the window: the rail scrolls, and would cut off a label inside it. */
function useRailTip() {
  const [at, setAt] = useState<{ text: string; top: number; side: number; rtl: boolean } | null>(null)
  const show = (e: ReactMouseEvent | FocusEvent) => {
    const el = (e.target as HTMLElement).closest<HTMLElement>("[data-tip]")
    const text = el?.dataset.tip
    if (!el || !text || (e.type === "focus" && !el.matches(":focus-visible"))) return setAt(null)
    const r = el.getBoundingClientRect()
    const rtl = document.documentElement.dir === "rtl"
    const side = rtl ? window.innerWidth - r.left + 10 : r.right + 10
    setAt((was) => (was?.text === text && was.top === r.top + r.height / 2 ? was : { text, top: r.top + r.height / 2, side, rtl }))
  }
  const hide = () => setAt(null)
  return {
    on: { onMouseOver: show, onFocus: show, onMouseLeave: hide, onBlur: hide, onClick: hide, onWheel: hide },
    label: at && (
      <span
        aria-hidden
        style={{ top: at.top, [at.rtl ? "right" : "left"]: at.side }}
        className="pointer-events-none fixed -translate-y-1/2 whitespace-nowrap rounded-md bg-zinc-900 px-2 py-1 text-xs font-medium text-zinc-50 shadow-lg"
      >
        {at.text}
      </span>
    ),
  }
}

export default function AppShell() {
  const { user, roles, can, allowed, signOut } = useAuth()
  const { t } = useT()
  const location = useLocation()
  const navigate = useNavigate()
  // The router keeps the old page up until the next one has loaded. The menu
  // does not wait for it: it moves to the page clicked at once. A click counts
  // only from the address it was made on, so arriving anywhere ends it.
  const [clicked, setClicked] = useState<{ path: string; app?: string; from: string } | null>(null)
  const going = clicked?.from === location.key && clicked.path !== location.pathname ? clicked : null
  const path = going?.path ?? location.pathname
  const open = (to: string, app?: string) => (e: ReactMouseEvent) => {
    // a new tab or window leaves this page where it is
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return
    setClicked({ path: to, app, from: location.key })
  }
  const [booking, setBooking] = useState<BookingInitial | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)
  const [properties, setProperties] = useState<PropertyRow[]>([])
  const [property, setProperty] = useState(getCurrentProperty())
  const [demoMode, setDemoMode] = useState(false)
  const [build, setBuild] = useState<string | null>(null)
  // co-branding: the hotel's name and logo on top, Kamra PMS kept beneath
  const [brand, setBrand] = useState<{ name: string | null; logo: string | null }>({ name: null, logo: null })
  // is an AI key connected? undefined until the server answers
  const [aiOn, setAiOn] = useState<boolean | undefined>(undefined)
  const [navOpen, setNavOpen] = useState(false)

  useEffect(() => {
    getSiteInfo().then((info) => {
      setBuild(versionLabel(info))
      setBrand({ name: info.brand_name ?? null, logo: info.brand_logo ?? null })
      setDemoMode(info.demo_mode)
      document.title = info.brand_name ? `${info.brand_name} · Kamra PMS` : "Kamra PMS"
    })
  }, [])

  useEffect(() => {
    if (!navOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setNavOpen(false)
    }
    document.addEventListener("keydown", onKey)
    document.body.style.overflow = "hidden"
    return () => {
      document.removeEventListener("keydown", onKey)
      document.body.style.overflow = ""
    }
  }, [navOpen])

  // read again only around the pages that can change it, not on every click
  // (`navigate` is a new function on every page, so it is held in a ref)
  const nav = useRef(navigate)
  useEffect(() => { nav.current = navigate }, [navigate])
  const area = /^\/(setup|settings|all-properties)(\/|$)/.exec(location.pathname)?.[1]
  useEffect(() => {
    myProperties().then((props) => {
      setProperties(props)
      if (props.length === 0) {
        // Fresh install / Frappe Cloud: force setup wizard, not empty Desk.
        if (area !== "setup") nav.current("/setup", { replace: true })
        return
      }
      if (!props.some((p) => p.name === getCurrentProperty())) {
        setCurrentProperty(props[0].name)
        setProperty(props[0].name)
      }
    })
  }, [area])

  useEffect(() => subscribeRealtime(() => setRefreshKey((k) => k + 1)), [])

  // currency symbol + number locale follow the property's country pack
  useEffect(() => {
    const was = JSON.stringify(locale())
    loadLocale().then((now) => {
      if (JSON.stringify(now) !== was) setRefreshKey((k) => k + 1)
    })
  }, [property])

  function switchProperty(name: string) {
    if (name === "__all__") {
      navigate("/all-properties")
      return
    }
    setCurrentProperty(name)
    setProperty(name)
    if (location.pathname === "/all-properties") {
      navigate("/")
    }
  }
  // a screen can switch the property too (the owner view on a phone)
  useEffect(() => {
    const on = (e: Event) => setProperty((e as CustomEvent<string>).detail)
    window.addEventListener("kamra:property", on)
    return () => window.removeEventListener("kamra:property", on)
  }, [])

  // which parts of the product this property runs. Until it answers, what it
  // ran last time on this device, so nothing flashes in and then disappears
  const [modules, setModules] = useState<string[] | undefined>(() => savedModules(property))
  const [simpleMode, setSimpleMode] = useState(() => savedSimple(property))
  useEffect(() => {
    setModules(savedModules(property))
    setSimpleMode(savedSimple(property))
    const load = () => {
      hotelMode()
        .then((now) => {
          setSimpleMode(now === "Simple")
          try {
            localStorage.setItem(MODE_KEY + property, now)
          } catch {
            /* private window */
          }
        })
        .catch(() => undefined)
      enabledModules()
        .then((now) => {
          setModules(now)
          try {
            localStorage.setItem(MODULES_KEY + property, JSON.stringify(now))
          } catch {
            /* private window */
          }
        })
        .catch(() => setModules(undefined))
    }
    load()
    // Settings switches a module or the mode without a reload
    window.addEventListener("kamra:modules-changed", load)
    return () => window.removeEventListener("kamra:modules-changed", load)
  }, [property])

  const apps = visibleApps(roles, modules, can)
  const [rail, setRail] = useState(savedRail)
  const connected = useConnectedApps()
  // phone drawer: the module opened by hand, else the one this page is in
  const [openModule, setOpenModule] = useState<string | null>(null)
  const [allModules, setAllModules] = useState(false)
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
  // the menu / launcher / palette name the app they open (state.app)
  const routeApp = appForPath(
    path, apps,
    (going ? going.app : (location.state as { app?: string } | null)?.app) ?? lastApp.current,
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

  // the same object until something in it changes: the open page is not drawn
  // again for a click in the menu
  const openBooking = useCallback((initial: BookingInitial) => {
    if (canBook) setBooking(initial)
  }, [canBook])
  const shell = useMemo<ShellContext>(
    () => ({ refreshKey, canBook, modules, openBooking }),
    [refreshKey, canBook, modules, openBooking],
  )
  const railTip = useRailTip()

  // One menu, the same rows in the same order on every page: the everyday
  // pages, then the modules. On a module's page it narrows to its icons and
  // that module's own pages stand beside it. A page is listed once.
  const under = (to?: string) => !!to && (path === to || (to !== "/" && path.startsWith(to + "/")))
  const everyday = everydayItems(apps, roles, can)
  // Simple shortens the desk's and the managers' menu. A cook's or a
  // housekeeper's own app is their whole job and stays whole, and so does the
  // module of a page opened from search or All modules.
  const simple = simpleMode && everyday.some((i) => i.to === "/housekeeping-board" || i.to === "/in-house")
  const offMenu = (app: AppDef) =>
    app.id === currentApp?.id && !everyday.some((i) => under(i.to)) && !app.items.some((i) => inSimple(i) && under(i.to))
  const modulesMenu = apps
    .map((app) => ({
      app,
      items: app.items
        .filter((i) => itemVisible(i, roles, can) && !everyday.some((e) => e.to && e.to === i.to) && (!simple || inSimple(i) || offMenu(app)))
        // so few pages need no folding
        .map((i) => (simple && !offMenu(app) ? { ...i, group: undefined } : i)),
    }))
    .filter((m) => m.items.length > 0)
  const isEveryday = everyday.some((i) => under(i.to)) && !modulesMenu.some((m) => m.items.some((i) => under(i.to)))
  const hereId = isEveryday || path === "/apps" ? undefined : currentApp?.id
  // a new page closes the phone's drawer, which next opens at that page's module
  useEffect(() => {
    setNavOpen(false)
    setOpenModule(hereId ?? null)
  }, [hereId, location.pathname])
  function resize(small: boolean) {
    setRail(small)
    try {
      localStorage.setItem(RAIL_KEY, small ? "1" : "0")
    } catch {
      /* private window: remembered until the page closes */
    }
  }
  // a page far down a long section is still in view after a reload or a search
  useEffect(() => {
    document.querySelector("aside nav a[aria-current=page]")?.scrollIntoView({ block: "nearest" })
  }, [path, hereId])
  /** `touch`: the phone's drawer, with rows a thumb can hit. */
  const rowCls = (touch: boolean) =>
    cn(
      "flex w-full shrink-0 items-center gap-2.5 rounded-lg px-2.5 text-start font-medium",
      // a long name takes a second line, it is never cut
      touch ? "min-h-11 py-1.5 text-[15px] leading-5" : "min-h-8 py-1.5 text-[13px] leading-4",
    )
  const quiet = "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"

  // one module is the whole job (a housekeeper, a cook): its pages are the menu
  const only = everyday.length === 0 && modulesMenu.length === 1 ? modulesMenu[0] : undefined
  // desktop: the open module's pages, beside the menu
  const beside = only ? undefined : modulesMenu.find((m) => m.app.id === hereId)
  /** Is this row the page that is open (or was just clicked)? */
  const here = (i: AppNavItem) => (i.end ? path === i.to : under(i.to))
  // the icon rail shows its own label, so the browser's does not come up too
  const small = rail || !!beside
  const tip = (label: string, wide: boolean) => (small && !wide ? undefined : label)

  /** `page`: a module's page, always shown with its name. */
  const renderItem = (item: AppNavItem, o: { app?: string; touch?: boolean; page?: boolean }) => {
    const { app, touch = false, page = false } = o
    const label = t(item.label)
    const body = (
      <>
        <item.icon className={cn("size-4 shrink-0", page && !here(item) && "text-zinc-400")} aria-hidden />
        <span data-label className="min-w-0 flex-1 break-words">{label}</span>
      </>
    )
    return item.href ? (
      <a key={item.href} href={item.href} target="_blank" rel="noreferrer" title={tip(label, touch || page)} data-tip={label} className={cn(rowCls(touch), quiet)}>
        {body}
      </a>
    ) : (
      <Link
        key={item.to}
        to={item.to!}
        state={app ? { app } : undefined}
        onClick={open(item.to!, app)}
        aria-current={here(item) ? "page" : undefined}
        title={tip(label, touch || page)}
        data-tip={label}
        data-tour={`nav-${item.to!.slice(1).replace(/\//g, "-")}`}
        className={cn(rowCls(touch), here(item) ? "bg-brand-50 text-brand-700" : quiet)}
      >
        {body}
      </Link>
    )
  }

  /** A module's own pages; long modules fold theirs into groups, and the
   *  group of the page you are on is open. */
  const renderPages = (items: AppNavItem[], app: string, touch: boolean) => {
    const at = items.filter((i) => under(i.to)).sort((a, b) => b.to!.length - a.to!.length)[0]?.group
    return items.map((item, i) => {
      const g = item.group
      if (!g) return renderItem(item, { app, touch, page: true })
      if (items.findIndex((x) => x.group === g) !== i) return null // drawn with the group's first page
      const GroupIcon = GROUP_ICONS[g]
      return (
        <details key={`${g}-${at === g}`} open={at === g} className="group/fold">
          <summary className={cn(rowCls(touch), quiet, "cursor-pointer list-none [&::-webkit-details-marker]:hidden")}>
            <GroupIcon className="size-4 shrink-0 text-zinc-400" aria-hidden />
            <span className="min-w-0 flex-1 break-words">{t(g)}</span>
            <ChevronDown className="size-3.5 shrink-0 -rotate-90 text-zinc-400 transition-transform group-open/fold:rotate-0 rtl:rotate-90 rtl:group-open/fold:rotate-0" aria-hidden />
          </summary>
          <div className="ms-2.5 flex flex-col gap-0.5 border-s border-zinc-200 ps-1.5">
            {items.filter((x) => x.group === g).map((x) => renderItem(x, { app, touch, page: true }))}
          </div>
        </details>
      )
    })
  }

  const agent = everyday.find((i) => i.to === "/assistant")

  const navMenu = (touch: boolean) => {
    if (only) return only.items.map((i) => renderItem(i, { app: only.app.id, touch }))
    const label = "px-2.5 pb-1.5 text-xs font-medium text-zinc-500"
    // four modules, the rest one tap away; the one you are in always shows
    const listed = modulesMenu.filter((m, i) => m.app.id !== "admin" && (simple || allModules || i < 4 || m.app.id === hereId))
    const hidden = modulesMenu.filter((m) => m.app.id !== "admin").length - listed.length
    const renderModule = ({ app, items }: (typeof modulesMenu)[number]) => {
      const first = items.find((i) => i.to)
      const row = cn(rowCls(touch), hereId === app.id ? "bg-brand-50 text-brand-700" : quiet)
      const body = (
        <>
          <app.icon className="size-4 shrink-0" aria-hidden />
          <span data-label className="min-w-0 flex-1 break-words">{t(app.name)}</span>
        </>
      )
      if (!touch && first)
        return (
          <Link key={app.id} to={first.to!} state={{ app: app.id }} onClick={open(first.to!, app.id)} title={tip(t(app.name), touch)} data-tip={t(app.name)} className={row}>
            {body}
            <ChevronRight data-label className="size-3.5 shrink-0 text-zinc-400 rtl:rotate-180" aria-hidden />
          </Link>
        )
      const unfolded = (openModule ?? hereId) === app.id
      return (
        <Fragment key={app.id}>
          <button type="button" aria-expanded={unfolded} onClick={() => setOpenModule(unfolded ? "" : app.id)} className={row}>
            {body}
            <ChevronDown className={cn("size-3.5 shrink-0 text-zinc-400 transition-transform", !unfolded && "-rotate-90 rtl:rotate-90")} aria-hidden />
          </button>
          {unfolded && <div className="mb-2 ms-[18px] flex flex-col gap-0.5 border-s border-zinc-200 ps-2">{renderPages(items, app.id, touch)}</div>}
        </Fragment>
      )
    }
    const admin = modulesMenu.find((m) => m.app.id === "admin")
    return (
      <>
        {agent && (
          <Link
            to="/assistant"
            onClick={open("/assistant")}
            aria-current={here(agent) ? "page" : undefined}
            title={tip(t(agent.label), touch)}
            data-tip={t(agent.label)}
            data-tour="nav-assistant"
            className={cn(rowCls(touch), "mb-2 border border-brand-600/30 text-brand-700", here(agent) ? "bg-brand-100" : "bg-brand-50 hover:bg-brand-100")}
          >
            <agent.icon className="size-4 shrink-0" aria-hidden />
            <span data-label className="min-w-0 flex-1 break-words">{t(agent.label)}</span>
            {aiOn === false && <span data-label className="shrink-0 rounded-md bg-amber-100 px-1.5 py-0.5 text-[11px] leading-4 text-amber-900">{t("Connect AI")}</span>}
          </Link>
        )}
        {everyday.filter((i) => i !== agent).map((i) => renderItem(i, { touch }))}
        <div className={cn("flex flex-col gap-0.5", everyday.length > 0 && "mt-2 border-t border-zinc-200 pt-3")}>
          {everyday.length > 0 && <div className={cn(label, small && !touch && "invisible whitespace-nowrap")}>{t("Modules")}</div>}
          {listed.map(renderModule)}
          {!simple && (hidden > 0 || allModules) && (
            <button type="button" aria-expanded={allModules} onClick={() => setAllModules(!allModules)} data-tip={allModules ? t("Show less") : t("{n} more", { n: hidden })} className={cn(rowCls(touch), quiet)}>
              <ChevronDown className={cn("size-4 shrink-0 transition-transform", allModules && "rotate-180")} aria-hidden />
              <span data-label>{allModules ? t("Show less") : t("{n} more", { n: hidden })}</span>
            </button>
          )}
          {simple && renderItem({ to: "/apps", label: "All modules", icon: LayoutGrid }, { touch })}
          {/* add-ons on their own site, paired in Marketplace */}
          {connected.map((c) => renderItem({ href: c.url, label: c.name, icon: ExternalLink }, { touch }))}
        </div>
        {admin && <div className="mt-auto flex flex-col gap-0.5 pt-3">{renderModule(admin)}</div>}
      </>
    )
  }

  // the desk's four first, then a department's own pages in their order
  const barOrder = (i: AppNavItem) => (everyday.some((e) => e.to === "/housekeeping-board") && BAR_PAGES.includes(i.to!) ? BAR_PAGES.indexOf(i.to!) : BAR_PAGES.length)
  const bar = (everyday.length > 0
    ? [...everyday].sort((a, b) => barOrder(a) - barOrder(b))
    : (modulesMenu[0]?.items ?? []).filter((i) => i.to)
  ).slice(0, 4)

  const navBrand = (
    <NavLink
      to="/"
      end
      onClick={open("/")}
      aria-label={t("Home")}
      className="flex items-center gap-2 rounded-lg px-1 outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
    >
      <img src={brand.logo || asset("kamra-mark.svg")} alt="" className="size-7 object-contain" aria-hidden />
      {brand.name ? (
        <span data-label className="min-w-0 leading-tight">
          <span className="block truncate text-sm font-semibold text-zinc-900">{brand.name}</span>
          <span className="block text-xs text-zinc-500">Kamra PMS</span>
        </span>
      ) : (
        <span data-label className="text-lg font-semibold tracking-tight text-zinc-900">
          kamra <span className="font-normal text-zinc-500">PMS</span>
        </span>
      )}
    </NavLink>
  )

  const navFooter = (
    <>
      <div className="mt-auto border-t border-zinc-100 pt-2">
        {/* on a phone the top bar keeps its room for the property name */}
        <div className="sm:hidden">
          {aiOn && (
            <button type="button"
              onClick={() => { setNavOpen(false); window.dispatchEvent(new Event("kamra:open-help")) }}
              className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium text-zinc-500 hover:bg-zinc-100 hover:text-zinc-700">
              <HelpCircle className="size-4 shrink-0" aria-hidden />
              {t("Help")}
            </button>
          )}
          <LanguageToggle row />
        </div>
        <AlertSettings />
      </div>
      {build ? (
        <p
          data-label
          className="px-2.5 pt-2 text-xs text-zinc-500"
          title={t("The Kamra version this site is running")}
        >
          Kamra v{build}
        </p>
      ) : null}
    </>
  )

  return (
    // Floor pages (POS / Kitchen) get a bounded frame at lg+ so only pane
    // content scrolls; everything else keeps normal page flow.
    <div className={cn("flex min-h-screen flex-col", floor && "lg:h-screen")}>
      <a
        href="#main"
        onClick={(e) => {
          e.preventDefault() // keep the page's own address
          document.getElementById("main")?.focus()
        }}
        className="sr-only focus:not-sr-only focus:fixed focus:start-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-white focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-brand-700 focus:shadow-lg"
      >
        {t("Skip to the page")}
      </a>
      <NotificationHost />
      <PhoneEmergencyAlert property={property} />
      {demoMode && !kiosk && (
        <div className="bg-amber-500 px-4 py-1.5 text-center text-xs font-medium text-amber-950">
          {t("Shared playground, not your hotel. Data is wiped every night.")}
          {" "}
          <a
            href="https://kamrapms.com"
            className="underline underline-offset-2 hover:text-black"
          >
            {t("Get your own Kamra →")}
          </a>
        </div>
      )}
      {!kiosk && !demoMode && <UpdateNag />}
      {!kiosk && !demoMode && <AutopayBanner />}
      {!kiosk && !demoMode && properties.some((p) => p.name === property) && <SetupNag />}
      {!kiosk && !demoMode && <WhatsNewTour />}
      <div className="flex min-h-0 flex-1">
      {!kiosk && (
      // Two fixed widths and no opening on hover: shrunk (by hand, or beside a
      // module's pages) it shows icons, each named by a label next to it.
      <aside
        className={cn(
          "relative z-[45] hidden shrink-0 border-e border-zinc-200 bg-white sm:sticky sm:top-0 sm:block sm:h-screen print:hidden",
          small ? "w-14 [&_[data-label]]:sr-only" : "w-60",
        )}
        {...(small ? railTip.on : undefined)}
      >
          <div className="flex h-full flex-col px-2 py-4">
            <div className={cn("mb-3 flex items-center gap-1", small ? "flex-col" : "h-9")}>
              <div className="min-w-0 flex-1">{navBrand}</div>
              {!beside && (
                <button
                  type="button"
                  data-tip={rail ? t("Expand menu") : undefined}
                  onClick={() => resize(!rail)}
                  aria-label={rail ? t("Expand menu") : t("Shrink menu")}
                  title={rail ? undefined : t("Shrink menu")}
                  className="grid size-8 shrink-0 place-items-center rounded-lg text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800"
                >
                  {rail ? <PanelLeftOpen className="size-4 rtl:rotate-180" aria-hidden /> : <PanelLeftClose className="size-4 rtl:rotate-180" aria-hidden />}
                </button>
              )}
            </div>
            <nav aria-label={t("Navigation")} className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto overscroll-contain [scrollbar-width:none] [&_svg]:stroke-[1.75]">{navMenu(false)}</nav>
            {!small && navFooter}
          </div>
          {small && railTip.label}
      </aside>
      )}
      {!kiosk && beside && (
        <aside className="hidden w-54 shrink-0 flex-col border-e border-zinc-200 bg-white px-3 py-4 sm:sticky sm:top-0 sm:flex sm:h-screen print:hidden">
          <h2 className="mb-3 flex h-9 items-center px-2.5 text-sm font-semibold text-zinc-900">{t(beside.app.name)}</h2>
          <nav aria-label={t(beside.app.name)} className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto overscroll-contain">{renderPages(beside.items, beside.app.id, false)}</nav>
        </aside>
      )}

      {/* Phone: same nav as the sticky aside, in a left drawer (aside is sm+ only). */}
      {!kiosk && navOpen && (
        <div className="fixed inset-0 z-50 sm:hidden" role="dialog" aria-modal="true" aria-label={t("Navigation")}>
          <div
            className="absolute inset-0 bg-black/40 animate-fade-in"
            onClick={() => setNavOpen(false)}
            aria-hidden
          />
          <aside className="absolute inset-y-0 start-0 flex w-64 max-w-[85vw] flex-col border-e border-zinc-200 bg-white px-3 py-5 shadow-2xl animate-fade-in">
            <div className="mb-5 flex items-center justify-between gap-2">
              <div className="min-w-0 flex-1">{navBrand}</div>
              <button
                type="button"
                className="grid size-9 shrink-0 place-items-center rounded-lg text-zinc-500 hover:bg-zinc-100"
                aria-label={t("Close")}
                onClick={() => setNavOpen(false)}
              >
                <X className="size-5" aria-hidden />
              </button>
            </div>
            <nav aria-label={t("Navigation")} className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto overscroll-contain [&_svg]:stroke-[1.75]">{navMenu(true)}</nav>
            {navFooter}
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        {!kiosk && (
        <header className="sticky top-0 z-40 flex min-w-0 items-center gap-1 border-b border-zinc-200 bg-white/90 px-4 sm:gap-2 py-2.5 backdrop-blur print:hidden">
          <button
            type="button"
            className={cn("grid size-9 shrink-0 place-items-center rounded-md text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800 sm:hidden", !floor && "hidden")}
            aria-label={t("Open menu")}
            title={t("Open menu")}
            aria-expanded={navOpen}
            onClick={() => setNavOpen(true)}
          >
            <Menu className="size-5" strokeWidth={1.75} aria-hidden />
          </button>
          {properties.length > 1 ? (
            <select
              className="min-w-0 max-w-[55vw] truncate rounded-lg border border-zinc-200 bg-white px-2 py-1.5 text-[13px] font-medium focus:outline-2 sm:px-2.5 sm:text-sm focus:outline-brand-600 lg:max-w-xs"
              value={location.pathname === "/all-properties" ? "__all__" : property}
              onChange={(e) => switchProperty(e.target.value)}
              aria-label={t("Property")}
            >
              {allowed("Unit Owner", "read", ["Hotel Admin", "System Manager", "Administrator"]) && (
                <option value="__all__">{t("All properties")}</option>
              )}
              {properties.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.property_name}
                  {/* the city only where two properties share a name */}
                  {p.city && properties.some((q) => q !== p && q.property_name === p.property_name) ? ` · ${p.city}` : ""}
                </option>
              ))}
            </select>
          ) : (
            <span className="min-w-0 truncate text-sm font-medium text-zinc-600">
              {properties[0]?.property_name ?? ""}
            </span>
          )}
          <div className="flex flex-1 justify-center lg:min-w-0 lg:px-2">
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
          <div className="flex shrink-0 items-center gap-1 sm:gap-3">
            <NotificationBell property={property} />
            <LanguageToggle />
            {user ? <AccountMenu user={user} onSignOut={signOut} /> : null}
            {canBook && (
              <Button onClick={() => setBooking({})} aria-label={t("New booking")}>
                <Plus className="size-4" aria-hidden />
                <span className="hidden sm:inline">{t("New booking")}</span>
              </Button>
            )}
          </div>
        </header>
        )}

        {going && <div role="progressbar" aria-label={t("Loading…")} className="page-loading fixed inset-x-0 top-0 z-50 h-0.5 bg-brand-600 print:hidden" />}
        <main
          key={property}
          id="main"
          tabIndex={-1}
          style={{ outline: "none" }}
          className={
            floor
              ? cn(
                  "max-w-none",
                  kiosk
                    ? "h-[100dvh] overflow-hidden p-0"
                    : "min-h-[calc(100dvh-3.5rem)] overflow-auto p-3 lg:min-h-0 lg:flex-1 lg:overflow-hidden",
                )
              : "w-full max-w-none px-4 pb-24 pt-5 sm:py-6 lg:px-6"
          }
        >
          <ErrorBoundary>
          <Outlet context={shell} />
          </ErrorBoundary>
        </main>
      </div>

      {/* Never float over the till / kitchen pass in focus mode. */}
      {!kiosk && !floor && (
        <nav
          aria-label={t("Main pages")}
          className="fixed inset-x-0 bottom-0 z-40 flex border-t border-zinc-200 bg-white pb-[env(safe-area-inset-bottom)] sm:hidden print:hidden"
        >
          {bar.map((i) => (
            <Link
              key={i.to}
              to={i.to!}
              onClick={open(i.to!)}
              aria-current={here(i) ? "page" : undefined}
              className={cn("flex min-w-0 flex-auto flex-col items-center gap-0.5 px-1 py-2 text-[11px] font-medium", here(i) ? "text-brand-700" : "text-zinc-500")}
            >
              {/* named Rooms here, so it gets a door, not the menu's cleaning spray */}
              {i.to === "/housekeeping-board" ? <DoorOpen className="size-5" aria-hidden /> : <i.icon className="size-5" aria-hidden />}
              <span className="w-full break-words text-center leading-4">{i.to === "/housekeeping-board" ? t("Rooms") : t(i.label)}</span>
            </Link>
          ))}
          <button
            type="button"
            onClick={() => setNavOpen(true)}
            aria-expanded={navOpen}
            className={cn("flex min-w-0 flex-auto flex-col items-center gap-0.5 px-1 py-2 text-[11px] font-medium", bar.some((i) => i.to === path) ? "text-zinc-500" : "text-brand-700")}
          >
            <Menu className="size-5" aria-hidden />
            <span className="w-full break-words text-center leading-4">{t("Menu")}</span>
          </button>
        </nav>
      )}
      {!kiosk && (
        <Suspense fallback={null}>
          <HelpPanel onReady={setAiOn} />
          <CommandPalette />
          <Shortcuts />
        </Suspense>
      )}

      {booking && canBook && (
        <Suspense fallback={null}>
          <BookingDialog
            initial={booking}
            onClose={() => setBooking(null)}
            onBooked={() => setRefreshKey((k) => k + 1)}
          />
        </Suspense>
      )}

      <span className="hidden">
        <IndianRupee className="size-3" aria-hidden />
      </span>
    </div>
    </div>
  )
}
