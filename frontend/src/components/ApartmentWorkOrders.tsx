import { useCallback, useEffect, useRef, useState } from "react"
import { call, getCurrentProperty, serverError } from "../lib/api"
import { useT } from "../lib/i18n"
import { Button } from "./ui/button"

type Status = "PendingApproval" | "Approved" | "Assigned" | "InProgress" | "ReadyForInspection" | "Closed" | "Rejected"
type Kind = "issue" | "cleaning"
interface PhotoEvidence {
  name: string; reference: string; purpose: "request" | "completion"
  uploaded_by: string; uploaded_at: string; sha256: string; byte_length: number
}
interface WorkOrder {
  name: string; lease: string; property: string; room: string; room_number: string
  kind: Kind; title: string; description: string; priority: string; status: Status
  requested_by: string; requested_at: string; assigned_to?: string; approval_reason?: string
  work_note?: string; evidence?: string; inspection_note?: string; expense_request_reference?: string
  can_update: boolean; history: { action: string; by: string; at: string; note?: string; status: Status; evidence?: string }[]
  can_upload_evidence?: boolean; attachments?: PhotoEvidence[]
}
interface Queue {
  lease?: string; property?: string; orders: WorkOrder[]
  capabilities: { can_request: boolean; can_approve_ops: boolean; can_approve_finance: boolean; can_assign: boolean; can_inspect: boolean }
  assignees: { name: string; full_name: string; kinds: Kind[] }[]
  handover_blocked: boolean; handover_message: string
}
interface Props { lease?: string; property?: string; revision?: number; rooms?: { room: string; room_number?: string }[] }
type Run = (method: string, values: Record<string, unknown>) => Promise<boolean>
const field = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50"
const labels: Record<Status, string> = {
  PendingApproval: "Pending office approval", Approved: "Approved", Assigned: "Assigned",
  InProgress: "In progress", ReadyForInspection: "Ready for inspection", Closed: "Inspected and closed", Rejected: "Rejected",
}

/** With no lease, this is the assigned-worker queue and never calls Lease APIs. */
export default function ApartmentWorkOrders(props: Props) {
  const property = props.property || getCurrentProperty()
  return <WorkQueue key={props.lease || property} {...props} property={property} />
}

function WorkQueue({ lease, property = "", revision = 0, rooms = [] }: Props) {
  const { t } = useT()
  const [queue, setQueue] = useState<Queue | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [needsReload, setNeedsReload] = useState(false)
  const [kind, setKind] = useState<Kind>("issue")
  const [title, setTitle] = useState("")
  const [description, setDescription] = useState("")
  const [priority, setPriority] = useState("normal")
  const [targetRoom, setTargetRoom] = useState("")
  const targetAvailable = !targetRoom || rooms.some(room => room.room === targetRoom)
  useEffect(() => { if (!targetAvailable) setTargetRoom("") }, [targetAvailable])
  const live = useRef(true)
  const lock = useRef(false)
  const attempt = useRef<{ payload: string; key: string } | null>(null)
  useEffect(() => { live.current = true; return () => { live.current = false } }, [])
  const load = useCallback(async () => {
    setLoading(true)
    try {
      const result = await call<Queue>(`kamra.apartment_work_orders.${lease ? "list_orders" : "list_my_orders"}`, lease ? { lease } : { property })
      if (!live.current) return false
      if ((lease && result.lease !== lease) || (!lease && result.property !== property)) throw new Error("The work queue changed. Reload this page.")
      setQueue(result); setError(""); setNeedsReload(false)
      return true
    } catch (e) {
      if (live.current) { setError(serverError(e)); setNeedsReload(true) }
      return false
    } finally { if (live.current) setLoading(false) }
  }, [lease, property])
  useEffect(() => { void load() }, [load, revision])
  const run: Run = async (method, values) => {
    if (lock.current || needsReload) return false
    lock.current = true; setBusy(true); setError(""); setNotice("")
    try {
      await call<Queue>(`kamra.apartment_work_orders.${method}`, values)
      if (!live.current) return false
      const refreshed = await load()
      if (refreshed) setNotice(t("Work queue updated."))
      return refreshed
    } catch (e) {
      if (live.current) { setError(serverError(e)); setNeedsReload(true) }
      return false
    } finally { lock.current = false; if (live.current) setBusy(false) }
  }
  const create = async () => {
    if (!lease || !targetAvailable || !title.trim() || !description.trim()) return
    const values = { lease, kind, title: title.trim(), description: description.trim(), priority, ...(targetRoom ? { room: targetRoom } : {}) }
    const payload = JSON.stringify(values)
    if (attempt.current?.payload !== payload) attempt.current = { payload, key: crypto.randomUUID() }
    if (await run("create_order", { ...values, idempotency_key: attempt.current.key })) {
      setTitle(""); setDescription(""); setPriority("normal"); attempt.current = null
    }
  }
  const disabled = busy || loading || needsReload
  return <section className="mt-5 rounded-xl border border-zinc-200 bg-white p-4 sm:p-5" aria-label={t("Apartment work orders")}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="font-semibold">{t(lease ? "Room issues and cleaning" : "Apartment work queue")}</h2>
      <Button type="button" variant="outline" disabled={busy} onClick={() => void load()}>{t("Refresh")}</Button>
    </div>
    <p className="mt-2 text-sm text-zinc-600">{t("Request → office approval → assigned staff work and evidence → staff inspection.")}</p>
    {error && <p className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-800" role="alert">{error}</p>}
    {needsReload && <p className="mt-2 text-sm text-amber-800">{t("Refresh the queue before retrying an action.")}</p>}
    {notice && <p className="mt-2 text-sm text-emerald-700" role="status">{notice}</p>}
    {lease && queue?.handover_message && <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{t(queue.handover_message)}</p>}
    {lease && queue?.capabilities.can_request && <div className="mt-4 grid gap-3 rounded-lg bg-zinc-50 p-3 sm:grid-cols-2">
      {rooms.length > 0 && <label className="text-sm sm:col-span-2">{t("Unit for this work request")}<select aria-label={t("Unit for this work request")} className={field} value={targetRoom} disabled={disabled} onChange={event => setTargetRoom(event.target.value)}><option value="">{t("Current unit")}</option>{[...new Map(rooms.map(room => [room.room, room])).values()].map(room => <option key={room.room} value={room.room}>{room.room_number || room.room}</option>)}</select></label>}
      <label className="text-sm">{t("Work type")}<select aria-label={t("Work type")} className={field} value={kind} disabled={disabled} onChange={e => setKind(e.target.value as Kind)}><option value="issue">{t("Room issue / repair")}</option><option value="cleaning">{t("Cleaning")}</option></select></label>
      <label className="text-sm">{t("Queue priority")}<select aria-label={t("Queue priority")} className={field} value={priority} disabled={disabled} onChange={e => setPriority(e.target.value)}><option value="normal">{t("Normal")}</option><option value="high">{t("High")}</option><option value="urgent">{t("Urgent")}</option></select></label>
      <label className="text-sm sm:col-span-2">{t("Title")}<input className={field} value={title} maxLength={140} disabled={disabled} onChange={e => setTitle(e.target.value)} /></label>
      <label className="text-sm sm:col-span-2">{t("Description")}<textarea className={field} value={description} maxLength={2000} disabled={disabled} onChange={e => setDescription(e.target.value)} /></label>
      <p className="text-xs text-zinc-600 sm:col-span-2">{t("Urgent requests still require office approval. For handover, request cleaning after tenant move-out and finish its inspection.")}</p>
      <Button type="button" disabled={disabled || !targetAvailable || !title.trim() || !description.trim()} onClick={() => void create()}>{t("Submit for office approval")}</Button>
    </div>}
    {loading && !queue && <p className="mt-4 text-sm">{t("Loading work queue…")}</p>}
    {queue && queue.orders.length === 0 && <p className="mt-4 text-sm text-zinc-500">{t("No work orders in this queue.")}</p>}
    <div className="mt-4 space-y-3">{queue?.orders.map(order => <OrderCard key={order.name} order={order} queue={queue} disabled={disabled} run={run} />)}</div>
  </section>
}

function OrderCard({ order, queue, disabled, run }: { order: WorkOrder; queue: Queue; disabled: boolean; run: Run }) {
  const { t } = useT()
  const [note, setNote] = useState("")
  const [evidence, setEvidence] = useState("")
  const [expense, setExpense] = useState("")
  const [assignee, setAssignee] = useState(order.assigned_to || "")
  const [photo, setPhoto] = useState<File | null>(null)
  const [photoError, setPhotoError] = useState("")
  const [readingPhoto, setReadingPhoto] = useState(false)
  const photoInput = useRef<HTMLInputElement>(null)
  const photoAttempt = useRef<{ data: string; key: string } | null>(null)
  const live = useRef(true)
  const photoLock = useRef(false)
  useEffect(() => { live.current = true; return () => { live.current = false } }, [])
  const pending = order.status === "PendingApproval" && queue.capabilities.can_approve_ops
  const assigning = ["Approved", "Assigned", "InProgress"].includes(order.status) && queue.capabilities.can_assign
  const inspecting = order.status === "ReadyForInspection" && queue.capabilities.can_inspect
  const working = order.can_update
  useEffect(() => { setNote(""); setEvidence(""); setAssignee(order.assigned_to || "") }, [order.status, order.assigned_to])
  useEffect(() => {
    const latest = [...(order.attachments || [])].reverse().find(image => image.purpose === "completion" && image.uploaded_by === order.assigned_to)
    if (latest && order.status === "InProgress") setEvidence(latest.reference)
  }, [order.attachments?.length, order.assigned_to, order.status])
  const action = (method: string, values: Record<string, unknown>) => void run(method, { order: order.name, ...values })
  const upload = async () => {
    if (!photo || disabled || photoLock.current) return
    if (photo.size > 1024 * 1024 || !["image/png", "image/jpeg"].includes(photo.type)) {
      setPhotoError(t("Choose a JPG or PNG photo up to 1 MiB.")); return
    }
    photoLock.current = true; setReadingPhoto(true); setPhotoError("")
    try {
      const data = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onerror = () => reject(new Error("The photo could not be read."))
        reader.onload = () => typeof reader.result === "string" ? resolve(reader.result) : reject(new Error("The photo could not be read."))
        reader.readAsDataURL(photo)
      })
      if (!live.current) return
      if (photoAttempt.current?.data !== data) photoAttempt.current = { data, key: crypto.randomUUID() }
      if (await run("upload_evidence", { order: order.name, data, idempotency_key: photoAttempt.current.key })) {
        if (!live.current) return
        setPhoto(null); photoAttempt.current = null
        if (photoInput.current) photoInput.current.value = ""
      }
    } catch (e) { if (live.current) setPhotoError(serverError(e)) }
    finally { photoLock.current = false; if (live.current) setReadingPhoto(false) }
  }
  return <article className="rounded-lg border border-zinc-200 p-3">
    <div className="flex flex-wrap justify-between gap-2"><h3 className="font-medium">{order.room_number} · {order.title}</h3><span className="rounded-full bg-zinc-100 px-2 py-1 text-xs">{t(labels[order.status])}</span></div>
    <p className="mt-1 whitespace-pre-wrap text-sm">{order.description}</p>
    <p className="mt-1 text-xs text-zinc-500">{t(order.kind === "cleaning" ? "Cleaning" : "Room issue / repair")} · {t(order.priority)} · {order.assigned_to || t("Unassigned")}</p>
    {order.evidence && <p className="mt-2 break-words text-sm">{t("Evidence")}: {order.evidence}</p>}
    {order.inspection_note && <p className="mt-1 text-sm">{t("Inspection")}: {order.inspection_note}</p>}
    {order.expense_request_reference && <p className="mt-1 text-xs text-zinc-500">{t("External expense request")}: {order.expense_request_reference}</p>}
    {(order.attachments || []).length > 0 && <div className="mt-3 space-y-2">{order.attachments?.map(image => <EvidencePhoto key={image.name} order={order.name} image={image} />)}</div>}
    {order.can_upload_evidence && <div className="mt-3 rounded-lg bg-zinc-50 p-3">
      <label className="block text-sm">{t(order.status === "PendingApproval" ? "Attach request photo" : "Attach completion photo")}<input ref={photoInput} className={`${field} mt-1`} type="file" accept="image/jpeg,image/png" disabled={disabled || readingPhoto} onChange={event => { setPhoto(event.target.files?.[0] || null); setPhotoError("") }} /></label>
      <p className="mt-1 text-xs text-zinc-500">{t("JPG or PNG, up to 1 MiB each. Photos stay private to this work order.")}</p>
      {photoError && <p className="mt-1 text-sm text-red-700" role="alert">{photoError}</p>}
      <Button className="mt-2" type="button" disabled={disabled || readingPhoto || !photo} onClick={() => void upload()}>{t(readingPhoto ? "Uploading photo…" : "Upload private photo")}</Button>
    </div>}
    {(pending || working || inspecting) && <label className="mt-3 block text-sm">{t(pending ? "Approval / rejection reason" : inspecting ? "Inspection note" : "Work note")}<textarea aria-label={t(pending ? "Approval / rejection reason" : inspecting ? "Inspection note" : "Work note")} className={field} value={note} maxLength={2000} disabled={disabled} onChange={e => setNote(e.target.value)} /></label>}
    {pending && <>
      <label className="mt-2 block text-sm">{t("External expense request reference (optional)")}<input className={field} value={expense} maxLength={140} disabled={disabled} onChange={e => setExpense(e.target.value)} /></label>
      <div className="mt-2 flex flex-wrap gap-2"><Button type="button" disabled={disabled || !note.trim()} onClick={() => action("approve_order", { decision: "approve", reason: note, expense_request_reference: expense })}>{t("Approve work")}</Button><Button type="button" variant="outline" disabled={disabled || !note.trim()} onClick={() => action("approve_order", { decision: "reject", reason: note, expense_request_reference: expense })}>{t("Reject request")}</Button></div>
    </>}
    {assigning && <div className="mt-3 flex flex-wrap gap-2"><select className={`${field} sm:flex-1`} aria-label={t("Assign staff")} value={assignee} disabled={disabled} onChange={e => setAssignee(e.target.value)}><option value="">{t("Select staff")}</option>{queue.assignees.filter(person => person.kinds.includes(order.kind)).map(person => <option key={person.name} value={person.name}>{person.full_name}</option>)}</select><Button type="button" disabled={disabled || !assignee} onClick={() => action("assign_order", { assignee })}>{t("Assign staff")}</Button></div>}
    {working && <>
      {order.status === "InProgress" && <label className="mt-2 block text-sm">{t("Completion evidence reference")}<input className={field} value={evidence} maxLength={1000} disabled={disabled} onChange={e => setEvidence(e.target.value)} /></label>}
      <Button className="mt-2" type="button" disabled={disabled || !note.trim() || (order.status === "InProgress" && !evidence.trim())} onClick={() => action("update_order", { status: order.status === "Assigned" ? "InProgress" : "ReadyForInspection", note, evidence })}>{t(order.status === "Assigned" ? "Start work" : "Submit for inspection")}</Button>
    </>}
    {inspecting && <div className="mt-2 flex flex-wrap gap-2"><Button type="button" disabled={disabled || !note.trim()} onClick={() => action("inspect_order", { decision: "close", note })}>{t("Inspection passed · close work")}</Button><Button type="button" variant="outline" disabled={disabled || !note.trim()} onClick={() => action("inspect_order", { decision: "rework", note })}>{t("Return for rework")}</Button></div>}
    <details className="mt-3 text-xs text-zinc-500"><summary className="cursor-pointer">{t("Work history")}</summary><ol className="mt-2 space-y-1">{order.history.map((event, index) => <li key={index}>{event.at} · {event.by} · {event.action} · {t(labels[event.status])}{event.note ? ` · ${event.note}` : ""}</li>)}</ol></details>
  </article>
}

function EvidencePhoto({ order, image }: { order: string; image: PhotoEvidence }) {
  const { t } = useT()
  const [data, setData] = useState("")
  const [error, setError] = useState("")
  const [loading, setLoading] = useState(false)
  const live = useRef(true)
  useEffect(() => { live.current = true; return () => { live.current = false } }, [])
  const view = async () => {
    if (loading) return
    if (data) { setData(""); return }
    setLoading(true); setError("")
    try {
      const result = await call<{ name: string; data_url: string }>("kamra.apartment_work_orders.evidence_image", { order, evidence: image.name })
      if (!live.current) return
      if (result.name !== image.name || !result.data_url.startsWith("data:image/jpeg;base64,")) throw new Error("The photo does not match this work order.")
      setData(result.data_url)
    } catch (e) { if (live.current) setError(serverError(e)) }
    finally { if (live.current) setLoading(false) }
  }
  return <div className="rounded-lg border border-zinc-200 p-2 text-xs">
    <div className="flex flex-wrap items-center justify-between gap-2"><span>{t(image.purpose === "completion" ? "Completion photo" : "Request photo")} · {image.uploaded_by} · {image.uploaded_at}</span><Button type="button" variant="outline" disabled={loading} onClick={() => void view()}>{t(loading ? "Loading photo…" : data ? "Hide photo" : "View private photo")}</Button></div>
    {error && <p className="mt-1 text-red-700" role="alert">{error}</p>}
    {data && <img className="mt-2 max-h-72 max-w-full rounded-lg object-contain" src={data} alt={t("Private work order evidence")} />}
  </div>
}
