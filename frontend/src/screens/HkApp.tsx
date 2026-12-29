import { useCallback, useEffect, useState } from "react"
import { BedDouble, Boxes, Camera, LogOut, Plane, RefreshCw, Star, Clock, PackageSearch, X } from "lucide-react"
import {
  call,
  getCurrentProperty,
  isNetworkError,
  logout,
  pickOwnProperty,
  uploadTo,
  whoami,
} from "../lib/api"
import { subscribeRealtime } from "../lib/realtime"
import { Badge } from "../components/ui/badge"
import { Button } from "../components/ui/button"
import { cn } from "../lib/utils"
import { asset } from "../lib/asset"
import Login from "./Login"
import HkLaundry from "./HkLaundry"
import { RoomCount } from "../components/RoomCount"
import { roomsToCount, type ToCount } from "../lib/roomAssets"
import { alertStatus, keepAlerts, turnOnAlerts, type AlertState } from "../lib/push"
import { serverError } from "../lib/resource"
import { cur, fmtAmount, fmtMoney, loadLocale, moneyDigits, moneyLocale } from "../lib/money"
import { typedAmount } from "../lib/typedAmount"
import { useT, t as translate } from "../lib/i18n"
import { hasPerm } from "../lib/can"


/** The housekeeper's phone app - big targets, one thumb, zero training. */

interface HkTask {
  name: string
  room: string
  room_number: string
  task_type: string
  priority: string
  status: "Pending" | "In Progress"
  notes: string | null
  arrival_today: boolean
  assigned_to_user: string | null
  assignment_status: "Unassigned" | "Assigned" | "Accepted"
  mine: boolean
  claimable: boolean
  vip: number
  special_requests: string | null
  /** an Extra Bed task: how many to bring */
  extra_beds?: number
  eta: string | null
  overdue: boolean
  media: string[]
  /** the clean's checklist; on an inspection, what the attendant ticked */
  checklist?: { step: string; done: boolean }[]
}

// who may pass an inspection or verify a clean - the server enforces the same rule
const SUPERVISOR_ROLES = ["Housekeeping Supervisor", "Front Desk", "Hotel Admin", "System Manager", "Kamra Agent"]

const isVideo = (url: string) => /\.(mp4|mov|webm|m4v|3gp|avi)$/i.test(url)

interface HkRoom {
  name: string
  room_number: string
  housekeeping_status: "Clean" | "Dirty" | "Inspected" | "Ready" | "Out of Order"
  occupancy_status: "Vacant" | "Occupied"
  arrival_today: boolean
  vip?: number
  in_house_guest?: string
  arriving_guest?: string
  special_requests?: string
  eta?: string
  departure_today?: number
}

const hkTone: Record<HkRoom["housekeeping_status"], string> = {
  Clean: "border-emerald-300 bg-emerald-50 text-emerald-900",
  Ready: "border-emerald-400 bg-emerald-100 text-emerald-950",
  Inspected: "border-sky-300 bg-sky-50 text-sky-900",
  Dirty: "border-amber-300 bg-amber-50 text-amber-900",
  "Out of Order": "border-rose-300 bg-rose-50 text-rose-900",
}

export default function HkApp() {
  const { t, tn } = useT()
  const [auth, setAuth] = useState<"loading" | "anon" | "ok">("loading")
  const [supervisor, setSupervisor] = useState(false)
  // a refused action (taken by someone else, not allowed…) - shown, never swallowed
  const [notice, setNotice] = useState<string | null>(null)
  const [logErr, setLogErr] = useState<string | null>(null)
  const [data, setData] = useState<{ tasks: HkTask[]; rooms: HkRoom[] } | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  // a tapped room check alert opens on the unassigned list
  const [view, setView] = useState<"mine" | "pool" | "rooms" | "laundry">(
    new URLSearchParams(window.location.search).get("view") === "pool" ? "pool" : "mine")
  // room check alerts (kamra.push): null until the property has them on
  const [alerts, setAlerts] = useState<{ key: string; state: AlertState } | null>(null)
  const [rejecting, setRejecting] = useState<string | null>(null)
  // a supervisor failing an inspection says why (kamra.housekeeping.hk_fail_inspection)
  const [failing, setFailing] = useState<string | null>(null)
  const [reason, setReason] = useState("")
  const [logItem, setLogItem] = useState<{ desc: string; condition: string; room: string } | null>(null)
  const [logMsg, setLogMsg] = useState<string | null>(null)
  const [charge, setCharge] = useState<{ room: string; num: string; type: string; desc: string; amount: string } | null>(null)
  const [chargeMsg, setChargeMsg] = useState<string | null>(null)
  // counting a room's items as the guest leaves (kamra.room_assets): today's
  // departures are listed on the Rooms tab, and any room can be tapped
  const [counting, setCounting] = useState<{ room: string; num: string; task?: string } | null>(null)
  const [toCount, setToCount] = useState<ToCount[]>([])
  const [countMsg, setCountMsg] = useState<{ text: string; missing: boolean } | null>(null)
  const [roomMenu, setRoomMenu] = useState<HkRoom | null>(null)
  // "15.000" is fifteen thousand where the property writes it so
  const chargeAmount = charge ? typedAmount(charge.amount, moneyLocale(), Math.min(moneyDigits(), 3)) : null

  const checkAuth = () =>
    whoami()
      .then(async (w) => {
        // before anything is asked for: a phone that only ever opened this
        // screen holds no hotel yet. No network: retried below with the sign-in
        // check. Any other refusal keeps the hotel this phone holds.
        if (w.user !== "Guest")
          await pickOwnProperty().catch((e) => {
            if (isNetworkError(e)) throw e
          })
        setSupervisor(
          w.user === "Administrator" ||
            hasPerm(w.can ?? null, w.roles ?? [], "Housekeeping Task", "supervise", SUPERVISOR_ROLES),
        )
        setAuth(w.user === "Guest" ? "anon" : "ok")
      })
      .catch((e) => {
        // an unreachable server is not a sign-out - keep trying quietly
        if (isNetworkError(e)) setTimeout(checkAuth, 4000)
        else setAuth("anon")
      })

  useEffect(() => {
    checkAuth()
  }, [])

  const load = useCallback(() => {
    call<{ tasks: HkTask[]; rooms: HkRoom[] }>("kamra.api.hk_queue", {
      property: getCurrentProperty(),
    }).then(setData)
    roomsToCount(getCurrentProperty())
      .then(setToCount)
      .catch(() => setToCount([]))
  }, [])

  useEffect(() => {
    if (auth !== "ok") return
    load()
    const unsub = subscribeRealtime(load) // live room/task updates
    const t = setInterval(load, 20_000) // safety net
    return () => { unsub(); clearInterval(t) }
  }, [auth, load])

  useEffect(() => {
    if (auth !== "ok") return
    alertStatus(getCurrentProperty(), "rooms")
      .then(async ({ enabled, key }) => {
        if (enabled) setAlerts({ key, state: await keepAlerts(key, "rooms") })
      })
      .catch(() => undefined) // alerts are extra: the task list works without them
    const tapped = (e: MessageEvent) => { if (e.data?.show === "available") { setView("pool"); load() } }
    navigator.serviceWorker?.addEventListener("message", tapped)
    return () => navigator.serviceWorker?.removeEventListener("message", tapped)
  }, [auth, load])

  // a room somebody has taken or counted stops showing on this phone
  useEffect(() => {
    if (!data) return
    const waiting = new Set(data.tasks
      .filter((x) => x.task_type === "Room Check" && x.status === "Pending" && x.assignment_status !== "Accepted")
      .map((x) => x.name))
    navigator.serviceWorker?.getRegistration("/kamra")
      .then((reg) => reg?.getNotifications())
      // only room checks: the same device may also ring for kitchen orders
      .then((shown) => shown?.forEach((n) => { if (n.data?.url === "/kamra/hk" && !waiting.has(n.tag)) n.close() }))
      .catch(() => undefined)
  }, [data])

  async function ring() {
    if (!alerts) return
    setNotice(null)
    try {
      setAlerts({ key: alerts.key, state: await turnOnAlerts(alerts.key, "rooms") })
    } catch (e) {
      setNotice(serverError(e))
    }
  }

  // this screen sits outside the app shell, so it loads the property's
  // currency and number format itself (a phone that never opened the desk has none)
  const [, setNumberFormat] = useState("")
  useEffect(() => {
    if (auth === "ok") void loadLocale().then((l) => setNumberFormat(l.locale))
  }, [auth])

  async function run(task: string, method: string, params: Record<string, unknown> = {}) {
    setBusy(task)
    setNotice(null)
    try {
      await call(method, { task, ...params })
      load()
      return true
    } catch (e) {
      // e.g. "Already taken by …" - say so, and refresh so the card moves on
      setNotice(serverError(e))
      load()
      return false
    } finally {
      setBusy(null)
    }
  }

  // proof-of-clean: attach photos/videos to the task from the phone camera/gallery
  async function addMedia(task: string, files: FileList | null) {
    if (!files || !files.length) return
    setBusy(task)
    try {
      for (const f of Array.from(files)) {
        await uploadTo("kamra.api.hk_upload_media", f, { task })
      }
      load()
    } catch (e) {
      alert(serverError(e))
    } finally {
      setBusy(null)
    }
  }

  // remove a photo/video from the task
  async function removeMedia(task: string, url: string) {
    if (!confirm(translate("Remove this photo/video?"))) return
    setBusy(task)
    try {
      await call("kamra.api.hk_delete_media", { task, file_url: url })
      load()
    } catch (e) {
      alert(serverError(e))
    } finally {
      setBusy(null)
    }
  }

  if (auth === "loading")
    return <p className="py-20 text-center text-zinc-400">{t("Loading…")}</p>
  if (auth === "anon") return <Login onSuccess={checkAuth} />

  const mine = (data?.tasks ?? []).filter((t) => t.mine)
  const pool = (data?.tasks ?? []).filter((t) => t.claimable)

  const TaskCard = ({ task }: { task: HkTask }) => (
    <li className="rounded-2xl border border-zinc-200 bg-white p-4 shadow-sm">
      <div className="flex items-center gap-3">
        <span className="text-3xl font-bold tabular-nums">{task.room_number}</span>
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-1.5 font-medium">
            {task.vip ? (
              <Star className="size-4 shrink-0 fill-amber-400 text-amber-400" aria-label={t("VIP")} />
            ) : null}
            {task.task_type === "Extra Bed"
              ? tn(task.extra_beds || 1, "Extra bed", "{n} extra beds")
              : task.task_type}
          </p>
          <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
            <Badge tone={task.priority === "Urgent" ? "rose" : task.priority === "High" ? "amber" : "zinc"}>
              {t(task.priority)}
            </Badge>
            {task.arrival_today && (
              <Badge tone="brand">
                <Plane className="mr-1 size-3" aria-hidden />
                {task.eta ? t("arrival {eta}", { eta: task.eta }) : t("arrival today")}
              </Badge>
            )}
            {task.assignment_status === "Assigned" && task.mine && (
              <Badge tone="amber">{t("assigned to you")}</Badge>
            )}
            {task.overdue && <Badge tone="rose">{t("overdue")}</Badge>}
          </div>
        </div>
      </div>
      {task.special_requests && (
        <p className="mt-2 rounded-lg bg-amber-50 px-2.5 py-1.5 text-sm text-amber-800">
          {t("Guest request: {req}", { req: task.special_requests })}
        </p>
      )}
      {task.notes && <p className="mt-2 text-sm text-zinc-500">{task.notes}</p>}
      {!!task.checklist?.length && (
        <fieldset className="mt-3 rounded-xl border border-zinc-200 p-3">
          <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-zinc-500">
            {task.task_type === "Inspection" ? t("Checklist the attendant ticked") : t("Checklist")}
          </legend>
          <ul className="space-y-1">
            {task.checklist.map((c) => (
              <li key={c.step}>
                <label className="flex items-center gap-3 py-1.5 text-base">
                  <input
                    type="checkbox"
                    className="size-5 accent-brand-600"
                    checked={c.done}
                    disabled={task.claimable || task.task_type === "Inspection" || busy === task.name}
                    onChange={(e) => run(task.name, "kamra.housekeeping.hk_tick_checklist",
                      { step: c.step, done: e.target.checked ? 1 : 0 })}
                  />
                  <span className={c.done ? "text-zinc-500 line-through" : ""}>{c.step}</span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
      )}

      {task.claimable ? (
        <button
          disabled={busy === task.name}
          onClick={() => run(task.name, "kamra.api.hk_claim_task")}
          className="mt-3 w-full rounded-xl bg-brand-600 py-3 text-base font-semibold text-white active:bg-brand-700"
        >
          {t("Take this room")}
        </button>
      ) : task.assignment_status === "Assigned" ? (
        rejecting === task.name ? (
          <div className="mt-3 space-y-2">
            <input
              className="w-full rounded-xl border border-zinc-300 px-3 py-2.5 text-base"
              placeholder={t("Reason (optional)")}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
            <div className="flex gap-2">
              <button
                className="flex-1 rounded-xl border border-zinc-300 py-3 text-base font-semibold text-zinc-600"
                onClick={() => { setRejecting(null); setReason("") }}
              >
                {t("Keep")}
              </button>
              <button
                disabled={busy === task.name}
                onClick={() =>
                  run(task.name, "kamra.api.hk_reject_task", { reason }).then((ok) => {
                    if (!ok) return
                    setRejecting(null)
                    setReason("")
                  })
                }
                className="flex-1 rounded-xl bg-rose-600 py-3 text-base font-semibold text-white"
              >
                {t("Send back")}
              </button>
            </div>
          </div>
        ) : (
          <div className="mt-3 flex gap-2">
            <button
              disabled={busy === task.name}
              onClick={() => setRejecting(task.name)}
              className="flex-1 rounded-xl border border-zinc-300 py-3 text-base font-semibold text-zinc-600 active:bg-zinc-100"
            >
              {t("Decline")}
            </button>
            <button
              disabled={busy === task.name}
              onClick={() => run(task.name, "kamra.api.hk_accept_task")}
              className="flex-1 rounded-xl bg-brand-600 py-3 text-base font-semibold text-white active:bg-brand-700"
            >
              {t("Accept")}
            </button>
          </div>
        )
      ) : task.task_type === "Room Check" ? (
        // the desk is waiting: saving the count finishes the task
        <button
          onClick={() => { setCounting({ room: task.room, num: task.room_number, task: task.name }); setCountMsg(null) }}
          className="mt-3 w-full rounded-xl bg-brand-600 py-3 text-base font-semibold text-white active:bg-brand-700"
        >
          {t("Count room items")}
        </button>
      ) : (
        // accepted/mine: work it
        <>
          {/* proof of clean: capture photos/videos before marking Done */}
          {task.task_type !== "Extra Bed" && <div className="mt-3">
            {(task.media ?? []).length > 0 && (
              <div className="mb-2 flex gap-2 overflow-x-auto">
                {(task.media ?? []).map((url) => (
                  <div key={url} className="relative shrink-0">
                    {isVideo(url) ? (
                      <video
                        src={url}
                        muted
                        playsInline
                        controls
                        className="size-16 rounded-lg bg-zinc-100 object-cover"
                      />
                    ) : (
                      <img
                        src={url}
                        alt={t("Room clean")}
                        className="size-16 rounded-lg object-cover"
                      />
                    )}
                    <button
                      type="button"
                      aria-label={t("Remove")}
                      disabled={busy === task.name}
                      onClick={() => removeMedia(task.name, url)}
                      className="absolute -right-1.5 -top-1.5 flex size-5 items-center justify-center rounded-full bg-rose-600 text-white shadow active:bg-rose-700"
                    >
                      <X className="size-3" />
                    </button>
                  </div>
                ))}
              </div>
            )}
            <label className="flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-dashed border-zinc-300 py-2.5 text-sm font-medium text-zinc-600 active:bg-zinc-100">
              <Camera className="size-4" aria-hidden />
              {(task.media ?? []).length ? t("Add another photo / video") : t("Add photo / video")}
              <input
                type="file"
                accept="image/*,video/*"
                capture="environment"
                multiple
                hidden
                disabled={busy === task.name}
                onChange={(e) => {
                  addMedia(task.name, e.target.files)
                  e.target.value = ""
                }}
              />
            </label>
          </div>}
          <div className="mt-2 flex gap-2">
            {task.status === "Pending" ? (
              <button
                disabled={busy === task.name}
                onClick={() => run(task.name, "kamra.api.hk_update_task", { status: "In Progress" })}
                className="flex-1 rounded-xl border border-zinc-300 py-3 text-base font-semibold text-zinc-700 active:bg-zinc-100"
              >
                {t("Start")}
              </button>
            ) : (
              <span className="flex flex-1 items-center justify-center rounded-xl bg-sky-50 py-3 text-base font-medium text-sky-700">
                {t("In progress…")}
              </span>
            )}
            {task.task_type === "Inspection" && supervisor ? (
              <button
                disabled={busy === task.name}
                onClick={() => { setFailing(task.name); setReason("") }}
                className="flex-1 rounded-xl border border-rose-300 py-3 text-base font-semibold text-rose-700 active:bg-rose-50"
              >
                {t("Fail")}
              </button>
            ) : null}
            {task.task_type === "Inspection" ? (
              // an inspection is passed (room → Inspected / Ready), not "done"
              <button
                disabled={busy === task.name || !supervisor}
                title={(supervisor ? undefined : t("A supervisor passes the inspection"))}
                onClick={() => run(task.name, "kamra.api.hk_update_task", { status: "Verified" })}
                className="flex-1 rounded-xl bg-sky-600 py-3 text-base font-semibold text-white active:bg-sky-700 disabled:opacity-50"
              >
                {supervisor ? t("Pass inspection ✓") : t("Supervisor passes")}
              </button>
            ) : (
              <button
                disabled={busy === task.name || !!task.checklist?.some((c) => !c.done)}
                title={task.checklist?.some((c) => !c.done) ? t("Tick every checklist step first") : undefined}
                onClick={() => run(task.name, "kamra.api.hk_update_task", { status: "Done" })}
                className="flex-1 rounded-xl bg-brand-600 py-3 text-base font-semibold text-white active:bg-brand-700 disabled:opacity-50"
              >
                {task.task_type === "Extra Bed" ? t("Bed is in the room ✓") : t("Done ✓")}
              </button>
            )}
          </div>
          {failing === task.name && (
            <div className="mt-2 space-y-2">
              <input
                autoFocus
                className="w-full rounded-xl border border-zinc-300 px-3 py-2.5 text-base"
                placeholder={t("What failed (required)")}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
              <div className="flex gap-2">
                <button
                  className="flex-1 rounded-xl border border-zinc-300 py-3 text-base font-semibold text-zinc-600"
                  onClick={() => { setFailing(null); setReason("") }}
                >
                  {t("Keep")}
                </button>
                <button
                  disabled={busy === task.name || !reason.trim()}
                  onClick={() =>
                    run(task.name, "kamra.housekeeping.hk_fail_inspection", { reason: reason.trim() }).then((ok) => {
                      if (!ok) return
                      setFailing(null)
                      setReason("")
                    })
                  }
                  className="flex-1 rounded-xl bg-rose-600 py-3 text-base font-semibold text-white disabled:opacity-50"
                >
                  {t("Fail and re-clean")}
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </li>
  )

  return (
    <div className="min-h-screen bg-zinc-50 pb-20">
      <header className="sticky top-0 z-40 flex items-center gap-2 border-b border-zinc-200 bg-white px-4 py-3">
        <img src={asset("kamra-mark.svg")} alt="" className="size-6" aria-hidden />
        <span className="font-semibold">{t("Housekeeping")}</span>
        <span className="ml-auto flex items-center gap-3">
          <button
            onClick={() => { setLogItem({ desc: "", condition: "Found", room: "" }); setLogMsg(null); setLogErr(null) }}
            aria-label={t("Log a lost or found item")}
          >
            <PackageSearch className="size-5 text-zinc-400" />
          </button>
          <button onClick={load} aria-label={t("Refresh")}>
            <RefreshCw className="size-5 text-zinc-400" />
          </button>
          <button
            onClick={() => logout().then(() => setAuth("anon"))}
            aria-label={t("Sign out")}
          >
            <LogOut className="size-5 text-zinc-400" />
          </button>
        </span>
      </header>

      <main className="mx-auto max-w-lg px-3 py-4">
        {notice && (
          <div
            role="alert"
            className="mb-3 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-800"
          >
            <span className="flex-1">{notice}</span>
            <button onClick={() => setNotice(null)} aria-label={t("Dismiss")}>
              <X className="size-4" />
            </button>
          </div>
        )}
        {alerts && (view === "mine" || view === "pool") && (
          alerts.state === "on" ? (
            <p className="mb-3 px-1 text-xs text-zinc-500">{t("This phone rings for room checks.")}</p>
          ) : (
            <div className="mb-3 flex items-center gap-3 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2.5 text-sm text-amber-900">
              <span className="flex-1">
                {alerts.state === "denied"
                  ? t("Alerts are blocked for this site. Allow notifications in the browser's settings.")
                  : alerts.state === "insecure"
                    ? t("Phone alerts need an https address.")
                    : alerts.state === "unsupported"
                      ? t("This browser can't ring. On an iPhone, add this app to the Home Screen and open it from there.")
                      : t("Get a ring on this phone when a room needs a check.")}
              </span>
              {alerts.state === "off" && <Button onClick={ring}>{t("Turn on alerts")}</Button>}
            </div>
          )
        )}
        {view === "mine" && (
          <>
            <p className="mb-3 px-1 text-sm text-zinc-500">
              {tn(mine.length, "{n} task for you - arrivals first", "{n} tasks for you - arrivals first")}
            </p>
            <ul className="space-y-3">
              {mine.map((task) => <TaskCard key={task.name} task={task} />)}
              {mine.length === 0 && (
                <li className="rounded-2xl border border-dashed border-zinc-300 p-8 text-center text-zinc-400">
                  {t("Nothing assigned to you. Check")}{" "}
                  <button className="font-semibold text-brand-700" onClick={() => setView("pool")}>
                    {t("Available")}
                  </button>{" "}
                  {t("to pick up a room.")}
                </li>
              )}
            </ul>
          </>
        )}

        {view === "pool" && (
          <>
            <p className="mb-3 px-1 text-sm text-zinc-500">
              {t("{n} unassigned - take one to add it to your list", { n: pool.length })}
            </p>
            <ul className="space-y-3">
              {pool.map((task) => <TaskCard key={task.name} task={task} />)}
              {pool.length === 0 && (
                <li className="rounded-2xl border border-dashed border-zinc-300 p-8 text-center text-zinc-400">
                  {t("No unassigned rooms right now.")}
                </li>
              )}
            </ul>
          </>
        )}

        {view === "rooms" && toCount.length > 0 && (
          <section className="mb-3 rounded-2xl border border-violet-200 bg-violet-50 p-3">
            <h2 className="mb-2 text-sm font-semibold text-violet-900">{t("Guests leaving today - count these rooms")}</h2>
            <ul className="space-y-2">
              {toCount.map((r) => (
                <li key={r.reservation}>
                  <button
                    onClick={() => { setCounting({ room: r.room, num: r.room_number }); setCountMsg(null) }}
                    className={cn(
                      "flex w-full items-center gap-3 rounded-xl border bg-white px-3 py-2.5 text-left active:bg-zinc-50",
                      r.counted ? "border-emerald-200" : "border-violet-300",
                    )}
                  >
                    <span className="text-xl font-bold tabular-nums">{r.room_number}</span>
                    <span className="min-w-0 flex-1 truncate text-sm text-zinc-500">{r.guest_name}</span>
                    <span className={cn("text-sm font-semibold", r.counted ? "text-emerald-700" : "text-violet-700")}>
                      {r.counted ? t("counted") : r.left ? t("left - count now") : t("to count")}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {view === "rooms" && (
          <div className="grid grid-cols-3 gap-2">
            {(data?.rooms ?? []).map((r) => (
              <button
                key={r.name}
                onClick={() => setRoomMenu(r)}
                className={cn(
                  "relative rounded-xl border p-3 text-center active:brightness-95",
                  hkTone[r.housekeeping_status],
                )}
              >
                {r.vip ? (
                  <Star className="absolute right-1.5 top-1.5 size-3.5 fill-amber-400 text-amber-400" aria-label={translate("VIP")} />
                ) : null}
                <div className="flex items-center justify-center gap-1 text-xl font-bold">
                  {r.room_number}
                  {r.occupancy_status === "Occupied" && (
                    <BedDouble className="size-4" aria-hidden />
                  )}
                </div>
                <div className="mt-0.5 text-[10px] font-medium uppercase tracking-wide opacity-70">
                  {t(r.housekeeping_status)}
                </div>
                <div className="mt-1 flex items-center justify-center gap-1">
                  {r.arrival_today && (
                    <span className="inline-flex items-center gap-0.5 text-[9px] font-medium">
                      <Plane className="size-3" aria-label={translate("Arrival today")} />
                      {r.eta || ""}
                    </span>
                  )}
                  {r.departure_today ? (
                    <Clock className="size-3" aria-label={translate("Departure today")} />
                  ) : null}
                </div>
              </button>
            ))}
          </div>
        )}
        {view === "rooms" && (
          <p className="mt-3 text-center text-xs text-zinc-400">
            {t("Tap a room to count its items, or to post minibar or laundry to an occupied room.")}
          </p>
        )}

        {view === "laundry" && <HkLaundry rooms={data?.rooms ?? []} />}
      </main>

      <nav className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-4 border-t border-zinc-200 bg-white">
        {(
          [
            ["mine", t("My Tasks{n}", { n: mine.length ? ` (${mine.length})` : "" })],
            ["pool", t("Available{n}", { n: pool.length ? ` (${pool.length})` : "" })],
            ["rooms", t("Rooms")],
            ["laundry", t("Laundry")],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            onClick={() => setView(key)}
            className={cn(
              "py-3.5 text-sm font-semibold",
              view === key ? "text-brand-700" : "text-zinc-400",
            )}
          >
            {translate(label)}
          </button>
        ))}
      </nav>

      {logItem && (
        <div
          className="fixed inset-0 z-50 flex items-end bg-black/40"
          onClick={() => setLogItem(null)}
        >
          <div
            className="w-full rounded-t-2xl bg-white p-4"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 className="mb-3 text-lg font-semibold">{t("Log an item")}</h2>
            {logMsg ? (
              <div className="space-y-3">
                <p className="rounded-xl bg-emerald-50 px-3 py-3 text-emerald-800">
                  {logMsg}
                </p>
                <button
                  className="w-full rounded-xl bg-brand-600 py-3 text-base font-semibold text-white"
                  onClick={() => setLogItem(null)}
                >
                  {t("Done")}
                </button>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="grid grid-cols-3 gap-2">
                  {["Found", "Missing", "Damaged"].map((c) => (
                    <button
                      key={c}
                      onClick={() => setLogItem({ ...logItem, condition: c })}
                      className={cn(
                        "rounded-xl border py-2.5 text-sm font-semibold",
                        logItem.condition === c
                          ? "border-brand-500 bg-brand-50 text-brand-700"
                          : "border-zinc-300 text-zinc-600",
                      )}
                    >
                      {t(c)}
                    </button>
                  ))}
                </div>
                <input
                  className="w-full rounded-xl border border-zinc-300 px-3 py-3 text-base"
                  placeholder={t("What is it? (e.g. black umbrella)")}
                  value={logItem.desc}
                  autoFocus
                  onChange={(e) => setLogItem({ ...logItem, desc: e.target.value })}
                />
                <select
                  className="w-full rounded-xl border border-zinc-300 px-3 py-3 text-base"
                  value={logItem.room}
                  onChange={(e) => setLogItem({ ...logItem, room: e.target.value })}
                >
                  <option value="">{t("Room (optional)")}</option>
                  {(data?.rooms ?? []).map((r) => (
                    <option key={r.name} value={r.name}>{r.room_number}</option>
                  ))}
                </select>
                {logErr && (
                  <p role="alert" className="rounded-xl bg-rose-50 px-3 py-2.5 text-sm text-rose-800">
                    {logErr}
                  </p>
                )}
                <div className="flex gap-2">
                  <button
                    className="flex-1 rounded-xl border border-zinc-300 py-3 text-base font-semibold text-zinc-600"
                    onClick={() => setLogItem(null)}
                  >
                    {t("Cancel")}
                  </button>
                  <button
                    disabled={!logItem.desc.trim() || busy === "log"}
                    className="flex-1 rounded-xl bg-brand-600 py-3 text-base font-semibold text-white disabled:opacity-50"
                    onClick={async () => {
                      setBusy("log")
                      setLogErr(null)
                      try {
                        await call("kamra.api.hk_log_item", {
                          property: getCurrentProperty(),
                          item_description: logItem.desc.trim(),
                          condition: logItem.condition,
                          room: logItem.room || null,
                        })
                        setLogMsg(t("Logged {condition}: {desc}", {
                          condition: logItem.condition.toLowerCase(),
                          desc: logItem.desc.trim(),
                        }))
                      } catch (e) {
                        setLogErr(serverError(e))
                      } finally {
                        setBusy(null)
                      }
                    }}
                  >
                    {t("Log it")}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {countMsg && (
        <div
          role="status"
          className={cn(
            "fixed inset-x-3 bottom-16 z-50 flex items-start gap-2 rounded-xl px-3 py-2.5 text-sm shadow-lg",
            countMsg.missing ? "bg-rose-600 text-white" : "bg-emerald-600 text-white",
          )}
        >
          <span className="flex-1">{countMsg.text}</span>
          <button onClick={() => setCountMsg(null)} aria-label={t("Dismiss")}>
            <X className="size-4" />
          </button>
        </div>
      )}

      {roomMenu && (
        <div className="fixed inset-0 z-50 flex items-end bg-black/40" onClick={() => setRoomMenu(null)}>
          <div className="w-full space-y-2 rounded-t-2xl bg-white p-4" onClick={(e) => e.stopPropagation()}>
            <h2 className="mb-1 text-lg font-semibold">{t("Room {num}", { num: roomMenu.room_number })}</h2>
            <button
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-brand-600 py-3 text-base font-semibold text-white"
              onClick={() => {
                setCounting({ room: roomMenu.name, num: roomMenu.room_number })
                setCountMsg(null)
                setRoomMenu(null)
              }}
            >
              <Boxes className="size-5" aria-hidden />
              {t("Count room items")}
            </button>
            {roomMenu.occupancy_status === "Occupied" && (
              <button
                className="w-full rounded-xl border border-zinc-300 py-3 text-base font-semibold text-zinc-700"
                onClick={() => {
                  setCharge({ room: roomMenu.name, num: roomMenu.room_number, type: "Minibar", desc: "", amount: "" })
                  setChargeMsg(null)
                  setRoomMenu(null)
                }}
              >
                {t("Post minibar or laundry")}
              </button>
            )}
            <button className="w-full py-2 text-sm font-medium text-zinc-500" onClick={() => setRoomMenu(null)}>
              {t("Cancel")}
            </button>
          </div>
        </div>
      )}

      {counting && (
        <div className="fixed inset-0 z-50 flex items-end bg-black/40" onClick={() => setCounting(null)}>
          <div
            className="max-h-[92vh] w-full overflow-y-auto rounded-t-2xl bg-zinc-50 p-4"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 className="mb-2 text-lg font-semibold">{t("Count room {num}", { num: counting.num })}</h2>
            <RoomCount
              big
              room={counting.room}
              task={counting.task}
              onCancel={() => setCounting(null)}
              onDone={(missing) => {
                setCountMsg({
                  missing: missing.length > 0,
                  text: missing.length
                    ? t("Room {num}: missing {items}. The front desk will see it at checkout.", {
                        num: counting.num,
                        items: missing.join(", "),
                      })
                    : t("Room {num}: all items there.", { num: counting.num }),
                })
                setCounting(null)
                load()
              }}
            />
          </div>
        </div>
      )}

      {charge && (
        <div
          className="fixed inset-0 z-50 flex items-end bg-black/40"
          onClick={() => setCharge(null)}
        >
          <div
            className="w-full rounded-t-2xl bg-white p-4"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 className="mb-3 text-lg font-semibold">
              {t("Post to room {num}", { num: charge.num })}
            </h2>
            {chargeMsg ? (
              <div className="space-y-3">
                <p className="rounded-xl bg-emerald-50 px-3 py-3 text-emerald-800">
                  {chargeMsg}
                </p>
                <button
                  className="w-full rounded-xl bg-brand-600 py-3 text-base font-semibold text-white"
                  onClick={() => setCharge(null)}
                >{translate("Done")}</button>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-2">
                  {["Minibar", "Laundry"].map((type) => (
                    <button
                      key={type}
                      onClick={() => setCharge({ ...charge, type: type })}
                      className={cn(
                        "rounded-xl border py-2.5 text-sm font-semibold",
                        charge.type === type
                          ? "border-brand-500 bg-brand-50 text-brand-700"
                          : "border-zinc-300 text-zinc-600",
                      )}
                    >
                      {t(type)}
                    </button>
                  ))}
                </div>
                <input
                  className="w-full rounded-xl border border-zinc-300 px-3 py-3 text-base"
                  placeholder={(charge.type === "Minibar" ? t("e.g. 2 cola, 1 water") : t("e.g. 3 shirts pressed"))}
                  value={charge.desc}
                  autoFocus
                  onChange={(e) => setCharge({ ...charge, desc: e.target.value })}
                />
                <input
                  className="w-full rounded-xl border border-zinc-300 px-3 py-3 text-base"
                  placeholder={t("Amount {cur}", { cur: cur() })}
                  inputMode={moneyDigits() > 0 ? "decimal" : "numeric"}
                  value={charge.amount}
                  onChange={(e) => setCharge({ ...charge, amount: e.target.value })}
                />
                {charge.amount.trim() !== "" && chargeAmount === null && (
                  <p role="alert" className="rounded-xl bg-rose-50 px-3 py-2.5 text-sm text-rose-800">
                    {t("Check the amount. Type it like {example}.", { example: fmtAmount(15000) })}
                  </p>
                )}
                <div className="flex gap-2">
                  <button
                    className="flex-1 rounded-xl border border-zinc-300 py-3 text-base font-semibold text-zinc-600"
                    onClick={() => setCharge(null)}
                  >
                    {t("Cancel")}
                  </button>
                  <button
                    disabled={!charge.desc.trim() || chargeAmount === null || busy === "charge"}
                    className="flex-1 rounded-xl bg-brand-600 py-3 text-base font-semibold text-white disabled:opacity-50"
                    onClick={async () => {
                      setBusy("charge")
                      try {
                        await call("kamra.api.hk_post_consumable", {
                          room: charge.room,
                          charge_type: charge.type,
                          description: charge.desc.trim(),
                          amount: chargeAmount,
                        })
                        setChargeMsg(t("Posted {amount} {type} to room {num}.", {
                          amount: fmtMoney(chargeAmount),
                          type: charge.type.toLowerCase(),
                          num: charge.num,
                        }))
                        load()
                      } catch (e) {
                        setChargeMsg(serverError(e))
                      } finally {
                        setBusy(null)
                      }
                    }}
                  >
                    {t("Post {amount}", { amount: chargeAmount === null ? `${cur()}0` : fmtMoney(chargeAmount) })}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
