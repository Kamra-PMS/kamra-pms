/*  The check-in step's "Photo" button: opens the camera, ticked once there
    is a picture. */

import { Camera, Check } from "lucide-react"
import { useT } from "../lib/i18n"
import { Button } from "./ui/button"

export default function PhotoButton({ has, disabled, title, shortcut, onClick }: {
  has: boolean
  disabled: boolean
  /** already translated */
  title?: string
  /** the shortcut that presses it (lib/shortcuts.ts) */
  shortcut?: string
  onClick: () => void
}) {
  const { t } = useT()
  return (
    <Button type="button" variant="outline" disabled={disabled} onClick={onClick}
      data-key={shortcut} data-done={has ? "" : undefined}
      title={title ?? t("Take the guest's photo")} className="shrink-0">
      {has ? <Check className="size-4 text-emerald-600" /> : <Camera className="size-4" />}
      {t("Photo")}
    </Button>
  )
}
