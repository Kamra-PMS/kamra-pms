import { useEffect, useRef, useState } from "react"
import { Button } from "../components/ui/button"
import { call, serverError } from "../lib/api"

interface MoveOutSummary {
  lease: string
  status: string
  notice_date: string | null
  scheduled_move_out_date: string | null
  notice_period_days: number
  recommended_notice_days: number
  actual_move_out_date: string | null
  inspection_status: string
  inspection_note: string
  inspection_evidence: string
  deposit_received: string
  confirmed_deductions: string
  settlement_status: string
  settlement_net_amount: string
  refund_due_days: number
  refund_due_date: string | null
  settlement_paid_at: string | null
  settlement_paid_reference: string
}

const field = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm disabled:bg-zinc-50"

const STATUS_BADGE: Record<string, { label: string; cls: string }> = {
  PendingReview: { label: "รอตรวจยอด", cls: "bg-amber-100 text-amber-900" },
  PendingRefund: { label: "รอคืนเงิน", cls: "bg-sky-100 text-sky-900" },
  PendingPayment: { label: "รอรับชำระ", cls: "bg-rose-100 text-rose-900" },
  Settled: { label: "จบรายการการเงิน", cls: "bg-emerald-100 text-emerald-900" },
}

function makeKey(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

export function ApartmentMoveOut({ lease, canManage, currency, revision = 0 }: {
  lease: string
  canManage: boolean
  currency: string
  revision?: number
}) {
  const [summary, setSummary] = useState<MoveOutSummary | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")

  const [noticeDate, setNoticeDate] = useState("")
  const [scheduledDate, setScheduledDate] = useState("")
  const [inspectionStatus, setInspectionStatus] = useState<"PendingReview" | "Completed">("Completed")
  const [deductions, setDeductions] = useState("0")
  const [inspectionNote, setInspectionNote] = useState("")
  const [inspectionEvidence, setInspectionEvidence] = useState("")
  const [refundDueDays, setRefundDueDays] = useState<number>(0)

  const [payRef, setPayRef] = useState("")
  const [payReason, setPayReason] = useState("")
  const [payEvidence, setPayEvidence] = useState("")
  const payKeyRef = useRef<string | null>(null)
  const submitLock = useRef(false)

  useEffect(() => {
    let alive = true
    call<MoveOutSummary>("kamra.apartment_moveout.get_moveout_summary", { lease })
      .then((row) => {
        if (!alive) return
        setSummary(row)
        setNoticeDate(row.notice_date || new Date().toISOString().slice(0, 10))
        setScheduledDate(row.scheduled_move_out_date || "")
        setDeductions(row.confirmed_deductions || "0")
        setInspectionNote(row.inspection_note || "")
        setInspectionEvidence(row.inspection_evidence || "")
        setRefundDueDays(row.refund_due_days || 0)
        setInspectionStatus(row.inspection_status === "PendingReview" ? "PendingReview" : "Completed")
      })
      .catch(() => {})
    return () => { alive = false }
  }, [lease, revision])

  async function saveNotice(e: React.FormEvent) {
    e.preventDefault()
    if (submitLock.current || !noticeDate || !scheduledDate) return
    submitLock.current = true
    setBusy(true); setError(""); setNotice("")
    try {
      const next = await call<MoveOutSummary>("kamra.apartment_moveout.record_moveout_notice", {
        lease, notice_date: noticeDate, scheduled_move_out_date: scheduledDate,
      })
      setSummary(next)
      setNotice("บันทึกวันรับแจ้งย้ายออกและวันนัดคืนห้องแล้ว")
    } catch (err) {
      setError(serverError(err))
    } finally {
      submitLock.current = false; setBusy(false)
    }
  }

  async function saveInspection(e: React.FormEvent) {
    e.preventDefault()
    if (submitLock.current) return
    submitLock.current = true
    setBusy(true); setError(""); setNotice("")
    try {
      const next = await call<MoveOutSummary>("kamra.apartment_moveout.record_moveout_inspection", {
        lease,
        inspection_status: inspectionStatus,
        confirmed_deductions: deductions || "0",
        note: inspectionNote,
        evidence: inspectionEvidence,
        refund_due_days: refundDueDays,
      })
      setSummary(next)
      payKeyRef.current = null
      setNotice(next.settlement_status === "Settled"
        ? "ยอดสุทธิเป็น 0 จบรายการการเงินแล้ว (ไม่สร้างธุรกรรม)"
        : "บันทึกผลตรวจรับห้องและสรุปยอดเงินประกันแล้ว")
    } catch (err) {
      setError(serverError(err))
    } finally {
      submitLock.current = false; setBusy(false)
    }
  }

  async function confirmPayment(e: React.FormEvent) {
    e.preventDefault()
    if (submitLock.current || !payRef.trim() || !payReason.trim()) return
    submitLock.current = true
    setBusy(true); setError(""); setNotice("")
    const key = payKeyRef.current || makeKey("settle")
    payKeyRef.current = key
    try {
      const next = await call<MoveOutSummary>("kamra.apartment_moveout.confirm_settlement_payment", {
        lease,
        reference: payRef.trim(),
        reason: payReason.trim(),
        evidence: payEvidence.trim(),
        idempotency_key: key,
      })
      setSummary(next)
      payKeyRef.current = null
      setPayRef(""); setPayReason(""); setPayEvidence("")
      setNotice("บันทึกการชำระ/คืนเงินจริงเรียบร้อยแล้ว")
    } catch (err) {
      setError(serverError(err))
    } finally {
      submitLock.current = false; setBusy(false)
    }
  }

  if (!summary) return null

  const receivedNum = Number(summary.deposit_received || 0)
  const deductNum = Number(deductions || 0)
  const previewNet = Number.isFinite(deductNum) ? receivedNum - deductNum : receivedNum
  const badge = STATUS_BADGE[summary.settlement_status]

  return (
    <section className="mt-5 space-y-4 rounded-xl border border-zinc-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="font-semibold text-zinc-900">ปิดสัญญา คืนห้อง และสรุปเงินประกัน</h3>
          <p className="text-xs text-zinc-500">
            สถานะคืนห้อง งานแม่บ้าน และการเงินแยกจากกัน สามารถสรุปและคืน/รับเงินได้ทันทีโดยไม่ต้องรอแม่บ้าน
          </p>
        </div>
        {badge && (
          <span className={`rounded-full px-3 py-1 text-xs font-medium ${badge.cls}`}>
            {badge.label}
          </span>
        )}
      </div>

      {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
      {notice && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>}

      <form onSubmit={saveNotice} className="grid gap-3 rounded-lg bg-zinc-50 p-3 sm:grid-cols-3">
        <div className="sm:col-span-3 text-xs font-medium text-zinc-700">
          1. รับแจ้งย้ายออก (เงื่อนไขตามสัญญา: แจ้งล่วงหน้า {summary.recommended_notice_days} วัน)
        </div>
        <label className="space-y-1 text-xs">
          <span>วันที่รับแจ้งย้ายออก</span>
          <input type="date" className={field} value={noticeDate} disabled={!canManage || busy}
            onChange={(e) => setNoticeDate(e.target.value)} required />
        </label>
        <label className="space-y-1 text-xs">
          <span>วันนัดคืนห้อง (แยกจากวันคืนจริง)</span>
          <input type="date" className={field} value={scheduledDate} disabled={!canManage || busy}
            onChange={(e) => setScheduledDate(e.target.value)} required />
        </label>
        <div className="flex items-end">
          {canManage && <Button type="submit" variant="outline" disabled={busy || !noticeDate || !scheduledDate}>บันทึกวันนัดคืนห้อง</Button>}
        </div>
      </form>

      {summary.settlement_status !== "Settled" && (
        <form onSubmit={saveInspection} className="grid gap-3 rounded-lg bg-zinc-50 p-3 sm:grid-cols-2">
          <div className="sm:col-span-2 text-xs font-medium text-zinc-700">
            2. ตรวจรับห้องและสรุปยอดเงินประกัน (เงินประกันที่รับจริง {currency} {summary.deposit_received} − ยอดหักที่ยืนยันแล้ว = ยอดสุทธิ {currency} {previewNet.toFixed(2)})
          </div>
          <label className="space-y-1 text-xs">
            <span>สถานะการตรวจยอด</span>
            <select className={field} value={inspectionStatus} disabled={!canManage || busy}
              onChange={(e) => setInspectionStatus(e.target.value as "PendingReview" | "Completed")}>
              <option value="Completed">ตรวจครบและยืนยันยอดแล้ว</option>
              <option value="PendingReview">รอตรวจยอด (ยังตรวจไม่ครบ)</option>
            </select>
          </label>
          <label className="space-y-1 text-xs">
            <span>ยอดหักที่ยืนยันแล้ว (ค่าเสียหาย/ทำความสะอาด) {currency}</span>
            <input className={field} inputMode="decimal" value={deductions} disabled={!canManage || busy}
              onChange={(e) => setDeductions(e.target.value)} />
          </label>
          {inspectionStatus === "Completed" && previewNet > 0 && (
            <label className="space-y-1 text-xs sm:col-span-2">
              <span>กำหนดคืนเงินประกัน</span>
              <select className={field} value={refundDueDays} disabled={!canManage || busy}
                onChange={(e) => setRefundDueDays(Number(e.target.value))}>
                <option value={0}>คืนทันที</option>
                <option value={1}>กำหนดคืนใน 1 วัน</option>
                <option value={7}>กำหนดคืนใน 7 วัน</option>
                <option value={30}>กำหนดคืนใน 30 วัน</option>
              </select>
            </label>
          )}
          <label className="space-y-1 text-xs">
            <span>หมายเหตุผลตรวจห้อง</span>
            <input className={field} value={inspectionNote} disabled={!canManage || busy}
              onChange={(e) => setInspectionNote(e.target.value)} placeholder="รายละเอียดความเสียหายหรือการทำความสะอาด" />
          </label>
          <label className="space-y-1 text-xs">
            <span>ลิงก์รูป/หลักฐานประกอบ</span>
            <input className={field} value={inspectionEvidence} disabled={!canManage || busy}
              onChange={(e) => setInspectionEvidence(e.target.value)} placeholder="URL รูปถ่ายหรือเลขเอกสารอ้างอิง" />
          </label>
          <div className="sm:col-span-2">
            {canManage && <Button type="submit" disabled={busy}>บันทึกผลตรวจและคำนวณยอด</Button>}
          </div>
        </form>
      )}

      {(summary.settlement_status === "PendingRefund" || summary.settlement_status === "PendingPayment") && (
        <form onSubmit={confirmPayment} className="grid gap-3 rounded-lg border border-sky-200 bg-sky-50 p-3 sm:grid-cols-3">
          <div className="sm:col-span-3 text-xs font-medium text-sky-900">
            {summary.settlement_status === "PendingRefund"
              ? `3. บันทึกเมื่อคืนเงินจริง จำนวน ${currency} ${summary.settlement_net_amount}${summary.refund_due_date ? ` (ครบกำหนด ${summary.refund_due_date})` : ""}`
              : `3. บันทึกเมื่อรับชำระส่วนต่างจริง จำนวน ${currency} ${Math.abs(Number(summary.settlement_net_amount)).toFixed(2)}`}
          </div>
          <label className="space-y-1 text-xs">
            <span>เลขอ้างอิงการโอน/ใบเสร็จ</span>
            <input className={field} value={payRef} disabled={!canManage || busy}
              onChange={(e) => setPayRef(e.target.value)} required />
          </label>
          <label className="space-y-1 text-xs">
            <span>เหตุผล/หมายเหตุ</span>
            <input className={field} value={payReason} disabled={!canManage || busy}
              onChange={(e) => setPayReason(e.target.value)} required />
          </label>
          <label className="space-y-1 text-xs">
            <span>หลักฐาน (ถ้ามี)</span>
            <input className={field} value={payEvidence} disabled={!canManage || busy}
              onChange={(e) => setPayEvidence(e.target.value)} />
          </label>
          <div className="sm:col-span-3">
            {canManage && (
              <Button type="submit" disabled={busy || !payRef.trim() || !payReason.trim()}>
                {summary.settlement_status === "PendingRefund" ? "ยืนยันคืนเงินจริงแล้ว" : "ยืนยันรับชำระส่วนต่างแล้ว"}
              </Button>
            )}
          </div>
        </form>
      )}

      {summary.settlement_status === "Settled" && (
        <p className="rounded-lg bg-emerald-50 p-3 text-xs text-emerald-900">
          จบรายการการเงินแล้ว · ยอดสุทธิ {currency} {summary.settlement_net_amount}
          {summary.settlement_paid_reference ? ` · อ้างอิง ${summary.settlement_paid_reference}` : ""}
        </p>
      )}
    </section>
  )
}
