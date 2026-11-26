import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { getCurrentProperty } from "../lib/api"
import { useAuth } from "../lib/auth"
import { useT } from "../lib/i18n"
import { listResource, serverError, type Row } from "../lib/resource"
import { isBeds24ITAdmin } from "../lib/beds24Settings"
import Beds24Onboarding from "../components/Beds24Onboarding"
import { Badge } from "../components/ui/badge"
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card"

/** Hotel-facing OTA request rehearsal and safe saved connection status. */
export default function SalesChannels({ overview = false }: { overview?: boolean }) {
  const { roles, allowed } = useAuth()
  const { t } = useT()
  const itAdmin = isBeds24ITAdmin(roles)
  const canRequest = (itAdmin || roles.includes("Hotel Admin"))
    && allowed("Channel Manager Connection", "configure", ["System Manager", "Administrator", "Hotel Admin"])
  const property = getCurrentProperty()
  const [rows, setRows] = useState<Row[]>([])
  const [selected, setSelected] = useState("")
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const saved = rows.find((row) => row.name === selected)

  useEffect(() => {
    if (!canRequest) return
    let current = true
    setLoading(true); setError(null); setRows([]); setSelected("")
    const filters: (string | number)[][] = [["property", "=", property]]
    if (!overview) filters.push(["provider", "=", "Beds24"])
    listResource("Channel Manager Connection", {
      fields: ["name", "provider", "property", "company", "external_property_id", "active", "last_push", "last_push_status"],
      filters, limit: 100,
    }).then((connections) => {
      if (!current) return
      setRows(connections); setSelected(connections[0]?.name ?? "")
    }).catch((e) => { if (current) setError(serverError(e)) })
      .finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  }, [property, canRequest, overview])

  if (!canRequest) return <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">{t("A hotel administrator with property and company access is required to view OTA requests.")}</p>
  return <div className="space-y-5">
    <header className="flex flex-wrap items-start justify-between gap-3"><div><h1 className="text-xl font-semibold tracking-tight">{t(overview ? "Channel Manager" : "Sales Channels")}</h1><p className="mt-1 max-w-3xl text-sm leading-relaxed text-zinc-500">{t("OTA connection requests and saved integration status for this property. Guest messaging channels are managed separately.")}</p></div>
      {itAdmin && <Link className="text-sm text-brand-700 underline" to="/settings/integrations/beds24">{t("Beds24 admin setup")}</Link>}
    </header>
    <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">{t("MOCK only: requests are not sent or saved. No OTA connection is created.")}</div>
    {loading && <p role="status" className="text-sm text-zinc-500">{t("Loading saved connections…")}</p>}
    {error && <p role="alert" className="text-sm text-rose-700">{t(error)}</p>}
    {!loading && !error && rows.length === 0 && <Card><CardContent><p className="text-sm text-zinc-600">{t("No saved Beds24 connection is available for this property. Ask your IT administrator to complete setup.")}</p></CardContent></Card>}
    {rows.length > 0 && <>
      <Card><CardHeader><CardTitle>{t("Saved integration status")}</CardTitle>{saved && <Badge tone={Number(saved.active) ? "green" : "zinc"}>{Number(saved.active) ? t("Enabled") : t("Disabled")}</Badge>}</CardHeader><CardContent className="space-y-4">
        <label className="block"><span className="mb-1 block text-sm font-medium text-zinc-700">{t("Saved connection")}</span><select className="w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm focus:outline-2 focus:outline-brand-600" value={selected} onChange={(e) => setSelected(e.target.value)}>{rows.map((row) => <option key={row.name} value={row.name}>{row.name} · {String(row.provider)} · {String(row.external_property_id)}</option>)}</select></label>
        {saved && <dl className="grid gap-3 text-sm sm:grid-cols-3"><div><dt className="text-xs text-zinc-500">{t("Company")}</dt><dd className="break-words">{String(saved.company || "—")}</dd></div><div><dt className="text-xs text-zinc-500">{t("Last push")}</dt><dd>{String(saved.last_push || "—")}</dd></div><div><dt className="text-xs text-zinc-500">{t("Result")}</dt><dd>{String(saved.last_push_status || "—")}</dd></div></dl>}
      </CardContent></Card>
      {saved?.provider === "Beds24" && <Beds24Onboarding key={saved.name} row={saved} />}
    </>}
  </div>
}
