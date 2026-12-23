/*  Room Assets: the hotel's own rooms x items sheet, laid out like the
    checklist a hotel keeps in Excel - rooms down the side, items across the
    top under their groups. Adding an item says where it goes: every room of
    a room type, or single rooms, and how many. A room is on the sheet once it
    holds items. Only an admin (Property configure) changes counts, adds
    items, takes a room off or imports; everyone else sees the sheet
    read-only. Housekeeping checks the rooms whose guests leave today
    (the list at the top) or any room by tapping it. A red cell is an item the
    room's last count found short. Everything goes through kamra.room_assets. */

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Check, LogOut, Plus, RefreshCw, Save, Trash2, Upload, X } from "lucide-react"

import { call, getCurrentProperty, serverError } from "../lib/api"
import { useT, t as translate, uiDateLocale } from "../lib/i18n"
import { cn } from "../lib/utils"
import {
  assetSheet,
  groupItems,
  importAssetSheet,
  type AssetItem,
  type AssetSheet,
} from "../lib/roomAssets"
import { Button } from "../components/ui/button"
import { Sheet } from "../components/ui/sheet"
import { RoomCount } from "../components/RoomCount"

type Row = { name: string; group: string; quantity: string }
type Editing = {
  item?: AssetItem
  name: string
  group: string
  /** adding: several items at once, each with its group and how many */
  rows: Row[]
  /** where the item goes: every room of a room type, or rooms picked */
  mode: "type" | "rooms"
  roomType: string
  rooms: string[]
  quantity: string
}

const key = (room: string, item: string) => `${room}|${item}`

export default function RoomAssets() {
  const { t, tn } = useT()
  const [data, setData] = useState<AssetSheet | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState<Editing | null>(null)
  const [counting, setCounting] = useState<{ room: string; number: string } | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const load = useCallback(() => {
    assetSheet(getCurrentProperty())
      .then((d) => {
        setData(d)
        setError(null)
      })
      .catch((e) => setError(serverError(e)))
  }, [])

  useEffect(load, [load])

  const groups = useMemo(() => groupItems(data?.items ?? []), [data])
  const ordered = groups.flatMap((g) => g.items)
  const groupNames = groups.map((g) => g.group).filter(Boolean)

  const changes = Object.entries(drafts)
    .map(([k, v]) => {
      const [room, item] = k.split("|")
      const n = v.trim() === "" ? 0 : Number(v)
      return { room, item, quantity: n, ok: Number.isInteger(n) && n >= 0 && n <= 999 }
    })
    .filter((c) => c.quantity !== (data?.quantities[c.room]?.[c.item] ?? 0) || !c.ok)
  const badDraft = changes.some((c) => !c.ok)

  async function run(fn: () => Promise<unknown>, done?: string) {
    setBusy(true)
    setNotice(null)
    setError(null)
    try {
      await fn()
      if (done) setNotice(done)
      load()
      return true
    } catch (e) {
      setError(serverError(e))
      return false
    } finally {
      setBusy(false)
    }
  }

  async function saveCells() {
    const ok = await run(
      () =>
        call("kamra.room_assets.set_room_assets", {
          property: getCurrentProperty(),
          changes: changes.map(({ room, item, quantity }) => ({ room, item, quantity })),
        }),
      t("Saved."),
    )
    if (ok) setDrafts({})
  }

  const newItem = (): Editing => ({
    name: "",
    group: "",
    rows: [{ name: "", group: "", quantity: "1" }],
    mode: "type",
    roomType: "",
    rooms: [],
    quantity: "1",
  })
  const filled = (e: Editing) => e.rows.filter((r) => r.name.trim())
  const setRow = (i: number, patch: Partial<Row>) =>
    setEditing((e) => (e ? { ...e, rows: e.rows.map((r, j) => (j === i ? { ...r, ...patch } : r)) } : e))
  const placing = (e: Editing) => (e.mode === "type" ? !!e.roomType : e.rooms.length > 0)

  async function saveItem() {
    if (!editing) return
    const place = placing(editing)
    const where = {
      room_type: place && editing.mode === "type" ? editing.roomType : null,
      rooms: place && editing.mode === "rooms" ? editing.rooms : null,
    }
    if (!editing.item) {
      const rows = filled(editing)
      const ok = await run(
        () =>
          call("kamra.room_assets.add_asset_items", {
            property: getCurrentProperty(),
            items: rows.map((r) => ({ item_name: r.name, group_name: r.group, quantity: r.quantity })),
            ...where,
          }),
        tn(rows.length, "Added {n} item.", "Added {n} items."),
      )
      if (ok) setEditing(null)
      return
    }
    const ok = await run(() =>
      call("kamra.room_assets.save_asset_item", {
        property: getCurrentProperty(),
        item_name: editing.name,
        group_name: editing.group,
        item: editing.item?.name ?? null,
        room_type: place && editing.mode === "type" ? editing.roomType : null,
        rooms: place && editing.mode === "rooms" ? editing.rooms : null,
        quantity: place ? editing.quantity : null,
      }),
    )
    if (ok) setEditing(null)
  }

  async function removeItem() {
    if (!editing?.item) return
    if (!confirm(t("Remove {item} from every room? Past counts keep it.", { item: editing.item.item_name }))) return
    const ok = await run(() => call("kamra.room_assets.remove_asset_item", { item: editing.item!.name }))
    if (ok) setEditing(null)
  }

  async function removeRoom(room: string, num: string) {
    if (!confirm(t("Take room {num} off the sheet? Its counts here are deleted; past counts are kept.", { num })))
      return
    await run(() => call("kamra.room_assets.remove_asset_room", { room }))
  }

  async function importFile(file: File | undefined) {
    if (!file) return
    setBusy(true)
    setNotice(null)
    setError(null)
    try {
      const out = await importAssetSheet(getCurrentProperty(), file)
      setNotice(
        t("Imported {items} items ({new} new) for {rooms} rooms.", {
          items: out.items,
          new: out.new_items,
          rooms: out.rooms,
        }) +
          (out.unknown_rooms.length
            ? " " + t("Rooms not found here: {rooms}.", { rooms: out.unknown_rooms.join(", ") })
            : ""),
      )
      setDrafts({})
      load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  if (!data)
    return error ? (
      <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>
    ) : (
      <p className="py-10 text-center text-zinc-400">{t("Loading…")}</p>
    )

  const roomsShort = Object.values(data.last_count).filter((c) => Object.keys(c.short).length).length
  const leaving = new Set(data.to_count.filter((r) => !r.counted).map((r) => r.room))

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">{t("Room Assets")}</h1>
          <p className="text-sm text-zinc-500">
            {data.can_edit
              ? t("How many of each item every room has. Change a number, add items, or tap a room to count it.")
              : t("How many of each item every room has. Only an admin changes this list. Tap a room to check it after the guest leaves.")}
          </p>
          {data.can_edit && (
            <a className="text-sm font-medium text-brand-700 underline" href="/kamra/settings/housekeeping">
              {t("Require a room check before check-out")}
            </a>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {data.can_edit && (
            <>
              <Button variant="outline" disabled={busy} onClick={() => setEditing(newItem())}>
                <Plus className="size-4" aria-hidden />
                {t("Add items")}
              </Button>
              <Button variant="outline" disabled={busy} onClick={() => fileRef.current?.click()}>
                <Upload className="size-4" aria-hidden />
                {t("Import Excel")}
              </Button>
              <input
                ref={fileRef}
                type="file"
                hidden
                accept=".xlsx,.xlsm,.csv"
                onChange={(e) => {
                  void importFile(e.target.files?.[0])
                  e.target.value = ""
                }}
              />
            </>
          )}
          <Button variant="outline" onClick={load}>
            <RefreshCw className="size-4" aria-hidden />
            {t("Refresh")}
          </Button>
          {data.can_edit && changes.length > 0 && (
            <Button disabled={busy || badDraft} onClick={saveCells}>
              <Save className="size-4" aria-hidden />
              {tn(changes.length, "Save {n} change", "Save {n} changes")}
            </Button>
          )}
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-700">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-800">{notice}</div>
      )}

      {data.to_count.length > 0 && (
        <section className="rounded-xl border border-violet-200 bg-violet-50/60 p-3">
          <h2 className="mb-2 flex items-center gap-2 text-sm font-semibold text-violet-900">
            <LogOut className="size-4" aria-hidden />
            {t("Guests leaving today - count these rooms")}
          </h2>
          <div className="flex flex-wrap gap-2">
            {data.to_count.map((r) => (
              <button
                key={r.reservation}
                onClick={() => setCounting({ room: r.room, number: r.room_number })}
                className={cn(
                  "flex items-center gap-2 rounded-lg border px-3 py-1.5 text-sm",
                  r.counted
                    ? "border-emerald-200 bg-white text-emerald-800"
                    : "border-violet-300 bg-white font-medium text-violet-900 hover:bg-violet-100",
                )}
              >
                <span className="font-semibold tabular-nums">{r.room_number}</span>
                {r.guest_name && <span className="text-xs text-zinc-500">{r.guest_name}</span>}
                <span className="text-xs">
                  {r.counted ? (
                    <span className="inline-flex items-center gap-0.5">
                      <Check className="size-3" aria-hidden />
                      {t("counted")}
                    </span>
                  ) : r.left ? (
                    t("left - count now")
                  ) : (
                    t("to count")
                  )}
                </span>
              </button>
            ))}
          </div>
        </section>
      )}

      {badDraft && <p className="text-sm text-rose-700">{t("Type whole numbers from 0 to 999.")}</p>}
      {roomsShort > 0 && (
        <p className="text-sm text-rose-700">
          {tn(roomsShort, "{n} room's last count found items missing (red).", "{n} rooms' last counts found items missing (red).")}
        </p>
      )}

      {!data.items.length || !data.rooms.length ? (
        <div className="rounded-xl border border-dashed border-zinc-300 p-8 text-center text-sm text-zinc-500">
          {data.can_edit
            ? t("No items yet. Add an item and pick the room type or rooms it goes in, or import your Excel checklist.")
            : t("No room items are listed yet. An admin adds them here.")}
        </div>
      ) : (
        <div className="overflow-auto rounded-xl border border-zinc-200 bg-white" style={{ maxHeight: "70vh" }}>
          <table className="border-separate border-spacing-0 text-sm">
            <thead className="sticky top-0 z-20 bg-zinc-50">
              <tr>
                <th rowSpan={2} className="sticky left-0 z-30 border-b border-r border-zinc-200 bg-zinc-50 px-3 py-2 text-left">
                  {t("Room")}
                </th>
                {groups.map((g) => (
                  <th
                    key={g.group || "-"}
                    colSpan={g.items.length}
                    className="border-b border-r border-zinc-200 px-2 py-1.5 text-center text-xs font-semibold uppercase tracking-wide text-zinc-600"
                  >
                    {g.group || t("Other items")}
                  </th>
                ))}
              </tr>
              <tr>
                {ordered.map((i) => (
                  <th key={i.name} className="border-b border-r border-zinc-200 px-1 py-1.5 align-bottom font-medium text-zinc-700">
                    {data.can_edit ? (
                      <button
                        className="w-20 whitespace-normal break-words text-xs hover:text-brand-700 hover:underline"
                        title={t("Rename, move, put in more rooms or remove")}
                        onClick={() =>
                          setEditing({ ...newItem(), item: i, name: i.item_name, group: i.group_name || "" })
                        }
                      >
                        {i.item_name}
                      </button>
                    ) : (
                      <span className="block w-20 whitespace-normal break-words text-xs">{i.item_name}</span>
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rooms.map((r) => {
                const last = data.last_count[r.name]
                const short = last?.short ?? {}
                return (
                  <tr key={r.name}>
                    <th className="sticky left-0 z-10 border-b border-r border-zinc-200 bg-white px-2 py-1 text-left">
                      <div className="flex items-center gap-1">
                        <button
                          className="flex flex-col items-start rounded px-1 hover:bg-brand-50"
                          onClick={() => setCounting({ room: r.name, number: r.room_number })}
                          title={t("Count this room")}
                        >
                          <span className={cn("font-semibold tabular-nums", Object.keys(short).length > 0 && "text-rose-700")}>
                            {r.room_number}
                          </span>
                          <span className={cn("whitespace-nowrap text-[10px] font-normal", leaving.has(r.name) ? "text-violet-700" : "text-zinc-400")}>
                            {leaving.has(r.name)
                              ? t("leaving today")
                              : last
                                ? new Date(last.counted_on.replace(" ", "T")).toLocaleDateString(uiDateLocale(), {
                                    day: "numeric",
                                    month: "short",
                                  })
                                : t("not counted")}
                          </span>
                        </button>
                        {data.can_edit && (
                          <button
                            className="ml-auto rounded p-1 text-zinc-300 hover:bg-rose-50 hover:text-rose-600"
                            aria-label={t("Take room {num} off the sheet", { num: r.room_number })}
                            title={t("Take room {num} off the sheet", { num: r.room_number })}
                            disabled={busy}
                            onClick={() => removeRoom(r.name, r.room_number)}
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        )}
                      </div>
                    </th>
                    {ordered.map((i) => {
                      const saved = data.quantities[r.name]?.[i.name] ?? 0
                      const k = key(r.name, i.name)
                      const missing = short[i.name]
                      return (
                        <td
                          key={i.name}
                          className={cn(
                            "border-b border-r border-zinc-100 p-0.5 text-center tabular-nums",
                            !!missing && "bg-rose-100",
                          )}
                          title={missing ? t("{n} missing on the last count", { n: missing }) : undefined}
                        >
                          {data.can_edit ? (
                            <input
                              inputMode="numeric"
                              aria-label={`${r.room_number} ${i.item_name}`}
                              className={cn(
                                "w-12 rounded border border-transparent bg-transparent px-1 py-0.5 text-center hover:border-zinc-300 focus:border-brand-500 focus:bg-white",
                                k in drafts && "border-amber-400 bg-amber-50",
                                !!missing && "font-semibold text-rose-700",
                                !saved && !(k in drafts) && "text-zinc-300",
                              )}
                              value={drafts[k] ?? String(saved)}
                              onChange={(e) => setDrafts((d) => ({ ...d, [k]: e.target.value.replace(/[^\d]/g, "") }))}
                            />
                          ) : (
                            <span className={cn(missing ? "font-semibold text-rose-700" : !saved && "text-zinc-300")}>
                              {saved}
                            </span>
                          )}
                        </td>
                      )
                    })}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {editing && (
        <Sheet
          title={editing.item ? translate("Edit item") : translate("Add items")}
          onClose={() => setEditing(null)}
          footer={
            <div className="flex w-full items-center gap-2">
              {editing.item && (
                <Button variant="ghost" className="text-rose-700" disabled={busy} onClick={removeItem}>
                  {t("Remove")}
                </Button>
              )}
              <Button
                className="ml-auto"
                disabled={
                  busy ||
                  (editing.item
                    ? !editing.name.trim() || (placing(editing) && editing.quantity.trim() === "")
                    : !filled(editing).length ||
                      !placing(editing) ||
                      filled(editing).some((r) => r.quantity.trim() === ""))
                }
                onClick={saveItem}
              >
                {t("Save")}
              </Button>
            </div>
          }
        >
          <div className="space-y-4 text-sm">
            {!editing.item ? (
              <div className="space-y-2">
                <div className="grid grid-cols-[1fr_1fr_4rem_1.5rem] gap-2 text-xs font-medium text-zinc-600">
                  <span>{t("Item")}</span>
                  <span>{t("Group")}</span>
                  <span>{t("How many")}</span>
                  <span />
                </div>
                {editing.rows.map((r, i) => (
                  <div key={i} className="grid grid-cols-[1fr_1fr_4rem_1.5rem] items-center gap-2">
                    <input
                      autoFocus={i === editing.rows.length - 1}
                      className="min-w-0 rounded-lg border border-zinc-300 px-2 py-1.5"
                      placeholder={t("e.g. Iron box")}
                      aria-label={t("Item")}
                      value={r.name}
                      onChange={(e) => setRow(i, { name: e.target.value })}
                    />
                    <input
                      list="room-asset-groups"
                      className="min-w-0 rounded-lg border border-zinc-300 px-2 py-1.5"
                      placeholder={t("e.g. Bathroom")}
                      aria-label={t("Group")}
                      value={r.group}
                      onChange={(e) => setRow(i, { group: e.target.value })}
                    />
                    <input
                      inputMode="numeric"
                      className="min-w-0 rounded-lg border border-zinc-300 px-2 py-1.5 text-center"
                      aria-label={t("How many in each room")}
                      value={r.quantity}
                      onChange={(e) => setRow(i, { quantity: e.target.value.replace(/[^\d]/g, "") })}
                    />
                    <button
                      type="button"
                      className="rounded p-1 text-zinc-400 hover:bg-zinc-100 disabled:opacity-30"
                      aria-label={t("Remove")}
                      disabled={editing.rows.length === 1}
                      onClick={() => setEditing({ ...editing, rows: editing.rows.filter((_, j) => j !== i) })}
                    >
                      <X className="size-4" />
                    </button>
                  </div>
                ))}
                <button
                  type="button"
                  className="inline-flex items-center gap-1 text-sm font-medium text-brand-700"
                  onClick={() =>
                    setEditing({
                      ...editing,
                      rows: [
                        ...editing.rows,
                        { name: "", group: editing.rows[editing.rows.length - 1]?.group ?? "", quantity: "1" },
                      ],
                    })
                  }
                >
                  <Plus className="size-4" aria-hidden />
                  {t("Add another item")}
                </button>
                <datalist id="room-asset-groups">
                  {groupNames.map((g) => (
                    <option key={g} value={g} />
                  ))}
                </datalist>
                <p className="text-xs text-zinc-400">
                  {t("Pick a group or type a new one. How many is for each room.")}
                </p>
              </div>
            ) : (
            <>
            <label className="block">
              <span className="font-medium text-zinc-700">{t("Item")}</span>
              <input
                autoFocus
                className="mt-1 w-full rounded-lg border border-zinc-300 px-3 py-2"
                placeholder={t("e.g. Iron box")}
                value={editing.name}
                onChange={(e) => setEditing({ ...editing, name: e.target.value })}
              />
            </label>
            <label className="block">
              <span className="font-medium text-zinc-700">{t("Group")}</span>
              <input
                list="room-asset-groups"
                className="mt-1 w-full rounded-lg border border-zinc-300 px-3 py-2"
                placeholder={t("e.g. Bathroom")}
                value={editing.group}
                onChange={(e) => setEditing({ ...editing, group: e.target.value })}
              />
              <datalist id="room-asset-groups">
                {groupNames.map((g) => (
                  <option key={g} value={g} />
                ))}
              </datalist>
              <span className="mt-1 block text-xs text-zinc-400">{t("Pick a group or type a new one.")}</span>
            </label>
            </>
            )}

            <fieldset className="space-y-3 rounded-lg border border-zinc-200 p-3">
              <legend className="px-1 font-medium text-zinc-700">
                {editing.item ? t("Also put it in (optional)") : t("Which rooms have it")}
              </legend>
              <div className="grid grid-cols-2 gap-2" role="radiogroup">
                {(
                  [
                    ["type", t("All rooms of a room type")],
                    ["rooms", t("Single rooms")],
                  ] as const
                ).map(([mode, label]) => (
                  <button
                    key={mode}
                    type="button"
                    role="radio"
                    aria-checked={editing.mode === mode}
                    onClick={() => setEditing({ ...editing, mode })}
                    className={cn(
                      "rounded-lg border px-3 py-2 font-medium",
                      editing.mode === mode ? "border-brand-500 bg-brand-50 text-brand-700" : "border-zinc-300 text-zinc-600",
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {editing.mode === "type" ? (
                <select
                  className="w-full rounded-lg border border-zinc-300 px-3 py-2"
                  value={editing.roomType}
                  onChange={(e) => setEditing({ ...editing, roomType: e.target.value })}
                >
                  <option value="">{t("Pick a room type")}</option>
                  {data.room_types.map((rt) => {
                    const n = data.all_rooms.filter((r) => r.room_type === rt.name).length
                    return (
                      <option key={rt.name} value={rt.name}>
                        {`${rt.room_type_name || rt.name} (${tn(n, "{n} room", "{n} rooms")})`}
                      </option>
                    )
                  })}
                </select>
              ) : (
                <div className="grid max-h-60 grid-cols-4 gap-1.5 overflow-y-auto">
                  {data.all_rooms.map((r) => {
                    const on = editing.rooms.includes(r.name)
                    return (
                      <label
                        key={r.name}
                        className={cn(
                          "flex items-center gap-1.5 rounded-lg border px-2 py-1",
                          on ? "border-brand-500 bg-brand-50" : "border-zinc-200",
                        )}
                      >
                        <input
                          type="checkbox"
                          checked={on}
                          onChange={() =>
                            setEditing({
                              ...editing,
                              rooms: on ? editing.rooms.filter((x) => x !== r.name) : [...editing.rooms, r.name],
                            })
                          }
                        />
                        <span className="font-medium tabular-nums">{r.room_number}</span>
                      </label>
                    )
                  })}
                </div>
              )}
              {editing.item && (
              <label className="block">
                <span className="font-medium text-zinc-700">{t("How many in each room")}</span>
                <input
                  inputMode="numeric"
                  className="mt-1 block w-24 rounded-lg border border-zinc-300 px-3 py-2"
                  value={editing.quantity}
                  onChange={(e) => setEditing({ ...editing, quantity: e.target.value.replace(/[^\d]/g, "") })}
                />
                <span className="mt-1 block text-xs text-zinc-400">
                  {t("You can change single rooms on the sheet afterwards.")}
                </span>
              </label>
              )}
            </fieldset>
          </div>
        </Sheet>
      )}

      {counting && (
        <Sheet
          title={translate("Count room {num}", { num: counting.number })}
          onClose={() => setCounting(null)}
        >
          <RoomCount
            room={counting.room}
            onCancel={() => setCounting(null)}
            onDone={(missing) => {
              setCounting(null)
              setNotice(
                missing.length
                  ? t("Room {num}: missing {items}.", { num: counting.number, items: missing.join(", ") })
                  : t("Room {num}: all items there.", { num: counting.number }),
              )
              load()
            }}
          />
        </Sheet>
      )}
    </div>
  )
}
