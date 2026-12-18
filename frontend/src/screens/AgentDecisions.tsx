import { useCallback, useEffect, useState } from "react"
import { Check, Loader2, RefreshCw, Undo2, X } from "lucide-react"
import { call } from "../lib/api"
import { useAuth } from "../lib/auth"
import { useT, uiDateLocale } from "../lib/i18n"
import { moneyLocale } from "../lib/money"
import { useRealtime } from "../lib/realtime"
import { serverError } from "../lib/resource"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card"

/*  The built-in engines (kamra.engines, #555): how far each may act at this
    property, and what they recommend. Approving runs the action under your
    own rights, through the same checks a change by hand gets. */

type Mode = "off" | "manual" | "suggest" | "autopilot"
type Risk = "ops" | "money" | "guest"

interface EngineSetting {
  id: string
  label: string
  risk: Risk
  description: string
  reversible: boolean
  mode: Mode
  threshold: number
  acts_from: number
}

interface EngineSettings {
  engines: EngineSetting[]
  money_floor: number
  can_configure: boolean
}

interface Decision {
  name: string
  creation: string
  engine: string
  engine_label: string
  subject: string
  status: string
  mode: Mode
  risk: Risk
  confidence: number
  reason: string
  source_rows: { doctype: string; name: string }[] | null
  outcome: { error?: string } | null
  decided_by: string | null
  reversible: boolean
}

const MODES: Mode[] = ["off", "manual", "suggest", "autopilot"]
const STATUSES = ["Pending", "All", "Executed", "Approved", "Rejected", "Reverted", "Failed", "Superseded"]

const statusTone: Record<string, "zinc" | "sky" | "amber" | "rose" | "green"> = {
  Pending: "amber",
  Executed: "green",
  Approved: "green",
  Rejected: "rose",
  Failed: "rose",
  Reverted: "sky",
  Superseded: "zinc",
}

const riskTone: Record<Risk, "zinc" | "amber" | "indigo"> = { ops: "zinc", money: "amber", guest: "indigo" }

const fmtWhen = (d: string) =>
  new Date(d.replace(" ", "T")).toLocaleString(uiDateLocale(moneyLocale()), {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  })

const pct = (n: number) => `${Math.round(n * 100)}%`

function ErrorBox({ text }: { text: string }) {
  const { t } = useT()
  return <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{t(text)}</div>
}

function EngineCard({ property, onChange }: { property: string; onChange: () => void }) {
  const { t } = useT()
  const [data, setData] = useState<EngineSettings | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState<string | null>(null)

  const load = useCallback(() => {
    call<EngineSettings>("kamra.agents_api.engine_settings", { property })
      .then((r) => {
        setData(r)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [property])
  useEffect(load, [load])

  const save = (engine: EngineSetting, mode: Mode, threshold: number) => {
    setSaving(engine.id)
    call("kamra.agents_api.set_engine_mode", { property, engine: engine.id, mode, threshold })
      .then(() => {
        load()
        onChange()
      })
      .catch((e) => setError(serverError(e)))
      .finally(() => setSaving(null))
  }

  const hint = (e: EngineSetting) => {
    if (e.mode === "off") return t("Does not run.")
    if (e.mode === "manual" || e.risk === "guest") return t("Recommends only. A person approves or rejects each one.")
    if (e.mode === "suggest") return t("Acts on its own from {n} confidence, and recommends the rest.", { n: pct(e.acts_from) })
    return t("Acts on its own and logs every action.")
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("Engines")}</CardTitle>
        <p className="text-sm text-zinc-500">
          {t("Built-in and rule-based. A price change never acts below {n} confidence, and a message to a guest always waits for a person.", {
            n: pct(data?.money_floor ?? 0.9),
          })}
        </p>
      </CardHeader>
      <CardContent className="space-y-3">
        {error && <ErrorBox text={error} />}
        {!data ? (
          <Loader2 className="size-4 animate-spin text-zinc-400" aria-hidden />
        ) : (
          data.engines.map((e) => (
            <div key={e.id} className="flex flex-wrap items-start gap-3 rounded-lg border border-zinc-200 p-3">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="font-medium">{t(e.label)}</span>
                  <Badge tone={riskTone[e.risk]}>
                    {e.risk === "money" ? t("Money") : e.risk === "guest" ? t("Guest-facing") : t("Operations")}
                  </Badge>
                  {e.reversible && <Badge tone="sky">{t("Can be undone")}</Badge>}
                </div>
                <p className="mt-0.5 text-sm text-zinc-500">{t(e.description)}</p>
                <p className="mt-1 text-xs text-zinc-400">{hint(e)}</p>
              </div>
              <div className="flex items-center gap-2">
                <select
                  value={e.mode}
                  disabled={!data.can_configure || saving === e.id}
                  onChange={(ev) => save(e, ev.target.value as Mode, e.threshold)}
                  className="rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-sm"
                  aria-label={t("Mode for {engine}", { engine: t(e.label) })}
                >
                  {MODES.map((m) => (
                    <option key={m} value={m}>
                      {m === "off" ? t("Off") : m === "manual" ? t("Manual") : m === "suggest" ? t("Suggest") : t("Autopilot")}
                    </option>
                  ))}
                </select>
                <label className="flex items-center gap-1 text-xs text-zinc-500">
                  {t("Threshold")}
                  <input
                    type="number"
                    min={0}
                    max={1}
                    step={0.05}
                    defaultValue={e.threshold}
                    disabled={!data.can_configure || saving === e.id}
                    onBlur={(ev) => {
                      const v = Number(ev.target.value)
                      if (v !== e.threshold && v >= 0 && v <= 1) save(e, e.mode, v)
                    }}
                    className="w-16 rounded-lg border border-zinc-300 px-2 py-1 text-sm"
                  />
                </label>
              </div>
            </div>
          ))
        )}
      </CardContent>
    </Card>
  )
}

export default function AgentDecisions({ property }: { property: string }) {
  const { t } = useT()
  const { allowed } = useAuth()
  const canDecide = allowed("Agent Decision", "decide", ["Hotel Admin", "Revenue Manager", "Front Desk"])
  // a price is approved or undone only by someone who may set rates
  const canSetRates = allowed("Rate Plan", "set_rates", ["Hotel Admin", "Revenue Manager"])
  const [status, setStatus] = useState("Pending")
  const [rows, setRows] = useState<Decision[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const load = useCallback(
    (silent = false) => {
      if (!silent) setRows(null)
      call<Decision[]>("kamra.agents_api.decisions", { property, status, limit: 100 })
        .then((r) => {
          setRows(r)
          setError(null)
        })
        .catch((e) => setError(serverError(e)))
    },
    [property, status],
  )
  useEffect(() => load(), [load])
  useRealtime(useCallback(() => load(true), [load]))

  const act = (key: string, method: string, params: Record<string, unknown>) => {
    setBusy(key)
    call(method, params)
      .then(() => load(true))
      .catch((e) => setError(serverError(e)))
      .finally(() => setBusy(null))
  }

  return (
    <div className="space-y-4">
      <EngineCard property={property} onChange={() => load(true)} />
      <div className="flex flex-wrap items-center gap-2">
        <select
          value={status}
          onChange={(e) => setStatus(e.target.value)}
          className="rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-sm"
          aria-label={t("Filter by status")}
        >
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s === "Pending" ? t("Waiting for you") : t(s)}
            </option>
          ))}
        </select>
        {canDecide && (
          <Button
            variant="outline"
            disabled={busy === "run"}
            onClick={() => act("run", "kamra.agents_api.run_engines", { property })}
          >
            <RefreshCw className={"me-1.5 inline size-4" + (busy === "run" ? " animate-spin" : "")} aria-hidden />
            {t("Check now")}
          </Button>
        )}
      </div>
      {error && <ErrorBox text={error} />}
      {!rows ? (
        <p className="py-10 text-center text-sm text-zinc-400">
          <Loader2 className="me-2 inline size-4 animate-spin" aria-hidden />
          {t("Loading…")}
        </p>
      ) : rows.length === 0 ? (
        <p className="py-8 text-center text-sm text-zinc-400">{t("Nothing to review.")}</p>
      ) : (
        <ul className="space-y-2">
          {rows.map((d) => (
            <li key={d.name} className="rounded-xl border border-zinc-200 bg-white p-3">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-medium">{t(d.engine_label)}</span>
                <Badge tone={statusTone[d.status] ?? "zinc"}>{t(d.status)}</Badge>
                <span className="text-xs text-zinc-500">
                  {t("Confidence {n}", { n: pct(d.confidence) })} · {fmtWhen(d.creation)}
                </span>
                {d.decided_by && <span className="text-xs text-zinc-400">{d.decided_by.split("@")[0]}</span>}
              </div>
              <p className="mt-1 text-sm">{d.reason}</p>
              {d.outcome?.error && <p className="mt-1 text-sm text-rose-700">{d.outcome.error}</p>}
              {d.source_rows && (
                <p className="mt-1 text-xs text-zinc-400">
                  {t("Based on")}: {d.source_rows.map((r) => `${t(r.doctype)} ${r.name}`).join(", ")}
                </p>
              )}
              {canDecide && (d.status === "Pending" || d.reversible) && (
                <div className="mt-2 flex gap-2">
                  {d.status === "Pending" && (
                    <>
                      {(d.risk !== "money" || canSetRates) && (
                        <Button
                          disabled={busy === d.name}
                          onClick={() => act(d.name, "kamra.agents_api.decide", { decision: d.name, approve: 1 })}
                        >
                          <Check className="me-1.5 inline size-4" aria-hidden />
                          {d.risk === "guest" ? t("Approve and send") : t("Approve")}
                        </Button>
                      )}
                      <Button
                        variant="outline"
                        disabled={busy === d.name}
                        onClick={() => act(d.name, "kamra.agents_api.decide", { decision: d.name, approve: 0 })}
                      >
                        <X className="me-1.5 inline size-4" aria-hidden />
                        {t("Reject")}
                      </Button>
                    </>
                  )}
                  {d.reversible && (d.risk !== "money" || canSetRates) && (
                    <Button
                      variant="outline"
                      disabled={busy === d.name}
                      onClick={() => act(d.name, "kamra.agents_api.reverse_decision", { decision: d.name })}
                    >
                      <Undo2 className="me-1.5 inline size-4" aria-hidden />
                      {t("Undo")}
                    </Button>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
