/** What people read in place of a linked record's ID. An ID is not always
 *  readable: a Room is "PROPERTY-101" and a Room Type "PROPERTY-CODE". */
type Row = Record<string, unknown>
export type Opt = { value: string; label: string }

export interface ColumnValueSpec {
  field: string
  /** Another field shown in this column's place when it holds a value. */
  or?: string
  /** For a link: the field of the linked record shown instead of its ID. */
  linkField?: string
}

const linked = (c: ColumnValueSpec) => `${c.field}__${c.linkField}`

/** The fields a list asks the server for to fill these columns. */
export function columnFields(columns: ColumnValueSpec[]): string[] {
  return Array.from(new Set(["name", ...columns.flatMap((c) => [
    c.field,
    ...(c.linkField ? [`${c.field}.${c.linkField} as ${linked(c)}`] : []),
    ...(c.or ? [c.or] : []),
  ])]))
}

/** What a column shows for a row, in the table and in the export. */
export function columnValue(c: ColumnValueSpec, row: Row): unknown {
  return (c.or && row[c.or]) || (c.linkField && row[linked(c)]) || row[c.field]
}

/** What a dropdown shows for a linked record. Add a doctype here when its ID
 *  is a code. */
export const LINK_LABELS: Record<string, { fields: string[]; label: (x: Row) => string }> = {
  Room: {
    fields: ["property", "room_number"],
    label: (x) => String(x.room_number || x.name),
  },
  "Room Type": {
    fields: ["property", "room_type_name", "room_type_code"],
    label: (x) => (x.room_type_name ? `${x.room_type_name} (${x.room_type_code})` : String(x.name)),
  },
}

/** The options of a link, labelled; the property is named only when the list
 *  holds records of more than one. */
export function linkOpts(doctype: string, rows: Row[]): Opt[] {
  const l = LINK_LABELS[doctype]
  if (!l) return rows.map((x) => ({ value: String(x.name), label: String(x.name) }))
  const many = new Set(rows.map((x) => x.property)).size > 1
  return rows.map((x) => ({
    value: String(x.name),
    label: (many && x.property ? `${x.property} - ` : "") + l.label(x),
  }))
}
