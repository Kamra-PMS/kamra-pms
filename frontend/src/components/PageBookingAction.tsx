import { Plus } from "lucide-react"
import { useOutletContext } from "react-router-dom"
import type { ShellContext } from "../AppShell"
import { useT } from "../lib/i18n"
import { Button } from "./ui/button"

/** The existing booking action, placed with page content in Light mode. */
export default function PageBookingAction({ canBook, onClick }: { canBook?: boolean; onClick?: () => void }) {
  const shell = useOutletContext<ShellContext | undefined>()
  const { t } = useT()
  if (!(canBook ?? shell?.canBook)) return null
  return <Button className="pms-page-booking" onClick={onClick ?? (() => shell?.openBooking({}))}>
    <Plus className="size-4" aria-hidden />{t("New booking")}
  </Button>
}
