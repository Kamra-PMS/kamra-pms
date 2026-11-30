import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Building2, Check, ChevronDown, ChevronRight, QrCode, Trash2, Upload } from "lucide-react"
import { call, uploadFile } from "../../lib/api"
import { serverError } from "../../lib/resource"
import { useT } from "../../lib/i18n"
import {
  buildPromptPayPayload,
  decodeQrFromFile,
  isValidPromptPayId,
  type PropertyPaymentSettings,
} from "../../lib/promptpay"
import { Button } from "../../components/ui/button"
import { Badge } from "../../components/ui/badge"
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card"
import { QrCodeSvg } from "../../components/QrCodeSvg"

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

export function LocalPaymentMethodsCards({ property }: { property: string }) {
  const { t } = useT()
  const [doc, setDoc] = useState<PropertyPaymentSettings | null>(null)
  const [saving, setSaving] = useState<"bank" | "promptpay" | "kshop" | null>(null)
  const [savedKey, setSavedKey] = useState<"bank" | "promptpay" | "kshop" | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [decoding, setDecoding] = useState(false)
  const [decodeNotice, setDecodeNotice] = useState<{ tone: "green" | "amber"; text: string } | null>(null)
  const [showRawPayload, setShowRawPayload] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const load = useCallback(() => {
    call<PropertyPaymentSettings>("kamra.payment_methods.get_property_payment_settings", {
      property,
    })
      .then((res) => setDoc(res))
      .catch((e) => setErr(serverError(e)))
  }, [property])

  useEffect(() => {
    load()
  }, [load])

  const promptPayPreview = useMemo(() => {
    if (!doc?.promptpay_id || !isValidPromptPayId(doc.promptpay_id)) return ""
    try {
      return buildPromptPayPayload(doc.promptpay_id, 100)
    } catch {
      return ""
    }
  }, [doc?.promptpay_id])

  const saveSection = async (
    section: "bank" | "promptpay" | "kshop",
    patch: Partial<PropertyPaymentSettings>,
  ) => {
    if (!doc) return
    setSaving(section)
    setErr(null)
    try {
      const updated = await call<PropertyPaymentSettings>(
        "kamra.payment_methods.save_property_payment_settings",
        { property, data: { ...doc, ...patch } },
      )
      setDoc(updated)
      setSavedKey(section)
      setTimeout(() => setSavedKey((cur) => (cur === section ? null : cur)), 2000)
    } catch (e) {
      setErr(serverError(e))
    } finally {
      setSaving(null)
    }
  }

  const handleKshopUpload = async (file: File | undefined) => {
    if (!file || !doc) return
    setDecoding(true)
    setDecodeNotice(null)
    setErr(null)
    try {
      const [decoded, url] = await Promise.all([
        decodeQrFromFile(file),
        uploadFile(file).catch(() => ""),
      ])
      if (decoded) {
        setDoc({
          ...doc,
          kshop_enabled: 1,
          kshop_qr_payload: decoded,
          kshop_qr_image: url || doc.kshop_qr_image,
        })
        setDecodeNotice({
          tone: "green",
          text: t("QR decoded successfully — will render as a crisp, resizable vector QR."),
        })
      } else if (url) {
        setDoc({
          ...doc,
          kshop_enabled: 1,
          kshop_qr_image: url,
        })
        setDecodeNotice({
          tone: "amber",
          text: t("Could not decode QR text from this image — saved image as fallback."),
        })
      } else {
        setErr(t("Upload failed - try a smaller file (under 2 MB)."))
      }
    } catch (e) {
      setErr(serverError(e))
    } finally {
      setDecoding(false)
      if (fileRef.current) fileRef.current.value = ""
    }
  }

  if (!doc) return null

  return (
    <div className="space-y-4">
      {err && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {err}
        </div>
      )}

      {/* Bank Transfer */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Building2 className="size-4 text-zinc-500" />
            <CardTitle>{t("Bank Transfer")}</CardTitle>
          </div>
          <Badge tone={doc.bank_transfer_enabled ? "green" : "zinc"}>
            {doc.bank_transfer_enabled ? t("Enabled") : t("Disabled")}
          </Badge>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-xs text-zinc-500">
            {t("Bank account details shown to guests when collecting transfer payments.")}
          </p>
          <label className="flex items-center gap-2 text-sm text-zinc-700">
            <input
              type="checkbox"
              className="size-4 accent-brand-600"
              checked={Boolean(doc.bank_transfer_enabled)}
              onChange={(e) =>
                setDoc({ ...doc, bank_transfer_enabled: e.target.checked ? 1 : 0 })
              }
            />
            {t("Enable Bank Transfer")}
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block">
              <span className="mb-1 block text-sm font-medium text-zinc-600">{t("Bank Name")}</span>
              <input
                className={inputCls}
                placeholder="e.g. Kasikornbank (KBANK)"
                value={doc.bank_name}
                onChange={(e) => setDoc({ ...doc, bank_name: e.target.value })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-sm font-medium text-zinc-600">{t("Account Name")}</span>
              <input
                className={inputCls}
                value={doc.bank_account_name}
                onChange={(e) => setDoc({ ...doc, bank_account_name: e.target.value })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-sm font-medium text-zinc-600">{t("Account Number")}</span>
              <input
                className={inputCls}
                placeholder="xxx-x-xxxxx-x"
                value={doc.bank_account_number}
                onChange={(e) => setDoc({ ...doc, bank_account_number: e.target.value })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-sm font-medium text-zinc-600">{t("Branch")}</span>
              <input
                className={inputCls}
                value={doc.bank_branch}
                onChange={(e) => setDoc({ ...doc, bank_branch: e.target.value })}
              />
            </label>
          </div>
          <div className="flex items-center gap-2 pt-1">
            <Button
              type="button"
              disabled={saving === "bank"}
              onClick={() =>
                saveSection("bank", {
                  bank_transfer_enabled: doc.bank_transfer_enabled,
                  bank_name: doc.bank_name,
                  bank_account_name: doc.bank_account_name,
                  bank_account_number: doc.bank_account_number,
                  bank_branch: doc.bank_branch,
                })
              }
            >
              {saving === "bank" ? t("Saving…") : t("Save")}
            </Button>
            {savedKey === "bank" && (
              <span className="inline-flex items-center gap-1 text-xs text-emerald-600">
                <Check className="size-3.5" />
                {t("Saved")}
              </span>
            )}
          </div>
        </CardContent>
      </Card>

      {/* PromptPay QR */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <QrCode className="size-4 text-zinc-500" />
            <CardTitle>{t("PromptPay QR")}</CardTitle>
          </div>
          <Badge tone={doc.promptpay_enabled ? "green" : "zinc"}>
            {doc.promptpay_enabled ? t("Enabled") : t("Disabled")}
          </Badge>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-xs text-zinc-500">
            {t("Enter a PromptPay mobile number or 13-digit National/Tax ID. When collecting a transfer payment on a folio, the system generates a QR with the remaining balance embedded automatically.")}
          </p>
          <label className="flex items-center gap-2 text-sm text-zinc-700">
            <input
              type="checkbox"
              className="size-4 accent-brand-600"
              checked={Boolean(doc.promptpay_enabled)}
              onChange={(e) =>
                setDoc({ ...doc, promptpay_enabled: e.target.checked ? 1 : 0 })
              }
            />
            {t("Enable PromptPay QR")}
          </label>
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
            <div className="grid flex-1 gap-3">
              <label className="block">
                <span className="mb-1 block text-sm font-medium text-zinc-600">
                  {t("PromptPay ID")}
                </span>
                <input
                  className={inputCls}
                  placeholder="08xxxxxxxx / 13-digit Tax ID"
                  value={doc.promptpay_id}
                  onChange={(e) => setDoc({ ...doc, promptpay_id: e.target.value })}
                />
                {doc.promptpay_id && !isValidPromptPayId(doc.promptpay_id) && (
                  <span className="mt-1 block text-xs text-amber-600">
                    {t("Enter a 10-digit Thai mobile number, 13-digit National/Tax ID, or 15-digit e-Wallet ID.")}
                  </span>
                )}
              </label>
              <label className="block">
                <span className="mb-1 block text-sm font-medium text-zinc-600">
                  {t("PromptPay Account Name")}
                </span>
                <input
                  className={inputCls}
                  placeholder={t("Optional display name under QR")}
                  value={doc.promptpay_account_name}
                  onChange={(e) => setDoc({ ...doc, promptpay_account_name: e.target.value })}
                />
              </label>
            </div>
            {promptPayPreview && (
              <div className="flex flex-col items-center gap-1 rounded-xl border border-zinc-200 bg-zinc-50 p-3">
                <QrCodeSvg value={promptPayPreview} size={132} />
                <span className="text-[11px] text-zinc-500">{t("Sample QR (฿100.00)")}</span>
              </div>
            )}
          </div>
          <div className="flex items-center gap-2 pt-1">
            <Button
              type="button"
              disabled={saving === "promptpay"}
              onClick={() =>
                saveSection("promptpay", {
                  promptpay_enabled: doc.promptpay_enabled,
                  promptpay_id: doc.promptpay_id,
                  promptpay_account_name: doc.promptpay_account_name,
                })
              }
            >
              {saving === "promptpay" ? t("Saving…") : t("Save")}
            </Button>
            {savedKey === "promptpay" && (
              <span className="inline-flex items-center gap-1 text-xs text-emerald-600">
                <Check className="size-3.5" />
                {t("Saved")}
              </span>
            )}
          </div>
        </CardContent>
      </Card>

      {/* K SHOP QR */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <QrCode className="size-4 text-zinc-500" />
            <CardTitle>{t("K SHOP QR")}</CardTitle>
          </div>
          <Badge tone={doc.kshop_enabled ? "green" : "zinc"}>
            {doc.kshop_enabled ? t("Enabled") : t("Disabled")}
          </Badge>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-xs text-zinc-500">
            {t("Upload your K SHOP QR image. The system decodes the QR payload text and re-renders a crisp, resizable QR on the payment screen.")}
          </p>
          <label className="flex items-center gap-2 text-sm text-zinc-700">
            <input
              type="checkbox"
              className="size-4 accent-brand-600"
              checked={Boolean(doc.kshop_enabled)}
              onChange={(e) =>
                setDoc({ ...doc, kshop_enabled: e.target.checked ? 1 : 0 })
              }
            />
            {t("Enable K SHOP QR")}
          </label>

          <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
            <div className="flex-1 space-y-3">
              <label className="block">
                <span className="mb-1 block text-sm font-medium text-zinc-600">
                  {t("Display Label")}
                </span>
                <input
                  className={inputCls}
                  value={doc.kshop_label}
                  onChange={(e) => setDoc({ ...doc, kshop_label: e.target.value })}
                />
              </label>

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={decoding}
                  onClick={() => fileRef.current?.click()}
                >
                  <Upload className="size-3.5" />
                  {decoding ? t("Decoding QR…") : t("Upload K SHOP QR image")}
                </Button>
                {(doc.kshop_qr_payload || doc.kshop_qr_image) && (
                  <Button
                    type="button"
                    variant="ghost"
                    className="px-2 py-1 text-xs"
                    onClick={() => {
                      setDoc({ ...doc, kshop_qr_payload: "", kshop_qr_image: "" })
                      setDecodeNotice(null)
                    }}
                  >
                    <Trash2 className="size-3.5" />
                    {t("Clear")}
                  </Button>
                )}
                <input
                  ref={fileRef}
                  type="file"
                  className="hidden"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={(e) => handleKshopUpload(e.target.files?.[0])}
                />
              </div>

              {decodeNotice && (
                <p
                  className={`text-xs ${
                    decodeNotice.tone === "green" ? "text-emerald-700" : "text-amber-700"
                  }`}
                >
                  {decodeNotice.text}
                </p>
              )}

              <div>
                <button
                  type="button"
                  className="inline-flex items-center gap-1 text-xs font-medium text-zinc-500 hover:text-zinc-800"
                  onClick={() => setShowRawPayload((v) => !v)}
                >
                  {showRawPayload ? (
                    <ChevronDown className="size-3.5" />
                  ) : (
                    <ChevronRight className="size-3.5" />
                  )}
                  {t("Advanced: Decoded QR Payload")}
                </button>
                {showRawPayload && (
                  <textarea
                    className={`${inputCls} mt-1.5 min-h-20 font-mono text-xs`}
                    placeholder="000201010211..."
                    value={doc.kshop_qr_payload}
                    onChange={(e) => setDoc({ ...doc, kshop_qr_payload: e.target.value })}
                  />
                )}
              </div>
            </div>

            {(doc.kshop_qr_payload || doc.kshop_qr_image) && (
              <div className="flex flex-col items-center gap-1.5 rounded-xl border border-zinc-200 bg-zinc-50 p-3">
                {doc.kshop_qr_payload ? (
                  <>
                    <QrCodeSvg value={doc.kshop_qr_payload} size={132} />
                    <Badge tone="green">{t("Decoded vector QR")}</Badge>
                  </>
                ) : (
                  <>
                    <img
                      src={doc.kshop_qr_image}
                      alt={doc.kshop_label || "K SHOP QR"}
                      className="size-[132px] rounded-lg border border-zinc-200 bg-white object-contain p-1"
                    />
                    <Badge tone="amber">{t("Image fallback")}</Badge>
                  </>
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 pt-1">
            <Button
              type="button"
              disabled={saving === "kshop"}
              onClick={() =>
                saveSection("kshop", {
                  kshop_enabled: doc.kshop_enabled,
                  kshop_label: doc.kshop_label,
                  kshop_qr_image: doc.kshop_qr_image,
                  kshop_qr_payload: doc.kshop_qr_payload,
                })
              }
            >
              {saving === "kshop" ? t("Saving…") : t("Save")}
            </Button>
            {savedKey === "kshop" && (
              <span className="inline-flex items-center gap-1 text-xs text-emerald-600">
                <Check className="size-3.5" />
                {t("Saved")}
              </span>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
