/*  Call rates: the table that prices an answered call, and a box to try a
    number before a guest dials it. The most specific rate wins (longest
    prefix, then a named zone, then a named line, then the higher priority).
    Backend: kamra.phones rates, save_rate, delete_rate, test_number. */

import { useCallback, useEffect, useState } from "react"
import { Plus } from "lucide-react"

import { Badge } from "../../components/ui/badge"
import { Button } from "../../components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card"
import { DataTable, type Column } from "../../components/ui/data-table"
import { Sheet } from "../../components/ui/sheet"
import { Switch } from "../../components/ui/switch"
import { useT } from "../../lib/i18n"
import { fmtAmount, fmtMoney, useLocale } from "../../lib/money"
import { serverError } from "../../lib/resource"
import {
  ErrorNote, Field, Notice, PageHeader, SwitchRow, inputCls, mmss, phones, say, usePhoneLabels,
} from "./shared"

interface Rate {
  name: string
  label: string
  enabled: number
  priority: number
  prefix: string | null
  zone: string | null
  line: string | null
  min_length: number
  max_length: number
  connection_fee: number
  initial_seconds: number
  initial_cost: number
  step_seconds: number
  step_price: number
  minimum_charge: number
}

interface Rates {
  rates: Rate[]
  zones: string[]
}

interface Tested {
  digits: string
  zone: string
  country: string | null
  rate: string | null
  rate_label: string | null
  amount: number
}

// a new rate: on, priced by the minute
const NEW_RATE: Rate = {
  name: "", label: "", enabled: 1, priority: 0, prefix: "", zone: "", line: "", min_length: 0, max_length: 0,
  connection_fee: 0, initial_seconds: 0, initial_cost: 0, step_seconds: 60, step_price: 0, minimum_charge: 0,
}

export default function CallRates() {
  const { t } = useT()
  const L = usePhoneLabels()
  useLocale()
  const [data, setData] = useState<Rates | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [editing, setEditing] = useState<Rate | null>(null)

  const load = useCallback(() => {
    phones<Rates>("rates")
      .then((r) => {
        setData(r)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [])
  useEffect(load, [load])

  const columns: Column<Rate>[] = [
    { key: "label", label: t("Name"), align: "left", render: (r) => <span className="font-medium">{r.label}</span> },
    {
      key: "enabled", label: t("Status"), value: (r) => r.enabled,
      render: (r) => <Badge tone={r.enabled ? "green" : "zinc"}>{r.enabled ? t("On") : t("Off")}</Badge>,
    },
    { key: "priority", label: t("Priority"), align: "right" },
    { key: "prefix", label: t("Prefix"), align: "left", render: (r) => <span className="tabular-nums">{r.prefix || "-"}</span> },
    { key: "zone", label: t("Zone"), align: "left", value: (r) => say(L.zone, r.zone), render: (r) => say(L.zone, r.zone) || "-" },
    { key: "line", label: t("Line"), align: "left", render: (r) => r.line || "-" },
    {
      key: "length", label: t("Number length"), align: "left", hidden: true,
      value: (r) => (r.min_length || r.max_length ? `${r.min_length || 0}-${r.max_length || t("any")}` : null),
      render: (r) => (r.min_length || r.max_length ? `${r.min_length || 0}-${r.max_length || t("any")}` : "-"),
    },
    { key: "connection_fee", label: t("Connection fee"), align: "right", render: (r) => fmtAmount(r.connection_fee) },
    {
      key: "initial_cost", label: t("First period"), align: "right", value: (r) => r.initial_cost,
      render: (r) =>
        r.initial_seconds ? t("{price} for the first {seconds} s", { price: fmtAmount(r.initial_cost), seconds: r.initial_seconds }) : "-",
    },
    {
      key: "step_price", label: t("Then"), align: "right", value: (r) => r.step_price,
      render: (r) => t("{price} per {seconds} s", { price: fmtAmount(r.step_price), seconds: r.step_seconds }),
    },
    { key: "minimum_charge", label: t("Minimum"), align: "right", render: (r) => fmtAmount(r.minimum_charge) },
  ]

  return (
    <div className="space-y-4">
      <PageHeader
        title={t("Call rates")}
        description={t("What an answered call costs. When several rates fit a number, the most specific one wins.")}
      >
        <Button onClick={() => setEditing(NEW_RATE)}>
          <Plus className="size-4" aria-hidden />
          {t("Add rate")}
        </Button>
      </PageHeader>

      <ErrorNote error={error} />
      {notice && <Notice>{notice}</Notice>}

      <TestNumber />

      <div className="rounded-xl border border-zinc-200 bg-white p-3 shadow-sm">
        {!data ? (
          !error && <p className="py-8 text-center text-sm text-zinc-400">{t("Loading…")}</p>
        ) : (
          <DataTable
            id="phones-rates"
            exportName="call-rates"
            columns={columns}
            rows={data.rates}
            rowKey={(r) => r.name}
            onRowClick={setEditing}
            empty={t("No rates yet. Without a rate a call costs nothing. Add one for each kind of number.")}
          />
        )}
      </div>

      {editing && data && (
        <RateSheet
          rate={editing}
          zones={data.zones}
          onClose={() => setEditing(null)}
          onDone={(message) => {
            setEditing(null)
            setNotice(message)
            load()
          }}
        />
      )}
    </div>
  )
}

/** Type a number and the seconds it was answered: what it is, which rate it
 *  gets and the price. */
function TestNumber() {
  const { t } = useT()
  const L = usePhoneLabels()
  useLocale()
  const [number, setNumber] = useState("")
  const [seconds, setSeconds] = useState("60")
  const [line, setLine] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<Tested | null>(null)

  async function test() {
    setBusy(true)
    setError(null)
    try {
      setResult(await phones<Tested>("test_number", { number, seconds: Number(seconds) || 0, line: line.trim() || undefined }))
    } catch (e) {
      setResult(null)
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("Test a number")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <Field label={t("Number")} className="w-56">
            <input
              className={inputCls}
              inputMode="tel"
              value={number}
              placeholder={t("As a guest dials it")}
              onChange={(e) => setNumber(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && number.trim() && !busy && test()}
            />
          </Field>
          <Field label={t("Answered seconds")} className="w-40">
            <input
              className={inputCls}
              type="number"
              min={0}
              value={seconds}
              onChange={(e) => setSeconds(e.target.value)}
            />
          </Field>
          <Field label={t("Line")} className="w-40">
            <input
              className={inputCls}
              value={line}
              placeholder={t("Optional")}
              onChange={(e) => setLine(e.target.value)}
            />
          </Field>
          <Button disabled={busy || !number.trim()} onClick={test}>
            {busy ? t("Testing…") : t("Test")}
          </Button>
        </div>
        <ErrorNote error={error} />
        {result && (
          <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <dt className="text-xs text-zinc-500">{t("Read as")}</dt>
              <dd className="font-medium tabular-nums">{result.zone === "Unknown" ? result.digits : `+${result.digits}`}</dd>
            </div>
            <div>
              <dt className="text-xs text-zinc-500">{t("Zone and country")}</dt>
              <dd className="font-medium">
                {say(L.zone, result.zone)}
                {result.country && ` · ${result.country}`}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-zinc-500">{t("Rate it gets")}</dt>
              <dd className="font-medium">{result.rate_label ?? t("No rate fits")}</dd>
            </div>
            <div>
              <dt className="text-xs text-zinc-500">{t("Price for {time}", { time: mmss(Number(seconds) || 0) })}</dt>
              <dd className="font-medium tabular-nums">{fmtMoney(result.amount)}</dd>
            </div>
          </dl>
        )}
      </CardContent>
    </Card>
  )
}

const num = (v: string) => Number(v) || 0

/** Add or change a rate; delete one (a rate that priced calls is switched
 *  off, not removed). */
function RateSheet(props: { rate: Rate; zones: string[]; onClose: () => void; onDone: (message: string | null) => void }) {
  const { t } = useT()
  const L = usePhoneLabels()
  const isNew = !props.rate.name
  const [label, setLabel] = useState(props.rate.label)
  const [enabled, setEnabled] = useState(!!props.rate.enabled)
  // typed as text so a half-typed price is not rewritten under the cursor
  const [v, setV] = useState({
    priority: String(props.rate.priority ?? 0),
    prefix: props.rate.prefix ?? "",
    zone: props.rate.zone ?? "",
    line: props.rate.line ?? "",
    min_length: String(props.rate.min_length ?? 0),
    max_length: String(props.rate.max_length ?? 0),
    connection_fee: String(props.rate.connection_fee ?? 0),
    initial_seconds: String(props.rate.initial_seconds ?? 0),
    initial_cost: String(props.rate.initial_cost ?? 0),
    step_seconds: String(props.rate.step_seconds ?? 60),
    step_price: String(props.rate.step_price ?? 0),
    minimum_charge: String(props.rate.minimum_charge ?? 0),
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const set = (key: keyof typeof v) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setV((old) => ({ ...old, [key]: e.target.value }))

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await phones("save_rate", {
        phone_rate: isNew ? undefined : props.rate.name,
        values: {
          label: label.trim(),
          enabled: enabled ? 1 : 0,
          priority: Math.trunc(num(v.priority)),
          prefix: v.prefix.trim(),
          zone: v.zone,
          line: v.line.trim(),
          min_length: Math.trunc(num(v.min_length)),
          max_length: Math.trunc(num(v.max_length)),
          connection_fee: num(v.connection_fee),
          initial_seconds: Math.trunc(num(v.initial_seconds)),
          initial_cost: num(v.initial_cost),
          step_seconds: Math.trunc(num(v.step_seconds)),
          step_price: num(v.step_price),
          minimum_charge: num(v.minimum_charge),
        },
      })
      props.onDone(null)
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (!window.confirm(t("Delete the rate {name}?", { name: props.rate.label }))) return
    setBusy(true)
    setError(null)
    try {
      const out = await phones<{ switched_off: boolean }>("delete_rate", { phone_rate: props.rate.name })
      props.onDone(out.switched_off ? t("Calls were priced with this rate, so it was switched off instead of deleted.") : null)
    } catch (e) {
      setError(serverError(e))
      setBusy(false)
    }
  }

  const numberField = (key: keyof typeof v, label: string, hint?: string) => (
    <Field label={label} hint={hint}>
      <input className={inputCls} type="number" min={0} step="any" value={v[key]} onChange={set(key)} />
    </Field>
  )

  return (
    <Sheet
      title={isNew ? t("Add rate") : props.rate.label}
      description={isNew ? t("A price rule for the numbers it fits.") : t("Change this rate.")}
      onClose={props.onClose}
      footer={
        <div className="flex items-center justify-between gap-2">
          {isNew ? <span /> : (
            <Button variant="ghost" className="text-rose-700" disabled={busy} onClick={remove}>
              {t("Delete")}
            </Button>
          )}
          <div className="flex gap-2">
            <Button variant="outline" onClick={props.onClose}>
              {t("Cancel")}
            </Button>
            <Button disabled={busy || !label.trim()} onClick={save}>
              {busy ? t("Saving…") : t("Save")}
            </Button>
          </div>
        </div>
      }
    >
      <div className="space-y-5">
        <ErrorNote error={error} />
        <Field label={t("Name")}>
          <input
            className={inputCls}
            value={label}
            placeholder={t("For example: Mobile calls")}
            onChange={(e) => setLabel(e.target.value)}
            autoFocus
          />
        </Field>
        <SwitchRow label={t("On")} hint={t("A rate that is off is not used to price calls.")}>
          <Switch on={enabled} label={t("On")} onToggle={() => setEnabled(!enabled)} />
        </SwitchRow>

        <fieldset className="space-y-3">
          <legend className="mb-1 text-sm font-semibold text-zinc-800">{t("Numbers it fits")}</legend>
          <Field
            label={t("Prefix")}
            hint={t("Digits only, in the international form without +, for example 44 for the UK. Empty fits every number.")}
          >
            <input className={inputCls} inputMode="numeric" value={v.prefix} onChange={set("prefix")} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label={t("Zone")}>
              <select className={inputCls} value={v.zone} onChange={set("zone")}>
                <option value="">{t("Any zone")}</option>
                {props.zones.map((z) => (
                  <option key={z} value={z}>{say(L.zone, z)}</option>
                ))}
              </select>
            </Field>
            <Field label={t("Line")} hint={t("Empty fits every line.")}>
              <input className={inputCls} value={v.line} onChange={set("line")} />
            </Field>
            {numberField("min_length", t("Shortest number"), t("Digits. 0 for no limit."))}
            {numberField("max_length", t("Longest number"), t("Digits. 0 for no limit."))}
          </div>
          {numberField("priority", t("Priority"), t("When two rates fit equally, the higher priority wins."))}
        </fieldset>

        <fieldset className="space-y-3">
          <legend className="mb-1 text-sm font-semibold text-zinc-800">{t("Price of an answered call")}</legend>
          <div className="grid grid-cols-2 gap-3">
            {numberField("connection_fee", t("Connection fee"), t("Once, when the call is answered."))}
            {numberField("minimum_charge", t("Minimum charge"), t("A call never costs less."))}
            {numberField("initial_seconds", t("First period, seconds"), t("0 for no first period."))}
            {numberField("initial_cost", t("First period price"))}
            {numberField("step_seconds", t("Step, seconds"), t("After the first period."))}
            {numberField("step_price", t("Price per step"), t("For every step started."))}
          </div>
        </fieldset>
      </div>
    </Sheet>
  )
}
