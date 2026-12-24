/** Canonical English weekday tokens stored in the backend + locale-aware display labels. */

export const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const

export type WeekdayCode = (typeof WEEKDAYS)[number]

const WEEKDAY_UTC_MS: Record<WeekdayCode, number> = {
  mon: Date.UTC(2024, 0, 1), // Monday 2024-01-01
  tue: Date.UTC(2024, 0, 2),
  wed: Date.UTC(2024, 0, 3),
  thu: Date.UTC(2024, 0, 4),
  fri: Date.UTC(2024, 0, 5),
  sat: Date.UTC(2024, 0, 6),
  sun: Date.UTC(2024, 0, 7),
}

const FALLBACK_SHORT: Record<WeekdayCode, string> = {
  mon: "Mon",
  tue: "Tue",
  wed: "Wed",
  thu: "Thu",
  fri: "Fri",
  sat: "Sat",
  sun: "Sun",
}

const ALIASES: Record<string, WeekdayCode> = {
  mon: "mon",
  monday: "mon",
  lun: "mon",
  lunes: "mon",
  seg: "mon",
  segunda: "mon",
  "segunda-feira": "mon",
  "segunda feira": "mon",
  "2a": "mon",
  tue: "tue",
  tues: "tue",
  tuesday: "tue",
  mar: "tue",
  martes: "tue",
  ter: "tue",
  terca: "tue",
  "terca-feira": "tue",
  "terca feira": "tue",
  "3a": "tue",
  wed: "wed",
  wednesday: "wed",
  mie: "wed",
  mier: "wed",
  miercoles: "wed",
  qua: "wed",
  quarta: "wed",
  "quarta-feira": "wed",
  "quarta feira": "wed",
  "4a": "wed",
  thu: "thu",
  thur: "thu",
  thurs: "thu",
  thursday: "thu",
  jue: "thu",
  jueves: "thu",
  qui: "thu",
  quinta: "thu",
  "quinta-feira": "thu",
  "quinta feira": "thu",
  "5a": "thu",
  fri: "fri",
  friday: "fri",
  vie: "fri",
  viernes: "fri",
  sex: "fri",
  sexta: "fri",
  "sexta-feira": "fri",
  "sexta feira": "fri",
  "6a": "fri",
  sat: "sat",
  saturday: "sat",
  sab: "sat",
  sabado: "sat",
  sun: "sun",
  sunday: "sun",
  dom: "sun",
  domingo: "sun",
}

const WEEKEND_ALIASES = new Set(["weekend", "weekends", "fin de semana", "fines de semana", "fim de semana", "fds"])
const WEEKDAY_GROUP_ALIASES = new Set([
  "weekday",
  "weekdays",
  "entre semana",
  "dia de semana",
  "dias de semana",
  "dias uteis",
  "dia util",
  "dias habiles",
  "dia habil",
])
const ALL_DAYS_ALIASES = new Set(["all", "every day", "everyday", "todos", "todas", "todos los dias", "todos os dias", "*"])

function normalizeToken(raw: string): string {
  return raw
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .trim()
    .toLowerCase()
    .replace(/\s+/g, " ")
}

export function weekdayLabel(code: WeekdayCode, lang: string, style: "short" | "long" = "short"): string {
  try {
    const text = new Intl.DateTimeFormat(lang || "en", { weekday: style, timeZone: "UTC" }).format(
      new Date(WEEKDAY_UTC_MS[code]),
    )
    return style === "short" ? text.replace(/\.$/, "") : text
  } catch {
    return FALLBACK_SHORT[code]
  }
}

export function parseWeekdays(value: unknown): WeekdayCode[] {
  if (Array.isArray(value)) {
    return parseWeekdays(value.join(","))
  }
  const raw = String(value ?? "").trim()
  if (!raw) return []
  const tokens = raw.split(/[,;/|]+/).map(normalizeToken).filter(Boolean)
  if (!tokens.length) return []

  const matched = new Set<WeekdayCode>()
  for (const tok of tokens) {
    if (ALL_DAYS_ALIASES.has(tok)) return []
    if (WEEKEND_ALIASES.has(tok)) {
      matched.add("sat")
      matched.add("sun")
    } else if (WEEKDAY_GROUP_ALIASES.has(tok)) {
      matched.add("mon")
      matched.add("tue")
      matched.add("wed")
      matched.add("thu")
      matched.add("fri")
    } else if (ALIASES[tok]) {
      matched.add(ALIASES[tok])
    } else if (!tok.includes("-") && tok.length >= 3 && ALIASES[tok.slice(0, 3)]) {
      matched.add(ALIASES[tok.slice(0, 3)])
    }
  }
  if (matched.size === 0 || matched.size === WEEKDAYS.length) return []
  return WEEKDAYS.filter((d) => matched.has(d))
}

export function serializeWeekdays(selected: WeekdayCode[]): string {
  const set = new Set(selected)
  const ordered = WEEKDAYS.filter((d) => set.has(d))
  if (ordered.length === 0 || ordered.length === WEEKDAYS.length) return ""
  return ordered.join(", ")
}

export function formatWeekdays(value: unknown, lang: string, everyDayLabel: string): string {
  const parsed = parseWeekdays(value)
  if (parsed.length === 0 || parsed.length === WEEKDAYS.length) return everyDayLabel
  return parsed.map((d) => weekdayLabel(d, lang, "short")).join(", ")
}
