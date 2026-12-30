import { useCallback, useEffect, useMemo, useState } from "react"
import { useNavigate } from "react-router-dom"
import { ExternalLink, Search, Store } from "lucide-react"

import { call, getCurrentProperty } from "../lib/api"
import { serverError } from "../lib/resource"
import { Button } from "../components/ui/button"
import { Sheet } from "../components/ui/sheet"
import { Switch } from "../components/ui/switch"
import ConnectApp from "../components/ConnectApp"
import ConnectedAppIcon from "../components/ConnectedAppIcon"
import UnlockButton from "../components/UnlockButton"
import { useAuth } from "../lib/auth"
import { useT, t as translate } from "../lib/i18n"

interface Asked {
  title: string
  votes: number
  status: string | null
  mine: boolean
}
interface Card {
  kind: "module" | "connector" | "custom" | "link" | "enterprise" | "app" | "request"
  name: string
  blurb: string
  status: string
  detail?: string | null
  action?: string | null
  route?: string | null
  channel?: string | null
  key?: string
  connection?: string | null
  links?: { label: string; href: string }[]
  url?: string
  icon?: string
  by?: string
  verified?: boolean
  request?: Asked
}
interface RequestReply {
  ok: boolean
  sending: boolean
  github_url?: string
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
  pending: "bg-amber-50 text-amber-700",
  requested: "bg-violet-50 text-violet-700",
  locked: "bg-zinc-100 text-zinc-600",
}
const STATUS_LABEL: Record<string, string> = {
  included: "Included",
  connected: "Connected",
  configure: "Set up",
  available: "Available",
  on_request: "On request",
  help_wanted: "Help wanted",
  planned: "Planned",
  pending: "Waiting to pair",
  requested: "Requested",
  locked: "Not in your plan",
}
// where a request stands, as the Kamra team sets it on the hub
const REQUEST_LABEL: Record<string, string> = {
  Waiting: "Waiting to send",
  Received: "Received",
  Planned: "Planned",
  "In progress": "In progress",
  Available: "Available",
}
const URGENCY = ["Now", "This quarter", "Later"]
const WOULD_PAY = ["Yes", "Maybe", "No"]
const inputCls = "w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"

/** Cards a hotel can ask for: not built yet, or asked for already. */
function requestable(c: Card): boolean {
  return c.status === "planned" || c.kind === "request"
}

function RequestSheet({
  title, sending, onClose, onSent,
}: {
  title: string
  sending: boolean
  onClose: () => void
  onSent: (reply: RequestReply) => void
}) {
  const { t } = useT()
  const [f, setF] = useState({ title, vendor: "", why: "", urgency: "", would_pay: "" })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const set = (k: keyof typeof f, v: string) => setF((x) => ({ ...x, [k]: v }))

  async function send() {
    setBusy(true)
    setError(null)
    try {
      onSent(await call<RequestReply>("kamra.marketplace.request_integration", {
        property: getCurrentProperty(), ...f,
      }))
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet
      title={t("Request this integration")}
      onClose={onClose}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>{t("Cancel")}</Button>
          <Button disabled={busy || !f.title.trim()} onClick={() => void send()}>
            {sending ? t("Send request") : t("Open a GitHub issue")}
          </Button>
        </div>
      }
    >
      <div className="space-y-4 text-sm">
        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-rose-700">
            {translate(error)}
          </div>
        )}
        <label className="block space-y-1">
          <span className="font-medium text-zinc-700">{t("What do you need?")}</span>
          <input className={inputCls} value={f.title} onChange={(e) => set("title", e.target.value)} />
        </label>
        <label className="block space-y-1">
          <span className="font-medium text-zinc-700">{t("Which vendor or product?")}</span>
          <input className={inputCls} value={f.vendor} onChange={(e) => set("vendor", e.target.value)} />
        </label>
        <label className="block space-y-1">
          <span className="font-medium text-zinc-700">{t("Why does your hotel need it?")}</span>
          <textarea className={inputCls} rows={3} value={f.why} onChange={(e) => set("why", e.target.value)} />
        </label>
        <label className="block space-y-1">
          <span className="font-medium text-zinc-700">{t("How soon?")}</span>
          <select className={inputCls} value={f.urgency} onChange={(e) => set("urgency", e.target.value)}>
            <option value="">{t("Not sure")}</option>
            {URGENCY.map((u) => <option key={u} value={u}>{t(u)}</option>)}
          </select>
        </label>
        <label className="block space-y-1">
          <span className="font-medium text-zinc-700">{t("Would your hotel pay for it?")}</span>
          <select className={inputCls} value={f.would_pay} onChange={(e) => set("would_pay", e.target.value)}>
            <option value="">{t("Not sure")}</option>
            {WOULD_PAY.map((u) => <option key={u} value={u}>{t(u)}</option>)}
          </select>
        </label>
        <p className="rounded-lg bg-zinc-50 p-3 text-xs text-zinc-500">
          {sending
            ? t("Sending shares this request with the Kamra team at kamrapms.com, with your name and email, the property name and country, your plan and your Kamra version, so we can follow up. A copy stays in the Activity log.")
            : t("Sending to the Kamra team is off on this site. This opens a prefilled GitHub issue instead; nothing is sent until you submit it there. A copy stays in the Activity log.")}
        </p>
      </div>
    </Sheet>
  )
}

export default function Marketplace() {
  const { t, tn } = useT()
  const [cats, setCats] = useState<Category[]>([])
  const [error, setError] = useState<string | null>(null)
  const [enquired, setEnquired] = useState<Set<string>>(new Set())
  const [query, setQuery] = useState("")
  const [asking, setAsking] = useState<string | null>(null)
  const [sending, setSending] = useState(true)
  const [notice, setNotice] = useState<string | null>(null)
  const [address, setAddress] = useState<{ url: string; n: number }>()
  const navigate = useNavigate()
  const property = getCurrentProperty()
  // connecting an app creates a service account: admins, like the server
  // (a Hotel Admin for their own properties); trusting publishers is IT's
  const { roles } = useAuth()
  const isIT = ["System Manager", "Administrator"].some((r) => roles.includes(r))
  const isAdmin = isIT || roles.includes("Hotel Admin")

  const load = useCallback(() => {
    call<Category[]>("kamra.marketplace.registry", { property })
      .then(setCats)
      .catch((e) => setError(serverError(e)))
  }, [property])
  useEffect(load, [load])
  useEffect(() => {
    call<{ sending: boolean }>("kamra.marketplace.request_sending")
      .then((r) => setSending(r.sending))
      .catch(() => undefined)
  }, [])

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return cats
    const hit = (s?: string | null) => !!s && (s.toLowerCase().includes(q) || translate(s).toLowerCase().includes(q))
    return cats
      .map((cat) => ({
        ...cat,
        cards: hit(cat.category)
          ? cat.cards
          : cat.cards.filter((c) => hit(c.name) || hit(c.blurb) || hit(c.by)),
      }))
      .filter((cat) => cat.cards.length)
  }, [cats, query])

  function sent(reply: RequestReply) {
    setAsking(null)
    if (reply.github_url) {
      window.open(reply.github_url, "_blank", "noopener")
      setNotice(t("Saved here and opened a GitHub issue to send it."))
    } else {
      setNotice(t("Thanks - your request is on its way to the Kamra team."))
    }
    load()
  }

  function vote(c: Card) {
    call<RequestReply>("kamra.marketplace.request_integration", {
      property, title: c.request?.title || c.name, vote: 1,
    })
      .then(sent)
      .catch((e) => setError(serverError(e)))
  }

  async function toggleSending() {
    try {
      const r = await call<{ sending: boolean }>("kamra.marketplace.set_request_sending", {
        enabled: sending ? 0 : 1,
      })
      setSending(r.sending)
    } catch (e) {
      setError(serverError(e))
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center gap-2">
        <Store className="size-5 text-brand-600" aria-hidden />
        <h1 className="text-xl font-semibold tracking-tight">{t("Marketplace")}</h1>
        <p className="w-full text-sm text-zinc-500 sm:ms-2 sm:w-auto">
          {t("Your Kamra apps, plus the AI, channels, payments, accounting and country packs you can plug in.")}
        </p>
      </header>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {translate(error)}
        </div>
      )}

      {isAdmin && <ConnectApp canTrust={isIT} address={address} />}

      <div className="flex flex-wrap items-center gap-3">
        <label className="relative min-w-64 flex-1">
          <Search className="absolute left-3 top-2.5 size-4 text-zinc-400" aria-hidden />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("Search apps and integrations")}
            aria-label={t("Search apps and integrations")}
            className={inputCls + " pl-9"}
          />
        </label>
        <span className="flex items-center gap-2 text-xs text-zinc-500">
          <Switch on={sending} onToggle={() => void toggleSending()} label="Send integration requests to the Kamra team" />
          {t("Send integration requests to the Kamra team")}
        </span>
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
          {notice}
        </div>
      )}

      {query.trim() && !shown.length && (
        <div className="rounded-2xl border border-dashed border-zinc-300 bg-white p-6 text-center text-sm text-zinc-500">
          <p>{t("Nothing in the Marketplace matches \"{q}\".", { q: query.trim() })}</p>
          <Button className="mt-3" onClick={() => setAsking(query.trim())}>
            {t("Request this integration")}
          </Button>
        </div>
      )}

      {asking !== null && (
        <RequestSheet title={asking} sending={sending} onClose={() => setAsking(null)} onSent={sent} />
      )}

      {shown.map((cat) => (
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
                    <span className="flex min-w-0 items-center gap-2 font-semibold text-zinc-800">
                      {c.kind === "app" && (
                        <span className="flex size-7 shrink-0 items-center justify-center rounded-md border border-zinc-200 text-zinc-600">
                          <ConnectedAppIcon src={c.icon} />
                        </span>
                      )}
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
                  {c.kind === "app" && (
                    <p className="mt-1 text-xs text-zinc-500">
                      {c.by ? t("By {by}", { by: c.by }) : t("By partner")}
                      {!c.verified && <> · {t("Unverified")}</>}
                    </p>
                  )}
                  <p className="mt-1 flex-1 text-sm text-zinc-500">{c.blurb && translate(c.blurb)}</p>

                  {c.request && (
                    <p className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                      {c.request.status && (
                        <span className="rounded-full bg-violet-50 px-2 py-0.5 font-medium text-violet-700">
                          {t(REQUEST_LABEL[c.request.status] ?? c.request.status)}
                        </span>
                      )}
                      {c.request.votes > 0 && (
                        <span className="text-zinc-500">
                          {tn(c.request.votes, "{n} hotel asked", "{n} hotels asked")}
                        </span>
                      )}
                    </p>
                  )}

                  {c.status === "connected" && c.detail && (
                    <p className="mt-2 text-xs text-emerald-700">{c.detail}</p>
                  )}

                  {/* actions */}
                  {requestable(c) && (
                    c.request?.mine ? (
                      <p className="mt-3 text-sm text-violet-700">{t("You asked for this.")}</p>
                    ) : c.request ? (
                      <Button variant="outline" className="mt-3" onClick={() => vote(c)}>
                        {t("Me too")}
                      </Button>
                    ) : (
                      <Button variant="outline" className="mt-3" onClick={() => setAsking(c.name)}>
                        {t("Request this integration")}
                      </Button>
                    )
                  )}
                  {c.kind === "app" && isAdmin && c.status === "available" && c.url && (
                    <Button
                      variant="outline"
                      className="mt-3"
                      onClick={() => {
                        setAddress({ url: c.url!, n: Date.now() })
                        window.scrollTo({ top: 0, behavior: "smooth" })
                      }}
                    >
                      {t("Connect")}
                    </Button>
                  )}
                  {c.kind === "module" && c.status === "locked" && c.url && isAdmin && (
                    <div className="mt-3"><UnlockButton url={c.url} /></div>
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
