/*  The other people staying with the primary guest, one card each.

    The primary guest's own ID document, scan and face photo live in the
    Primary guest ID document card above. This section only carries the
    additional guests the booking says are coming: one card per extra
    person, with their ID document and (where the country or property asks
    for one) face photo. A child is kept by name and age only, unless the
    country's register needs their ID. */

import { useEffect, useRef, useState, type ChangeEvent } from "react"
import { Camera, Check, IdCard, Loader2, ScanLine, Upload } from "lucide-react"
import { call, occupantDocumentImage } from "../lib/api"
import { toDownscaledDataUrl } from "../lib/imageFile"
import { serverError } from "../lib/resource"
import { useLocale } from "../lib/money"
import { useT, t as translate } from "../lib/i18n"
import { cn } from "../lib/utils"
import { Button } from "./ui/button"
import CameraCapture from "./CameraCapture"
import IdScan, { type IdRead } from "./IdScan"
import NationalityList from "./NationalityList"
import { normalizeNationality } from "../lib/nationalities"

export type FacePhotoMode = "optional" | "required" | "hidden"
export interface FacePhotoPolicy {
  domestic: FacePhotoMode
  foreign: FacePhotoMode
}

export interface GuestOccupant {
  row: string
  full_name: string
  age: number | null
  /** the age the guest gave online, for the desk to confirm */
  guest_stated_age?: number | null
  gender?: string | null
  nationality?: string | null
  id_type?: string | null
  id_number?: string | null
  has_id: boolean
  exempt: boolean
  has_photo?: boolean
  has_id_file?: boolean
  photo_ok?: boolean
}

interface Draft {
  row?: string
  full_name: string
  age: string
  gender: string
  nationality: string
  id_type: string
  id_number: string
  has_id: boolean
  has_photo: boolean
  has_id_file: boolean
  photo_ok: boolean
  stated: number | null
  /** edited on this screen since the last load, not yet saved */
  touched?: boolean
}

const draft = (o?: GuestOccupant, fallbackNationality = ""): Draft => ({
  row: o?.row,
  full_name: o?.full_name ?? "",
  age: o?.age != null ? String(o.age) : "",
  gender: o?.gender ?? "",
  nationality: o?.nationality || fallbackNationality,
  id_type: o?.id_type ?? "",
  id_number: o?.id_number ?? "",
  has_id: !!o?.has_id,
  has_photo: !!o?.has_photo,
  has_id_file: !!o?.has_id_file,
  photo_ok: !!o?.photo_ok,
  stated: o?.guest_stated_age ?? null,
  touched: false,
})

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-2.5 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

type Shot = { who: number; kind: "id" | "photo" }

/** Country/property face-photo rule for one guest, from their nationality. */
export function isForeignGuest(
  nationality: string | null | undefined,
  homeNationality: string[],
): boolean {
  const value = normalizeNationality(nationality ?? "").toLowerCase()
  return (
    !!value &&
    homeNationality.length > 0 &&
    !homeNationality.some((home) => normalizeNationality(home).toLowerCase() === value)
  )
}

export function facePhotoMode(
  nationality: string | null | undefined,
  policy: FacePhotoPolicy,
  homeNationality: string[],
): FacePhotoMode {
  return isForeignGuest(nationality, homeNationality) ? policy.foreign : policy.domestic
}

export function FaceBadge({ mode }: { mode: FacePhotoMode }) {
  const { t } = useT()
  if (mode === "hidden") return null
  if (mode === "required") {
    return (
      <span className="rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-rose-700">
        {t("Required")}
      </span>
    )
  }
  return (
    <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-emerald-700">
      {t("Optional")}
    </span>
  )
}

export default function CheckInGuests({
  reservation,
  adults,
  children,
  occupants,
  idTypes,
  idTypeHints,
  idRequired,
  facePhoto,
  acceptsIdScan,
  homeNationality,
  primaryNationality = "",
  onChanged,
  onBusyChange,
}: {
  reservation: string
  adults: number
  children: number
  occupants: GuestOccupant[]
  idTypes: string[]
  idTypeHints?: Record<string, string>
  idRequired: boolean
  facePhoto: FacePhotoPolicy
  acceptsIdScan?: { domestic: boolean; foreign: boolean }
  homeNationality: string[]
  primaryNationality?: string
  onChanged: () => void
  onBusyChange?: (busy: boolean) => void
}) {
  const { t } = useT()
  const loc = useLocale()
  const others = Math.max(occupants.length, (adults || 1) + (children || 0) - 1)
  const [rows, setRows] = useState<Draft[]>(() =>
    Array.from({ length: others }, (_, i) => draft(occupants[i], primaryNationality)))
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [scanning, setScanning] = useState<number | null>(null)
  const [shot, setShot] = useState<Shot | null>(null)
  const [previews, setPreviews] = useState<Record<string, string>>({})
  const previewsRef = useRef<Record<string, string>>({})
  const editVersionRef = useRef(0)
  const pickForRef = useRef<Shot | null>(null)
  const inFlightRef = useRef(false)
  const fileRef = useRef<HTMLInputElement>(null)

  // Reconcile with the server list without overwriting text the desk is
  // still typing: match saved rows by row id, unsaved drafts by non-blank
  // name (never by array position), append occupants added elsewhere, and
  // drop only untouched rows the server removed.
  useEffect(() => {
    const flags = (o: GuestOccupant) => ({
      has_id: o.has_id, has_photo: !!o.has_photo,
      has_id_file: !!o.has_id_file, photo_ok: !!o.photo_ok,
    })
    setRows((prev) => {
      const next: Draft[] = []
      const used = new Set<Draft>()
      const prevUnsaved = prev.filter((d) => !d.row)
      for (const o of occupants) {
        const saved = prev.find((d) => d.row === o.row)
        if (saved) {
          used.add(saved)
          next.push({ ...saved, ...flags(o) })
          continue
        }
        const key = (o.full_name || "").trim().toLowerCase()
        const draftMatch = key
          ? prevUnsaved.find((d) => !used.has(d) && d.full_name.trim().toLowerCase() === key)
          : undefined
        if (draftMatch) {
          used.add(draftMatch)
          next.push({ ...draftMatch, row: o.row, ...flags(o) })
        } else {
          next.push({ ...draft(o, primaryNationality), ...flags(o) })
        }
      }
      for (const d of prev) {
        if (used.has(d)) continue
        if (!d.row) {
          next.push(d)
        } else if (d.touched) {
          // the other terminal removed this row, but the desk has unsaved
          // edits: keep them as a local draft so save can restore the guest
          next.push({
            ...d, row: undefined, has_id: false, has_photo: false,
            has_id_file: false, photo_ok: false,
          })
        }
      }
      return next
    })
  }, [occupants, primaryNationality])

  const occSig = occupants.map((o) => `${o.row}:${o.has_id_file ? 1 : 0}:${o.has_photo ? 1 : 0}`).join("|")

  const minor = (d: Draft) => d.age !== "" && Number(d.age) > 0 && Number(d.age) < loc.adult_age
  const homeNames = homeNationality.length ? homeNationality : [loc.default_nationality].filter(Boolean)
  const isHome = (nationality: string) => {
    const value = normalizeNationality(nationality).toLowerCase()
    return !!value && homeNames.some((home) => normalizeNationality(home).toLowerCase() === value)
  }
  const noId = (d: Draft) => minor(d) && loc.minor_ids !== "all" &&
    (!d.nationality.trim() || isHome(d.nationality))

  function cachePreview(key: string, data: string) {
    previewsRef.current = { ...previewsRef.current, [key]: data }
    setPreviews(previewsRef.current)
  }

  // Preview existing private occupant images through the role-gated endpoint;
  // only fetch missing keys and drop previews whose server file is gone.
  useEffect(() => {
    let live = true
    const valid = new Set<string>()
    for (const o of occupants) {
      const exemptMinor = noId(draft(o, primaryNationality))
      if (o.has_id_file && !exemptMinor) valid.add(`${o.row}:id`)
      if (o.has_photo && !exemptMinor
          && facePhotoMode(o.nationality, facePhoto, homeNationality) !== "hidden") {
        valid.add(`${o.row}:photo`)
      }
    }
    const kept: Record<string, string> = {}
    for (const [key, val] of Object.entries(previewsRef.current)) {
      if (valid.has(key)) kept[key] = val
    }
    if (Object.keys(kept).length !== Object.keys(previewsRef.current).length) {
      previewsRef.current = kept
      setPreviews(kept)
    }
    for (const key of valid) {
      if (previewsRef.current[key]) continue
      const [row, kind] = key.split(":") as [string, "id" | "photo"]
      occupantDocumentImage(reservation, row, kind)
        .then((r) => {
          // a local upload may have cached this preview while the fetch was
          // in flight: never let the older server image overwrite it
          if (live && !previewsRef.current[key]) cachePreview(key, r.data)
        })
        .catch(() => {})
    }
    return () => { live = false }
  }, [occSig, reservation, facePhoto, homeNationality, loc.adult_age, loc.minor_ids, loc.default_nationality, primaryNationality])

  function set(i: number, patch: Partial<Draft>) {
    editVersionRef.current += 1
    setRows((r) => r.map((d, j) => (j === i ? { ...d, ...patch, touched: true } : d)))
    setDirty(true)
  }

  async function busyDo(fn: () => Promise<unknown>) {
    if (inFlightRef.current) return
    inFlightRef.current = true
    setBusy(true)
    setErr(null)
    onBusyChange?.(true)
    try {
      await fn()
    } catch (e) {
      setErr(serverError(e))
    } finally {
      inFlightRef.current = false
      setBusy(false)
      onBusyChange?.(false)
    }
  }

  /** Save the register; hands back the saved rows' ids in card order. */
  async function save(notify = true): Promise<(string | undefined)[]> {
    const version = editVersionRef.current
    const named = rows.filter((d) => d.full_name.trim())
    const out = await call<{ rows: { row: string }[] }>("kamra.api.update_occupants", {
      reservation,
      occupants: named.map((d) => ({
        row: d.row, full_name: d.full_name.trim(), age: d.age === "" ? null : Number(d.age),
        gender: d.gender, nationality: normalizeNationality(d.nationality), id_type: d.id_type, id_number: d.id_number,
      })),
    })
    let k = 0
    const ids = rows.map((d) => (d.full_name.trim() ? out.rows[k++]?.row : undefined))
    const sameVersion = editVersionRef.current === version
    setRows((r) => r.map((d, i) => ({
      ...d, row: ids[i] ?? d.row, ...(sameVersion ? { touched: false } : {}),
    })))
    if (sameVersion) setDirty(false)
    if (notify) onChanged()
    return ids
  }

  function onOtherRead(i: number, r: IdRead) {
    editVersionRef.current += 1
    setScanning(null)
    setRows((prev) => prev.map((d, j) => (j === i ? {
      ...d, touched: true,
      full_name: r.full_name || d.full_name,
      age: r.age != null ? String(r.age) : d.age,
      gender: r.gender ?? d.gender,
      nationality: r.nationality ?? d.nationality,
      id_type: r.id_type || d.id_type, id_number: r.id_number || d.id_number,
    } : d)))
    setDirty(true)
  }

  async function uploadNow(s: Shot, data: string) {
    const i = s.who
    const version = editVersionRef.current
    const row = dirty || !rows[i].row ? (await save(false))[i] : rows[i].row
    if (!row) throw new Error(t("Type the guest's name first."))
    await call("kamra.api.upload_occupant_id", { reservation, row, image: data, kind: s.kind })
    cachePreview(`${row}:${s.kind}`, data)
    setRows((prev) => prev.map((d, j) => (
      j === i
        ? {
          ...d,
          ...(s.kind === "id"
            ? { has_id: true, has_id_file: true }
            : { has_photo: true }),
        }
        : d
    )))
    if (editVersionRef.current === version) setDirty(false)
    onChanged()
  }

  async function sendShot(s: Shot, data: string) {
    await busyDo(() => uploadNow(s, data))
  }

  async function takeShot(data: string) {
    const s = shot
    setShot(null)
    if (s) await sendShot(s, data)
  }

  function chooseFile(target: Shot) {
    setErr(null)
    pickForRef.current = target
    fileRef.current?.click()
  }

  async function onFilePicked(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    const target = pickForRef.current
    e.target.value = ""
    pickForRef.current = null
    if (!file || !target) return
    await busyDo(async () => {
      const data = await toDownscaledDataUrl(file)
      await uploadNow(target, data)
    })
  }

  return (
    <section className="space-y-3">
      <NationalityList id="checkin-guest-nationalities" />
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold text-zinc-800">
            {t("Other guests staying ({n})", { n: rows.length })}
          </h4>
          <p className="mt-0.5 text-xs text-zinc-500">
            {t("People sharing the room besides the primary guest. Each adult needs a photo ID document; face photos follow the country and property rules.")}
          </p>
        </div>
        <span className="text-xs text-zinc-500">
          {t("{adults} adults, {children} children on the booking", { adults: adults || 1, children: children || 0 })}
        </span>
      </div>
      {err && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">{err}</p>}

      {rows.map((d, i) => {
        const faceMode = facePhotoMode(d.nationality, facePhoto, homeNationality)
        const acceptsScan = isForeignGuest(d.nationality, homeNationality)
          ? !!acceptsIdScan?.foreign
          : !!acceptsIdScan?.domestic
        const photoOk = !!d.has_photo || (!!d.has_id_file && acceptsScan)
        const idPreview = d.row ? previews[`${d.row}:id`] : undefined
        const photoPreview = d.row ? previews[`${d.row}:photo`] : undefined
        return (
          <div key={i} className="space-y-3 rounded-xl border border-zinc-200 bg-white p-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="flex-1 text-xs font-semibold uppercase tracking-wider text-zinc-500">
                {t("Guest {n}", { n: i + 2 })}
              </span>
            </div>
            {scanning === i && (
              <div id={`occupant-scan-${i}`}>
                <IdScan onRead={(r) => onOtherRead(i, r)} onClose={() => setScanning(null)} />
              </div>
            )}
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <input className={cn(inputCls, "col-span-2")} placeholder={t("Full name")} value={d.full_name}
                aria-label={t("Guest {n} full name", { n: i + 2 })}
                onChange={(e) => set(i, { full_name: e.target.value })} />
              <input className={inputCls} placeholder={t("Age")} inputMode="numeric" value={d.age}
                aria-label={t("Guest {n} age", { n: i + 2 })}
                onChange={(e) => set(i, { age: e.target.value.replace(/\D/g, "").slice(0, 3) })} />
              <select className={inputCls} value={d.gender} onChange={(e) => set(i, { gender: e.target.value })}
                aria-label={t("Guest {n} gender", { n: i + 2 })}>
                <option value="">{t("Gender")}</option>
                {["Male", "Female", "Other"].map((g) => <option key={g} value={g}>{translate(g)}</option>)}
              </select>
              {noId(d) ? (
                <p className="col-span-2 self-center text-xs text-zinc-500 sm:col-span-4">
                  {t("Child: name and age are enough, no ID needed.")}
                </p>
              ) : (
                <>
                  <select className={inputCls} value={d.id_type} onChange={(e) => set(i, { id_type: e.target.value })}
                    aria-label={t("Guest {n} ID type", { n: i + 2 })}>
                    <option value="">{t("ID type")}</option>
                    {idTypes.map((x) => <option key={x} value={x}>{translate(x)}</option>)}
                  </select>
                  <input className={inputCls} placeholder={t("ID number")} value={d.id_number} autoComplete="off"
                    aria-label={t("Guest {n} ID number", { n: i + 2 })}
                    onChange={(e) => set(i, { id_number: e.target.value })} />
                </>
              )}
              <input className={cn(inputCls, "col-span-2")} placeholder={t("Nationality")} value={d.nationality}
                aria-label={t("Guest {n} nationality", { n: i + 2 })}
                list="checkin-guest-nationalities" autoComplete="off"
                onFocus={(e) => e.target.select()}
                onChange={(e) => set(i, { nationality: e.target.value })}
                onBlur={(e) => {
                  const tidy = normalizeNationality(e.target.value)
                  if (tidy !== e.target.value) set(i, { nationality: tidy })
                }} />
              {!noId(d) && idTypeHints?.[d.id_type] && (
                <p className="col-span-2 text-xs text-zinc-500 sm:col-span-4">{t(idTypeHints[d.id_type])}</p>
              )}
            </div>
            {d.age === "" && d.stated != null && (
              <p className="text-xs text-amber-700">
                {t("guest says age {v0}, not confirmed", { v0: String(d.stated) })}
              </p>
            )}

            {!noId(d) && (
              <div className={cn("grid gap-3 border-t border-zinc-100 pt-3", faceMode !== "hidden" && "sm:grid-cols-2")}>
                <div className="rounded-lg border border-zinc-200 bg-white p-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="flex items-center gap-1.5 text-xs font-semibold text-zinc-700">
                        <IdCard className="size-3.5 text-zinc-400" aria-hidden />
                        {t("ID document")}
                      </p>
                      <p className="mt-0.5 text-[11px] text-zinc-500">
                        {d.has_id ? t("ID details on file.") : t("Government photo ID for the guest register.")}
                      </p>
                    </div>
                    <span className={cn(
                      "rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide",
                      idRequired
                        ? "border-rose-200 bg-rose-50 text-rose-700"
                        : "border-zinc-200 bg-zinc-50 text-zinc-600",
                    )}>
                      {idRequired ? t("Required") : t("Optional")}
                    </span>
                  </div>
                  {idPreview && (
                    <img src={idPreview} alt={t("ID document preview")}
                      className="mt-2 h-24 max-w-full w-auto rounded-lg border border-zinc-200 object-contain" />
                  )}
                  <div className="mt-2 flex flex-wrap gap-2">
                    <Button type="button" variant="outline" disabled={busy || !d.full_name.trim()}
                      onClick={() => setShot({ who: i, kind: "id" })}
                      title={t("Take a picture of this guest's ID")}>
                      {d.has_id ? <Check className="size-4 text-emerald-600" /> : <Camera className="size-4" />}
                      {d.has_id ? t("Retake ID photo") : t("Take ID photo")}
                    </Button>
                    <Button type="button" variant="outline" disabled={busy || !d.full_name.trim()}
                      onClick={() => chooseFile({ who: i, kind: "id" })}
                      title={t("Upload a saved ID image from your device")}>
                      <Upload className="size-4" />{d.has_id ? t("Replace ID") : t("Upload ID")}
                    </Button>
                    <Button type="button" variant="outline" disabled={busy}
                      aria-expanded={scanning === i}
                      aria-controls={`occupant-scan-${i}`}
                      onClick={() => setScanning(scanning === i ? null : i)}>
                      <ScanLine className="size-4" />{scanning === i ? t("Close scanner") : t("Scan ID")}
                    </Button>
                  </div>
                </div>

                {faceMode !== "hidden" && (
                  <div className="rounded-lg border border-zinc-200 bg-white p-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <p className="text-xs font-semibold text-zinc-700">{t("Guest face photo")}</p>
                        <p className="mt-0.5 text-[11px] text-zinc-500">
                          {faceMode === "required"
                            ? (d.has_photo
                              ? t("Required — face photo on file.")
                              : photoOk
                                ? t("Required — satisfied by the ID document.")
                                : t("Required for this guest."))
                            : t("Optional — used only for staff recognition.")}
                        </p>
                      </div>
                      <FaceBadge mode={faceMode} />
                    </div>
                    {photoPreview && (
                      <img src={photoPreview} alt={t("Guest face photo preview")}
                        className="mt-2 h-24 max-w-full w-auto rounded-lg border border-zinc-200 object-contain" />
                    )}
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <Button type="button" variant="outline" disabled={busy || !d.full_name.trim()}
                        onClick={() => setShot({ who: i, kind: "photo" })}>
                        {d.has_photo ? <Check className="size-4 text-emerald-600" /> : <Camera className="size-4" />}
                        {d.has_photo ? t("Retake photo") : t("Take photo")}
                      </Button>
                      <Button type="button" variant="outline" disabled={busy || !d.full_name.trim()}
                        onClick={() => chooseFile({ who: i, kind: "photo" })}
                        title={t("Upload a saved photo from your device")}>
                        <Upload className="size-4" />{d.has_photo ? t("Replace photo") : t("Upload photo")}
                      </Button>
                      {d.has_photo && (
                        <span className="text-xs font-medium text-emerald-700">{t("Photo on file")}</span>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )
      })}

      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" disabled={busy}
          onClick={() => {
            editVersionRef.current += 1
            setRows((r) => [...r, draft(undefined, primaryNationality)])
            setDirty(true)
          }}>
          {t("Add a guest")}
        </Button>
        {rows.length > 0 && (
          <Button type="button" disabled={busy || !dirty} onClick={() => void busyDo(() => save())}>
            {busy && <Loader2 className="size-4 animate-spin" />}{t("Save guests")}
          </Button>
        )}
        {dirty && <span className="text-xs text-amber-700">{t("Not saved yet")}</span>}
      </div>

      <input
        ref={fileRef}
        type="file"
        accept="image/*"
        className="hidden"
        aria-hidden="true"
        tabIndex={-1}
        onChange={(e) => void onFilePicked(e)}
      />
      {shot && (
        <CameraCapture
          title={shot.kind === "id" ? translate("Picture of the ID") : translate("Guest photo")}
          facing={shot.kind === "id" ? "environment" : "user"}
          onUse={(data) => void takeShot(data)}
          onClose={() => setShot(null)}
        />
      )}
    </section>
  )
}
