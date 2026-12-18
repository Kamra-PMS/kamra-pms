import { useState } from "react"
import { call } from "../lib/api"
import { useAuth } from "../lib/auth"
import { serverError } from "../lib/resource"
import { useT } from "../lib/i18n"
import { Button } from "./ui/button"

/** Who may change a tax exemption by default (Folio: exempt_tax); the
 *  server (kamra.api.set_tax_exempt) checks it again. */
const EXEMPT_ROLES = ["Hotel Admin", "Finance", "System Manager", "Administrator"]

/** Tax exempt or not, with its reason, for a guest, a company or a stay.
 *  Shows the state to everyone; only a user with the right to exempt tax
 *  gets the button. A reason or certificate number is asked both ways. */
export default function TaxExemptControl(props: {
  doctype: "Guest" | "Corporate Account" | "Reservation"
  name: string
  exempt: boolean
  reason?: string | null
  onDone: () => void
  /** one line, for a row of controls: the reason box opens over the page */
  compact?: boolean
}) {
  const { t } = useT()
  const { allowed } = useAuth()
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState("")
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const canChange = allowed("Folio", "exempt_tax", EXEMPT_ROLES)
  const adding = !props.exempt
  const compact = props.compact
  const hint =
    props.doctype === "Reservation"
      ? t("The open bills of this stay follow at once. An invoiced bill keeps its tax.")
      : t("New stays start with this. Stays already booked are changed on their own bill.")

  async function save() {
    setBusy(true)
    setErr(null)
    try {
      await call("kamra.api.set_tax_exempt", {
        doctype: props.doctype, name: props.name, exempt: adding ? 1 : 0, reason: reason.trim(),
      })
      setOpen(false)
      setReason("")
      props.onDone()
    } catch (e) {
      setErr(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={compact ? "relative flex flex-wrap items-center justify-end gap-3 print:hidden" : "space-y-2 print:hidden"}>
      {props.exempt && (
        <p className={compact
          ? "max-w-72 truncate rounded-full bg-emerald-50 px-3 py-1.5 text-sm text-emerald-800"
          : "rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800"}
          title={compact ? props.reason ?? undefined : undefined}>
          {t("Tax exempt: {reason}", { reason: props.reason ?? "" })}
        </p>
      )}
      {canChange && compact && (
        <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)}
          className={"inline-flex h-8.5 items-center rounded-full border border-zinc-200 bg-white px-3 " +
            "text-sm text-zinc-600 transition hover:border-brand-400 hover:text-brand-700"}>
          {adding ? t("Mark tax exempt") : t("Charge tax again")}
        </button>
      )}
      {canChange && !compact && !open && (
        <div>
          <Button variant="outline" onClick={() => setOpen(true)}>
            {adding ? t("Mark tax exempt") : t("Charge tax again")}
          </Button>
          <p className="mt-1.5 text-xs text-zinc-400">{hint}</p>
        </div>
      )}
      {open && (
        <div className={compact
          ? "absolute end-0 top-full z-20 mt-2 w-80 space-y-2 rounded-lg border border-zinc-200 bg-white p-3 text-start shadow-lg"
          : "space-y-2 rounded-lg border border-zinc-200 p-3"}>
          <label className="block text-sm font-medium text-zinc-700">
            {adding ? t("Reason or certificate number (prints on the invoice)") : t("Why is tax charged again?")}
          </label>
          {compact && <p className="text-xs text-zinc-400">{hint}</p>}
          <input
            className="w-full rounded-lg border border-zinc-300 px-3 py-1.5 text-sm"
            value={reason}
            autoFocus
            maxLength={140}
            onChange={(e) => setReason(e.target.value)}
            placeholder={t("Reason (required)")}
          />
          {err && <p className="text-sm text-rose-600">{err}</p>}
          <div className="flex gap-2">
            <Button disabled={busy || !reason.trim()} onClick={save}>
              {busy ? t("Saving…") : adding ? t("Mark tax exempt") : t("Charge tax again")}
            </Button>
            <Button variant="outline" disabled={busy}
              onClick={() => { setOpen(false); setReason(""); setErr(null) }}>
              {t("Cancel")}
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
