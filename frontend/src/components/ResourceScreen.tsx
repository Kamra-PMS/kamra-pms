import {
  useCallback,
  useEffect,
  useState,
  Fragment,
  Suspense,
  type ComponentType,
  type ReactNode,
} from "react"
import { useSearchParams } from "react-router-dom"
import { Columns3, Download, Plus, Search, Trash2, Check } from "lucide-react"
import { Sheet } from "./ui/sheet"
import { call, getCurrentProperty } from "../lib/api"
import {
  createResource,
  deleteResource,
  listResource,
  serverError,
  updateResource,
  type Row,
} from "../lib/resource"
import { frappeFetch } from "../lib/api"
import { Badge } from "./ui/badge"
import { Button } from "./ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card"
import { Switch } from "./ui/switch"
import ImageField from "./ImageField"
import ChoiceGroupsField from "./ChoiceGroupsField"
import TagPills from "./TagPills"
import MadeRecipe from "./MadeRecipe"
import { fmtAmount } from "../lib/money"
import { fmtUnitCost } from "../lib/stockCost"
import { formPayload, isLocked } from "../lib/formPayload"
import { useT, t as translate, useUILanguage } from "../lib/i18n"
import {
  WEEKDAYS,
  formatWeekdays,
  parseWeekdays,
  serializeWeekdays,
  weekdayLabel,
  type WeekdayCode,
} from "../lib/weekdays"
import { useAuth } from "../lib/auth"
import { downloadCsv } from "../lib/csv"

const BACKDATE_ROLES = ["Finance", "Hotel Admin", "System Manager", "Administrator"]

function isoToday() {
  const d = new Date()
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, "0")
  const day = String(d.getDate()).padStart(2, "0")
  return `${y}-${m}-${day}`
}


/** Keys from kamra.settings.menu_masters - property-editable master lists. */
export type MenuMasterKey =
  | "allergens"
  | "prep_stations"
  | "courses"
  | "categories"

/** Options loaded from a doctype: the value stored, the label shown. */
export interface OptionSource {
  linkDoctype: string
  /** field stored/filtered on (default: the record name) */
  valueField?: string
  /** field shown (default: the value) */
  labelField?: string
  propertyScoped?: boolean
  orderBy?: string
}

/** The Floor master as an option source: floor names in the master's order. */
export const floorSource: OptionSource = {
  linkDoctype: "Floor",
  valueField: "floor_name",
  propertyScoped: true,
  orderBy: "sort_order asc, floor_name asc",
}

export type FilterSpec = {
  field: string
  label: string
  /** static options */
  options?: string[]
  /** what each static option shows, when its value is a code (e.g. "1") */
  optionLabels?: Record<string, string>
} & Partial<Omit<OptionSource, "linkDoctype">> & { linkDoctype?: string; optionsFrom?: "Floor" }

type Opt = { value: string; label: string }

function sourceOf(f: FilterSpec): OptionSource | null {
  if (f.optionsFrom === "Floor") return floorSource
  return f.linkDoctype ? (f as OptionSource) : null
}

function loadOptions(src: OptionSource): Promise<Opt[]> {
  const vf = src.valueField ?? "name"
  const lf = src.labelField ?? vf
  return listResource(src.linkDoctype, {
    fields: Array.from(new Set([vf, lf])),
    filters: src.propertyScoped ? [["property", "=", getCurrentProperty()]] : undefined,
    limit: 500,
    orderBy: src.orderBy ?? `${lf} asc`,
  }).then((r) =>
    r.map((x) => ({ value: String(x[vf] ?? ""), label: String(x[lf] ?? x[vf] ?? "") })),
  )
}

export interface FieldSpec {
  field: string
  label: string
  type:
    | "data"
    | "int"
    | "float"
    | "currency"
    | "select"
    | "check"
    | "switch" // a 0/1 field shown as Settings' on/off switch, label left and switch right
    | "date"
    | "link"
    | "readonly"
    | "password"
    | "image"
    | "tags"
    | "weekdays"
    | "text" // several lines, e.g. one checklist step per line
    // the dish's choice groups (milk, ice, extras) as ticks; the rows live in the `modifier_groups` child table
    | "choice_groups"
    | "recipe" // an ingredient made here: its batch recipe, a child table
  options?: string[] // for select / tags (static fallback)
  /** Load options from Settings → F&B → Menu master lists */
  optionsFrom?: MenuMasterKey
  /** select options loaded from a doctype (e.g. the property's floors) */
  source?: OptionSource
  /** with `source`: offer "Add a floor" to type a value not in the list yet */
  allowNew?: string
  linkDoctype?: string // for link
  /** link options only from the current property (the target has a `property` field) */
  linkPropertyScoped?: boolean
  /** which records a link offers, e.g. only active ones */
  linkFilters?: (string | number)[][]
  required?: boolean
  /** its own row, at half the form's width (the levy fields stack one under another) */
  ownRow?: boolean
  /** what a NEW row starts with, when the doctype's own default is not empty/off */
  defaultValue?: unknown
  hint?: string // for image: recommended size/format
  dependsOn?: (draft: Record<string, unknown>) => boolean
  /** Saved only when changed here, so an old value can't overwrite a newer one. */
  onlyIfChanged?: boolean
  /** Text fields: read-only while this field of the saved record is set. */
  lockedBy?: string
  /** Block dates before today unless the user may backdate (Finance / Hotel Admin). */
  notPast?: boolean
}

export interface ScreenConfig {
  doctype: string
  title: string
  /** The field that names a record in its panel (default: the record ID). */
  titleField?: string
  description?: string
  columns: {
    field: string
    label: string
    badge?: boolean
    /** Map a Check field (0/1) to Active / Disabled badges. */
    statusCheck?: boolean
    /** A cost per unit: keeps the decimals a small unit needs. */
    format?: "unitCost" | "weekdays"
    /** Another field shown in this column's place when it holds a value. */
    or?: string
    /** What the Active / Disabled badges of a statusCheck say here. */
    statusLabels?: [active: string, disabled: string]
    /** Show "-" for 0, where 0 means none. */
    zeroAsDash?: boolean
  }[]
  form: FieldSpec[]
  propertyScoped?: boolean
  allowCreate?: boolean
  allowDelete?: boolean
  orderBy?: string
  /** Fields searched (LIKE) by the search box. Adds a search input when set. */
  searchFields?: string[]
  /** Dropdown filters shown in the toolbar (e.g. status). */
  filters?: FilterSpec[]
  /** Rows per page (adds pagination when set). */
  pageSize?: number
  /** Date-range filter on this date field (adds From/To pickers). */
  dateFilter?: { field: string; label: string }
  /** Custom section rendered in the drawer below the form (existing rows only). */
  extra?: ComponentType<{ row: Row; reload: () => void }>
  /** Replace the generic edit form with a bespoke detail panel (existing rows).
   *  When set, the drawer opens wide and the panel owns its own actions. */
  detailPanel?: ComponentType<{
    row: Row
    reload: () => void
    onClose: () => void
  }>
}

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600 " +
  "disabled:bg-zinc-50 disabled:text-zinc-400"

function parseTags(value: unknown): string[] {
  if (Array.isArray(value))
    return value.map((x) => String(x).trim()).filter(Boolean)
  return String(value ?? "")
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean)
}

function TagsInput(props: {
  value: unknown
  onChange: (v: string) => void
  options: string[]
  t: (s: string) => string
}) {
  const selected = parseTags(props.value)
  const available = props.options.filter(
    (o) => !selected.some((s) => s.toLowerCase() === o.toLowerCase()),
  )
  const toggle = (tag: string) => {
    const next = selected.some((s) => s.toLowerCase() === tag.toLowerCase())
      ? selected.filter((s) => s.toLowerCase() !== tag.toLowerCase())
      : [...selected, tag]
    props.onChange(next.join(", "))
  }
  return (
    <TagPills
      selected={selected.map((tag) => ({ key: tag, label: props.t(tag) }))}
      available={available.map((tag) => ({ key: tag, label: props.t(tag) }))}
      onToggle={toggle}
      noneSelected={props.t("None selected")}
    />
  )
}

/** A select whose options come from a doctype; allowNew adds a typed value. */
function WeekdaysInput(props: {
  value: unknown
  onChange: (v: string) => void
  lang: string
  t: (s: string) => string
}) {
  const selected = parseWeekdays(props.value)
  const toggle = (code: WeekdayCode) => {
    const next = selected.includes(code)
      ? selected.filter((c) => c !== code)
      : [...selected, code]
    props.onChange(serializeWeekdays(next))
  }
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap gap-1.5">
        {WEEKDAYS.map((code) => {
          const active = selected.includes(code)
          return (
            <label
              key={code}
              title={weekdayLabel(code, props.lang, "long")}
              className={`inline-flex cursor-pointer select-none items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition ${
                active
                  ? "border-brand-600 bg-brand-50 font-semibold text-brand-700"
                  : "border-zinc-200 bg-white text-zinc-600 hover:border-zinc-300"
              }`}
            >
              <input
                type="checkbox"
                className="sr-only"
                checked={active}
                onChange={() => toggle(code)}
              />
              {active && <Check className="size-3 shrink-0" aria-hidden />}
              <span>{weekdayLabel(code, props.lang, "short")}</span>
            </label>
          )
        })}
      </div>
      {selected.length === 0 && (
        <p className="text-[11px] text-zinc-400">{props.t("Every day")}</p>
      )}
    </div>
  )
}

function SourceSelect(props: {
  spec: FieldSpec
  value: unknown
  onChange: (v: unknown) => void
  t: (s: string) => string
}) {
  const { spec, value, onChange, t } = props
  const [opts, setOpts] = useState<Opt[]>([])
  const [adding, setAdding] = useState(false)
  useEffect(() => {
    loadOptions(spec.source!).then(setOpts).catch(() => setOpts([]))
  }, [spec.source])
  const cur = String(value ?? "")
  if (adding)
    return (
      <div className="flex gap-2">
        <input
          autoFocus
          className={inputCls}
          value={cur}
          placeholder={t(spec.allowNew ?? "")}
          onChange={(e) => onChange(e.target.value)}
        />
        <button
          type="button"
          className="text-xs text-zinc-500 hover:text-zinc-700"
          onClick={() => setAdding(false)}
        >
          {t("Choose from list")}
        </button>
      </div>
    )
  return (
    <select
      className={inputCls}
      value={cur}
      onChange={(e) => {
        if (e.target.value === NEW) {
          onChange("")
          setAdding(true)
        } else onChange(e.target.value)
      }}
    >
      <option value="">-</option>
      {cur && !opts.some((o) => o.value === cur) && <option value={cur}>{cur}</option>}
      {opts.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
      {spec.allowNew && <option value={NEW}>{t(spec.allowNew)}</option>}
    </select>
  )
}
const NEW = "__new__"

/** A link's record ID is not always readable (a Room Type is "PROPERTY-CODE"):
 * what its dropdown and table cells show instead. ponytail: Room Type only;
 * add a doctype here when another one's ID is a code. */
const LINK_LABELS: Record<string, { fields: string[]; label: (x: Row) => string }> = {
  "Room Type": {
    fields: ["property", "room_type_name", "room_type_code"],
    label: (x) => (x.room_type_name ? `${x.room_type_name} (${x.room_type_code})` : String(x.name)),
  },
}

/** The options of a link, labelled; the property is named only when the list
 * holds records of more than one. */
function linkOpts(doctype: string, rows: Row[]): Opt[] {
  const l = LINK_LABELS[doctype]
  if (!l) return rows.map((x) => ({ value: String(x.name), label: String(x.name) }))
  const many = new Set(rows.map((x) => x.property)).size > 1
  return rows.map((x) => ({
    value: String(x.name),
    label: (many && x.property ? `${x.property} - ` : "") + l.label(x),
  }))
}

function FieldInput(props: {
  spec: FieldSpec
  value: unknown
  onChange: (v: unknown) => void
  linkOptions: Record<string, Opt[]>
  masterOptions: Partial<Record<MenuMasterKey, string[]>>
  /** Translate display labels; API values stay English. */
  t: (s: string) => string
  canBackdate?: boolean
  locked?: boolean
  /** the form so far and the row's name, for a field that reads them */
  draft?: Record<string, unknown>
  recordName?: string
}) {
  const lang = useUILanguage()
  const { spec, value, onChange, t, canBackdate } = props
  const masterOpts =
    (spec.optionsFrom && props.masterOptions[spec.optionsFrom]) ||
    spec.options ||
    []
  switch (spec.type) {
    case "recipe":
      return (
        <MadeRecipe value={value} onChange={onChange}
          draft={props.draft ?? {}} recordName={props.recordName} />
      )
    case "tags":
      return (
        <TagsInput
          value={value}
          onChange={(v) => onChange(v)}
          options={masterOpts}
          t={t}
        />
      )
    case "weekdays":
      return (
        <WeekdaysInput
          value={value}
          onChange={(v) => onChange(v)}
          lang={lang}
          t={t}
        />
      )
    case "select":
      if (spec.source)
        return (
          <SourceSelect spec={spec} value={value} onChange={onChange} t={t} />
        )
      return (
        <select
          className={inputCls}
          value={String(value ?? "")}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="">-</option>
          {masterOpts.map((o) => (
            <option key={o} value={o}>
              {t(o)}
            </option>
          ))}
        </select>
      )
    case "link":
      return (
        <select
          className={inputCls}
          value={String(value ?? "")}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="">-</option>
          {/* what is saved stays visible when the list no longer offers it */}
          {spec.linkFilters && !!value &&
            !(props.linkOptions[spec.linkDoctype ?? ""] ?? []).some((o) => o.value === value) && (
              <option value={String(value)}>{String(value)}</option>
            )}
          {(props.linkOptions[spec.linkDoctype ?? ""] ?? []).map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      )
    case "check":
      return (
        <input
          type="checkbox"
          className="size-4 accent-brand-600"
          checked={Boolean(Number(value ?? 0))}
          onChange={(e) => onChange(e.target.checked ? 1 : 0)}
        />
      )
    case "switch":
      return (
        <Switch
          on={Boolean(Number(value ?? 0))}
          label={spec.label}
          onToggle={() => onChange(Number(value ?? 0) ? 0 : 1)}
        />
      )
    case "date":
      return (
        <input
          type="date"
          className={inputCls}
          value={String(value ?? "")}
          min={spec.notPast && !canBackdate ? isoToday() : undefined}
          onChange={(e) => onChange(e.target.value)}
        />
      )
    case "int":
    case "float":
    case "currency":
      return (
        <input
          type="number"
          className={inputCls}
          value={value === null || value === undefined ? "" : Number(value)}
          onChange={(e) =>
            onChange(e.target.value === "" ? null : Number(e.target.value))
          }
        />
      )
    case "text":
      return (
        <textarea
          rows={6}
          className={inputCls}
          value={String(value ?? "")}
          onChange={(e) => onChange(e.target.value)}
        />
      )
    case "readonly":
      return (
        <input className={inputCls} disabled value={String(value ?? "")} />
      )
    case "password":
      // a stored secret is never shown nor sent back: always empty on open
      return (
        <input
          type="password"
          autoComplete="new-password"
          className={inputCls}
          value={String(value ?? "")}
          onChange={(e) => onChange(e.target.value)}
        />
      )
    case "image":
      return (
        <ImageField
          hint={t(spec.hint || "JPG/PNG/WebP · under 1 MB")}
          value={String(value ?? "")}
          onChange={(url) => onChange(url)}
        />
      )
    default: {
      const optionLabels = masterOpts.map((option) => ({ value: option, label: t(option) }))
      const labelCounts = new Map<string, number>()
      for (const { label } of optionLabels) {
        labelCounts.set(label, (labelCounts.get(label) ?? 0) + 1)
      }
      // Keep distinct original values selectable when their translations coincide.
      const suggestions = optionLabels.map((option) => ({
        ...option,
        label: (labelCounts.get(option.label) ?? 0) > 1 && option.label !== option.value
          ? `${option.label} (${option.value})`
          : option.label,
      }))
      const rawValue = String(value ?? "")
      const selected = suggestions.find((option) => option.value === rawValue)
      // a text field may suggest fixed options too, while still taking any text
      const suggests = !!spec.optionsFrom || (spec.type === "data" && !!spec.options)
      return (
        <>
          <input
            className={inputCls}
            disabled={props.locked}
            list={suggests ? `masters-${spec.field}` : undefined}
            value={selected?.label ?? rawValue}
            onChange={(e) => {
              const entered = e.target.value
              const suggestion = suggestions.find((option) => option.label === entered)
              // Store the master value; free text remains available for new categories.
              onChange(suggestion?.value ?? entered)
            }}
          />
          {suggests && suggestions.length > 0 && (
            <datalist id={`masters-${spec.field}`}>
              {suggestions.map((option) => (
                <option key={option.value} value={option.label} />
              ))}
            </datalist>
          )}
        </>
      )
    }
  }
}

function FieldWrap({ as: Tag, ...props }: {
  as: "label" | "div"; className: string; children: ReactNode
}) {
  return <Tag {...props} />
}

const BADGE_TONES: Record<string, "green" | "sky" | "amber" | "rose" | "zinc"> = {
  Confirmed: "green", "Checked In": "sky", "Checked Out": "zinc",
  Cancelled: "rose", "No Show": "rose", Waitlist: "amber",
  Requested: "amber", Held: "amber", "Pending Payment": "amber",
  Open: "amber", Closed: "zinc", Enquiry: "amber", Completed: "zinc",
  Clean: "green", Dirty: "amber", Inspected: "sky", "Out of Order": "rose",
  "In Progress": "sky", Done: "green",
}

const cellValue = (v: unknown, t: (s: string) => string = translate) =>
  typeof v === "number"
    ? fmtAmount(v)
    : v == null || v === ""
      ? "-"
      : typeof v === "string"
        ? t(v)
        : String(v)

export function ResourceScreen({
  config,
  headerAction,
}: {
  config: ScreenConfig
  /** Extra control rendered in the header next to New (e.g. a bulk import). */
  headerAction?: ReactNode
}) {
  const { t, lang } = useT()
  const { roles } = useAuth()
  const canBackdate = roles.some((r) => BACKDATE_ROLES.includes(r))
  const [rows, setRows] = useState<Row[]>([])
  const [fetched, setFetched] = useState(false) // the list has answered once
  const fieldType = (field: string) => config.form.find((f) => f.field === field)?.type
  const [editing, setEditing] = useState<Row | "new" | null>(null)
  const [draft, setDraft] = useState<Record<string, unknown>>({})
  // the record as the form opened it, to tell what was changed (null: new)
  const [loaded, setLoaded] = useState<Record<string, unknown> | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [linkOptions, setLinkOptions] = useState<Record<string, Opt[]>>({})
  const [masterOptions, setMasterOptions] = useState<
    Partial<Record<MenuMasterKey, string[]>>
  >({})
  const [search, setSearch] = useState("")
  // Frappe-style list settings: choose which columns this table shows,
  // remembered per user per doctype.
  const colsKey = `kamra:cols:${config.doctype}`
  const [hiddenCols, setHiddenCols] = useState<Set<string>>(() => {
    try {
      return new Set(JSON.parse(localStorage.getItem(colsKey) || "[]"))
    } catch {
      return new Set()
    }
  })
  const [colsOpen, setColsOpen] = useState(false)
  const toggleCol = (field: string) => {
    setHiddenCols((prev) => {
      const next = new Set(prev)
      if (next.has(field)) next.delete(field)
      else if (next.size < config.columns.length - 1) next.add(field)
      localStorage.setItem(colsKey, JSON.stringify([...next]))
      return next
    })
  }
  const visibleCols = config.columns.filter((c) => !hiddenCols.has(c.field))
  // a column showing a link field reads like its dropdown; a value not in the
  // loaded options (another property's) stays as stored
  const linkLabel = (field: string, v: unknown): string | undefined => {
    const dt = config.form.find((f) => f.field === field && f.type === "link")?.linkDoctype
    return dt && v ? linkOptions[dt]?.find((o) => o.value === v)?.label : undefined
  }
  const [debounced, setDebounced] = useState("")
  // a link from another screen (a Today tile) can open the list filtered:
  // ?status=Cancelled&from=&to= (the date filter), ?on=<field>:<date> (one
  // day of any date field, e.g. on=creation:2026-12-12)
  const [urlQ] = useState(() => new URLSearchParams(window.location.search))
  const [filterVals, setFilterVals] = useState<Record<string, string>>(() =>
    Object.fromEntries((config.filters ?? [])
      .filter((f) => urlQ.get(f.field))
      .map((f) => [f.field, urlQ.get(f.field) as string])))
  const [onDay, setOnDay] = useState(() => urlQ.get("on") ?? "")
  const onFilters = (): (string | number)[][] => {
    const [field, day] = onDay.split(":")
    return field && day ? [[field, ">=", day], [field, "<=", `${day} 23:59:59.999999`]] : []
  }
  const [filterOpts, setFilterOpts] = useState<Record<string, Opt[]>>({})
  useEffect(() => {
    for (const f of config.filters ?? []) {
      const src = sourceOf(f)
      if (src)
        loadOptions(src)
          .then((o) => setFilterOpts((p) => ({ ...p, [f.field]: o })))
          .catch(() => {})
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.doctype])
  const [dateFrom, setDateFrom] = useState(() => urlQ.get("from") ?? "")
  const [dateTo, setDateTo] = useState(() => urlQ.get("to") ?? "")
  const [page, setPage] = useState(0)

  const pageSize = config.pageSize ?? 0

  const fields = Array.from(
    new Set(["name", ...config.columns.flatMap((c) => (c.or ? [c.field, c.or] : [c.field]))]),
  )

  // debounce the search box
  useEffect(() => {
    const t = setTimeout(() => setDebounced(search.trim()), 300)
    return () => clearTimeout(t)
  }, [search])

  // any search/filter change resets to the first page
  useEffect(() => setPage(0), [debounced, filterVals, dateFrom, dateTo, onDay])

  const load = useCallback(() => {
    const filters: (string | number)[][] = []
    if (config.propertyScoped)
      filters.push(["property", "=", getCurrentProperty()])
    for (const [field, val] of Object.entries(filterVals))
      if (val) filters.push([field, "=", val])
    if (config.dateFilter?.field) {
      if (dateFrom) filters.push([config.dateFilter.field, ">=", dateFrom])
      if (dateTo) filters.push([config.dateFilter.field, "<=", dateTo])
    }
    filters.push(...onFilters())
    const orFilters =
      debounced && config.searchFields?.length
        ? config.searchFields.map((f) => [f, "like", `%${debounced}%`])
        : undefined
    listResource(config.doctype, {
      fields,
      filters: filters.length ? filters : undefined,
      orFilters,
      orderBy: config.orderBy,
      limit: pageSize || 100,
      start: pageSize ? page * pageSize : 0,
    })
      .then((r) => {
        setRows(r)
        setFetched(true)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.doctype, debounced, filterVals, page, dateFrom, dateTo, onDay])

  useEffect(load, [load])

  // ?open=<name> - a link from another record opens that row's panel
  const [searchParams, setSearchParams] = useSearchParams()
  const openParam = searchParams.get("open")
  useEffect(() => {
    if (!openParam) return
    openEdit({ name: openParam })
    setSearchParams(
      (p) => {
        p.delete("open")
        return p
      },
      { replace: true },
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openParam])

  async function exportCsv() {
    const filters: (string | number)[][] = []
    if (config.propertyScoped)
      filters.push(["property", "=", getCurrentProperty()])
    for (const [field, val] of Object.entries(filterVals))
      if (val) filters.push([field, "=", val])
    if (config.dateFilter?.field) {
      if (dateFrom) filters.push([config.dateFilter.field, ">=", dateFrom])
      if (dateTo) filters.push([config.dateFilter.field, "<=", dateTo])
    }
    filters.push(...onFilters())
    const orFilters =
      debounced && config.searchFields?.length
        ? config.searchFields.map((f) => [f, "like", `%${debounced}%`])
        : undefined
    const all = await listResource(config.doctype, {
      fields,
      filters: filters.length ? filters : undefined,
      orFilters,
      orderBy: config.orderBy,
      limit: 2000,
    })
    const cols = visibleCols
    downloadCsv(
      `${config.doctype.toLowerCase().replace(/ /g, "-")}-${new Date().toISOString().slice(0, 10)}`,
      cols.map((c) => c.label),
      all.map((r) => cols.map((c) => ((c.or && r[c.or]) || r[c.field]) as string | number | null)),
    )
  }

  // load link options and menu master lists once per screen
  useEffect(() => {
    const links = config.form.filter((f) => f.type === "link" && f.linkDoctype)
    links.forEach((f) => {
      listResource(f.linkDoctype!, {
        fields: ["name", ...(LINK_LABELS[f.linkDoctype!]?.fields ?? [])],
        filters: f.linkPropertyScoped
          ? [["property", "=", getCurrentProperty()], ...(f.linkFilters ?? [])]
          : f.linkFilters,
        limit: f.linkFilters ? 500 : 100,
        orderBy: "name asc",
      }).then((r) =>
        setLinkOptions((prev) => ({
          ...prev,
          [f.linkDoctype!]: linkOpts(f.linkDoctype!, r),
        })),
      )
    })
    if (config.form.some((f) => f.optionsFrom)) {
      call<Record<MenuMasterKey, string[]>>("kamra.settings.menu_masters", {
        property: getCurrentProperty(),
      })
        .then(setMasterOptions)
        .catch(() => setMasterOptions({}))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.doctype])

  function openEdit(row: Row | "new") {
    setEditing(row)
    setError(null)
    if (row === "new") {
      // ponytail: transaction dates default to today when notPast is set
      const defaults: Record<string, unknown> = {}
      for (const spec of config.form) {
        if (spec.type === "date" && spec.notPast) defaults[spec.field] = isoToday()
        if (spec.defaultValue !== undefined) defaults[spec.field] = spec.defaultValue
      }
      setDraft(defaults)
      setLoaded(null)
      return
    }
    // List rows only carry column fields - fetch the full document so
    // form extras (location, slugs, etc.) aren't blank and can't wipe DB values.
    const secrets = config.form.filter((f) => f.type === "password").map((f) => f.field)
    const withoutSecrets = (doc: Row) => {
      const copy: Record<string, unknown> = { ...doc }
      for (const field of secrets) delete copy[field]
      return copy
    }
    setDraft(withoutSecrets(row))
    setLoaded(withoutSecrets(row))
    frappeFetch<{ data: Row }>(
      `/api/resource/${encodeURIComponent(config.doctype)}/${encodeURIComponent(row.name)}`,
    )
      .then((r) => {
        setDraft(withoutSecrets(r.data))
        setLoaded(withoutSecrets(r.data))
      })
      .catch((e) => setError(serverError(e)))
  }

  async function save() {
    setBusy(true)
    try {
      const payload = formPayload(config.form, draft, editing === "new" ? null : loaded)
      if (config.propertyScoped) payload.property = getCurrentProperty()
      if (editing === "new") {
        await createResource(config.doctype, payload)
      } else if (editing) {
        await updateResource(config.doctype, editing.name, payload)
      }
      setEditing(null)
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (editing === "new" || !editing) return
    setBusy(true)
    try {
      await deleteResource(config.doctype, editing.name)
      setEditing(null)
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader className="flex-wrap gap-x-4 gap-y-2">
        {/* the title and description take the room the buttons leave and wrap inside it, so a long description
            never squeezes the buttons (a button's label stays on one line); on a phone the buttons drop below */}
        <div className="min-w-0 flex-1 basis-full sm:basis-56">
          <CardTitle>{t(config.title)}</CardTitle>
          {config.description && (
            <p className="mt-0.5 text-xs text-zinc-400">
              {t(config.description)}
            </p>
          )}
        </div>
        <div className="flex max-w-full flex-none flex-wrap items-center gap-2">
          {headerAction}
          {config.allowCreate !== false && (
            <Button onClick={() => openEdit("new")}>
              <Plus className="size-4" aria-hidden />
              {t("New")}
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent>
        {error && !editing && (
          <div className="mb-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
            {translate(error)}
          </div>
        )}
        <div className="mb-4 flex flex-wrap items-center gap-2">
            {config.searchFields?.length ? (
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2 size-4 text-zinc-400" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder={t("Search…")}
                  className="w-56 rounded-lg border border-zinc-300 bg-white py-1.5 pl-8 pr-3 text-sm focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
                />
              </div>
            ) : null}
            {config.filters?.map((f) => (
              <select
                key={f.field}
                value={filterVals[f.field] ?? ""}
                onChange={(e) =>
                  setFilterVals((v) => ({ ...v, [f.field]: e.target.value }))
                }
                className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
              >
                <option value="">{t("{label}: all", { label: t(f.label) })}</option>
                {f.options
                  ? f.options.map((o) => (
                      <option key={o} value={o}>
                        {t(f.optionLabels?.[o] ?? o)}
                      </option>
                    ))
                  : (filterOpts[f.field] ?? []).map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
              </select>
            ))}
            {onDay && (
              <button type="button" onClick={() => setOnDay("")}
                className="rounded-full border border-brand-200 bg-brand-50 px-3 py-1 text-xs font-medium text-brand-800 hover:bg-brand-100">
                {onDay.startsWith("creation:")
                  ? t("Booked on {date}", { date: onDay.split(":")[1] })
                  : onDay.startsWith("cancelled_on:")
                    ? t("Cancelled on {date}", { date: onDay.split(":")[1] })
                    : onDay}{" "}
                <span aria-hidden>×</span>
                <span className="sr-only">{t("Clear filter")}</span>
              </button>
            )}
            {config.dateFilter && (
              <div className="flex flex-wrap items-center gap-1.5 text-sm text-zinc-500">
                <span className="text-xs">{t(config.dateFilter.label)}</span>
                <input
                  type="date"
                  aria-label={(`${t(config.dateFilter.label)} ${t("from")}`)}
                  className="rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm"
                  value={dateFrom}
                  onChange={(e) => setDateFrom(e.target.value)}
                />
                <span className="text-xs">{t("to")}</span>
                <input
                  type="date"
                  aria-label={(`${t(config.dateFilter.label)} ${t("to")}`)}
                  className="rounded-lg border border-zinc-300 bg-white px-2 py-1.5 text-sm"
                  value={dateTo}
                  onChange={(e) => setDateTo(e.target.value)}
                />
                {(dateFrom || dateTo) && (
                  <button
                    className="text-xs text-zinc-400 hover:text-zinc-600"
                    onClick={() => {
                      setDateFrom("")
                      setDateTo("")
                    }}
                  >
                    {t("Clear")}
                  </button>
                )}
              </div>
            )}
            <div className="relative ml-auto flex items-center gap-2">
              <button
                onClick={exportCsv}
                title={t("Download the current view as CSV (Excel-ready)")}
                aria-label={t("Export as CSV")}
                className="flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-sm text-zinc-500 hover:bg-zinc-50 hover:text-zinc-700"
              >
                <Download className="size-4" aria-hidden />
                {t("Export")}
              </button>
              <button
                onClick={() => setColsOpen((o) => !o)}
                title={t("Choose which columns this table shows")}
                aria-label={t("Configure table columns")}
                className="flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-sm text-zinc-500 hover:bg-zinc-50 hover:text-zinc-700"
              >
                <Columns3 className="size-4" aria-hidden />
                {t("Columns")}
              </button>
              {colsOpen && (
                <div className="absolute right-0 z-30 mt-1 w-56 rounded-xl border border-zinc-200 bg-white p-2 shadow-xl">
                  {config.columns.map((c) => (
                    <label
                      key={c.field}
                      className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-zinc-50"
                    >
                      <input
                        type="checkbox"
                        className="size-4 accent-brand-600"
                        checked={!hiddenCols.has(c.field)}
                        onChange={() => toggleCol(c.field)}
                      />
                      {t(c.label)}
                    </label>
                  ))}
                  <button
                    className="mt-1 w-full rounded-lg px-2 py-1 text-left text-xs text-zinc-400 hover:text-zinc-600"
                    onClick={() => setColsOpen(false)}
                  >
                    {t("Done")}
                  </button>
                </div>
              )}
            </div>
          </div>
        <div className="overflow-x-auto">
          {/* narrow screens scroll the table; its columns never squeeze into each other */}
          <table className="w-full table-fixed text-sm" style={{ minWidth: `${visibleCols.length * 7}rem` }}>
            <thead>
              <tr className="border-b border-zinc-200 text-left text-xs font-medium uppercase tracking-wider text-zinc-500">
                {visibleCols.map((c, i) => (
                  <th
                    key={c.field}
                    className={
                      "py-2 pr-4" + (i === 0 ? " w-[22%]" : "")
                    }
                  >
                    {t(c.label)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {rows.map((row) => (
                <tr
                  key={row.name}
                  className="cursor-pointer hover:bg-zinc-50"
                  onClick={() => openEdit(row)}
                >
                  {visibleCols.map((c) => (
                    <td
                      key={c.field}
                      className={
                        "truncate py-2.5 pr-4" +
                        (typeof row[c.field] === "number"
                          ? " text-right tabular-nums"
                          : "")
                      }
                    >
                      {c.statusCheck ? (
                        <Badge tone={row[c.field] ? "zinc" : "green"}>
                          {t((c.statusLabels ?? ["Active", "Disabled"])[row[c.field] ? 1 : 0])}
                        </Badge>
                      ) : fieldType(c.field) === "check" ? (
                        t(row[c.field] ? "Yes" : "No")
                      ) : fieldType(c.field) === "int" && typeof row[c.field] === "number" ? (
                        String(row[c.field])
                      ) : c.badge && row[c.field] ? (
                        <Badge
                          tone={BADGE_TONES[String(row[c.field])] ?? "zinc"}
                        >
                          {t(String(row[c.field]))}
                        </Badge>
                      ) : c.format === "unitCost" && typeof row[c.field] === "number" ? (
                        fmtUnitCost(row[c.field])
                      ) : c.format === "weekdays" ? (
                        formatWeekdays(row[c.field], lang, t("Every day"))
                      ) : (
                        linkLabel(c.field, row[c.field]) ?? cellValue((c.or && row[c.or]) || (c.zeroAsDash ? row[c.field] || null : row[c.field]), t)
                      )}
                    </td>
                  ))}
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <td
                    colSpan={config.columns.length}
                    className="py-6 text-sm text-zinc-400 sm:text-center"
                  >
                    {fetched ? t("Nothing here yet.") : error ? null : t("Loading…")}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {pageSize > 0 && (page > 0 || rows.length >= pageSize) && (
          <div className="mt-3 flex items-center justify-between text-sm text-zinc-500">
            <span>{t("Page {n}", { n: page + 1 })}</span>
            <div className="flex gap-2">
              <Button
                variant="outline"
                disabled={page === 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
              >
                {t("Prev")}
              </Button>
              <Button
                variant="outline"
                disabled={rows.length < pageSize}
                onClick={() => setPage((p) => p + 1)}
              >
                {t("Next")}
              </Button>
            </div>
          </div>
        )}
      </CardContent>

      {editing && (() => {
        const useDetail = editing !== "new" && !!config.detailPanel
        return (
        <Sheet
          wide
          title={
            editing === "new"
              ? (lang !== "en") ? t("New record in {section}", { section: t(config.title) }) : t("New {thing}", {
                  thing: t(config.title.replace(/s$/, "")),
                })
              : String((config.titleField && loaded?.[config.titleField]) || editing.name)
          }
          description={(useDetail ? undefined : config.description ? t(config.description) : undefined)}
          onClose={() => setEditing(null)}
          footer={
            useDetail ? undefined : (
            <div className="flex items-center justify-between">
              {editing !== "new" && config.allowDelete !== false ? (
                <Button
                  variant="ghost"
                  disabled={busy}
                  onClick={remove}
                  aria-label={t("Delete")}
                >
                  <Trash2 className="size-4 text-rose-500" aria-hidden />
                  {t("Delete")}
                </Button>
              ) : (
                <span />
              )}
              <div className="flex gap-2">
                <Button variant="outline" onClick={() => setEditing(null)}>
                  {t("Cancel")}
                </Button>
                <Button disabled={busy} onClick={save}>
                  {busy ? t("Saving…") : t("Save")}
                </Button>
              </div>
            </div>
            )
          }
        >
          {useDetail && config.detailPanel ? (
            <Suspense fallback={<p className="text-sm text-zinc-400">{t("Loading…")}</p>}>
              <config.detailPanel
                row={editing}
                reload={load}
                onClose={() => setEditing(null)}
              />
            </Suspense>
          ) : (
            <div className="space-y-4">
              <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
                {config.form.filter(spec => spec.dependsOn ? spec.dependsOn(draft) : true).map((spec) => {
                  const node = spec.type === "choice_groups" ? (
                    // a row of ticks, not one input: no <label> around it, or a click on any pill would hit the first
                    <div className="block sm:col-span-2">
                      <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t(spec.label)}</span>
                      <ChoiceGroupsField
                        outlet={typeof draft.outlet === "string" ? draft.outlet : undefined}
                        value={draft[spec.field]}
                        onChange={(rows) => setDraft((d) => ({ ...d, [spec.field]: rows }))}
                      />
                      {spec.hint && (
                        <span className="mt-1 block text-xs leading-relaxed text-zinc-400">{t(spec.hint)}</span>
                      )}
                    </div>
                  ) : spec.type === "switch" ? (
                    <div className="block">
                      <div className="flex items-center justify-between gap-4 border-y border-zinc-100 py-3">
                        <span className="text-sm text-zinc-800">{t(spec.label)}</span>
                        <FieldInput
                          spec={spec}
                          value={draft[spec.field]}
                          onChange={(v) => setDraft((d) => ({ ...d, [spec.field]: v }))}
                          linkOptions={linkOptions}
                          masterOptions={masterOptions}
                          t={t}
                          canBackdate={canBackdate}
                        />
                      </div>
                      {spec.hint && (
                        <span className="mt-1 block text-xs leading-relaxed text-zinc-400">
                          {t(spec.hint)}
                        </span>
                      )}
                    </div>
                  ) : (
                    // a field of several inputs cannot sit inside one <label>
                    <FieldWrap
                      as={spec.type === "recipe" ? "div" : "label"}
                      className={
                        "block" +
                        (spec.type === "check" || spec.type === "tags" || spec.type === "recipe"
                          ? " sm:col-span-2"
                          : "")
                      }
                    >
                      <span className="mb-1.5 block text-sm font-medium text-zinc-600">
                        {t(spec.label)}
                        {spec.required && <span className="text-rose-500"> *</span>}
                      </span>
                      <FieldInput
                        spec={spec}
                        value={draft[spec.field]}
                        onChange={(v) =>
                          setDraft((d) => ({ ...d, [spec.field]: v }))
                        }
                        linkOptions={linkOptions}
                        masterOptions={masterOptions}
                        t={t}
                        canBackdate={canBackdate}
                        locked={isLocked(spec, loaded)}
                        draft={draft}
                        recordName={editing === "new" ? undefined : String(editing.name)}
                      />
                      {spec.hint && spec.type !== "image" && (
                        <span className="mt-1 block text-xs leading-relaxed text-zinc-400">
                          {t(spec.hint)}
                        </span>
                      )}
                    </FieldWrap>
                  )
                  return spec.ownRow ? (
                    <div key={spec.field} className="sm:col-span-2">
                      <div className="sm:w-[calc(50%-0.625rem)]">{node}</div>
                    </div>
                  ) : (
                    <Fragment key={spec.field}>{node}</Fragment>
                  )
                })}
              </div>
              {editing !== "new" && config.extra && (
                <Suspense fallback={null}>
                  <config.extra row={editing} reload={load} />
                </Suspense>
              )}
              {error && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
                  {translate(error)}
                </div>
              )}
            </div>
          )}
        </Sheet>
        )
      })()}
    </Card>
  )
}
