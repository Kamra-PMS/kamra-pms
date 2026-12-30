import { lazy, Suspense, useEffect, useRef, useState } from "react"
import {
  ArrowLeft,
  ChevronDown,
  DoorOpen,
  Globe,
  IndianRupee,
  KeyRound,
  LockKeyhole,
  LayoutGrid,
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
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom"
import UpdateNag from "./components/UpdateNag"
import ErrorBoundary from "./components/ErrorBoundary"
import SetupNag from "./components/SetupNag"
import WhatsNewTour from "./components/WhatsNewTour"
import { Avatar } from "./components/ui/avatar"
import { Button } from "./components/ui/button"
import {
  appForPath,
  itemVisible,
  everydayItems,
  GROUP_ICONS,
  visibleApps,
  type AppNavItem,
} from "./lib/apps"
import {
  call,
  enabledModules,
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
import { loadLocale } from "./lib/money"
import { cn } from "./lib/utils"
import { useKiosk } from "./lib/kiosk"
import { getSiteInfo, versionLabel } from "./lib/siteInfo"
import AlertSettings from "./components/AlertSettings"
import NotificationHost from "./components/NotificationHost"
import PhoneEmergencyAlert from "./components/PhoneEmergencyAlert"
import NotificationBell from "./components/NotificationBell"
import CashierPinDialog from "./components/CashierPinDialog"
import { useCashierAuth } from "./lib/cashierAuth"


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
  const isMac = /Mac|iP(hone|ad|od)/.test(navigator.platform)
  const combo = isMac ? "⌘K" : "Ctrl+K"
  return (
    <button
      onClick={() => window.dispatchEvent(new Event("kamra:open-palette"))}
      title={t("Search: find a guest or booking, or jump anywhere - press {combo}", { combo: (isMac ? "⌘ Command" : "Ctrl") + " + K" })}
      aria-label={t("Open search")}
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

/** The last pages this person opened outside the main menu, on this device. */
const recentKey = (user: string | null) => `kamra:recent:${user}`
function savedRecent(user: string | null): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(recentKey(user)) ?? "[]")
    return Array.isArray(v) ? v.filter((x) => typeof x === "string") : []
  } catch {
    return []
  }
}

/** The phone's bottom bar, in this order; the Menu button is always last. */
const BAR_PAGES = ["/", "/reservations", "/calendar", "/housekeeping-board"]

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
  // co-branding: the hotel's name and logo on top, Kamra PMS kept beneath
  const [brand, setBrand] = useState<{ name: string | null; logo: string | null }>({ name: null, logo: null })
  const [navOpen, setNavOpen] = useState(false)

  useEffect(() => {
    getSiteInfo().then((info) => {
      setBuild(versionLabel(info))
      setBrand({ name: info.brand_name ?? null, logo: info.brand_logo ?? null })
      document.title = info.brand_name ? `${info.brand_name} · Kamra PMS` : "Kamra PMS"
    })
  }, [])

  // Phone drawer: close when the route changes (tap a nav link).
  useEffect(() => {
    setNavOpen(false)
  }, [location.pathname])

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
  const [rail, setRail] = useState(savedRail)
  const [showMain, setShowMain] = useState(false) // "Main menu", pressed inside a module
  // the group opened or closed by hand; undefined = the one this page is in
  const [group, setGroup] = useState<string | null | undefined>(undefined)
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

  // The menu shows one short list at a time: the everyday pages, or, on a
  // module's page, that module's own pages with a way back.
  const everyday = everydayItems(apps, roles, can)
  const isEveryday = everyday.some((i) => i.to === location.pathname)
  const modulesMenu = apps
    .map((app) => ({
      app,
      items: app.items.filter(
        (i) =>
          itemVisible(i, roles, can) &&
          !(app.id === "front-desk" && everyday.some((e) => e.to && e.to === i.to)),
      ),
    }))
    .filter((m) => m.items.length > 0)
  // the module whose menu shows: none on an everyday page, unless it was
  // opened from a module's own menu (Billing from Finance)
  const fromModule = !!(location.state as { app?: string } | null)?.app
  const hereId = (isEveryday && !fromModule) || location.pathname === "/apps" ? undefined : currentApp?.id
  const recent = savedRecent(user)
    .flatMap((to) => modulesMenu.flatMap((m) => m.items).find((i) => i.to === to) ?? [])
    .filter((i) => !everyday.some((e) => e.to === i.to))
    .slice(0, 3)
  // "Settings" names a page in every module, so it would say nothing here
  const visited = modulesMenu.flatMap((m) => m.items).find((i) => i.to === location.pathname && i.label !== "Settings")
  const remember = visited && !isEveryday ? visited.to : undefined
  useEffect(() => {
    if (!remember) return
    try {
      localStorage.setItem(recentKey(user), JSON.stringify([remember, ...savedRecent(user).filter((x) => x !== remember)].slice(0, 6)))
    } catch {
      /* private window: no recent pages */
    }
  }, [remember, user])
  // a new page shows its own menu again
  useEffect(() => {
    setShowMain(false)
    setGroup(undefined)
  }, [location.pathname])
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
  }, [location.pathname, hereId])
  /** `touch`: the phone's drawer, with rows a thumb can hit. */
  const rowCls = (touch: boolean, small = false) =>
    cn(
      "flex w-full shrink-0 items-center gap-2.5 rounded-lg px-2.5 text-start font-medium",
      // a long name takes a second line, it is never cut
      touch ? "min-h-11 py-1.5 text-[15px] leading-5" : "min-h-8 py-1.5 text-[13px] leading-4",
      small && "justify-center px-0",
    )

  const renderItem = (item: AppNavItem, o: { app?: string; touch?: boolean; small?: boolean }) => {
    const { app, touch = false, small = false } = o
    const label = t(item.label)
    const body = (
      <>
        <item.icon className="size-4 shrink-0" aria-hidden />
        <span className={cn("min-w-0 flex-1 break-words", small && "sr-only")}>{label}</span>
      </>
    )
    return item.href ? (
      <a key={item.href} href={item.href} target="_blank" rel="noreferrer" title={label}
        className={cn(rowCls(touch, small), "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900")}>
        {body}
      </a>
    ) : (
      <NavLink
        key={item.to}
        to={item.to!}
        state={app ? { app } : undefined}
        end={item.to === "/" || !!item.end}
        title={label}
        data-tour={`nav-${item.to!.slice(1).replace(/\//g, "-")}`}
        className={({ isActive }) =>
          cn(
            rowCls(touch, small),
            isActive ? "bg-brand-50 text-brand-700" : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900",
          )
        }
      >
        {body}
      </NavLink>
    )
  }

  /** A module's own pages. Long modules sort them into groups that fold; the
   *  group of the page you are on is open. */
  const renderPages = (items: AppNavItem[], app: string, touch: boolean) => {
    const at = items
      .filter((i) => i.to && (location.pathname === i.to || location.pathname.startsWith(i.to + "/")))
      .sort((a, b) => b.to!.length - a.to!.length)[0]?.group
    const openGroup = group === undefined ? at : group
    return items.map((item, i) => {
      const g = item.group
      if (!g) return renderItem(item, { app, touch })
      if (items.findIndex((x) => x.group === g) !== i) return null // drawn with the group's first page
      const open = openGroup === g
      const GroupIcon = GROUP_ICONS[g] ?? item.icon
      return (
        <div key={g} className="flex flex-col gap-0.5">
          <button
            type="button"
            onClick={() => setGroup(open ? null : g)}
            aria-expanded={open}
            className={cn(rowCls(touch), "hover:bg-zinc-100 hover:text-zinc-900", at === g ? "text-brand-700" : "text-zinc-600")}
          >
            <GroupIcon className="size-4 shrink-0" aria-hidden />
            <span className="min-w-0 flex-1 break-words">{t(g)}</span>
            <ChevronDown className={cn("size-3.5 shrink-0 text-zinc-400 transition-transform", !open && "-rotate-90 rtl:rotate-90")} aria-hidden />
          </button>
          {open && (
            <div className="ms-[18px] flex flex-col gap-0.5 border-s border-zinc-200 ps-2">
              {items.filter((x) => x.group === g).map((x) => renderItem(x, { app, touch }))}
            </div>
          )}
        </div>
      )
    })
  }

  const navMenu = (touch: boolean, small = false) => {
    const only = everyday.length === 0 && modulesMenu.length === 1 ? modulesMenu[0] : undefined
    const module = only ?? (showMain ? undefined : modulesMenu.find((m) => m.app.id === hereId))
    if (module && !small) {
      return (
        <>
          {!only && (
            <>
              <button
                type="button"
                onClick={() => setShowMain(true)}
                className={cn(rowCls(touch), "text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900")}
              >
                <ArrowLeft className="size-4 shrink-0 rtl:rotate-180" aria-hidden />
                <span>{t("Main menu")}</span>
              </button>
              <div className="px-2.5 pb-2 pt-4 text-sm font-semibold text-zinc-900">{t(module.app.name)}</div>
            </>
          )}
          {renderPages(module.items, module.app.id, touch)}
        </>
      )
    }
    if (only) return only.items.map((i) => renderItem(i, { app: only.app.id, small }))
    const here = modulesMenu.find((m) => m.app.id === hereId)
    return (
      <>
        {everyday.map((i) => renderItem(i, { touch, small }))}
        {/* no front desk (finance, revenue): their modules are the menu */}
        {everyday.length === 0 && modulesMenu.map(({ app, items }) => renderItem({ ...items[0], label: app.name, icon: app.icon }, { app: app.id, touch, small }))}
        {everyday.length > 0 && recent.length > 0 && (
          <div className="mt-3 flex flex-col gap-0.5 border-t border-zinc-100 pt-3">
            {!small && <div className="px-2.5 pb-1.5 text-xs font-medium text-zinc-500">{t("Recent")}</div>}
            {recent.map((i) => renderItem(i, { touch, small }))}
          </div>
        )}
        <div className="mt-3 flex flex-col gap-0.5 border-t border-zinc-100 pt-3">
          {everyday.length > 0 && renderItem({ to: "/apps", label: "All modules", icon: LayoutGrid }, { touch, small })}
          {everyday.length > 0 && here && (
            <button
              type="button"
              title={t(here.app.name)}
              onClick={() => {
                if (small) resize(false)
                setShowMain(false)
              }}
              className={cn(rowCls(touch, small), "bg-brand-50 text-brand-700")}
            >
              <here.app.icon className="size-4 shrink-0" aria-hidden />
              <span className={cn("min-w-0 flex-1 break-words", small && "sr-only")}>{t(here.app.name)}</span>
            </button>
          )}
        </div>
      </>
    )
  }

  // the desk's four first, then a department's own pages in their order
  const barOrder = (i: AppNavItem) => (everyday.some((e) => e.to === "/housekeeping-board") && BAR_PAGES.includes(i.to!) ? BAR_PAGES.indexOf(i.to!) : BAR_PAGES.length)
  const bar = (everyday.length > 0
    ? [...everyday].sort((a, b) => barOrder(a) - barOrder(b))
    : (modulesMenu[0]?.items ?? []).filter((i) => i.to)
  ).slice(0, 4)

  const navMark = (
    <NavLink to="/" end aria-label={t("Home")} className="grid size-9 place-items-center rounded-lg">
      <img src={brand.logo || asset("kamra-mark.svg")} alt="" className="size-7 object-contain" aria-hidden />
    </NavLink>
  )

  const navBrand = (
    <NavLink
      to="/"
      end
      aria-label={t("Home")}
      className="flex items-center gap-2 rounded-lg px-1 outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
    >
      <img src={brand.logo || asset("kamra-mark.svg")} alt="" className="size-7 object-contain" aria-hidden />
      {brand.name ? (
        <span className="min-w-0 leading-tight">
          <span className="block truncate text-sm font-semibold text-zinc-900">{brand.name}</span>
          <span className="block text-xs text-zinc-500">Kamra PMS</span>
        </span>
      ) : (
        <span className="text-lg font-semibold tracking-tight text-zinc-900">
          kamra <span className="font-normal text-zinc-500">PMS</span>
        </span>
      )}
    </NavLink>
  )

  const navFooter = (
    <>
      <div className="mt-auto border-t border-zinc-100 pt-2">
        {/* on a phone the top bar keeps its room for the property name */}
        <div className="sm:hidden"><LanguageToggle row /></div>
        <AlertSettings />
      </div>
      {build ? (
        <p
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
      {!kiosk && !demoMode && properties.some((p) => p.name === property) && <SetupNag />}
      {!kiosk && !demoMode && <WhatsNewTour />}
      <div className="flex min-h-0 flex-1">
      {!kiosk && (
      <aside className={cn(
        "hidden shrink-0 flex-col border-e border-zinc-200 bg-white py-4 sm:sticky sm:top-0 sm:flex sm:h-screen print:hidden",
        rail ? "w-14 px-2" : "w-60 px-3",
      )}>
        <div className={cn("mb-3 flex items-center gap-1", rail && "flex-col gap-2")}>
          <div className={cn("min-w-0", !rail && "flex-1")}>{rail ? navMark : navBrand}</div>
          <button
            type="button"
            onClick={() => resize(!rail)}
            aria-label={rail ? t("Expand menu") : t("Shrink menu")}
            title={rail ? t("Expand menu") : t("Shrink menu")}
            className="grid size-8 shrink-0 place-items-center rounded-lg text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800"
          >
            {rail ? <PanelLeftOpen className="size-4 rtl:rotate-180" aria-hidden /> : <PanelLeftClose className="size-4 rtl:rotate-180" aria-hidden />}
          </button>
        </div>
        <nav aria-label={t("Navigation")} className="-mx-1 flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto overscroll-contain px-1 [&_svg]:stroke-[1.75]">{navMenu(false, rail)}</nav>
        {!rail && navFooter}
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
      {!kiosk && !floor && (
        <nav
          aria-label={t("Main pages")}
          className="fixed inset-x-0 bottom-0 z-40 flex border-t border-zinc-200 bg-white pb-[env(safe-area-inset-bottom)] sm:hidden print:hidden"
        >
          {bar.map((i) => (
            <NavLink
              key={i.to}
              to={i.to!}
              end={i.to === "/"}
              className={({ isActive }) =>
                cn("flex min-w-0 flex-auto flex-col items-center gap-0.5 px-1 py-2 text-[11px] font-medium", isActive ? "text-brand-700" : "text-zinc-500")
              }
            >
              {/* named Rooms here, so it gets a door, not the menu's cleaning spray */}
              {i.to === "/housekeeping-board" ? <DoorOpen className="size-5" aria-hidden /> : <i.icon className="size-5" aria-hidden />}
              <span className="w-full break-words text-center leading-4">{i.to === "/housekeeping-board" ? t("Rooms") : t(i.label)}</span>
            </NavLink>
          ))}
          <button
            type="button"
            onClick={() => setNavOpen(true)}
            aria-expanded={navOpen}
            className={cn("flex min-w-0 flex-auto flex-col items-center gap-0.5 px-1 py-2 text-[11px] font-medium", bar.some((i) => i.to === location.pathname) ? "text-zinc-500" : "text-brand-700")}
          >
            <Menu className="size-5" aria-hidden />
            <span className="w-full break-words text-center leading-4">{t("Menu")}</span>
          </button>
        </nav>
      )}
      {!kiosk && (
        <Suspense fallback={null}>
          <HelpPanel />
          <CommandPalette />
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
