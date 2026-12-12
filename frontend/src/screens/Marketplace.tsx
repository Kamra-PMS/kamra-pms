import { useCallback, useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { Check, Copy, ExternalLink, Store, Terminal } from "lucide-react"

import { call, getCurrentProperty } from "../lib/api"
import { serverError } from "../lib/resource"
import { Button } from "../components/ui/button"
import ConnectApp from "../components/ConnectApp"
import { useAuth } from "../lib/auth"
import { useT, t as translate } from "../lib/i18n"


interface Card {
  kind: "module" | "connector" | "bench_app" | "custom" | "link" | "enterprise"
  name: string
  blurb: string
  status: string
  detail?: string | null
  action?: string | null
  route?: string | null
  channel?: string | null
  key?: string
  command?: string | null
  connection?: string | null
  links?: { label: string; href: string }[]
}
interface Category {
  category: string
  blurb: string
  cards: Card[]
}

const STATUS_STYLE: Record<string, string> = {
  included: "bg-emerald-50 text-emerald-700",
  connected: "bg-emerald-50 text-emerald-700",
  configure: "bg-amber-50 text-amber-700",
  available: "bg-sky-50 text-sky-700",
  on_request: "bg-violet-50 text-violet-700",
  help_wanted: "bg-sky-50 text-sky-700",
  planned: "bg-zinc-100 text-zinc-500",
}
const STATUS_LABEL: Record<string, string> = {
  included: "Included",
  connected: "Connected",
  configure: "Set up",
  available: "Available",
  on_request: "On request",
  help_wanted: "Help wanted",
  planned: "Planned",
}

function Copyable({ value }: { value: string }) {
  const { t } = useT()
  const [done, setDone] = useState(false)
  return (
    <button
      onClick={() => {
        navigator.clipboard.writeText(value)
        setDone(true)
        setTimeout(() => setDone(false), 1400)
      }}
      className="inline-flex items-center gap-1 text-zinc-400 hover:text-zinc-700"
      aria-label={t("Copy")}
    >
      {done ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
    </button>
  )
}

export default function Marketplace() {
  const { t } = useT()
  const [cats, setCats] = useState<Category[]>([])
  const [error, setError] = useState<string | null>(null)
  const [enquired, setEnquired] = useState<Set<string>>(new Set())
  const navigate = useNavigate()
  const property = getCurrentProperty()
  // connecting an app creates a service account: IT only, like the server
  const { roles } = useAuth()
  const isIT = ["System Manager", "Administrator"].some((r) => roles.includes(r))

  const load = useCallback(() => {
    call<Category[]>("kamra.marketplace.registry", { property })
      .then(setCats)
      .catch((e) => setError(serverError(e)))
  }, [property])
  useEffect(load, [load])

  return (
    <div className="space-y-6">
      <header className="flex items-center gap-2">
        <Store className="size-5 text-brand-600" aria-hidden />
        <h1 className="text-xl font-semibold tracking-tight">{t("Marketplace")}</h1>
        <p className="ml-2 text-sm text-zinc-500">
          {t("Every app included, plus the AI, channels, payments, accounting and country packs you can plug in.")}
        </p>
      </header>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {translate(error)}
        </div>
      )}

      {isIT && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-teal-200 bg-teal-50/70 px-4 py-3">
          <div>
            <div className="text-sm font-semibold text-teal-900">{t("คำขอจาก Travigo Stay")}</div>
            <p className="text-xs text-teal-800">
              {t("Approve Full Sync pairing and manage active Stay connections.")}
            </p>
          </div>
          <Button variant="outline" onClick={() => navigate("/marketplace/stay-requests")}>
            {t("Open Stay requests")}
          </Button>
        </div>
      )}

      {isIT && <ConnectApp />}

      {cats.map((cat) => (
        <section key={cat.category} className="space-y-3">
          <div>
            <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-500">
              {translate(cat.category)}
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">{translate(cat.blurb)}</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {cat.cards.map((c) => {
              return (
                <div
                  key={c.name}
                  className="flex flex-col rounded-2xl border border-zinc-200 bg-white p-4"
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="font-semibold text-zinc-800">
                      {c.name}
                    </span>
                    <span
                      className={
                        "rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider " +
                        (STATUS_STYLE[c.status] ?? STATUS_STYLE.planned)
                      }
                    >
                      {c.detail && c.status === "included"
                        ? c.detail
                        : t(STATUS_LABEL[c.status] ?? c.status)}
                    </span>
                  </div>
                  <p className="mt-1 flex-1 text-sm text-zinc-500">{translate(c.blurb)}</p>

                  {c.status === "connected" && c.detail && (
                    <p className="mt-2 text-xs text-emerald-700">{c.detail}</p>
                  )}

                  {/* actions */}
                  {c.kind === "bench_app" && c.command && (
                    <div className="mt-3 flex items-center gap-2 rounded-lg bg-zinc-900 px-3 py-2 font-mono text-xs text-zinc-100">
                      <Terminal className="size-3.5 shrink-0 text-zinc-400" />
                      <span className="truncate">{c.command}</span>
                      <span className="ml-auto">
                        <Copyable value={c.command} />
                      </span>
                    </div>
                  )}
                  {c.kind === "link" && (
                    <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1">
                      {c.links?.map((l) => (
                        <a
                          key={l.href}
                          href={l.href}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-sm font-medium text-brand-700 hover:underline"
                        >
                          {translate(l.label)}
                          <ExternalLink className="size-3.5" aria-hidden />
                        </a>
                      ))}
                    </div>
                  )}
                  {(c.kind === "custom" || c.kind === "enterprise") && (
                    enquired.has(c.name) ? (
                      <p className="mt-3 text-sm text-violet-700">
                        {t("Thanks - our team will reach out about {name}.", { name: c.name })}
                      </p>
                    ) : (
                      <Button
                        variant="outline"
                        className="mt-3"
                        onClick={() =>
                          call("kamra.marketplace.enterprise_enquiry", {
                            property,
                            item: c.name,
                          }).then(() =>
                            setEnquired((s) => new Set(s).add(c.name)),
                          )
                        }
                      >
                        {c.kind === "enterprise"
                          ? t("Contact us for a quote")
                          : t("Request a custom integration")}
                      </Button>
                    )
                  )}
                  {c.kind === "enterprise" && c.action === "pair" && isIT && (
                    <Button
                      variant="ghost"
                      className="mt-2"
                      onClick={() => {
                        // pairing lives in Connected apps above: paste the
                        // address the Kamra Enterprise team gives you
                        const input = document.getElementById("app-url")
                        input?.scrollIntoView({ behavior: "smooth", block: "center" })
                        input?.focus()
                      }}
                    >
                      {t("Connect")}
                    </Button>
                  )}
                  {c.kind === "connector" &&
                    c.action === "route" &&
                    c.route && (
                      <Button
                        variant="outline"
                        className="mt-3"
                        onClick={() => navigate(c.route!)}
                      >
                        {c.status === "connected" ? t("Manage") : t("Set up")}
                      </Button>
                    )}
                </div>
              )
            })}
          </div>
        </section>
      ))}
    </div>
  )
}
