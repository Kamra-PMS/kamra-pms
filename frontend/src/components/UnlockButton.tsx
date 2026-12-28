import { Lock } from "lucide-react"

import { useT } from "../lib/i18n"

/** A module outside this site's Kamra Cloud plan: opens the owner's
 *  account page, where they change plan or add the add-on. */
export default function UnlockButton({ url }: { url?: string }) {
  const { t } = useT()
  if (!url) return null
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-brand-600 px-2.5 py-1 text-sm font-medium text-brand-700 hover:bg-brand-50"
    >
      <Lock className="size-3.5" aria-hidden />
      {t("Unlock")}
    </a>
  )
}
