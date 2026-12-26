import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"

/** "Not in your plan yet" with the way to add it, for a module outside the site's plan. */
export default function PlanLink() {
  const { t } = useT()
  const { planUrl } = useAuth()
  return (
    <>
      {t("Not in your plan yet")}.{" "}
      <a href={planUrl} target="_blank" rel="noreferrer" className="font-medium text-brand-700 hover:underline">
        {t("Upgrade to unlock")}
      </a>
    </>
  )
}
