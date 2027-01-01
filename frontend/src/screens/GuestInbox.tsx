import { useCallback, useEffect, useState } from "react"
import { Inbox, Mail, Send, Star } from "lucide-react"
import { useSearchParams } from "react-router-dom"
import { call, getCurrentProperty } from "../lib/api"
import { serverError } from "../lib/resource"
import { toFullPath } from "../lib/routing"
import { Button } from "../components/ui/button"
import { cn } from "../lib/utils"
import { t, useT, uiDateLocale } from "../lib/i18n"

/* Guest reviews and booking-channel messages (#537), read and answered
   through the channel manager, and guest emails from the property's own
   mailbox (kamra.guest_email), answered from that mailbox. Review replies
   start as drafts: nothing goes out until a person presses "Approve and
   send". Guest text is always rendered as text, never as HTML. */

interface Support { connection: string; provider: string; active: number; reviews: boolean; messages: boolean; error: string | null }
interface Thread {
  /** set on booking-channel rows: with "All properties" they can differ */
  property?: string
  medium?: "Email"
  address?: string | null
  subject?: string
  reservation: string | null
  thread_id: string | null
  guest_name: string
  channel: string
  check_in_date: string | null
  last_message: string
  last_direction: "Inbound" | "Outbound"
  last_at: string
  last_sender?: string
  has_attachment?: boolean
}
/** what a guest asks for before booking (an Airbnb enquiry) */
interface Enquiry {
  check_in?: string; check_out?: string; nights?: number; adults?: number; children?: number
  infants?: number; pets?: number; listing?: string; payout?: string | number; currency?: string
}
interface Msg {
  name: string
  direction: "Inbound" | "Outbound"
  sender: string
  status: string
  content: string
  error: string | null
  sent_at: string
  subject?: string
  has_attachment?: boolean
  attachments?: number
  details?: Enquiry | null
}
interface Review {
  name: string
  source: string
  score: number | null
  content: string
  guest_name: string
  received_at: string
  reservation: string | null
  reply_status: "Not replied" | "Draft" | "Replied" | "Failed"
  draft: string | null
  draft_style: string | null
  reply: string | null
  reply_error: string | null
}

const STYLES = ["formal", "friendly", "casual"] as const
const styleLabel = (s: string) => (s === "formal" ? t("Formal") : s === "casual" ? t("Casual") : t("Friendly"))
const statusLabel = (s: string) =>
  s === "Draft" ? t("Draft") : s === "Replied" ? t("Replied") : s === "Failed" ? t("Failed") : t("Not replied")

const fmtTime = (d: string) =>
  new Date(d.replace(" ", "T")).toLocaleString(uiDateLocale(undefined), {
    day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit",
  })

function StayLink({ reservation }: { reservation: string | null }) {
  if (!reservation) return <span className="text-xs text-zinc-400">{t("Not linked to a stay")}</span>
  return (
    <a href={toFullPath(`/grc/${reservation}`)} target="_blank" rel="noreferrer"
      className="text-xs font-medium text-brand-700 hover:underline">{t("Open stay →")}</a>
  )
}

/** A guest's photo; a file that is not a picture (or cannot be read) is a link. */
function Attachment({ message, n }: { message: string; n: number }) {
  const [plain, setPlain] = useState(false)
  const url = `/api/method/kamra.guest_inbox.message_attachment?message=${encodeURIComponent(message)}&n=${n}`
  return (
    <a href={url} target="_blank" rel="noreferrer" className="mt-1 block text-xs underline">
      {plain ? t("Attachment {n}", { n: n + 1 }) : (
        <img src={url} alt={t("Attachment {n}", { n: n + 1 })} loading="lazy" onError={() => setPlain(true)}
          className="max-h-64 max-w-full rounded-lg" />
      )}
    </a>
  )
}

/** News from the booking site itself: an enquiry with its dates, guests and payout. */
function Notice({ m }: { m: Msg }) {
  const d = m.details
  const rows: [string, string | number | undefined][] = d ? [
    [t("Listing"), d.listing], [t("Check-in"), d.check_in], [t("Check-out"), d.check_out], [t("Nights"), d.nights],
    [t("Adults"), d.adults], [t("Children"), d.children], [t("Infants"), d.infants], [t("Pets"), d.pets],
    [t("Payout"), d.payout && `${d.payout} ${d.currency ?? ""}`],
  ] : []
  return (
    <div className="mx-auto max-w-[78%] rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-sm text-zinc-800">
      <p className="font-semibold">{d ? t("Enquiry") : m.content}</p>
      {d && (
        <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 text-xs">
          {rows.filter(([, v]) => v).map(([label, v]) => (
            <div key={label} className="contents"><dt className="text-zinc-500">{label}</dt><dd>{v}</dd></div>
          ))}
        </dl>
      )}
      <p className="mt-1 text-right text-[10px] text-zinc-500">{fmtTime(m.sent_at)}</p>
    </div>
  )
}

export default function GuestInbox() {
  const { t } = useT()
  const property = getCurrentProperty()
  const [params] = useSearchParams() // the bell opens ?stay=… or ?tab=reviews
  const [tab, setTab] = useState<"messages" | "reviews">(params.get("tab") === "reviews" ? "reviews" : "messages")
  const [support, setSupport] = useState<Support[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    call<Support[]>("kamra.guest_inbox.inbox_support", { property }).then(setSupport)
      .catch((e) => setError(serverError(e)))
  }, [property])

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2">
          <Inbox className="size-5 text-brand-600" aria-hidden />
          <h1 className="text-xl font-semibold tracking-tight">{t("Channel inbox")}</h1>
        </div>
        <p className="text-sm text-zinc-500">
          {t("Guest messages and reviews from the booking channels and your email inbox. Replies go back the way the guest wrote.")}
        </p>
      </header>

      <ul className="space-y-1 text-xs">
        {support.length === 0 && <li className="text-zinc-500">{t("No channel manager is connected.")}</li>}
        {support.map((s) => (
          <li key={s.connection} className={s.error ? "text-rose-600" : s.reviews || s.messages ? "text-zinc-500" : "text-amber-700"}>
            {s.provider}: {s.reviews || s.messages
              ? (s.error ? t(s.error) : t("Messages and reviews arrive here."))
              : t("This channel manager does not offer messages or reviews to Kamra.")}
          </li>
        ))}
      </ul>

      <div role="tablist" className="flex gap-2">
        {(["messages", "reviews"] as const).map((k) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={cn("rounded-full border px-3 py-1.5 text-sm",
              tab === k ? "border-brand-600 bg-brand-50 text-brand-700" : "border-zinc-200 text-zinc-600 hover:bg-zinc-50")}>
            {k === "messages" ? t("Messages") : t("Reviews")}
          </button>
        ))}
      </div>
      {error && <p className="text-xs text-rose-600">{t(error)}</p>}
      {tab === "messages" ? <Messages property={property} stay={params.get("stay")} /> : <Reviews property={property} />}
    </div>
  )
}

function Messages({ property, stay }: { property: string; stay: string | null }) {
  const [threads, setThreads] = useState<Thread[]>([])
  const [active, setActive] = useState<Thread | null>(null)
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [text, setText] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [all, setAll] = useState(false)
  const [several, setSeveral] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [sentCount, setSentCount] = useState(0)

  useEffect(() => {
    call<unknown[]>("kamra.api.my_properties").then((p) => setSeveral(p.length > 1)).catch(() => {})
  }, [])

  const loadThreads = useCallback(() => {
    Promise.all([
      call<Thread[]>("kamra.guest_inbox.message_threads", all ? { all_properties: 1 } : { property }),
      call<Thread[]>("kamra.guest_email.email_threads", { property }),
      // a stay opened from its booking or the bell, maybe before anyone wrote
      stay ? call<Thread | null>("kamra.guest_inbox.conversation", { reservation: stay }) : null,
    ])
      .then(([ota, email, wanted]) => {
        const rows = [...ota, ...email].sort((a, b) => b.last_at.localeCompare(a.last_at))
        const found = rows.find((r) => r.medium !== "Email" && r.reservation === stay)
        if (wanted && !found) rows.unshift(wanted)
        setThreads(rows)
        setLoaded(true)
        setActive((a) => a ?? found ?? wanted ?? rows[0] ?? null)
      })
      .catch((e) => setError(serverError(e)))
  }, [property, all, stay])
  useEffect(() => {
    loadThreads()
    const timer = setInterval(loadThreads, 15_000)
    return () => clearInterval(timer)
  }, [loadThreads])
  useEffect(() => {
    if (!active) return
    let live = true // a late reply must not show under another conversation
    const at = active.property ?? property
    const load = () => {
      const req = active.medium === "Email"
        ? call<Msg[]>("kamra.guest_email.email_messages", active.reservation
          ? { property: at, reservation: active.reservation } : { property: at, address: active.address })
        : call<Msg[]>("kamra.guest_inbox.reservation_messages",
          active.reservation ? { reservation: active.reservation } : { thread_id: active.thread_id, property: at })
      req.then((m) => live && setMsgs(m)).catch((e) => live && setError(serverError(e)))
    }
    load()
    const timer = setInterval(load, 10_000)
    return () => {
      live = false
      clearInterval(timer)
    }
  }, [active, property, sentCount])

  async function send() {
    if (!active || !text.trim()) return
    setBusy(true)
    setError(null)
    try {
      if (active.medium === "Email")
        await call("kamra.guest_email.send_email_reply", active.reservation
          ? { property, reservation: active.reservation, text: text.trim() }
          : { property, address: active.address, text: text.trim() })
      else
        await call("kamra.guest_inbox.send_reservation_message", active.reservation
          ? { reservation: active.reservation, text: text.trim() }
          : { thread_id: active.thread_id, property: active.property ?? property, text: text.trim() })
      setText("")
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
      setSentCount((n) => n + 1)
    }
  }

  const toggle = several && (
    <label className="flex w-fit items-center gap-2 text-sm text-zinc-600">
      <input type="checkbox" checked={all} onChange={(e) => { setAll(e.target.checked); setActive(null); setMsgs([]) }} />
      {t("All properties")}
    </label>
  )
  if (threads.length === 0) {
    return (
      <div className="space-y-3">
        {toggle}
        {loaded && <p className="text-sm text-zinc-500">{t("No guest messages yet.")}</p>}
      </div>
    )
  }
  const key = (th: Thread) => `${th.medium ?? "OTA"}:${th.reservation || th.thread_id || th.address || ""}`
  return (
    <div className="space-y-3">
    {toggle}
    <div className="grid gap-4 lg:grid-cols-3">
      <ul className="max-h-[70vh] divide-y divide-zinc-100 overflow-y-auto rounded-2xl border border-zinc-200 bg-white">
        {threads.map((th) => (
          <li key={key(th)}>
            <button onClick={() => { setActive(th); setMsgs([]); setText("") }}
              className={cn("w-full px-4 py-3 text-left hover:bg-zinc-50", active && key(active) === key(th) && "bg-brand-50/60")}>
              <div className="flex items-baseline justify-between gap-2">
                <span className="truncate text-sm font-semibold text-zinc-800">{th.guest_name || t("Guest")}</span>
                <span className="shrink-0 text-[11px] text-zinc-400">{th.last_at && fmtTime(th.last_at)}</span>
              </div>
              <p className="flex items-center gap-1 text-[11px] text-zinc-400">
                {th.medium === "Email" && <Mail className="size-3" aria-hidden />}
                {th.medium === "Email" ? t("Email") : th.channel}{th.reservation ? ` · ${th.reservation}` : ""}{all && th.property ? ` · ${th.property}` : ""}
                {th.medium === "Email" && !th.reservation && ` · ${th.address ?? ""}`}
              </p>
              {th.subject && <p className="truncate text-xs text-zinc-600">{th.subject}</p>}
              <p className="mt-0.5 truncate text-xs text-zinc-500">
                {th.last_sender === "system" && th.last_message === "inquiry" ? t("Enquiry")
                  : th.last_sender === "agent" ? <>{t("Airbnb Support")}: {th.last_message || (th.has_attachment && t("Photo"))}</>
                  : <>{th.last_direction === "Outbound" && `${t("You")}: `}{th.last_message || (th.has_attachment && t("Photo"))}</>}
              </p>
            </button>
          </li>
        ))}
      </ul>
      <div className="flex max-h-[70vh] flex-col rounded-2xl border border-zinc-200 bg-white lg:col-span-2">
        {active && (
          <div className="flex items-center gap-2 border-b border-zinc-100 px-4 py-3">
            <p className="text-sm font-semibold text-zinc-800">{active.guest_name || t("Guest")}</p>
            <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[11px] text-zinc-600">
              {active.medium === "Email" ? t("Email") : t("Booking channel")}
            </span>
            <span className="ml-auto"><StayLink reservation={active.reservation} /></span>
          </div>
        )}
        <div className="flex-1 space-y-2 overflow-y-auto bg-zinc-50/60 p-4">
          {msgs.map((m) => m.sender === "system" ? <Notice key={m.name} m={m} /> : (
            <div key={m.name} className={cn("max-w-[78%] rounded-2xl px-3.5 py-2 text-sm shadow-sm",
              m.direction === "Outbound" && m.sender !== "agent" ? "ml-auto rounded-br-md bg-brand-600 text-white" : "rounded-bl-md border border-zinc-200 bg-white text-zinc-800")}>
              {m.sender === "agent" && <p className="mb-1 text-xs font-semibold text-amber-800">{t("Airbnb Support")}</p>}
              {m.subject && active?.medium === "Email" && <p className="mb-1 text-xs font-semibold">{m.subject}</p>}
              {m.content && <p className="whitespace-pre-wrap break-words">{m.content}</p>}
              {Array.from({ length: m.attachments ?? 0 }, (_, n) => <Attachment key={n} message={m.name} n={n} />)}
              {m.has_attachment && (
                <p className="mt-1 text-[11px] italic opacity-80">{t("This email has attachments. They are not shown here yet.")}</p>
              )}
              <p className={cn("mt-1 text-right text-[10px]", m.direction === "Outbound" && m.sender !== "agent" ? "text-brand-100" : "text-zinc-400")}>
                {fmtTime(m.sent_at)}{m.status === "Failed" && ` · ${t("Failed")}`}
              </p>
              {m.status === "Failed" && m.error && <p className={cn("mt-0.5 text-[11px]", m.direction === "Outbound" && m.sender !== "agent" ? "text-rose-200" : "text-rose-600")}>{m.error}</p>}
            </div>
          ))}
        </div>
        <div className="border-t border-zinc-100 p-3">
          {error && <p className="mb-2 text-xs text-rose-600">{t(error)}</p>}
          <div className="flex gap-2">
            <textarea rows={2} aria-label={t("Reply to the guest…")}
              className="flex-1 rounded-xl border border-zinc-300 bg-white px-3.5 py-2 text-sm focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"
              placeholder={t("Reply to the guest…")} value={text} onChange={(e) => setText(e.target.value)} disabled={!active} />
            <Button disabled={busy || !text.trim() || !active} onClick={() => { void send() }}>
              <Send className="size-4" aria-hidden />{t("Send")}
            </Button>
          </div>
        </div>
      </div>
    </div>
    </div>
  )
}

function Reviews({ property }: { property: string }) {
  const [rows, setRows] = useState<Review[]>([])
  const [edits, setEdits] = useState<Record<string, string>>({})
  const [styles, setStyles] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})

  const load = useCallback(() => {
    call<Review[]>("kamra.guest_inbox.reviews", { property })
      .then((r) => { setRows(r); setEdits(Object.fromEntries(r.map((x) => [x.name, x.draft || ""]))) })
      .catch((e) => setErrors({ "": serverError(e) }))
  }, [property])
  useEffect(load, [load])

  async function act(review: string, fn: () => Promise<unknown>) {
    setBusy(review)
    setErrors((e) => ({ ...e, [review]: "" }))
    try {
      await fn()
    } catch (e) {
      setErrors((x) => ({ ...x, [review]: serverError(e) }))
    } finally {
      setBusy(null)
      load()
    }
  }

  if (errors[""]) return <p className="text-xs text-rose-600">{t(errors[""])}</p>
  if (rows.length === 0) return <p className="text-sm text-zinc-500">{t("No reviews yet.")}</p>
  return (
    <ul className="space-y-3">
      {rows.map((r) => {
        const style = styles[r.name] || r.draft_style || "friendly"
        const replied = r.reply_status === "Replied"
        return (
          <li key={r.name} className="space-y-2 rounded-2xl border border-zinc-200 bg-white p-4">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-semibold text-zinc-800">{r.guest_name || t("Guest")}</span>
              <span className="text-zinc-400">{r.source}</span>
              {r.score != null && (
                <span className="flex items-center gap-1 text-amber-700"><Star className="size-3.5" aria-hidden />{t("{score} / 10", { score: r.score })}</span>
              )}
              <span className="text-xs text-zinc-400">{fmtTime(r.received_at)}</span>
              <span className={cn("rounded-full px-2 py-0.5 text-[11px]", replied ? "bg-emerald-50 text-emerald-700" : "bg-zinc-100 text-zinc-600")}>{statusLabel(r.reply_status)}</span>
              <span className="ml-auto"><StayLink reservation={r.reservation} /></span>
            </div>
            <p className="whitespace-pre-wrap text-sm text-zinc-700">{r.content}</p>
            {replied ? (
              <p className="whitespace-pre-wrap rounded-lg bg-zinc-50 p-3 text-sm text-zinc-600">{r.reply}</p>
            ) : (
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <label className="text-xs text-zinc-500" htmlFor={`style-${r.name}`}>{t("Draft style")}</label>
                  <select id={`style-${r.name}`} className="rounded-lg border border-zinc-300 px-2 py-1 text-sm" value={style}
                    onChange={(e) => setStyles((s) => ({ ...s, [r.name]: e.target.value }))}>
                    {STYLES.map((s) => <option key={s} value={s}>{styleLabel(s)}</option>)}
                  </select>
                  <Button variant="outline" disabled={busy === r.name}
                    onClick={() => { void act(r.name, () => call("kamra.guest_inbox.draft_review_reply", { review: r.name, style })) }}>
                    {r.draft ? t("Redraft") : t("Draft a reply")}
                  </Button>
                </div>
                {(r.draft || edits[r.name]) && (
                  <>
                    <textarea rows={7} aria-label={t("Draft reply")}
                      className="w-full rounded-xl border border-zinc-300 px-3 py-2 text-sm"
                      value={edits[r.name] ?? ""} onChange={(e) => setEdits((x) => ({ ...x, [r.name]: e.target.value }))} />
                    <p className="text-xs text-zinc-500">{t("Drafts never send on their own. Read and edit it, then approve.")}</p>
                    <div className="flex gap-2">
                      <Button variant="outline" disabled={busy === r.name}
                        onClick={() => { void act(r.name, () => call("kamra.guest_inbox.save_review_draft", { review: r.name, text: edits[r.name] })) }}>
                        {t("Save draft")}
                      </Button>
                      <Button disabled={busy === r.name || !(edits[r.name] || "").trim()}
                        onClick={() => { void act(r.name, () => call("kamra.guest_inbox.send_review_reply", { review: r.name, text: edits[r.name] })) }}>
                        <Send className="size-4" aria-hidden />{t("Approve and send")}
                      </Button>
                    </div>
                  </>
                )}
                {(errors[r.name] || r.reply_error) && <p className="text-xs text-rose-600">{t(errors[r.name] || r.reply_error || "")}</p>}
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )
}
