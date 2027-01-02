import { useEffect, useRef, useState } from "react"
import { Loader2 } from "lucide-react"
import { useT, t as translate } from "../lib/i18n"
import { fmtMoney } from "../lib/money"
import { Button } from "./ui/button"

/* Check-in, Who pays: the OTA collected the room and the booking has no
   company. Bill the room to the OTA's company account, so the room goes to
   the account at check-out and the guest settles only the extras. An OTA
   with its own account is not asked about: Continue bills it (`auto`, see
   CheckInDialog). This box is for the rest: no account yet (whoever may open
   accounts opens it in one click; the server decides, see
   kamra.checkin.bill_room_to_ota_account), one that can't be used, or money
   already on the guest's bill. Leaving it alone keeps the booking as it was. */

export interface OtaOffer {
  /** the OTA's name on the booking, as the site names it */
  channel: string | null
  /** the active company account on credit that is this OTA's */
  match: string | null
  /** why the account by this OTA's name can't be used (switched off, not on credit) */
  blocked: string | null
  /** confirming "OTA has paid the room" bills it to `match` by itself */
  auto: boolean
  /** money already on the guest's bill, which stops that */
  paid: number
  accounts: { name: string; company_name: string }[]
  can_link: boolean
  can_create: boolean
}

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

export default function OtaAccountOffer(props: {
  offer: OtaOffer
  busy: boolean
  onBill: (args: { company?: string; create?: boolean }) => void
}) {
  const { t } = useT()
  const { offer } = props
  const ota = offer.channel ?? t("the OTA")
  // the OTA's own is preselected only where this person is listed it
  const [picked, setPicked] = useState(
    offer.accounts.find((a) => a.name === offer.match)?.name ?? "",
  )
  // billing a picked account asks first: one slip in the list is easy
  const [asking, setAsking] = useState(false)
  const question = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (asking) question.current?.scrollIntoView({ block: "nearest" })
  }, [asking])
  const pickedName = offer.accounts.find((a) => a.name === picked)?.company_name ?? picked

  return (
    <div className="space-y-3 rounded-xl border border-brand-100 bg-brand-50 p-4 text-sm" data-testid="ota-offer">
      <div>
        <p className="font-semibold text-zinc-800">{t("Bill the room to {ota}'s account", { ota })}</p>
        <p className="mt-0.5 text-zinc-600">
          {t("{ota} has already collected the room. On its account the room is settled with {ota}, and the guest pays only the extras.", { ota })}
        </p>
      </div>

      {!offer.can_link ? (
        <p className="text-xs text-zinc-500">
          {t("Billing the room to an account is for the Front Desk or a Hotel Admin.")}
        </p>
      ) : (
        <>
          {offer.match && offer.paid > 0 && (
            <p className="text-sm font-medium text-amber-700">
              {t("{amount} is already on the guest's bill as paid. Check what {ota} still owes before you bill the whole room to its account.",
                { amount: fmtMoney(offer.paid), ota })}
            </p>
          )}
          {offer.blocked && <p className="text-sm font-medium text-amber-700">{translate(offer.blocked)}</p>}
          {offer.accounts.length > 0 && (
            <div className="flex flex-wrap items-end gap-2">
              <label className="block min-w-48 flex-1">
                <span className="mb-1 block text-xs font-medium text-zinc-500">{t("Account")}</span>
                <select className={inputCls} value={picked}
                  onChange={(e) => { setPicked(e.target.value); setAsking(false) }}>
                  <option value="">{t("Pick an account…")}</option>
                  {offer.accounts.map((a) => (
                    <option key={a.name} value={a.name}>{a.company_name}</option>
                  ))}
                </select>
              </label>
              <Button disabled={!picked || props.busy || asking} onClick={() => setAsking(true)}>
                {props.busy && <Loader2 className="size-4 animate-spin" aria-hidden />}
                {t("Bill the room to this account")}
              </Button>
            </div>
          )}
          {/* below the button, so the second click of a double click cannot answer it */}
          {asking && (
            <div ref={question} className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2">
              <span role="alert" className="mr-auto font-semibold text-amber-900">
                {t("Bill the room to {account}?", { account: pickedName })}
              </span>
              <div className="flex gap-2">
                <Button disabled={props.busy}
                  onClick={() => { setAsking(false); props.onBill({ company: picked }) }}>
                  {t("Yes, bill the room")}
                </Button>
                <Button variant="outline" disabled={props.busy} onClick={() => setAsking(false)}>
                  {t("No")}
                </Button>
              </div>
            </div>
          )}
          {!offer.match && !offer.blocked && offer.channel && (
            offer.can_create ? (
              <div className="space-y-1">
                <Button variant="outline" disabled={props.busy} onClick={() => props.onBill({ create: true })}>
                  {t("Open an account for {ota} and bill the room to it", { ota })}
                </Button>
                <p className="text-xs text-zinc-500">
                  {t("A company account on credit, with no billing rules. Your next {ota} booking finds it here.", { ota })}
                </p>
              </div>
            ) : (
              <p className="text-xs text-zinc-500">
                {t("There is no account for {ota} yet. Ask Finance or a Hotel Admin to open it, or pick another account.", { ota })}
              </p>
            )
          )}
        </>
      )}

      <p className="text-xs text-zinc-500">
        {t("Skip this and the room stays on the guest's bill. You can still use Change company on the bill later.")}
      </p>
    </div>
  )
}
