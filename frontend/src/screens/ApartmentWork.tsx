import ApartmentWorkOrders from "../components/ApartmentWorkOrders"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"

const WORK_ROLES = ["Front Desk", "Finance", "Housekeeping", "Housekeeping Supervisor", "Hotel Admin", "System Manager", "Administrator"]

/** Assigned staff use this queue without mounting any tenant or lease API. */
export default function ApartmentWork() {
  const { allowed } = useAuth()
  const { t } = useT()
  if (!allowed("Apartment Work Order", "read", WORK_ROLES)) return <p role="alert" className="text-sm text-zinc-600">{t("You do not have permission to view the apartment work queue.")}</p>
  return <div className="mx-auto max-w-5xl"><h1 className="text-2xl font-semibold">{t("Apartment work queue")}</h1><ApartmentWorkOrders /></div>
}
