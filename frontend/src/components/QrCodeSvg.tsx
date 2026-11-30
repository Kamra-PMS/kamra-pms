import { useEffect, useState } from "react"
import QRCode from "qrcode"

export function QrCodeSvg({
  value,
  size = 220,
  className = "",
}: {
  value: string
  size?: number
  className?: string
}) {
  const [svg, setSvg] = useState<string>("")

  useEffect(() => {
    let active = true
    if (!value) {
      setSvg("")
      return
    }
    QRCode.toString(value, {
      type: "svg",
      margin: 2,
      errorCorrectionLevel: "M",
      color: { dark: "#18181b", light: "#ffffff" },
    })
      .then((out) => {
        if (active) setSvg(out)
      })
      .catch(() => {
        if (active) setSvg("")
      })
    return () => {
      active = false
    }
  }, [value])

  if (!svg) return null

  return (
    <div
      className={`inline-block rounded-xl border border-zinc-200 bg-white p-2 shadow-xs [&_svg]:block [&_svg]:h-full [&_svg]:w-full ${className}`}
      style={{ width: size, height: size }}
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  )
}
