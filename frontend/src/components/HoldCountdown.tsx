import { useEffect, useState } from "react"
import { t } from "../lib/i18n"

/** Time left on a hold, counting down from the seconds the server sent
 *  (so the browser's clock never has to match the server's). */
export function holdLeftText(seconds: number) {
  if (seconds <= 0) return t("Hold expired, releasing")
  const m = Math.ceil(seconds / 60)
  const h = Math.floor(m / 60)
  const left = h >= 24 ? `${Math.floor(h / 24)}d ${h % 24}h` : h ? `${h}h ${m % 60}m` : `${m}m`
  return t("Hold ends in {left}", { left })
}

export default function HoldCountdown({ seconds, className }: { seconds: number; className?: string }) {
  const [end] = useState(() => Date.now() + seconds * 1000)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 30_000)
    return () => clearInterval(id)
  }, [])
  return <span className={className}>{holdLeftText((end - now) / 1000)}</span>
}
