import { useEffect, useState } from "react"
import { call } from "../lib/api"
import { serverError } from "../lib/resource"
import { Button } from "./ui/button"
import { t as translate, useUILanguage } from "../lib/i18n"

const inputCls =
  "rounded-lg border border-zinc-300 bg-white px-2 py-1 text-sm font-normal text-zinc-900 " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

/** Inline guest name editor — updates the existing Guest profile in place and
 * syncs linked stays and folios (works before and after check-in). */
export default function EditableGuestName(props: {
  value: string | null | undefined
  guestId?: string | null
  reservation?: string | null
  editable?: boolean
  className?: string
  onSaved?: (fullName: string) => void
}) {
  useUILanguage()
  const displayed = props.value?.trim() || "-"
  const canEdit =
    props.editable !== false && Boolean(props.guestId || props.reservation)
  const [editing, setEditing] = useState(false)
  const [val, setVal] = useState(props.value ?? "")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!editing) setVal(props.value ?? "")
  }, [props.value, editing])

  async function save() {
    const next = val.replace(/\s+/g, " ").trim()
    if (!next) return
    if (next === (props.value ?? "").replace(/\s+/g, " ").trim()) {
      setEditing(false)
      return
    }
    setBusy(true)
    setError(null)
    try {
      const payload: Record<string, string> = { guest_name: next }
      if (props.reservation) payload.reservation = props.reservation
      if (props.guestId) payload.guest = props.guestId
      const out = await call<{ guest_name: string }>(
        "kamra.api.update_guest_name",
        payload,
      )
      props.onSaved?.(out?.guest_name || next)
      setEditing(false)
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  function startEdit() {
    setVal(props.value ?? "")
    setError(null)
    setEditing(true)
  }

  if (editing) {
    return (
      <span className="inline-flex flex-wrap items-center gap-1 print:hidden">
        <input
          className={inputCls}
          value={val}
          onChange={(e) => setVal(e.target.value)}
          placeholder={translate("Guest name")}
          aria-label={translate("Guest name")}
          maxLength={140}
          autoFocus
          autoComplete="off"
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault()
              save()
            } else if (e.key === "Escape") {
              setEditing(false)
              setError(null)
            }
          }}
        />
        <Button
          variant="outline"
          className="!px-2 !py-1 text-xs"
          disabled={busy || !val.trim()}
          onClick={save}
        >
          {busy ? "…" : translate("Save")}
        </Button>
        <button
          type="button"
          className="px-1 text-xs text-zinc-400 hover:text-zinc-600"
          aria-label={translate("Cancel")}
          disabled={busy}
          onClick={() => {
            setEditing(false)
            setError(null)
          }}
        >
          ✕
        </button>
        {error && <span className="text-xs text-rose-600">{translate(error)}</span>}
      </span>
    )
  }

  return (
    <span className={props.className ?? "inline-flex flex-wrap items-center gap-x-2"}>
      <span>{displayed}</span>
      {canEdit && (
        <button
          type="button"
          className="text-xs font-medium text-brand-700 hover:underline print:hidden"
          aria-label={translate("Edit name")}
          onClick={startEdit}
        >
          {translate("edit")}
        </button>
      )}
    </span>
  )
}
