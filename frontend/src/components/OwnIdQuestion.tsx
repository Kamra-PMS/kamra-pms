import { useState } from "react"
import { Check, CircleHelp, Loader2 } from "lucide-react"
import { saveIdToProfile, type IdUploadResult } from "../lib/api"
import { serverError } from "../lib/resource"
import { Button } from "./ui/button"
import { useT } from "../lib/i18n"

/* The guest has another room for the same nights, so Kamra cannot tell whose
 * card was just photographed and does not put it on the profile by itself.
 * It asks here. No answer is the same as No: the picture stays on this booking. */
export type TakenId = IdUploadResult & { answer?: "yes" | "no" }

export default function OwnIdQuestion({ reservation, guestName, taken, onAnswer, onSaved }: {
  reservation: string
  guestName: string
  /** What the server said when the picture was saved, and the desk's answer.
   *  The screen keeps it, so going to another step and back does not ask again. */
  taken: TakenId
  onAnswer: (answer: "yes" | "no") => void
  onSaved: () => void | Promise<void>
}) {
  const { t } = useT()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  if (!taken.ask_own_id) return null

  async function yes() {
    setBusy(true)
    setErr(null)
    try {
      await saveIdToProfile(reservation)
      onAnswer("yes")
      await onSaved()
    } catch (e) {
      setErr(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  if (taken.answer) {
    return (
      <p role="status" className="flex items-center gap-1.5 text-sm text-zinc-600">
        <Check className="size-4 shrink-0 text-emerald-600" />
        {taken.answer === "yes"
          ? t("Saved to {name}'s profile.", { name: guestName })
          : t("Kept on this booking only.")}
      </p>
    )
  }

  return (
    <div role="group" aria-label={t("Does this ID belong to {name}?", { name: guestName })}
      className="rounded-xl border border-amber-300 bg-amber-50 p-4">
      <div className="flex items-start gap-2.5">
        <CircleHelp className="mt-0.5 size-5 shrink-0 text-amber-700" />
        <div className="min-w-0 flex-1" role="status">
          <p className="text-sm font-semibold text-zinc-900">
            {t("Does this ID belong to {name}?", { name: guestName })}
          </p>
          <p className="mt-0.5 text-sm text-zinc-600">
            {t("If yes, the ID will be saved to the guest profile and used for the other room and future reservations.")}
            {taken.replaces_id && <> {t("The ID picture currently on the profile will be replaced.")}</>}
          </p>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap justify-end gap-2">
        <Button type="button" variant="outline" disabled={busy} onClick={() => onAnswer("no")}>
          {t("No, another person's")}
        </Button>
        <Button type="button" disabled={busy} onClick={yes}>
          {busy && <Loader2 className="size-4 animate-spin" />}
          {t("Yes, save to profile")}
        </Button>
      </div>
      {err && <p role="alert" className="mt-2 text-sm text-rose-700">{err}</p>}
    </div>
  )
}
