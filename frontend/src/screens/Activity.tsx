import { ScrollText } from "lucide-react"

import { getCurrentProperty } from "../lib/api"
import { ActivityTab } from "./Agents"
import { t as translate, useUILanguage } from "../lib/i18n"

/** The complete ledger - every action anyone took, human or AI. Admin view. */
export default function Activity() {
  useUILanguage()
  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-center gap-2">
        <ScrollText className="size-5 text-brand-600" aria-hidden />
        <h1 className="text-xl font-semibold tracking-tight">{translate("Activity Log")}</h1>
        <p className="w-full text-sm text-zinc-500 sm:ms-2 sm:w-auto">{translate("Everything that happened on the property, by people and by AI.")}</p>
      </header>
      <ActivityTab property={getCurrentProperty()} />
    </div>
  )
}
