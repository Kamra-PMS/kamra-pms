import { Fragment, useCallback, useEffect, useRef, useState } from "react"
import {
  Bot,
  ClipboardCheck,
  Copy,
  ExternalLink,
  Loader2,
  MessageSquare,
  Plug,
  Sparkles,
} from "lucide-react"
import { call, getCurrentProperty } from "../lib/api"
import { useRealtime } from "../lib/realtime"
import Assistant from "./Assistant"
import AgentDecisions from "./AgentDecisions"
import { ActivityFilters, type ActivityQuery } from "../components/ActivityFilters"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "../components/ui/card"
import { serverError } from "../lib/resource"
import { moneyLocale } from "../lib/money"
import { useAuth } from "../lib/auth"
import { useT, t as translate, useUILanguage, uiDateLocale } from "../lib/i18n"


interface SignInRow {
  name: string
  creation: string
  user: string
  full_name: string
  operation: "Login" | "Logout"
  status: string
}

/** Roles that may see staff sign-ins (Frappe's Login / Logout records). */
const SIGN_IN_ROLES = ["Hotel Admin", "Finance", "System Manager", "Administrator"]

/** Staff sign-ins: who signed in or out, when, and whether it worked. */
const filtered = (query: ActivityQuery) => !!(query.q || query.who || query.from || query.to)

function SignInsTable({ property, query, page, setPage }: {
  property: string
  query: ActivityQuery
  page: number
  setPage: React.Dispatch<React.SetStateAction<number>>
}) {
  const { t } = useT()
  const [rows, setRows] = useState<SignInRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const PAGE = 50
  useEffect(() => {
    let current = true
    setRows(null)
    call<SignInRow[]>("kamra.agents_api.staff_sign_ins", {
      property, limit: PAGE, start: page * PAGE, user: query.who || null,
      q: query.q || null, from_date: query.from || null, to_date: query.to || null,
    })
      .then((r) => {
        if (!current) return
        setRows(r)
        setError(null)
      })
      .catch((e) => { if (current) setError(serverError(e)) })
    return () => { current = false }
  }, [property, page, query])
  if (error)
    return (
      <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{translate(error)}</div>
    )
  if (!rows) return <LoadingRow />
  return (
    <div className="space-y-3">
      {rows.length === 0 ? (
        <p className="py-8 text-center text-sm text-zinc-400">{filtered(query) ? t("Nothing matches these filters.") : t("No sign-ins recorded yet.")}</p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-zinc-200 bg-white">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-zinc-200 text-start text-xs font-medium uppercase tracking-wider text-zinc-500">
                <th className="px-3 py-2 text-start">{t("When")}</th>
                <th className="px-3 py-2 text-start">{t("Who")}</th>
                <th className="px-3 py-2 text-start">{t("What")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {rows.map((r) => (
                <tr key={r.name}>
                  <td className="whitespace-nowrap px-3 py-2 text-xs text-zinc-500">{fmtWhen(r.creation)}</td>
                  <td className="whitespace-nowrap px-3 py-2">
                    <span className="font-medium">{r.full_name}</span>
                    <span className="ms-1 text-xs text-zinc-400">{r.user}</span>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">
                    <Badge tone={r.status === "Success" ? (r.operation === "Login" ? "green" : "zinc") : "rose"}>
                      {r.status !== "Success"
                        ? t("Sign-in failed")
                        : r.operation === "Login"
                          ? t("Signed in")
                          : t("Signed out")}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex items-center justify-between text-sm text-zinc-500">
        <span>{t("Page {n}", { n: page + 1 })}</span>
        <div className="flex gap-2">
          <Button variant="outline" disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
            {t("Prev")}
          </Button>
          <Button variant="outline" disabled={rows.length < PAGE} onClick={() => setPage((p) => p + 1)}>
            {t("Next")}
          </Button>
        </div>
      </div>
    </div>
  )
}



const statusTone: Record<string, "zinc" | "sky" | "amber" | "rose" | "green"> = {
  Executed: "green",
  Suggested: "sky",
  Pending: "amber",
  Approved: "green",
  Rejected: "rose",
  Expired: "zinc",
}

export default function Agents() {
  useUILanguage()
  const property = getCurrentProperty()
  const [panel, setPanel] = useState<"none" | "connect" | "decisions">("none")
  const { allowed } = useAuth()
  const canSeeDecisions = allowed("Agent Decision", "view_decisions", [
    "Hotel Admin", "Revenue Manager", "Front Desk", "Finance",
  ])

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Sparkles className="size-5 text-brand-600" aria-hidden />
            <h1 className="text-xl font-semibold tracking-tight">{translate("Kamra Agent")}</h1>
          </div>
          <p className="mt-0.5 text-sm text-zinc-500">{translate("Chat here, or connect your AI provider. Either way it acts as you, within your role.")}</p>
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {panel !== "none" && (
            <button
              onClick={() => setPanel("none")}
              className="flex items-center gap-1.5 rounded-full bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700"
            >
              <MessageSquare className="size-4" aria-hidden />{translate("Back to chat")}</button>
          )}
          {canSeeDecisions && (
            <button
              onClick={() => setPanel((p) => (p === "decisions" ? "none" : "decisions"))}
              title={translate("What Kamra's built-in engines recommend, and how far each may act")}
              className={
                "flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm " +
                (panel === "decisions"
                  ? "border-brand-400 bg-brand-50 text-brand-700"
                  : "border-zinc-200 text-zinc-500 hover:bg-zinc-50 hover:text-zinc-700")
              }
            >
              <ClipboardCheck className="size-4" aria-hidden />{translate("Recommendations")}</button>
          )}
          <button
            onClick={() =>
              setPanel((p) => (p === "connect" ? "none" : "connect"))
            }
            title={translate("Connect your AI provider to this hotel over MCP - scoped to your role")}
            className={
              "flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm " +
              (panel === "connect"
                ? "border-brand-400 bg-brand-50 text-brand-700"
                : "border-zinc-200 text-zinc-500 hover:bg-zinc-50 hover:text-zinc-700")
            }
          >
            <Plug className="size-4" aria-hidden />{translate("AI Provider")}</button>
        </div>
      </header>

      {panel === "connect" && <ConnectTab property={property} />}
      {panel === "decisions" && <AgentDecisions property={property} />}
      {panel === "none" && <Assistant />}
    </div>
  )
}

function LoadingRow() {
  useUILanguage()
  return (
    <p className="py-10 text-center text-sm text-zinc-400">
      <Loader2 className="mr-2 inline size-4 animate-spin" aria-hidden />{translate("Loading…")}</p>
  )
}

interface ActivityRow {
  name: string
  creation: string
  actor: string | null
  agent_name: string | null
  action_type: string
  action_channel: string
  approval_status: string
  approver: string | null
  reference_doctype: string | null
  reference_name: string | null
  rationale: string
  minutes_saved: number
  booking: string | null
  booking_guest: string | null
  booking_room: string | null
}

interface ActivityPerson {
  actor: string | null
  agent_name: string | null
  full_name: string | null
}

interface ActivityDetail extends ActivityRow {
  executed_at: string | null
  property: string
  autonomy: string | null
  before_snapshot: unknown
  after_snapshot: unknown
}

const prettyAction = (t: string) =>
  t.replace(/^copilot_/, "").replace(/_/g, " ")


const fmtWhen = (d: string) =>
  new Date(d.replace(" ", "T")).toLocaleString(uiDateLocale(moneyLocale()), {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  })

export function ActivityTab({ property }: { property: string }) {
  const [rows, setRows] = useState<ActivityRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [kind, setKind] = useState("")
  const { allowed } = useAuth()
  const { t } = useT()
  const canSeeSignIns = allowed("Agent Action Log", "view_sign_ins", SIGN_IN_ROLES)
  const [query, setQuery] = useState<ActivityQuery>({ q: "", who: "", from: "", to: "" })
  const [people, setPeople] = useState<{ value: string; label: string; ai: boolean }[]>([])
  const [page, setPage] = useState(0)
  const [expanded, setExpanded] = useState<string | null>(null)
  const [detail, setDetail] = useState<ActivityDetail | null>(null)
  const PAGE = 50

  const toggleRow = (rowName: string) => {
    if (expanded === rowName) {
      setExpanded(null)
      return
    }
    setExpanded(rowName)
    setDetail(null)
    call<ActivityDetail>("kamra.agents_api.activity_detail", { name: rowName })
      .then(setDetail)
      .catch(() => setDetail(null))
  }

  const signIns = kind === "signins"
  // the names to choose from: whoever is in this log, or the staff who can sign in
  useEffect(() => {
    let current = true
    setPeople([])
    const named = (user: string, name: string | null) =>
      name && name !== user ? `${name} (${user.split("@")[0]})` : user.split("@")[0]
    const found = signIns
      ? call<{ user: string; full_name: string | null }[]>("kamra.agents_api.sign_in_people", { property })
          .then((r) => r.map((p) => ({ value: p.user, label: named(p.user, p.full_name), ai: false })))
      : call<ActivityPerson[]>("kamra.agents_api.activity_people", { property })
          .then((r) => r.map((p) => p.agent_name
            ? { value: `ai:${p.agent_name}`, label: p.agent_name, ai: true }
            : { value: `user:${p.actor}`, label: named(p.actor ?? "", p.full_name), ai: false }))
    found.then((r) => { if (current) setPeople(r) }).catch(() => undefined)
    return () => { current = false }
  }, [property, signIns])

  const onQuery = useCallback((next: Omit<ActivityQuery, "who">) => {
    setQuery((was) => was.q === next.q && was.from === next.from && was.to === next.to ? was : { ...was, ...next })
    setPage(0)
  }, [])
  const setWho = (who: string) => {
    setQuery((was) => ({ ...was, who }))
    setPage(0)
  }

  // only the newest request may fill the table: a slow answer to an earlier
  // word must not replace the one on screen
  const asked = useRef(0)
  const load = useCallback((silent = false) => {
    const mine = ++asked.current
    if (kind === "signins") return
    if (!silent) setLoading(true)
    call<ActivityRow[]>("kamra.agents_api.activity_feed", {
      property,
      actor_kind: kind || null,
      q: query.q || null,
      from_date: query.from || null,
      to_date: query.to || null,
      actor: query.who.startsWith("user:") ? query.who.slice(5) : null,
      agent_name: query.who.startsWith("ai:") ? query.who.slice(3) : null,
      limit: PAGE,
      start: page * PAGE,
    })
      .then((r) => {
        if (mine !== asked.current) return
        setRows(r)
        setError(null)
      })
      .catch((e) => { if (mine === asked.current) setError(serverError(e)) })
      .finally(() => { if (mine === asked.current) setLoading(false) })
  }, [property, kind, page, query])

  // live audit stream: refetch silently on any change (no loading flash)
  useRealtime(useCallback(() => load(true), [load]))

  useEffect(() => {
    load()
  }, [load])

  return (
    <div className="space-y-3">
      <ActivityFilters
        people={kind === "human" ? people.filter((p) => !p.ai) : kind === "agent" ? people.filter((p) => p.ai) : people}
        who={query.who}
        onWho={setWho}
        onQuery={onQuery}
        active={!!kind || !!query.who}
        onClear={() => {
          setKind("")
          setWho("")
        }}
      >
        <select
          value={kind}
          onChange={(e) => {
            setKind(e.target.value)
            setWho("")
          }}
          className="rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-sm"
          aria-label={translate("Filter by who acted")}
        >
          <option value="">{t("Everyone")}</option>
          <option value="human">{t("People only")}</option>
          <option value="agent">{t("AI only")}</option>
          {canSeeSignIns && <option value="signins">{t("Staff sign-ins")}</option>}
        </select>
      </ActivityFilters>
      <p className="text-xs text-zinc-400">
        {kind === "signins"
          ? t("Who signed in to and out of Kamra, newest first.")
          : t("Every action on the property, newest first - who did it and what changed.")}
      </p>
      {kind === "signins" ? (
        <SignInsTable property={property} query={query} page={page} setPage={setPage} />
      ) : (
      <>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {translate(error)}
        </div>
      )}
      {loading ? (
        <LoadingRow />
      ) : rows.length === 0 ? (
        <p className="py-8 text-center text-sm text-zinc-400">{filtered(query) ? t("Nothing matches these filters.") : translate("Nothing logged yet.")}</p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-zinc-200 bg-white">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-zinc-200 text-left text-xs font-medium uppercase tracking-wider text-zinc-500">
                <th className="px-3 py-2">{translate("When")}</th>
                <th className="px-3 py-2">{translate("Who")}</th>
                <th className="px-3 py-2">{translate("What")}</th>
                <th className="px-3 py-2">{translate("On")}</th>
                <th className="px-3 py-2">{translate("Status")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {rows.map((r) => (
                <Fragment key={r.name}>
                <tr
                  className="cursor-pointer hover:bg-zinc-50"
                  onClick={() => toggleRow(r.name)}
                >
                  <td className="px-3 py-2 text-xs text-zinc-500 sm:whitespace-nowrap">
                    {fmtWhen(r.creation)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">
                    {r.agent_name ? (
                      <span className="inline-flex items-center gap-1">
                        <Bot className="size-3.5 text-brand-600" aria-hidden />
                        <span className="font-medium">{r.agent_name}</span>
                      </span>
                    ) : (
                      <span className="font-medium">
                        {(r.actor ?? "system").split("@")[0]}
                      </span>
                    )}
                  </td>
                  <td className="min-w-[13rem] max-w-md px-3 py-2">
                    <span className="font-medium capitalize">
                      {prettyAction(r.action_type)}
                    </span>
                    {r.rationale && (
                      <span className="text-zinc-500"> - {r.rationale}</span>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-xs text-zinc-400">
                    {r.reference_name ?? "-"}
                    {(() => {
                      const about = [
                        r.booking !== r.reference_name && r.booking,
                        r.booking_guest,
                        r.reference_doctype !== "Room" && r.booking_room && t("Room {n}", { n: r.booking_room }),
                      ].filter(Boolean).join(" · ")
                      return about && <span className="block">{about}</span>
                    })()}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">
                    <Badge tone={statusTone[r.approval_status] ?? "zinc"}>
                      {r.approval_status}
                    </Badge>
                    {r.approver && (
                      <span className="ml-1 text-xs text-zinc-400">{translate("by ")}{r.approver.split("@")[0]}
                      </span>
                    )}
                  </td>
                </tr>
                {expanded === r.name && (
                  <tr className="bg-zinc-50/60">
                    <td colSpan={5} className="px-4 py-3">
                      {!detail ? (
                        <p className="text-xs text-zinc-400">{translate("Loading…")}</p>
                      ) : (
                        <div className="space-y-3 text-sm">
                          <dl className="grid grid-cols-2 gap-x-6 gap-y-1.5 sm:grid-cols-4">
                            {([
                              ["Logged", fmtWhen(detail.creation)],
                              ["Executed", detail.executed_at ? fmtWhen(detail.executed_at) : "-"],
                              ["Actor", detail.actor ?? "system"],
                              ["Agent", detail.agent_name ?? "-"],
                              ["Channel", detail.action_channel ?? "-"],
                              ["Autonomy", detail.autonomy ?? "-"],
                              [
                                "Reference",
                                detail.reference_name
                                  ? `${detail.reference_doctype} · ${detail.reference_name}`
                                  : "-",
                              ],
                              [
                                "Minutes saved",
                                detail.minutes_saved ? String(detail.minutes_saved) : "-",
                              ],
                            ] as [string, string][]).map(([k, v]) => (
                              <div key={k}>
                                <dt className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                                  {translate(k)}
                                </dt>
                                <dd className="text-zinc-700">{v}</dd>
                              </div>
                            ))}
                          </dl>
                          {detail.rationale && (
                            <p className="text-zinc-600">
                              <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">{translate("Why:")}{" "}
                              </span>
                              {detail.rationale}
                            </p>
                          )}
                          {(detail.before_snapshot || detail.after_snapshot) != null && (
                            <div className="grid gap-3 sm:grid-cols-2">
                              {(
                                [
                                  ["Before", detail.before_snapshot],
                                  ["After", detail.after_snapshot],
                                ] as [string, unknown][]
                              ).map(([label, snap]) =>
                                snap == null ? null : (
                                  <div key={label as string}>
                                    <p className="mb-1 text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                                      {translate(label)}
                                    </p>
                                    <pre className="max-h-56 overflow-auto rounded-lg border border-zinc-200 bg-white p-2.5 text-xs leading-relaxed text-zinc-700">
                                      {typeof snap === "string"
                                        ? snap
                                        : JSON.stringify(snap, null, 2)}
                                    </pre>
                                  </div>
                                ),
                              )}
                            </div>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex items-center justify-between text-sm text-zinc-500">
        <span>{translate("Page ")}{page + 1}</span>
        <div className="flex gap-2">
          <Button
            variant="outline"
            disabled={page === 0}
            onClick={() => setPage((p) => Math.max(0, p - 1))}
          >{translate("Prev")}</Button>
          <Button
            variant="outline"
            disabled={rows.length < PAGE}
            onClick={() => setPage((p) => p + 1)}
          >{translate("Next")}</Button>
        </div>
      </div>
      </>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Connect tab - one click into Claude's prefilled connector dialog + OAuth
// ---------------------------------------------------------------------------

interface ConnectInfo {
  disabled?: boolean
  mcp_url: string
  claude_install_url: string
  claude_code: string
  is_public_https: boolean
  property: string
  property_name: string
  user: string
  tool_count: number
  active_grants: number
  last_mcp: { creation: string; action_type: string } | null
}

export function ConnectTab({ property }: { property: string }) {
  useUILanguage()
  const [info, setInfo] = useState<ConnectInfo | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState<"url" | "code" | null>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      setInfo(
        await call<ConnectInfo>("kamra.mcp_oauth.connect_info", { property }),
      )
    } catch (e) {
      setError(serverError(e))
    }
  }, [property])

  useEffect(() => {
    void load()
  }, [load])

  function markCopied(which: "url" | "code", text: string) {
    navigator.clipboard.writeText(text)
    setCopied(which)
    setTimeout(() => setCopied(null), 1500)
  }

  if (info?.disabled) {
    return (
      <div className="max-w-2xl space-y-4">
        <Card>
          <CardHeader>
            <CardTitle>{translate("AI Provider")}</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-zinc-600">{translate("AI provider connections are turned off on this site. On your own Kamra, every staff member can connect an AI provider and act within their role.")}</p>
          </CardContent>
        </Card>
      </div>
    )
  }

  return (
    <div className="max-w-2xl space-y-4">
      <Card>
        <CardHeader>
          <div>
            <CardTitle>{translate("AI Provider")}</CardTitle>
            <p className="mt-0.5 text-xs text-zinc-500">{translate("Your AI provider acts as you at ")}{info?.property_name || translate("this hotel")}{translate(": your role decides what it can see and do. A front-desk connection books and checks in; it cannot touch rates or finance. Every action lands in Activity under your name.")}</p>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          {info && !info.is_public_https && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">{translate("Remote AI providers need a public HTTPS URL to reach this hotel. For a local site, use a local MCP client or the stdio sidecar.")}</p>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <Button
              disabled={!info?.claude_install_url}
              onClick={() => {
                if (!info) return
                window.open(info.claude_install_url, "_blank", "noopener")
              }}
            >
              <ExternalLink className="size-4" aria-hidden />{translate("Open Claude")}</Button>
            {info && info.active_grants > 0 && (
              <Button
                variant="outline"
                disabled={busy}
                onClick={async () => {
                  if (
                    !confirm(
                      translate("Disconnect your AI providers? They will have to sign in again."),
                    )
                  )
                    return
                  setBusy(true)
                  try {
                    await call("kamra.mcp_oauth.revoke_my_grants", {
                      property,
                    })
                    await load()
                  } catch (e) {
                    setError(serverError(e))
                  } finally {
                    setBusy(false)
                  }
                }}
              >{translate("Disconnect")}</Button>
            )}
          </div>
          {info?.last_mcp && (
            <p className="text-xs text-zinc-500">{translate("Last MCP action: ")}{prettyAction(info.last_mcp.action_type)} ·{" "}
              {fmtWhen(info.last_mcp.creation)}
            </p>
          )}
          {info && info.active_grants > 0 && !info.last_mcp && (
            <p className="text-xs text-green-700">{translate("An AI provider is authorised for this property. Enable its connector in your AI chat, then ask about the hotel.")}</p>
          )}
          <p className="text-sm text-zinc-600">{translate("Connect ChatGPT, Claude or another MCP-compatible AI provider using this hotel's MCP URL and OAuth. Sign in to Kamra, select the property and allow access. The Claude shortcut opens with the MCP URL filled in.")}</p>
          <p className="text-sm text-zinc-600">{translate("Enable the connector in your AI chat and say things like \"occupancy this week\" or \"book a Deluxe for Friday\".")}</p>
          {info && (
            <>
              <div>
                <div className="mb-1 text-xs font-medium text-zinc-500">{translate("MCP URL · ")}{info.tool_count}{translate(" governed tools")}</div>
                <div className="flex items-stretch gap-2">
                  <code className="flex-1 overflow-x-auto rounded-lg bg-zinc-100 px-3 py-2 font-mono text-xs text-zinc-800">
                    {info.mcp_url}
                  </code>
                  <Button
                    variant="outline"
                    onClick={() => markCopied("url", info.mcp_url)}
                  >
                    <Copy className="size-3.5" aria-hidden />
                    {copied === "url" ? translate("Copied") : translate("Copy")}
                  </Button>
                </div>
              </div>
              <div>
                <div className="mb-1 text-xs font-medium text-zinc-500">
                  Claude Code
                </div>
                <div className="flex items-stretch gap-2">
                  <pre className="flex-1 overflow-x-auto rounded-lg bg-zinc-100 p-3 text-xs leading-relaxed text-zinc-700">
                    {info.claude_code}
                  </pre>
                  <Button
                    variant="outline"
                    onClick={() => markCopied("code", info.claude_code)}
                  >
                    <Copy className="size-3.5" aria-hidden />
                    {copied === "code" ? translate("Copied") : translate("Copy")}
                  </Button>
                </div>
              </div>
            </>
          )}
          {error && (
            <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-600">
              {translate(error)}
            </p>
          )}
        </CardContent>
      </Card>
      <p className="text-xs text-zinc-400">{translate("Need a platform-wide or service key (HeyKoala, unattended jobs)? That is issued by your system admin under Developers. Staff should use AI Provider to connect with OAuth.")}</p>
    </div>
  )
}
