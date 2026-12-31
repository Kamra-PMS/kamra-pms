import { useT } from "../lib/i18n"

/** One question of the country's report on foreign guests (India: Form III).
 *  The country pack decides the list; a question with options is a choice. */
export interface ForeignField {
  key: string
  label: string
  required?: boolean
  options?: string[]
}

export default function ForeignFormFields(props: {
  fields: ForeignField[]
  values: Record<string, string>
  onChange: (key: string, value: string) => void
  inputCls: string
  labelCls: string
  /** mark what the form cannot go without */
  markRequired?: boolean
}) {
  const { t } = useT()
  return (
    <>
      {props.fields.map((f) => (
        <label key={f.key} className="block">
          <span className={props.labelCls}>
            {t(f.label)}
            {props.markRequired && f.required && <span className="text-rose-600"> *</span>}
          </span>
          {f.options ? (
            <select className={props.inputCls} value={props.values[f.key] ?? ""}
              onChange={(e) => props.onChange(f.key, e.target.value)}>
              <option value="">{t("Choose…")}</option>
              {f.options.map((o) => <option key={o} value={o}>{t(o)}</option>)}
            </select>
          ) : (
            <input className={props.inputCls} maxLength={140} autoComplete="off"
              value={props.values[f.key] ?? ""}
              onChange={(e) => props.onChange(f.key, e.target.value)} />
          )}
        </label>
      ))}
    </>
  )
}
