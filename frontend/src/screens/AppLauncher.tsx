import { useEffect, useState } from "react"
import { useNavigate, useOutletContext } from "react-router-dom"
import { Store } from "lucide-react"

import { useAuth } from "../lib/auth"
import type { ShellContext } from "../AppShell"
import { APP_TILE, EVERYDAY_PAGES, useConnectedApps, visibleApps, type AppDef } from "../lib/apps"
import ConnectedAppIcon from "../components/ConnectedAppIcon"
import UnlockButton from "../components/UnlockButton"
import { call } from "../lib/api"
import { cn } from "../lib/utils"
import { useT } from "../lib/i18n"

/** The suite launcher - the "all apps" home. Opens an app by routing to its
 *  first screen. Also the front door to the Marketplace. */
export default function AppLauncher() {
  const { t } = useT()
  const { roles, can } = useAuth()
  const navigate = useNavigate()
  // only the apps this property runs (enabled_modules, empty = all) -
  // the same rule as the sidebar and the MCP tool list
  const { modules } = useOutletContext<ShellContext>()
  const apps = visibleApps(roles, modules, can)
  const connected = useConnectedApps()
  const canMarket = ["Hotel Admin", "System Manager", "Administrator"].some(
    (r) => roles.includes(r),
  )
  // Kamra Cloud: apps outside the plan, shown to admins with an Unlock link
  const [lock, setLock] = useState<{ locked: string[]; unlock_url: string } | null>(null)
  useEffect(() => {
    if (canMarket) call<typeof lock>("kamra.api.plan_lock").then(setLock).catch(() => {})
  }, [canMarket])
  const locked = lock?.locked.length ? visibleApps(roles, undefined, can).filter((a) => lock.locked.includes(a.id)) : []

  const open = (app: AppDef) => {
    // its own first page: an everyday one would land on the main menu again
    const first = app.items.find((i) => i.to && !EVERYDAY_PAGES.includes(i.to)) ?? app.items.find((i) => i.to)
    if (first?.to) navigate(first.to, { state: { app: app.id } })
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-zinc-900">{t("All modules")}</h1>
        <p className="mt-0.5 text-sm text-zinc-500">
          {t("Pick where you want to work. The menu then shows only that module's pages.")}
        </p>
      </header>

      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {apps.map((app) => (
          <button
            key={app.id}
            onClick={() => open(app)}
            className="group flex items-start gap-3 rounded-lg border border-zinc-200 bg-white p-3.5 text-left transition-colors hover:border-zinc-300 hover:bg-zinc-50"
          >
            <span
              className={cn(
                "flex size-9 shrink-0 items-center justify-center rounded-md",
                APP_TILE,
              )}
            >
              <app.icon className="size-4" strokeWidth={1.75} aria-hidden />
            </span>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="text-sm font-semibold text-zinc-900">{t(app.name)}</span>
              </div>
              <p className="mt-0.5 text-sm leading-snug text-zinc-500">{t(app.description)}</p>
            </div>
          </button>
        ))}
        {locked.map((app) => (
          <div
            key={app.id}
            className="flex items-start gap-3 rounded-lg border border-dashed border-zinc-200 bg-zinc-50 p-3.5"
          >
            <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-md opacity-50", APP_TILE)}>
              <app.icon className="size-4" strokeWidth={1.75} aria-hidden />
            </span>
            <div className="min-w-0 flex-1">
              <span className="text-sm font-semibold text-zinc-500">{t(app.name)}</span>
              <p className="mt-0.5 text-sm leading-snug text-zinc-400">{t("Not in your plan")}</p>
            </div>
            <UnlockButton url={lock?.unlock_url} />
          </div>
        ))}
      </div>

      {connected.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-zinc-700">{t("Connected apps")}</h2>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {connected.map((app) => (
              <a
                key={app.app_id}
                href={app.url}
                target="_blank"
                rel="noreferrer"
                className="flex items-center gap-3 rounded-lg border border-zinc-200 bg-white p-3.5 text-left transition-colors hover:border-zinc-300 hover:bg-zinc-50"
              >
                <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-md", APP_TILE)}>
                  <ConnectedAppIcon src={app.icon} />
                </span>
                <span className="min-w-0 truncate text-sm font-semibold text-zinc-900">{app.name}</span>
              </a>
            ))}
          </div>
        </section>
      )}

      {canMarket && (
        <button
          onClick={() => navigate("/marketplace")}
          className="flex w-full items-center gap-3 rounded-lg border border-dashed border-zinc-300 bg-white p-3.5 text-left hover:border-zinc-400 hover:bg-zinc-50"
        >
          <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-md", APP_TILE)}>
            <Store className="size-4" strokeWidth={1.75} aria-hidden />
          </span>
          <div>
            <div className="text-sm font-semibold text-zinc-900">{t("Marketplace")}</div>
            <p className="mt-0.5 text-sm text-zinc-500">
              {t("Add channels, payments, accounting and country packs - and see what's included in your plan.")}
            </p>
          </div>
        </button>
      )}
    </div>
  )
}
