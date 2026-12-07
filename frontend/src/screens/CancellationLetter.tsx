import { useEffect, useState } from "react"
import { ArrowLeft, Printer } from "lucide-react"
import { Link, useParams } from "react-router-dom"
import { call } from "../lib/api"
import { Button } from "../components/ui/button"
import { cur, fmtAmount } from "../lib/money"
import { t as translate, useUILanguage } from "../lib/i18n"

/** Printable cancellation confirmation - the guest's proof, with the
 * cancellation number front and center. */

interface Letter {
  property: {
    property_name: string
    logo_url: string | null
    address: string
    phone: string | null
    email: string | null
  }
  guest: { full_name: string; phone: string | null; email: string | null }
  reservation: {
    name: string
    room_type: string
    check_in_date: string
    check_out_date: string
    nights: number
    amount_after_tax: number
    cancellation_number: string
    cancellation_reason: string | null
    cancellation_fee: number
    cancelled_on: string
    advance_paid: number
  }
}

const inr = (n: number) =>
  fmtAmount(n)

export default function CancellationLetter() {
  useUILanguage()
  const { name } = useParams()
  const [d, setD] = useState<Letter | null>(null)

  useEffect(() => {
    if (name)
      call<Letter>("kamra.api.cancellation_letter", { reservation: name }).then(
        (letter) => {
          if (letter?.reservation && letter.guest && letter.property) setD(letter)
        },
      )
  }, [name])

  if (!d) return <p className="py-10 text-center text-zinc-400">{translate("Loading…")}</p>

  const r = d.reservation
  const refundDue = Math.max(0, (r.advance_paid ?? 0) - (r.cancellation_fee ?? 0))

  return (
    <div className="mx-auto max-w-2xl">
      <div className="mb-4 flex items-center justify-between print:hidden">
        <Link
          to="/reservations"
          className="inline-flex items-center gap-1 text-sm text-zinc-500 hover:text-zinc-800"
        >
          <ArrowLeft className="size-4" aria-hidden />{translate(" Reservations")}</Link>
        <Button onClick={() => window.print()}>
          <Printer className="size-4" aria-hidden />{translate(" Print letter")}</Button>
      </div>

      <div className="rounded-xl border border-zinc-200 bg-white p-8 print:border-0">
        <div className="mb-6 flex items-start justify-between border-b border-zinc-300 pb-4">
          <div>
            <h1 className="text-lg font-bold">{d.property.property_name}</h1>
            <p className="text-xs text-zinc-500">{d.property.address}</p>
            <p className="text-xs text-zinc-500">
              {d.property.phone}
              {d.property.email && <> · {d.property.email}</>}
            </p>
          </div>
          <div className="text-right">
            <p className="text-sm font-semibold">{translate("CANCELLATION CONFIRMATION")}</p>
            <p className="text-lg font-bold text-brand-700">
              {r.cancellation_number}
            </p>
            <p className="text-xs text-zinc-500">
              {r.cancelled_on.slice(0, 16)}
            </p>
          </div>
        </div>

        <p className="text-sm leading-relaxed">{translate("Dear ")}{d.guest.full_name},
          <br />
          <br />{translate("This confirms that your reservation")}{" "}
          <span className="font-medium">{r.name}</span> - {r.room_type},{" "}
          {r.check_in_date}{translate(" to ")}{r.check_out_date} ({r.nights}{translate(" night")}{r.nights === 1 ? "" : translate("s")}{translate(") - has been cancelled")}{r.cancellation_reason
            ? ` (${r.cancellation_reason.toLowerCase()})`
            : ""}
          .
        </p>

        <div className="mt-5 space-y-1.5 rounded-lg bg-zinc-50 px-4 py-3 text-sm">
          <div className="flex justify-between">
            <span className="text-zinc-500">{translate("Stay value")}</span>
            <span>{cur()}{inr(r.amount_after_tax)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-zinc-500">{translate("Cancellation fee")}</span>
            <span>
              {r.cancellation_fee > 0 ? `${cur()}${inr(r.cancellation_fee)}` : translate("None")}
            </span>
          </div>
          {r.advance_paid > 0 && (
            <>
              <div className="flex justify-between">
                <span className="text-zinc-500">{translate("Advance paid")}</span>
                <span>{cur()}{inr(r.advance_paid)}</span>
              </div>
              <div className="flex justify-between border-t border-zinc-200 pt-1.5 font-medium">
                <span>{translate("Refund due")}</span>
                <span>{cur()}{inr(refundDue)}</span>
              </div>
            </>
          )}
        </div>

        <p className="mt-5 text-sm leading-relaxed text-zinc-600">{translate("Please keep the cancellation number")}{" "}
          <span className="font-medium text-zinc-900">
            {r.cancellation_number}
          </span>{" "}{translate("for your records. We'd love to host you another time -")}{" "}
          {d.property.phone
            ? translate("call us on {v0} and we'll find you a room.", { v0: String(d.property.phone) })
            : translate("reach out any time and we'll find you a room.")}
        </p>

        <p className="mt-8 text-sm text-zinc-500">{translate("Warm regards,")}<br />
          <span className="font-medium text-zinc-900">
            {d.property.property_name}
          </span>
        </p>
      </div>
    </div>
  )
}
