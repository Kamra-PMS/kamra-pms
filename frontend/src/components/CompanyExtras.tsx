import { useEffect, useState } from "react"
import { listResource, type Row } from "../lib/resource"
import BillingRulesEditor from "./BillingRulesEditor"
import CreditTermsEditor from "./CreditTermsEditor"
import TaxExemptControl from "./TaxExemptControl"

/** The corporate account editor's extra panels: tax exemption, credit terms,
 *  then billing rules. */
export default function CompanyExtras(props: { row: Row; reload: () => void }) {
  const [exempt, setExempt] = useState<Row | null>(null)
  const name = props.row.name
  const loadExempt = () =>
    listResource("Corporate Account", {
      fields: ["name", "tax_exempt", "tax_exempt_reason"], filters: [["name", "=", name]], limit: 1,
    }).then((r) => setExempt(r[0] ?? null)).catch(() => setExempt(null))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { loadExempt() }, [name])
  return (
    <div className="space-y-4">
      {exempt && (
        <TaxExemptControl
          doctype="Corporate Account"
          name={name}
          exempt={Boolean(exempt.tax_exempt)}
          reason={exempt.tax_exempt_reason as string | null}
          onDone={loadExempt}
        />
      )}
      <CreditTermsEditor {...props} />
      <BillingRulesEditor {...props} />
    </div>
  )
}
