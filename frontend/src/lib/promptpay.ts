import jsQR from "jsqr"

export interface PropertyPaymentSettings {
  name: string | null
  property: string
  bank_transfer_enabled: number
  bank_name: string
  bank_account_name: string
  bank_account_number: string
  bank_branch: string
  promptpay_enabled: number
  promptpay_id: string
  promptpay_account_name: string
  kshop_enabled: number
  kshop_label: string
  kshop_qr_image: string
  kshop_qr_payload: string
}

function tlv(tag: string, value: string): string {
  return `${tag}${String(value.length).padStart(2, "0")}${value}`
}

function crc16Ccitt(data: string): string {
  let crc = 0xffff
  for (let i = 0; i < data.length; i++) {
    crc ^= data.charCodeAt(i) << 8
    for (let j = 0; j < 8; j++) {
      if (crc & 0x8000) {
        crc = ((crc << 1) ^ 0x1021) & 0xffff
      } else {
        crc = (crc << 1) & 0xffff
      }
    }
  }
  return crc.toString(16).toUpperCase().padStart(4, "0")
}

export function normalizePromptPayId(raw: string): string {
  return (raw || "").replace(/[^0-9]/g, "")
}

export function isValidPromptPayId(raw: string): boolean {
  const digits = normalizePromptPayId(raw)
  return (
    (digits.length === 10 && digits.startsWith("0")) ||
    digits.length === 13 ||
    digits.length === 15
  )
}

export function maskPromptPayId(raw: string): string {
  const digits = normalizePromptPayId(raw)
  if (digits.length === 10) return `${digits.slice(0, 3)}-xxx-${digits.slice(-4)}`
  if (digits.length === 13) return `${digits.slice(0, 1)}-xxxx-xxxxx-${digits.slice(-3)}`
  if (digits.length > 4) return `${"x".repeat(digits.length - 4)}${digits.slice(-4)}`
  return digits
}

export function buildPromptPayPayload(promptpayId: string, amount?: number | null): string {
  const digits = normalizePromptPayId(promptpayId)
  let targetTag = ""
  let targetVal = ""
  if (digits.length === 10 && digits.startsWith("0")) {
    targetTag = "01"
    targetVal = "0066" + digits.slice(1)
  } else if (digits.length === 13) {
    targetTag = "02"
    targetVal = digits
  } else if (digits.length === 15) {
    targetTag = "03"
    targetVal = digits
  } else {
    throw new Error("Invalid PromptPay ID")
  }

  const amt = typeof amount === "number" && Number.isFinite(amount) && amount > 0 ? amount : 0
  const merchantInfo = tlv("00", "A000000677010111") + tlv(targetTag, targetVal)

  const parts = [
    tlv("00", "01"),
    tlv("01", amt > 0 ? "12" : "11"),
    tlv("29", merchantInfo),
    tlv("53", "764"),
  ]
  if (amt > 0) {
    parts.push(tlv("54", amt.toFixed(2)))
  }
  parts.push(tlv("58", "TH"))

  const body = parts.join("") + "6304"
  return body + crc16Ccitt(body)
}

export function decodeQrFromFile(file: File): Promise<string | null> {
  return new Promise((resolve) => {
    const reader = new FileReader()
    reader.onerror = () => resolve(null)
    reader.onload = () => {
      const img = new Image()
      img.onerror = () => resolve(null)
      img.onload = () => {
        try {
          const maxDim = 1600
          let w = img.naturalWidth || img.width
          let h = img.naturalHeight || img.height
          if (w > maxDim || h > maxDim) {
            const scale = maxDim / Math.max(w, h)
            w = Math.round(w * scale)
            h = Math.round(h * scale)
          }
          const canvas = document.createElement("canvas")
          canvas.width = w
          canvas.height = h
          const ctx = canvas.getContext("2d")
          if (!ctx) return resolve(null)
          ctx.drawImage(img, 0, 0, w, h)
          const imageData = ctx.getImageData(0, 0, w, h)
          const code = jsQR(imageData.data, imageData.width, imageData.height)
          resolve(code?.data?.trim() || null)
        } catch {
          resolve(null)
        }
      }
      img.src = String(reader.result || "")
    }
    reader.readAsDataURL(file)
  })
}
