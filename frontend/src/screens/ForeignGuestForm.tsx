import { useEffect, useState } from "react"
import { ArrowLeft, Printer } from "lucide-react"
import { Link, useParams } from "react-router-dom"
import ForeignFormFields, { type ForeignField } from "../components/ForeignFormFields"
import { Button } from "../components/ui/button"
import { call } from "../lib/api"
import { useT } from "../lib/i18n"
import { serverError } from "../lib/resource"

/** The country's report on foreign guests (India: Form III, the old Form C):
 *  fill in what is missing, print one page per foreign guest. The page itself
 *  stays in English, as the rules ask; only the desk's part is translated. */
interface Report {
  title: string
  subtitle: string
  hint: string
  fields: ForeignField[]
  reservation: string
  answers: Record<string, string>
  missing: string[]
  visa_types: string[]
  forms: {
    row: string
    full_name: string
    signature: string | null
    visa_type: string
    visa_number: string
    sections: { title: string; rows: { label: string; value: string }[] }[]
  }[]
}

type Visas = Record<string, { visa_type: string; visa_number: string }>

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
const labelCls = "mb-1 block text-xs font-medium text-zinc-500"

export default function ForeignGuestForm() {
  const { name } = useParams()
  const { t } = useT()
  // undefined while loading, null when this stay has no such form
  const [d, setD] = useState<Report | null>()
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [visas, setVisas] = useState<Visas>({})
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function adopt(r: Report | null) {
    setD(r)
    setAnswers(r?.answers ?? {})
    setVisas(Object.fromEntries((r?.forms ?? []).map((f) =>
      [f.row, { visa_type: f.visa_type, visa_number: f.visa_number }])))
    setDirty(false)
  }

  useEffect(() => {
    if (!name) return
    call<Report | null>("kamra.foreign_guests.foreign_guest_report", { reservation: name })
      .then((r) => adopt(r ?? null))
      .catch((e) => setError(serverError(e)))
  }, [name])

  async function save() {
    setBusy(true)
    setError(null)
    try {
      adopt(await call<Report | null>("kamra.foreign_guests.save_foreign_guest_details",
        { reservation: name, answers, visas }))
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  const setVisa = (row: string, patch: Partial<Visas[string]>) => {
    setVisas((v) => ({ ...v, [row]: { ...v[row], ...patch } }))
    setDirty(true)
  }

  const back = (
    <Link to={`/grc/${encodeURIComponent(name ?? "")}`}
      className="inline-flex items-center gap-1 text-sm text-zinc-500 hover:text-zinc-800">
      <ArrowLeft className="size-4" aria-hidden /> {t("Registration card")}
    </Link>
  )
  const problem = error && (
    <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700 print:hidden">
      {t(error)}
    </div>
  )

  if (d === undefined)
    return problem || <p className="py-10 text-center text-zinc-400">{t("Loading…")}</p>
  if (!d)
    return (
      <div className="mx-auto max-w-3xl space-y-4">
        {back}
        <p className="text-sm text-zinc-500">{t("No foreign guest is staying on this booking.")}</p>
      </div>
    )

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <div className="flex flex-wrap items-center gap-3 print:hidden">
        {back}
        <h1 className="text-lg font-semibold text-zinc-900">{d.title}</h1>
        <span className="font-mono text-sm text-zinc-500">{d.reservation}</span>
        <Button className="ms-auto" disabled={dirty} title={dirty ? t("Save the details first") : undefined}
          onClick={() => window.print()}>
          <Printer className="size-4" aria-hidden /> {t("Print")}
        </Button>
      </div>
      {problem}

      <div className="space-y-4 rounded-xl border border-zinc-200 bg-white p-4 print:hidden">
        <div>
          <h2 className="text-sm font-semibold text-zinc-800">{t("Details for the form")}</h2>
          <p className="mt-0.5 text-xs text-zinc-500">{t(d.hint)}</p>
        </div>
        {d.missing.length > 0 && (
          <p className="text-xs text-amber-800">
            {t("Still needed: {fields}", { fields: d.missing.map((m) => t(m)).join(", ") })}
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <ForeignFormFields fields={d.fields} values={answers} markRequired
            inputCls={inputCls} labelCls={labelCls}
            onChange={(k, v) => { setAnswers((a) => ({ ...a, [k]: v })); setDirty(true) }} />
        </div>
        {d.forms.map((f) => (
          <div key={f.row} className="grid items-end gap-3 border-t border-zinc-100 pt-3 sm:grid-cols-3">
            <p className="pb-2 text-sm font-medium text-zinc-800">{f.full_name}</p>
            <label className="block">
              <span className={labelCls}>{t("Visa type")}</span>
              <select className={inputCls} value={visas[f.row]?.visa_type ?? ""}
                onChange={(e) => setVisa(f.row, { visa_type: e.target.value })}>
                <option value="">{t("Choose…")}</option>
                {d.visa_types.map((v) => <option key={v} value={v}>{t(v)}</option>)}
              </select>
            </label>
            <label className="block">
              <span className={labelCls}>{t("Visa number")}</span>
              <input className={inputCls} autoComplete="off" value={visas[f.row]?.visa_number ?? ""}
                onChange={(e) => setVisa(f.row, { visa_number: e.target.value })} />
            </label>
          </div>
        ))}
        <Button disabled={busy || !dirty} onClick={save}>{busy ? t("Saving…") : t("Save")}</Button>
      </div>

      {d.forms.map((f) => (
        <article key={f.row} lang="en" dir="ltr"
          className="break-after-page rounded-xl border border-zinc-200 bg-white p-6 text-sm last:break-after-auto print:rounded-none print:border-0 print:p-0">
          <header className="mb-4 text-center">
            <p className="text-base font-bold uppercase">{d.title}</p>
            <p className="text-xs text-zinc-600">{d.subtitle}</p>
          </header>
          {f.sections.map((s) => (
            <section key={s.title} className="mb-4 break-inside-avoid">
              <h2 className="mb-1 font-semibold">{s.title}</h2>
              <table className="w-full border-collapse">
                <tbody>
                  {s.rows.map((r) => (
                    <tr key={r.label}>
                      <th scope="row" className="w-2/5 border border-zinc-300 px-2 py-1.5 text-left font-normal text-zinc-600">{r.label}</th>
                      <td className="border border-zinc-300 px-2 py-1.5 font-medium">{r.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          ))}
          <div className="mt-8 grid grid-cols-2 gap-8 text-center text-xs text-zinc-600">
            <div>
              <div className="flex h-14 items-end justify-center">
                {f.signature && <img src={f.signature} alt="Guest signature" className="max-h-14 object-contain" />}
              </div>
              <p className="border-t border-zinc-400 pt-1">Signature of the guest</p>
            </div>
            <div>
              <div className="h-14" />
              <p className="border-t border-zinc-400 pt-1">Signature of the hotel</p>
            </div>
          </div>
        </article>
      ))}
    </div>
  )
}
