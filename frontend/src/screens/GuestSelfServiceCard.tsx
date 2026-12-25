import { Fragment, useCallback, useEffect, useState } from "react"
import { Check, ConciergeBell, Sparkles, Wallet } from "lucide-react"
import { call } from "../lib/api"
import { Button } from "../components/ui/button"
import { cur, fmtAmount } from "../lib/money"
import { t as translate, useUILanguage } from "../lib/i18n"

/** Guest self-service on the check-in link: the bill and paying it online,
 * add-ons from the hotel's catalogue, and requests to the staff. Every write
 * goes through kamra.public_api with the link's token; hides itself when
 * the booking is not active. */

interface Addon {
  name: string
  experience_name: string
  category: string
  price: number
  gst_rate: number
  duration: string | null
  description: string | null
}

interface StayInfo {
  in_house: boolean
  paid: number
  balance_due: number
  can_pay: boolean
  addons: Addon[]
  booked_addons: { description: string; qty: number; amount: number }[]
  /** upcoming times of add-ons that run as sessions, with places left */
  sessions?: { name: string; experience: string; starts_at: string; meeting_point: string | null; left: number }[]
  booked_sessions?: { name: string; experience_name: string; starts_at: string; adults: number; children: number }[]
  request_kinds: string[]
  requests: { subject: string; status: string }[]
}

const REQUEST_LABELS: Record<string, string> = {
  pillow: "Extra pillow",
  towels: "Fresh towels",
  cleaning: "Room cleaning",
  late_checkout: "Late check-out",
  other: "Something else",
}

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3.5 py-2.5 text-base " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

const money = (n: number) => cur() + fmtAmount(n)

export function GuestSelfServiceCard({ token }: Readonly<{ token: string }>) {
  useUILanguage()
  const [info, setInfo] = useState<StayInfo | null>(null)
  const [amount, setAmount] = useState("")
  const [kind, setKind] = useState("")
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState("")
  const [party, setParty] = useState<Record<string, { adults: number; children: number }>>({})
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)

  const load = useCallback(() => {
    call<StayInfo>("kamra.public_api.guest_stay_info", { token })
      .then((i) => {
        setInfo(i)
        setAmount(i.balance_due > 0 ? String(i.balance_due) : "")
      })
      .catch(() => setInfo(null)) // not an active booking: hide
  }, [token])
  useEffect(load, [load])

  async function run(key: string, fn: () => Promise<unknown>, ok: string) {
    setBusy(key)
    setMsg(null)
    try {
      await fn()
      setMsg({ ok: true, text: ok })
      load()
    } catch {
      setMsg({ ok: false, text: "Couldn't send - please try again." })
    } finally {
      setBusy("")
    }
  }

  async function pay() {
    setBusy("pay")
    setMsg(null)
    try {
      const out = await call<{ url: string }>("kamra.public_api.guest_pay", {
        token, amount: Number(amount) || 0,
      })
      window.location.href = out.url
    } catch {
      setMsg({ ok: false, text: "Couldn't start the payment - check the amount and try again." })
      setBusy("")
    }
  }

  if (!info) return null
  const amt = Number(amount)
  const amountOk = amt > 0 && amt <= info.balance_due

  return (
    <div className="mb-5 space-y-5 rounded-xl border border-zinc-200 bg-white p-4 shadow-sm">
      <section>
        <p className="flex items-center gap-2 font-medium">
          <Wallet className="size-5 text-brand-600" aria-hidden />{translate("Your bill")}
        </p>
        <dl className="mt-2 grid grid-cols-2 gap-1 text-sm">
          <dt className="text-zinc-500">{translate("Paid")}</dt>
          <dd className="text-right tabular-nums">{money(info.paid)}</dd>
          <dt className="text-zinc-500">{translate("Left to pay")}</dt>
          <dd className="text-right font-semibold tabular-nums">{money(info.balance_due)}</dd>
        </dl>
        {(info.booked_sessions ?? []).length > 0 && (
          <ul className="mt-2 space-y-0.5 text-xs text-zinc-500">
            {(info.booked_sessions ?? []).map((b) => (
              <li key={b.name}>
                {b.experience_name} · {b.starts_at.slice(0, 16).replace("T", " ")} ·{" "}
                {translate("{adults} adults, {children} children", { adults: b.adults, children: b.children })}
              </li>
            ))}
          </ul>
        )}
        {info.booked_addons.length > 0 && (
          <ul className="mt-2 space-y-0.5 text-xs text-zinc-500">
            {info.booked_addons.map((a, i) => (
              <li key={i} className="flex justify-between">
                <span>{a.qty} × {a.description}</span>
                <span className="tabular-nums">{money(a.amount)}</span>
              </li>
            ))}
          </ul>
        )}
        {info.can_pay && (
          <div className="mt-3 flex gap-2">
            <label className="flex-1">
              <span className="sr-only">{translate("Amount to pay")}</span>
              <input className={inputCls} inputMode="decimal" value={amount}
                aria-label={translate("Amount to pay")}
                onChange={(e) => setAmount(e.target.value.replace(/[^\d.]/g, ""))} />
            </label>
            <Button disabled={!amountOk || !!busy} onClick={pay}>
              {translate("Pay online")}
            </Button>
          </div>
        )}
        {info.balance_due <= 0 && (
          <p className="mt-2 text-sm text-zinc-500">{translate("Nothing is due right now.")}</p>
        )}
      </section>

      {info.addons.length > 0 && (
        <section>
          <p className="flex items-center gap-2 font-medium">
            <Sparkles className="size-5 text-brand-600" aria-hidden />{translate("Add to your stay")}
          </p>
          <ul className="mt-2 divide-y divide-zinc-100">
            {info.addons.map((a) => (
              <Fragment key={a.name}>
              <li className="flex items-center gap-3 py-2">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">{a.experience_name}</p>
                  <p className="text-xs text-zinc-500">
                    {money(a.price)}
                    {a.gst_rate > 0 && " " + translate("plus {rate}% tax", { rate: a.gst_rate })}
                    {a.duration && ` · ${a.duration}`}
                  </p>
                  {a.description && <p className="mt-0.5 text-xs text-zinc-400">{a.description}</p>}
                </div>
                {!(info.sessions ?? []).some((x) => x.experience === a.name) && (
                  <Button variant="ghost" disabled={!!busy}
                    onClick={() => run("addon", () => call("kamra.public_api.guest_add_addon",
                      { token, experience: a.name, qty: 1 }), "Added to your bill.")}>
                    {translate("Add")}
                  </Button>
                )}
              </li>
              {(info.sessions ?? []).some((x) => x.experience === a.name) && (() => {
                const p = party[a.name] ?? { adults: 1, children: 0 }
                const pick = (k: "adults" | "children", v: number) => setParty({ ...party, [a.name]: { ...p, [k]: v } })
                return (
                  <li className="space-y-2 pb-3">
                    <div className="flex flex-wrap gap-3 text-xs text-zinc-600">
                      <label className="flex items-center gap-1">{translate("Adults")}
                        <select className="rounded border border-zinc-300 px-1 py-0.5" value={p.adults}
                          onChange={(e) => pick("adults", Number(e.target.value))}>
                          {[0, 1, 2, 3, 4, 5, 6, 7, 8].map((n) => <option key={n} value={n}>{n}</option>)}
                        </select>
                      </label>
                      <label className="flex items-center gap-1">{translate("Children")}
                        <select className="rounded border border-zinc-300 px-1 py-0.5" value={p.children}
                          onChange={(e) => pick("children", Number(e.target.value))}>
                          {[0, 1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n}</option>)}
                        </select>
                      </label>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {(info.sessions ?? []).filter((x) => x.experience === a.name).slice(0, 8).map((x) => (
                        <button key={x.name} type="button"
                          className="rounded-lg border border-zinc-300 px-2.5 py-1.5 text-left text-xs disabled:opacity-50"
                          disabled={!!busy || p.adults + p.children < 1 || p.adults + p.children > x.left}
                          onClick={() => run("session", () => call("kamra.public_api.guest_book_session",
                            { token, session: x.name, ...p }), translate("Booked. It goes on your bill when you join."))}>
                          <span className="block font-medium">{x.starts_at.slice(0, 16).replace("T", " ")}</span>
                          <span className="block text-zinc-500">
                            {translate("{left} places left", { left: x.left })}
                            {x.meeting_point ? ` · ${x.meeting_point}` : ""}
                          </span>
                        </button>
                      ))}
                    </div>
                  </li>
                )
              })()}
              </Fragment>
            ))}
          </ul>
        </section>
      )}

      <section>
        <p className="flex items-center gap-2 font-medium">
          <ConciergeBell className="size-5 text-brand-600" aria-hidden />{translate("Ask the hotel")}
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          {info.request_kinds.map((k) => (
            <button key={k} type="button"
              className={"rounded-full border px-3 py-1.5 text-sm " +
                (kind === k ? "border-brand-600 bg-brand-50 text-brand-700" : "border-zinc-300 text-zinc-600")}
              onClick={() => setKind(k)}>
              {translate(REQUEST_LABELS[k] ?? k)}
            </button>
          ))}
        </div>
        {kind && (
          <div className="mt-3 space-y-2">
            <input className={inputCls} value={note} maxLength={500}
              placeholder={kind === "other" ? translate("Tell us what you need") : translate("Anything to add? (optional)")}
              aria-label={translate("Your message")}
              onChange={(e) => setNote(e.target.value)} />
            <Button disabled={!!busy || (kind === "other" && !note.trim())}
              onClick={() => run("ask", () => call("kamra.public_api.guest_request",
                { token, kind, note }).then(() => { setKind(""); setNote("") }),
                "Request sent - the team will take care of it.")}>
              {translate("Send request")}
            </Button>
          </div>
        )}
        {info.requests.length > 0 && (
          <ul className="mt-3 space-y-1 text-xs text-zinc-500">
            {info.requests.map((r, i) => (
              <li key={i} className="flex justify-between gap-2">
                <span className="truncate">{r.subject}</span>
                <span>{translate(r.status)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {msg && (
        <p className={"flex items-center gap-2 rounded-lg px-3 py-2 text-sm " +
          (msg.ok ? "bg-emerald-50 text-emerald-800" : "bg-rose-50 text-rose-700")}>
          {msg.ok && <Check className="size-4" aria-hidden />}{translate(msg.text)}
        </p>
      )}
    </div>
  )
}
