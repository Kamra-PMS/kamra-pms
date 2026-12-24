import { useEffect, useMemo, useState } from "react"

import { Button } from "../../components/ui/button"
import { Sheet } from "../../components/ui/sheet"
import { getCurrentProperty, myProperties, type PropertyRow } from "../../lib/api"
import { useT } from "../../lib/i18n"
import { serverError } from "../../lib/resource"
import { copyPropertySettings, copySettingsGroups, type CopyChanges, type CopyGroup } from "./api"

/** Copy this property's settings to one, several or all other properties
 *  (#1013): pick targets and fields, preview the changes, then apply. */
export function CopySettingsSheet({ onClose }: { onClose: () => void }) {
  const { t } = useT()
  const source = getCurrentProperty()
  const [props, setProps] = useState<PropertyRow[]>([])
  const [groups, setGroups] = useState<CopyGroup[]>([])
  const [targets, setTargets] = useState<Set<string>>(new Set())
  const [fields, setFields] = useState<Set<string>>(new Set())
  const [preview, setPreview] = useState<CopyChanges | null>(null)
  const [skipped, setSkipped] = useState<Record<string, string[]>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)

  useEffect(() => {
    myProperties().then((ps) => setProps(ps.filter((p) => p.name !== source))).catch((e) => setError(serverError(e)))
    copySettingsGroups().then(setGroups).catch((e) => setError(serverError(e)))
  }, [source])

  const labels = useMemo(
    () => Object.fromEntries(groups.flatMap((g) => g.fields.map((f) => [f.key, f.label]))),
    [groups],
  )
  const toggle = (set: Set<string>, keys: string[], on: boolean) => {
    const next = new Set(set)
    keys.forEach((k) => (on ? next.add(k) : next.delete(k)))
    setPreview(null)
    setDone(false)
    return next
  }
  const run = async (dryRun: boolean) => {
    setBusy(true)
    setError(null)
    try {
      const res = await copyPropertySettings([...targets], [...fields], dryRun)
      setPreview(res.changes)
      setSkipped(res.skipped ?? {})
      setDone(!dryRun)
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }
  const allTargets = props.length > 0 && targets.size === props.length
  const box = "size-4 rounded border-zinc-300"

  return (
    <Sheet
      wide
      title={t("Copy settings to other properties")}
      description={t("From {property}. Name, address, contact, images, tax IDs and channel connections are never copied.", { property: source })}
      onClose={onClose}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" disabled={busy || !targets.size || !fields.size} onClick={() => run(true)}>
            {t("Preview")}
          </Button>
          <Button disabled={busy || !preview || done} onClick={() => run(false)}>
            {t("Apply")}
          </Button>
        </div>
      }
    >
      <div className="space-y-6 text-sm">
        {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-rose-600">{error}</p>}
        <section>
          <h3 className="mb-2 font-medium">{t("Copy to")}</h3>
          <label className="mb-2 flex items-center gap-2 font-medium">
            <input type="checkbox" className={box} checked={allTargets}
              onChange={(e) => setTargets(toggle(targets, props.map((p) => p.name), e.target.checked))} />
            {t("All properties")}
          </label>
          <div className="grid gap-1 sm:grid-cols-2">
            {props.map((p) => (
              <label key={p.name} className="flex items-center gap-2">
                <input type="checkbox" className={box} checked={targets.has(p.name)}
                  onChange={(e) => setTargets(toggle(targets, [p.name], e.target.checked))} />
                {p.property_name}{p.city ? ` · ${p.city}` : ""}
              </label>
            ))}
          </div>
        </section>
        <section>
          <h3 className="mb-2 font-medium">{t("Settings to copy")}</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            {groups.map((g) => {
              const keys = g.fields.map((f) => f.key)
              return (
                <div key={g.id}>
                  <label className="flex items-center gap-2 font-medium">
                    <input type="checkbox" className={box} checked={keys.every((k) => fields.has(k))}
                      onChange={(e) => setFields(toggle(fields, keys, e.target.checked))} />
                    {t(g.label)}
                  </label>
                  <div className="ms-6 mt-1 space-y-0.5 text-zinc-600">
                    {g.fields.map((f) => (
                      <label key={f.key} className="flex items-center gap-2">
                        <input type="checkbox" className={box} checked={fields.has(f.key)}
                          onChange={(e) => setFields(toggle(fields, [f.key], e.target.checked))} />
                        {t(f.label)}
                      </label>
                    ))}
                  </div>
                </div>
              )
            })}
          </div>
        </section>
        {preview && (
          <section>
            <h3 className="mb-2 font-medium">{done ? t("Applied") : t("Preview")}</h3>
            {Object.entries(preview).map(([prop, diff]) => (
              <div key={prop} className="mb-3">
                <div className="font-medium">{prop}</div>
                {skipped[prop]?.length ? (
                  <p className="text-amber-700">
                    {t("Other currency, amounts not copied: {fields}", {
                      fields: skipped[prop].map((k) => t(labels[k] ?? k)).join(", "),
                    })}
                  </p>
                ) : null}
                {Object.keys(diff).length === 0 ? (
                  <p className="text-zinc-500">{t("Already the same")}</p>
                ) : (
                  <ul className="text-zinc-600">
                    {Object.entries(diff).map(([k, v]) => (
                      <li key={k}>
                        {t(labels[k] ?? k)}: {String(v.old ?? "-")} → {String(v.new ?? "-")}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </section>
        )}
      </div>
    </Sheet>
  )
}
