/*  Extensions: every phone number of the hotel - a room's, a staff member's,
    a department's. Whoever manages phones adds and changes them, makes the
    room extensions in one go and reads or renews a device password. Backend:
    kamra.phones extensions, save_extension, room_extensions, delete_extension,
    extension_secret. */

import { useCallback, useEffect, useState } from "react"
import { ArrowDown, ArrowUp, Copy, Check, Eye, KeyRound, Plus, X } from "lucide-react"

import { Badge } from "../../components/ui/badge"
import { Button } from "../../components/ui/button"
import { DataTable, type Column } from "../../components/ui/data-table"
import { Sheet } from "../../components/ui/sheet"
import { Switch } from "../../components/ui/switch"
import { getCurrentProperty } from "../../lib/api"
import { useT } from "../../lib/i18n"
import { usePhonePerms } from "../../lib/phonePerms"
import { listResource, serverError } from "../../lib/resource"
import { listStaff } from "../settings/api"
import {
  ErrorNote, Field, LEVELS, Notice, PageHeader, SwitchRow, inputCls, phones, say, useLive, useMoment, usePhoneLabels,
} from "./shared"

interface Ext {
  name: string
  extension: string
  kind: string
  label: string | null
  room: string | null
  room_number: string | null
  user: string | null
  enabled: number
  call_permission: string | null
  ring_strategy: string | null
  guest_name: string | null
  apply_ok: number
  apply_message: string | null
  last_applied_at: string | null
  members: string[]
}

const LIVE = ["Phone Extension"]
const KINDS = ["Room", "Staff", "Department"]
const RINGS = ["Ring all", "In order"]

export default function PhoneExtensions() {
  const { t, tn } = useT()
  const L = usePhoneLabels()
  const perms = usePhonePerms()
  const moment = useMoment()
  const [rows, setRows] = useState<Ext[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ text: string; tone?: "amber" } | null>(null)
  const [editing, setEditing] = useState<Ext | "new" | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    phones<Ext[]>("extensions")
      .then((r) => {
        setRows(r)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [])
  useLive(load, LIVE)

  async function makeRoomExtensions() {
    if (!window.confirm(t("Make a phone extension for every room that has none? Its number is the room number."))) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const out = await phones<{ made: string[]; skipped: string[] }>("room_extensions")
      const made = tn(out.made.length, "{n} room extension made.", "{n} room extensions made.")
      setNotice(
        out.skipped.length
          ? { text: `${made} ${t("Not made, because the room number is not only digits or is taken: {list}.", { list: out.skipped.join(", ") })}`, tone: "amber" }
          : { text: made },
      )
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  const columns: Column<Ext>[] = [
    { key: "extension", label: t("Extension"), align: "left", render: (r) => <span className="font-semibold tabular-nums">{r.extension}</span> },
    { key: "kind", label: t("Kind"), align: "left", value: (r) => say(L.kind, r.kind), render: (r) => say(L.kind, r.kind) },
    {
      key: "label", label: t("Name, room or user"), align: "left",
      value: (r) => r.label || r.room_number || r.user || "",
      render: (r) => (
        <div>
          {r.label && <p className="font-medium">{r.label}</p>}
          {r.kind === "Room" && r.room_number && <p className={r.label ? "text-xs text-zinc-500" : "font-medium"}>{t("Room {n}", { n: r.room_number })}</p>}
          {r.kind === "Room" && r.guest_name && <p className="text-xs text-zinc-500">{r.guest_name}</p>}
          {r.kind === "Staff" && r.user && <p className={r.label ? "text-xs text-zinc-500" : "font-medium"}>{r.user}</p>}
        </div>
      ),
    },
    {
      key: "members", label: t("Members"), align: "left", value: (r) => r.members.join(", "),
      render: (r) => (r.kind === "Department" ? (
        <span className="tabular-nums">
          {r.members.length ? r.members.join(", ") : "-"}
          {r.members.length > 1 && <span className="ms-1 text-xs text-zinc-500">({say(L.ring, r.ring_strategy ?? RINGS[0])})</span>}
        </span>
      ) : null),
    },
    {
      key: "call_permission", label: t("Call permission"), align: "left", value: (r) => say(L.level, r.call_permission),
      render: (r) => (r.kind === "Department" ? null : say(L.level, r.call_permission) || "-"),
    },
    {
      key: "apply_ok", label: t("Phone system"), align: "left", value: (r) => (r.enabled ? r.apply_ok : -1),
      render: (r) =>
        !r.enabled ? (
          <Badge tone="zinc">{t("Switched off")}</Badge>
        ) : r.apply_ok ? (
          <Badge tone="green" >{t("Applied")}</Badge>
        ) : r.last_applied_at ? (
          <span title={r.apply_message ?? undefined}>
            <Badge tone="rose">{t("Not applied")}</Badge>
            <span className="mt-1 block text-xs text-zinc-500">{moment(r.last_applied_at)}</span>
          </span>
        ) : (
          <Badge tone="zinc">{t("Not sent yet")}</Badge>
        ),
    },
  ]

  return (
    <div className="space-y-4">
      <PageHeader
        title={t("Extensions")}
        description={t("The phone numbers of the hotel: rooms, staff and departments.")}
      >
        {perms.manage && (
          <>
            <Button variant="outline" disabled={busy} onClick={makeRoomExtensions}>
              {busy ? t("Making…") : t("Make room extensions")}
            </Button>
            <Button onClick={() => setEditing("new")}>
              <Plus className="size-4" aria-hidden />
              {t("Add extension")}
            </Button>
          </>
        )}
      </PageHeader>

      <ErrorNote error={error} />
      {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}

      <div className="rounded-xl border border-zinc-200 bg-white p-3 shadow-sm">
        {!rows ? (
          !error && <p className="py-8 text-center text-sm text-zinc-400">{t("Loading…")}</p>
        ) : (
          <DataTable
            id="phones-extensions"
            exportName="extensions"
            columns={columns}
            rows={rows}
            rowKey={(r) => r.name}
            pageSize={50}
            onRowClick={perms.manage ? setEditing : undefined}
            empty={t("No extensions yet.")}
          />
        )}
      </div>

      {editing && rows && (
        <ExtensionSheet
          ext={editing === "new" ? null : editing}
          known={rows.filter((r) => r.kind !== "Department")}
          onClose={() => setEditing(null)}
          onDone={(message) => {
            setEditing(null)
            setNotice(message ? { text: message, tone: "amber" } : null)
            load()
          }}
        />
      )}
    </div>
  )
}

/** Add or change one extension: the fields follow its kind. */
function ExtensionSheet(props: { ext: Ext | null; known: Ext[]; onClose: () => void; onDone: (message: string | null) => void }) {
  const { t } = useT()
  const L = usePhoneLabels()
  const ext = props.ext
  const [kind, setKind] = useState(ext?.kind ?? KINDS[0])
  const [number, setNumber] = useState(ext?.extension ?? "")
  const [label, setLabel] = useState(ext?.label ?? "")
  const [room, setRoom] = useState(ext?.room ?? "")
  const [user, setUser] = useState(ext?.user ?? "")
  const [level, setLevel] = useState(ext?.call_permission || LEVELS[LEVELS.length - 1])
  const [ring, setRing] = useState(ext?.ring_strategy || RINGS[0])
  const [members, setMembers] = useState<string[]>(ext?.members ?? [])
  const [member, setMember] = useState("")
  const [enabled, setEnabled] = useState(ext ? !!ext.enabled : true)
  const [rooms, setRooms] = useState<{ name: string; number: string }[]>([])
  const [staff, setStaff] = useState<{ user: string; name: string }[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // the room list, and (for those who may see it) the staff list; a person typed
  // in by hand still works when the list is not there
  useEffect(() => {
    listResource("Room", {
      fields: ["name", "room_number"],
      filters: [["property", "=", getCurrentProperty()]],
      orderBy: "room_number asc",
      limit: 1000,
    })
      .then((r) => setRooms(r.map((x) => ({ name: x.name, number: String(x.room_number ?? x.name) }))))
      .catch((e) => setError(serverError(e)))
    listStaff()
      .then((r) => setStaff(r.filter((s) => s.enabled).map((s) => ({ user: s.user, name: s.full_name }))))
      .catch(() => setStaff([]))
  }, [])

  const addMember = () => {
    const m = member.trim()
    if (m && !members.includes(m) && m !== number.trim()) setMembers([...members, m])
    setMember("")
  }
  const move = (i: number, by: number) => {
    const next = [...members]
    ;[next[i], next[i + by]] = [next[i + by], next[i]]
    setMembers(next)
  }

  const ready = !!number.trim() && (kind === "Room" ? !!room : kind === "Staff" ? !!user.trim() : !!label.trim())

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await phones("save_extension", {
        phone_extension: ext?.name,
        values: {
          extension: number.trim(),
          kind,
          enabled: enabled ? 1 : 0,
          ...(kind === "Room" ? { room } : {}),
          ...(kind === "Staff" ? { user: user.trim(), label: label.trim(), call_permission: level } : {}),
          ...(kind === "Department" ? { label: label.trim(), ring_strategy: ring, members } : {}),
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
    if (!ext || !window.confirm(t("Delete extension {n}? Its phone stops working.", { n: ext.extension }))) return
    setBusy(true)
    setError(null)
    try {
      const out = await phones<{ ok: boolean; message: string }>("delete_extension", { phone_extension: ext.name })
      props.onDone(out.ok ? null : t("Deleted in Kamra, but the phone system did not remove it: {message}", { message: out.message || t("no reason given") }))
    } catch (e) {
      setError(serverError(e))
      setBusy(false)
    }
  }

  return (
    <Sheet
      title={ext ? t("Extension {n}", { n: ext.extension }) : t("Add extension")}
      description={ext ? say(L.kind, ext.kind) : t("A room, a staff member or a department.")}
      onClose={props.onClose}
      footer={
        <div className="flex items-center justify-between gap-2">
          {ext ? (
            <Button variant="ghost" className="text-rose-700" disabled={busy} onClick={remove}>
              {t("Delete")}
            </Button>
          ) : <span />}
          <div className="flex gap-2">
            <Button variant="outline" onClick={props.onClose}>
              {t("Cancel")}
            </Button>
            <Button disabled={busy || !ready} onClick={save}>
              {busy ? t("Saving…") : t("Save")}
            </Button>
          </div>
        </div>
      }
    >
      <div className="space-y-4">
        <ErrorNote error={error} />
        {!ext && (
          <Field label={t("Kind")}>
            <select className={inputCls} value={kind} onChange={(e) => setKind(e.target.value)}>
              {KINDS.map((k) => (
                <option key={k} value={k}>{say(L.kind, k)}</option>
              ))}
            </select>
          </Field>
        )}
        <Field label={t("Extension")} hint={t("The number people dial.")}>
          <input
            className={inputCls}
            inputMode="numeric"
            value={number}
            onChange={(e) => setNumber(e.target.value)}
            autoFocus
          />
        </Field>

        {kind === "Room" && (
          <Field label={t("Room")}>
            <select className={inputCls} value={room} onChange={(e) => setRoom(e.target.value)}>
              <option value="" />
              {rooms.map((r) => (
                <option key={r.name} value={r.name}>{r.number}</option>
              ))}
            </select>
          </Field>
        )}

        {kind === "Staff" && (
          <>
            <Field label={t("User")} hint={t("The staff member's sign-in, for example name@hotel.com.")}>
              <input className={inputCls} list="phones-staff" value={user} onChange={(e) => setUser(e.target.value)} />
              <datalist id="phones-staff">
                {staff.map((s) => (
                  <option key={s.user} value={s.user}>{s.name}</option>
                ))}
              </datalist>
            </Field>
            <Field label={t("Name")} hint={t("Shown on calls from this phone. Empty shows the number.")}>
              <input className={inputCls} value={label} onChange={(e) => setLabel(e.target.value)} />
            </Field>
            <Field label={t("Call permission")}>
              <select className={inputCls} value={level} onChange={(e) => setLevel(e.target.value)}>
                {LEVELS.map((l) => (
                  <option key={l} value={l}>{say(L.level, l)}</option>
                ))}
              </select>
            </Field>
          </>
        )}

        {kind === "Department" && (
          <>
            <Field label={t("Name")} hint={t("For example: Housekeeping.")}>
              <input className={inputCls} value={label} onChange={(e) => setLabel(e.target.value)} />
            </Field>
            <Field label={t("When it is called")}>
              <select className={inputCls} value={ring} onChange={(e) => setRing(e.target.value)}>
                {RINGS.map((r) => (
                  <option key={r} value={r}>{say(L.ring, r)}</option>
                ))}
              </select>
            </Field>
            <div>
              <span className="mb-1.5 block text-sm font-medium text-zinc-600">{t("Members")}</span>
              {members.length > 0 && (
                <ul className="mb-2 divide-y divide-zinc-100 rounded-lg border border-zinc-200">
                  {members.map((m, i) => (
                    <li key={m} className="flex items-center gap-2 px-3 py-1.5 text-sm">
                      <span className="tabular-nums font-medium">{m}</span>
                      <span className="min-w-0 flex-1 truncate text-xs text-zinc-500">
                        {props.known.find((k) => k.extension === m)?.label}
                      </span>
                      {ring === "In order" && (
                        <>
                          <Button variant="ghost" className="px-1.5 py-1" disabled={i === 0} aria-label={t("Move up")} onClick={() => move(i, -1)}>
                            <ArrowUp className="size-4" aria-hidden />
                          </Button>
                          <Button variant="ghost" className="px-1.5 py-1" disabled={i === members.length - 1} aria-label={t("Move down")} onClick={() => move(i, 1)}>
                            <ArrowDown className="size-4" aria-hidden />
                          </Button>
                        </>
                      )}
                      <Button variant="ghost" className="px-1.5 py-1" aria-label={t("Remove")} onClick={() => setMembers(members.filter((x) => x !== m))}>
                        <X className="size-4" aria-hidden />
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
              <div className="flex gap-2">
                <input
                  className={inputCls}
                  list="phones-known"
                  inputMode="numeric"
                  value={member}
                  placeholder={t("An extension number")}
                  aria-label={t("An extension number")}
                  onChange={(e) => setMember(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault()
                      addMember()
                    }
                  }}
                />
                <datalist id="phones-known">
                  {props.known.map((k) => (
                    <option key={k.name} value={k.extension}>{k.label ?? k.guest_name ?? ""}</option>
                  ))}
                </datalist>
                <Button variant="outline" disabled={!member.trim()} onClick={addMember}>
                  {t("Add")}
                </Button>
              </div>
              <p className="mt-1 text-xs text-zinc-500">
                {ring === "In order" ? t("They ring one after the other, in this order.") : t("They all ring at once.")}
              </p>
            </div>
          </>
        )}

        <SwitchRow label={t("On")} hint={t("A switched off extension does not work.")}>
          <Switch on={enabled} label={t("On")} onToggle={() => setEnabled(!enabled)} />
        </SwitchRow>

        {ext && (ext.kind === "Room" || ext.kind === "Staff") && <DevicePassword ext={ext} />}
      </div>
    </Sheet>
  )
}

/** The password a phone or softphone signs in with. Shown on request only
 *  (it is logged); a new one signs every device of the extension out. */
function DevicePassword({ ext }: { ext: Ext }) {
  const { t } = useT()
  const [password, setPassword] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function fetchPassword(renew: boolean) {
    if (renew && !window.confirm(t("Make a new password? Every phone on extension {n} is signed out until it gets the new one.", { n: ext.extension }))) return
    setBusy(true)
    setError(null)
    setCopied(false)
    try {
      const out = await phones<{ password: string }>("extension_secret", { phone_extension: ext.name, new: renew ? 1 : 0 })
      setPassword(out.password)
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="space-y-3 rounded-lg border border-zinc-200 p-3">
      <div>
        <h3 className="text-sm font-semibold text-zinc-800">{t("Phone password")}</h3>
        <p className="text-xs text-zinc-500">{t("To set up a phone or softphone on this extension. Each time it is shown is recorded.")}</p>
      </div>
      <ErrorNote error={error} />
      {password && (
        <div className="flex items-stretch gap-2">
          <code className="flex-1 overflow-x-auto rounded-md bg-zinc-100 px-3 py-2 font-mono text-xs text-zinc-800">{password}</code>
          <Button
            variant="outline"
            onClick={() => {
              void navigator.clipboard?.writeText(password)
              setCopied(true)
            }}
          >
            {copied ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />}
            {copied ? t("Copied") : t("Copy")}
          </Button>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {password ? (
          <Button variant="ghost" onClick={() => setPassword(null)}>
            {t("Hide")}
          </Button>
        ) : (
          <Button variant="outline" disabled={busy} onClick={() => fetchPassword(false)}>
            <Eye className="size-4" aria-hidden />
            {t("Show password")}
          </Button>
        )}
        <Button variant="outline" disabled={busy} onClick={() => fetchPassword(true)}>
          <KeyRound className="size-4" aria-hidden />
          {t("New password")}
        </Button>
      </div>
    </section>
  )
}
