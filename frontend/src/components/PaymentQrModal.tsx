import { useEffect, useMemo, useState } from "react"
import { Check, Copy, Maximize2, Minimize2, Printer, QrCode, Building2, X } from "lucide-react"
import {
  buildPromptPayPayload,
  isValidPromptPayId,
  maskPromptPayId,
  type PropertyPaymentSettings,
} from "../lib/promptpay"
import { useT } from "../lib/i18n"
import { cur } from "../lib/money"
import { Button } from "./ui/button"
import { Badge } from "./ui/badge"
import { QrCodeSvg } from "./QrCodeSvg"

type TabId = "promptpay" | "kshop" | "bank"

export function PaymentQrModal({
  open,
  onClose,
  settings,
  initialAmount,
  onAmountChange,
  folioName,
  guestName,
}: {
  open: boolean
  onClose: () => void
  settings: PropertyPaymentSettings
  initialAmount: number
  onAmountChange?: (amount: number) => void
  folioName?: string
  guestName?: string
}) {
  const { t } = useT()

  const tabs = useMemo(() => {
    const list: { id: TabId; label: string }[] = []
    if (settings.promptpay_enabled && isValidPromptPayId(settings.promptpay_id)) {
      list.push({ id: "promptpay", label: t("PromptPay QR") })
    }
    if (settings.kshop_enabled && (settings.kshop_qr_payload || settings.kshop_qr_image)) {
      list.push({ id: "kshop", label: settings.kshop_label || t("K SHOP QR") })
    }
    if (settings.bank_transfer_enabled && settings.bank_account_number) {
      list.push({ id: "bank", label: t("Bank Transfer") })
    }
    return list
  }, [settings, t])

  const [activeTab, setActiveTab] = useState<TabId>(tabs[0]?.id ?? "promptpay")
  const [amountInput, setAmountInput] = useState<string>(
    initialAmount > 0 ? String(Number(initialAmount.toFixed(2))) : "",
  )
  useEffect(() => {
    if (open) {
      setAmountInput(initialAmount > 0 ? String(Number(initialAmount.toFixed(2))) : "")
    }
  }, [open, initialAmount])
  const [fullscreen, setFullscreen] = useState(false)
  const [copied, setCopied] = useState(false)

  const currentTab = tabs.some((x) => x.id === activeTab) ? activeTab : tabs[0]?.id
  const numericAmount = Number(amountInput) > 0 ? Number(amountInput) : 0

  const promptPayPayload = useMemo(() => {
    if (!settings.promptpay_enabled || !isValidPromptPayId(settings.promptpay_id)) return ""
    try {
      return buildPromptPayPayload(settings.promptpay_id, numericAmount > 0 ? numericAmount : null)
    } catch {
      return ""
    }
  }, [settings.promptpay_enabled, settings.promptpay_id, numericAmount])

  if (!open || !tabs.length) return null

  const copyAccount = async () => {
    try {
      await navigator.clipboard.writeText(settings.bank_account_number)
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      // ignore clipboard errors
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[1px]"
      onClick={onClose}
    >
      <div
        className={`relative max-h-[92dvh] w-full overflow-y-auto rounded-2xl border border-zinc-200 bg-white shadow-xl ${
          fullscreen ? "max-w-xl p-4 sm:p-8" : "max-w-md p-4 sm:p-5"
        }`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between gap-2">
          <div>
            <h3 className="text-base font-semibold text-zinc-900">
              {t("Transfer & QR Payment")}
            </h3>
            {(folioName || guestName) && (
              <p className="text-xs text-zinc-500">
                {[folioName, guestName].filter(Boolean).join(" · ")}
              </p>
            )}
          </div>
          <div className="flex items-center gap-1">
            {(currentTab === "promptpay" || currentTab === "kshop") && (
              <>
                <Button
                  type="button"
                  variant="ghost"
                  className="px-2 py-1"
                  title={fullscreen ? t("Exit full-screen") : t("Full-screen QR")}
                  onClick={() => setFullscreen((v) => !v)}
                >
                  {fullscreen ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  className="px-2 py-1"
                  title={t("Print QR")}
                  onClick={() => window.print()}
                >
                  <Printer className="size-4" />
                </Button>
              </>
            )}
            <Button type="button" variant="ghost" className="px-2 py-1" onClick={onClose} aria-label={t("Close")}>
              <X className="size-4" />
            </Button>
          </div>
        </div>

        {tabs.length > 1 && (
          <div className="mb-4 flex gap-1 rounded-lg bg-zinc-100 p-1">
            {tabs.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`flex-1 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  currentTab === tab.id
                    ? "bg-white text-zinc-900 shadow-xs"
                    : "text-zinc-600 hover:text-zinc-900"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        )}

        {currentTab === "promptpay" && (
          <div className="flex flex-col items-center text-center">
            <div className="mb-3 flex w-full items-center justify-between gap-2 rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2">
              <span className="text-xs font-medium text-zinc-600">{t("Amount")}</span>
              <div className="flex items-center gap-1.5">
                <span className="text-sm font-medium text-zinc-500">{cur()}</span>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  className="w-28 rounded-md border border-zinc-300 bg-white px-2 py-1 text-right text-sm font-semibold text-zinc-900 focus:outline-2 focus:outline-brand-600"
                  value={amountInput}
                  onChange={(e) => {
                    setAmountInput(e.target.value)
                    const n = Number(e.target.value)
                    if (onAmountChange && Number.isFinite(n) && n >= 0) onAmountChange(n)
                  }}
                />
              </div>
            </div>

            {promptPayPayload && (
              <QrCodeSvg value={promptPayPayload} size={fullscreen ? 300 : 220} />
            )}

            <div className="mt-3 space-y-1">
              {numericAmount > 0 && (
                <p className="text-xl font-bold text-zinc-900">
                  {cur()}
                  {numericAmount.toLocaleString(undefined, {
                    minimumFractionDigits: 2,
                    maximumFractionDigits: 2,
                  })}
                </p>
              )}
              {(settings.promptpay_account_name || settings.bank_account_name) && (
                <p className="text-sm font-medium text-zinc-700">
                  {settings.promptpay_account_name || settings.bank_account_name}
                </p>
              )}
              <p className="text-xs text-zinc-500">
                {t("PromptPay")}: {maskPromptPayId(settings.promptpay_id)}
              </p>
              <Badge tone="green" className="mt-1">
                {numericAmount > 0
                  ? t("Amount is embedded automatically")
                  : t("Static QR (guest enters amount)")}
              </Badge>
            </div>
          </div>
        )}

        {currentTab === "kshop" && (
          <div className="flex flex-col items-center text-center">
            {settings.kshop_qr_payload ? (
              <QrCodeSvg value={settings.kshop_qr_payload} size={fullscreen ? 300 : 220} />
            ) : settings.kshop_qr_image ? (
              <img
                src={settings.kshop_qr_image}
                alt={settings.kshop_label || "K SHOP QR"}
                className="rounded-xl border border-zinc-200 bg-white object-contain p-2"
                style={{ width: fullscreen ? 300 : 220, height: fullscreen ? 300 : 220 }}
              />
            ) : null}

            <div className="mt-3 space-y-1">
              <p className="text-sm font-semibold text-zinc-800">
                {settings.kshop_label || t("K SHOP QR")}
              </p>
              {numericAmount > 0 && (
                <p className="text-lg font-bold text-zinc-900">
                  {cur()}
                  {numericAmount.toLocaleString(undefined, {
                    minimumFractionDigits: 2,
                    maximumFractionDigits: 2,
                  })}
                </p>
              )}
              {settings.kshop_qr_payload && (
                <Badge tone="sky">
                  <QrCode className="mr-1 size-3" />
                  {t("Crisp vector QR")}
                </Badge>
              )}
            </div>
          </div>
        )}

        {currentTab === "bank" && (
          <div className="space-y-3 rounded-xl border border-zinc-200 bg-zinc-50 p-4">
            <div className="flex items-center gap-2 text-sm font-semibold text-zinc-800">
              <Building2 className="size-4 text-zinc-500" />
              {settings.bank_name}
            </div>
            <div className="space-y-1.5 text-sm">
              <div className="flex justify-between gap-2">
                <span className="text-zinc-500">{t("Account Name")}</span>
                <span className="font-medium text-zinc-900">{settings.bank_account_name}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-zinc-500">{t("Account Number")}</span>
                <div className="flex items-center gap-2">
                  <span className="font-mono font-semibold text-zinc-900">
                    {settings.bank_account_number}
                  </span>
                  <Button type="button" variant="outline" className="px-2 py-1 text-xs" onClick={copyAccount}>
                    {copied ? <Check className="size-3.5 text-emerald-600" /> : <Copy className="size-3.5" />}
                    {copied ? t("Copied") : t("Copy")}
                  </Button>
                </div>
              </div>
              {settings.bank_branch && (
                <div className="flex justify-between gap-2">
                  <span className="text-zinc-500">{t("Branch")}</span>
                  <span className="font-medium text-zinc-900">{settings.bank_branch}</span>
                </div>
              )}
              {numericAmount > 0 && (
                <div className="flex justify-between gap-2 border-t border-zinc-200 pt-2">
                  <span className="text-zinc-500">{t("Amount due")}</span>
                  <span className="font-bold text-zinc-900">
                    {cur()}
                    {numericAmount.toLocaleString(undefined, {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    })}
                  </span>
                </div>
              )}
            </div>
          </div>
        )}

        <div className="mt-5 flex justify-end">
          <Button type="button" variant="outline" onClick={onClose}>
            {t("Done")}
          </Button>
        </div>
      </div>
    </div>
  )
}
