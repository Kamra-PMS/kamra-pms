import { useCallback, useEffect, useMemo, useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import { ShieldAlert } from "lucide-react"

import { call } from "../lib/api"
import { serverError } from "../lib/resource"
import { useAuth } from "../lib/auth"
import { useT, t as translate } from "../lib/i18n"
import { Button } from "../components/ui/button"

interface Cap {
  capability: string
  label: string
  scope: string
}
interface PropRow {
  name: string
  property_name: string
  currency: string
}
interface Context {
  connector_enabled: boolean
  code: string
  mode: string
  currency: string
  stay_property: string
  requested_capabilities: Cap[]
  properties: PropRow[]
  default_properties: string[]
}
interface StayConnectionRow {
  name: string
  status: string
  pms_property: string
  stay_property_label?: string
  capability_labels: string[]
  properties: string[]
  connected_on?: string
}

const toggle = (list: string[], value: string) =>
  list.includes(value) ? list.filter((v) => v !== value) : [...list, value]

export default function StayRequests() {
  const { t } = useT()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const { roles } = useAuth()
  const isIT = ["System Manager", "Administrator"].some((r) => roles.includes(r))

  const code = params.get("code") || ""
  const secret = params.get("secret") || ""
  const caps = params.get("caps") || ""
  const currency = params.get("currency") || ""
  const mode = params.get("mode") || ""
  const stayProperty = params.get("stay_property") || ""

  const [ctx, setCtx] = useState<Context | null>(null)
  const [connections, setConnections] = useState<StayConnectionRow[]>([])
  const [selectedProps, setSelectedProps] = useState<string[]>([])
  const [selectedCaps, setSelectedCaps] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)

  const hasRequest = Boolean(code && secret)

  const load = useCallback(() => {
    if (!isIT) return
    setError(null)
    const jobs: Promise<unknown>[] = [
      call<StayConnectionRow[]>("kamra.stay_pairing.list_connections").then(setConnections),
    ]
    if (hasRequest) {
      jobs.push(
        call<Context>("kamra.stay_pairing.request_context", {
          code,
          caps,
          currency,
          mode,
          stay_property: stayProperty,
        }).then((c) => {
          setCtx(c)
          setSelectedProps(c.default_properties?.length ? c.default_properties : [])
          setSelectedCaps(c.requested_capabilities.map((x) => x.capability))
        }),
      )
    }
    Promise.all(jobs).catch((e) => setError(serverError(e)))
  }, [isIT, hasRequest, code, caps, currency, mode, stayProperty])

  useEffect(load, [load])

  const currencyOk = useMemo(() => {
    if (!ctx?.currency || !selectedProps.length) return true
    return selectedProps.every((name) => {
      const row = ctx.properties.find((p) => p.name === name)
      return !row?.currency || row.currency.toUpperCase() === ctx.currency.toUpperCase()
    })
  }, [ctx, selectedProps])

  async function run<T>(fn: () => Promise<T>) {
    setBusy(true)
    setError(null)
    try {
      return await fn()
    } catch (e) {
      setError(serverError(e))
      return undefined
    } finally {
      setBusy(false)
    }
  }

  async function approve() {
    if (!ctx || !currencyOk) return
    const out = await run(() =>
      call<{ ok: boolean; pms_property: string }>("kamra.stay_pairing.approve", {
        pair_code: code,
        completion_secret: secret,
        properties: selectedProps,
        capabilities: selectedCaps,
        currency: ctx.currency,
        stay_property: stayProperty,
        mode: ctx.mode,
      }),
    )
    if (!out) return
    setDone(t("Connected to Stay for {property}", { property: out.pms_property }))
    load()
  }

  async function reject() {
    const out = await run(() =>
      call("kamra.stay_pairing.reject", {
        pair_code: code,
        completion_secret: secret,
        reason: "คำขอถูกปฏิเสธที่ PMS",
      }),
    )
    if (!out) return
    setDone(t("Stay request rejected"))
    navigate("/marketplace")
  }

  async function revoke(row: StayConnectionRow) {
    const confirm = window.prompt(t("Type {name} to revoke", { name: row.pms_property }))
    if (!confirm) return
    const out = await run(() =>
      call("kamra.stay_pairing.revoke", { name: row.name, confirm_name: confirm }),
    )
    if (!out) return
    load()
  }

  if (!isIT) {
    return (
      <div className="mx-auto max-w-xl space-y-3 rounded-2xl border border-amber-200 bg-amber-50 p-6">
        <div className="flex items-center gap-2 text-amber-800">
          <ShieldAlert className="size-5" aria-hidden />
          <h1 className="text-lg font-semibold">{t("ต้องเป็น System Manager")}</h1>
        </div>
        <p className="text-sm text-amber-900">
          {t("Only System Manager can approve Travigo Stay connection requests.")}
        </p>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <header className="space-y-1">
        <p className="text-xs font-semibold uppercase tracking-wider text-zinc-500">
          {t("Connected apps")}
        </p>
        <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">
          {t("คำขอจาก Travigo Stay")}
        </h1>
        <p className="text-sm text-zinc-500">
          {t("Approve a scoped Stay connection. PMS stays the source of rooms and rates.")}
        </p>
      </header>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {translate(error)}
        </div>
      )}
      {done && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
          {done}
        </div>
      )}

      {hasRequest && ctx && (
        <section className="space-y-4 rounded-2xl border border-zinc-200 bg-white p-5">
          {!ctx.connector_enabled && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
              {t("ให้ System Manager เปิด Stay Connector ใน PMS ก่อน")}
            </div>
          )}
          <div>
            <div className="text-xs text-zinc-500">{t("From")}</div>
            <div className="font-medium text-zinc-900">
              Travigo Stay · {ctx.stay_property || t("Stay property")}
            </div>
            <div className="text-xs text-zinc-500">
              {ctx.mode === "full_sync" ? t("ซิงก์ครบวงจร (Full Sync)") : t("อ่านข้อมูลอย่างเดียว")}
              {ctx.currency ? ` · ${ctx.currency}` : ""}
              {code ? ` · ${code}` : ""}
            </div>
          </div>

          <fieldset className="space-y-2">
            <legend className="text-xs font-medium text-zinc-600">{t("Requested access")}</legend>
            {ctx.requested_capabilities.map((c) => (
              <label key={c.capability} className="flex items-start gap-2 text-sm text-zinc-800">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={selectedCaps.includes(c.capability)}
                  onChange={() => setSelectedCaps((x) => toggle(x, c.capability))}
                />
                <span>{c.label}</span>
              </label>
            ))}
          </fieldset>

          <fieldset className="space-y-2">
            <legend className="text-xs font-medium text-zinc-600">{t("Properties")}</legend>
            {ctx.properties.map((p) => (
              <label key={p.name} className="flex items-center gap-2 text-sm text-zinc-800">
                <input
                  type="checkbox"
                  checked={selectedProps.includes(p.name)}
                  onChange={() => setSelectedProps((x) => toggle(x, p.name))}
                />
                <span>
                  {p.property_name}
                  <span className="ml-2 text-xs text-zinc-400">{p.currency}</span>
                </span>
              </label>
            ))}
          </fieldset>

          {!currencyOk && (
            <p className="text-sm text-rose-700">{t("สกุลเงินไม่ตรงกับ Stay")}</p>
          )}

          <div className="flex flex-wrap gap-2">
            <Button
              disabled={
                busy ||
                !ctx.connector_enabled ||
                !selectedProps.length ||
                !selectedCaps.length ||
                !currencyOk
              }
              onClick={approve}
            >
              {t("อนุมัติและเชื่อมต่อ")}
            </Button>
            <Button variant="outline" disabled={busy} onClick={reject}>
              {t("ปฏิเสธ")}
            </Button>
          </div>
        </section>
      )}

      {!hasRequest && (
        <p className="rounded-2xl border border-dashed border-zinc-300 bg-zinc-50 px-4 py-6 text-sm text-zinc-600">
          {t("Open a Stay pairing link, or manage active Stay connections below.")}
        </p>
      )}

      <section className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-500">
          {t("Active Stay connections")}
        </h2>
        <div className="divide-y divide-zinc-200 overflow-hidden rounded-2xl border border-zinc-200 bg-white">
          {connections.filter((c) => c.status === "Active").map((c) => (
            <div key={c.name} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div>
                <div className="font-medium text-zinc-900">{c.pms_property}</div>
                <div className="text-xs text-zinc-500">
                  {(c.capability_labels || []).join(" · ") || t("Connected")}
                </div>
              </div>
              <Button variant="outline" disabled={busy} onClick={() => revoke(c)}>
                {t("ยกเลิกการเชื่อมต่อ")}
              </Button>
            </div>
          ))}
          {!connections.some((c) => c.status === "Active") && (
            <div className="px-4 py-6 text-sm text-zinc-500">{t("No active Stay connections.")}</div>
          )}
        </div>
      </section>
    </div>
  )
}
