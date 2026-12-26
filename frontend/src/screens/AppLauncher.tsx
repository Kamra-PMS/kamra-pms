import { useNavigate, useOutletContext } from "react-router-dom"
import { Lock, Store } from "lucide-react"

import { useAuth } from "../lib/auth"
import type { ShellContext } from "../AppShell"
import { APP_TILE, useConnectedApps, visibleApps, type AppDef } from "../lib/apps"
import ConnectedAppIcon from "../components/ConnectedAppIcon"
import { cn } from "../lib/utils"
import { useT } from "../lib/i18n"

/** The suite launcher - the "all apps" home. Opens an app by routing to its
 *  first screen. Also the front door to the Marketplace. */
export default function AppLauncher() {
  const { t } = useT()
  const { roles, can, locked, planUrl } = useAuth()
  const navigate = useNavigate()
  // only the apps this property runs (enabled_modules, empty = all) -
  // the same rule as the sidebar and the MCP tool list
  const { modules } = useOutletContext<ShellContext>()
  const apps = visibleApps(roles, modules, can)
  const lockedApps = locked.length ? visibleApps(roles, locked, can) : []
  const connected = useConnectedApps()
  const canMarket = ["Hotel Admin", "System Manager", "Administrator"].some(
    (r) => roles.includes(r),
  )

  const open = (app: AppDef) => {
    const first = app.items.find((i) => i.to)
    if (first?.to) navigate(first.to, { state: { app: app.id } })
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-zinc-900">{t("Your apps")}</h1>
        <p className="mt-0.5 text-sm text-zinc-500">
          {t("Everything Kamra does, one room at a time. Pick where you want to work.")}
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
      </div>

      {lockedApps.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-zinc-700">{t("Not in your plan yet")}</h2>
          <p className="text-sm text-zinc-500">
            {canMarket
              ? t("Add one in your Kamra Cloud account. It opens here a few minutes after you pay.")
              : t("Ask your hotel admin to add one.")}
          </p>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {lockedApps.map((app) => {
              const body = (
                <>
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-zinc-100 text-zinc-500">
                    <Lock className="size-4" strokeWidth={1.75} aria-hidden />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-sm font-semibold text-zinc-700">{t(app.name)}</span>
                    <span className="mt-0.5 block text-sm leading-snug text-zinc-500">{t(app.description)}</span>
                    {canMarket && (
                      <span className="mt-1.5 block text-sm font-medium text-brand-700">{t("Upgrade to unlock")}</span>
                    )}
                  </span>
                </>
              )
              const cls = "flex items-start gap-3 rounded-lg border border-dashed border-zinc-300 bg-white p-3.5 text-left"
              return canMarket ? (
                <a key={app.id} href={planUrl} target="_blank" rel="noreferrer"
                  className={cn(cls, "transition-colors hover:border-zinc-400 hover:bg-zinc-50")}>
                  {body}
                </a>
              ) : (
                <div key={app.id} className={cls}>{body}</div>
              )
            })}
          </div>
        </section>
      )}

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
