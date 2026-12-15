import { useCallback, useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { ChevronDown, ChevronRight, Lock, Plus, Search } from "lucide-react"

import { Badge } from "../../components/ui/badge"
import { Button } from "../../components/ui/button"
import { Card } from "../../components/ui/card"
import { call } from "../../lib/api"
import { useT, t as translate } from "../../lib/i18n"
import { serverError } from "../../lib/resource"
import { cn } from "../../lib/utils"
import { inputCls } from "./ModulePage"

type RoleRow = { role: string; label: string; description: string; custom: boolean; people: number; locked: boolean }
type Group = { doctype: string; items: { ptype: string; label: string; on: boolean; default: boolean }[] }

/** What each role may do. The same ticks as Frappe's Role Permission Manager,
 *  on Kamra's own actions only, so nobody has to open Desk. IT changes them;
 *  a Hotel Admin can look. Who holds a role is on Staff & access. */
export function RolesPage() {
  const { t } = useT()
  const [roles, setRoles] = useState<RoleRow[] | null>(null)
  const [canEdit, setCanEdit] = useState(false)
  const [picked, setPicked] = useState<string | null>(null)
  const [groups, setGroups] = useState<Group[] | null>(null)
  const [open, setOpen] = useState<Set<string>>(new Set())
  const [q, setQ] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [newName, setNewName] = useState("")
  const [copyFrom, setCopyFrom] = useState("")

  const loadRoles = useCallback(
    () =>
      call<{ roles: RoleRow[]; can_edit: boolean }>("kamra.roles.role_overview")
        .then((res) => {
          setRoles(res.roles)
          setCanEdit(res.can_edit)
          setPicked((p) => p ?? res.roles[0]?.role ?? null)
        })
        .catch((e) => setError(serverError(e))),
    [],
  )
  useEffect(() => {
    loadRoles()
  }, [loadRoles])

  const loadGroups = useCallback((role: string) => {
    setGroups(null)
    call<Group[]>("kamra.roles.role_permissions", { role })
      .then(setGroups)
      .catch((e) => setError(serverError(e)))
  }, [])
  useEffect(() => {
    if (picked) loadGroups(picked)
  }, [picked, loadGroups])

  const current = roles?.find((r) => r.role === picked) ?? null
  const editable = canEdit && current !== null && !current.locked
  const needle = q.trim().toLowerCase()
  const shown = useMemo(
    () =>
      (groups ?? [])
        .map((g) => ({
          ...g,
          items: needle
            ? g.items.filter((i) => i.label.toLowerCase().includes(needle) || g.doctype.toLowerCase().includes(needle))
            : g.items,
        }))
        .filter((g) => g.items.length > 0),
    [groups, needle],
  )
  const changed = (groups ?? []).some((g) => g.items.some((i) => i.on !== i.default))

  async function run(fn: () => Promise<unknown>) {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  const toggle = (g: Group, ptype: string, allow: boolean) =>
    run(async () => {
      await call("kamra.roles.set_role_permission", { role: picked, doctype: g.doctype, ptype, allow: allow ? 1 : 0 })
      setGroups((gs) =>
        (gs ?? []).map((x) =>
          x.doctype === g.doctype
            ? { ...x, items: x.items.map((i) => (i.ptype === ptype ? { ...i, on: allow } : i)) }
            : x,
        ),
      )
    })

  if (!roles) {
    return error ? (
      <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-600">{translate(error)}</p>
    ) : (
      <p className="py-10 text-center text-sm text-zinc-400">{t("Loading…")}</p>
    )
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-zinc-500">
        {t("Pick a role to see what it may do. Who holds each role is set on")}{" "}
        <Link to="/settings/staff" className="font-medium text-brand-700 hover:underline">{t("Staff & access")}</Link>.{" "}
        {t("AI clients such as Claude are set on")}{" "}
        <Link to="/settings/claude" className="font-medium text-brand-700 hover:underline">{t("AI access (MCP)")}</Link>.
      </p>
      {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-600">{translate(error)}</p>}

      <div className="grid gap-4 lg:grid-cols-[16rem_1fr]">
        <Card className="h-fit overflow-hidden">
          <ul className="divide-y divide-zinc-100">
            {roles.map((r) => (
              <li key={r.role}>
                <button
                  type="button"
                  onClick={() => setPicked(r.role)}
                  aria-current={r.role === picked}
                  className={cn(
                    "flex w-full items-center gap-2 px-3 py-2.5 text-start text-sm hover:bg-zinc-50",
                    r.role === picked && "bg-brand-50 font-medium text-brand-800",
                  )}
                >
                  <span className="min-w-0 flex-1 truncate">{t(r.label)}</span>
                  {r.custom && <Badge tone="sky">{t("Yours")}</Badge>}
                  {r.locked && <Lock className="size-3.5 text-zinc-400" aria-hidden />}
                  <span className="text-xs text-zinc-400">{r.people}</span>
                </button>
              </li>
            ))}
          </ul>
          {canEdit && (
            <div className="border-t border-zinc-100 p-3">
              {adding ? (
                <form
                  className="space-y-2"
                  onSubmit={(e) => {
                    e.preventDefault()
                    run(async () => {
                      const res = await call<{ role: string }>("kamra.roles.create_role", {
                        role_name: newName,
                        copy_from: copyFrom || undefined,
                      })
                      await loadRoles()
                      setPicked(res.role)
                      setAdding(false)
                      setNewName("")
                      setCopyFrom("")
                    })
                  }}
                >
                  <input
                    className={inputCls}
                    placeholder={t("Role name, e.g. Concierge")}
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    aria-label={t("Role name")}
                    autoFocus
                    required
                  />
                  <select
                    className={inputCls}
                    value={copyFrom}
                    onChange={(e) => setCopyFrom(e.target.value)}
                    aria-label={t("Start from")}
                  >
                    <option value="">{t("Start empty")}</option>
                    {roles.filter((r) => !r.locked && r.role !== "Kamra Agent").map((r) => (
                      <option key={r.role} value={r.role}>{t("Copy of {role}", { role: t(r.label) })}</option>
                    ))}
                  </select>
                  <div className="flex gap-2">
                    <Button type="submit" disabled={busy || newName.trim().length < 2}>{t("Create")}</Button>
                    <Button type="button" variant="outline" onClick={() => setAdding(false)}>{t("Cancel")}</Button>
                  </div>
                </form>
              ) : (
                <Button variant="outline" className="w-full justify-center" onClick={() => setAdding(true)}>
                  <Plus className="size-4" aria-hidden />
                  {t("New role")}
                </Button>
              )}
            </div>
          )}
        </Card>

        {current && (
          <Card className="p-4">
            <div className="flex flex-wrap items-start gap-3">
              <div className="min-w-0 flex-1">
                <h2 className="text-base font-semibold text-zinc-800">{t(current.label)}</h2>
                {current.description && <p className="mt-0.5 text-sm text-zinc-500">{t(current.description)}</p>}
                <p className="mt-1 text-xs text-zinc-400">
                  {current.locked
                    ? t("This role can always do everything. It cannot be changed.")
                    : canEdit
                      ? t("Changes apply at once, to the screens, the API and AI clients alike.")
                      : t("Only IT can change what a role may do.")}
                </p>
              </div>
              {editable && changed && !current.custom && (
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() => {
                    if (!confirm(t("Put {role} back to Kamra's defaults?", { role: t(current.label) }))) return
                    run(async () => {
                      await call("kamra.roles.reset_role", { role: current.role })
                      loadGroups(current.role)
                    })
                  }}
                >
                  {t("Restore defaults")}
                </Button>
              )}
              {editable && current.custom && (
                <Button
                  variant="outline"
                  disabled={busy || current.people > 0}
                  title={current.people > 0 ? t("People still have this role") : undefined}
                  onClick={() => {
                    if (!confirm(t("Delete the role {role}?", { role: current.label }))) return
                    run(async () => {
                      await call("kamra.roles.delete_role", { role: current.role })
                      setPicked(null)
                      await loadRoles()
                    })
                  }}
                >
                  {t("Delete role")}
                </Button>
              )}
            </div>

            <div className="relative mt-3">
              <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-zinc-400" aria-hidden />
              <input
                className={cn(inputCls, "ps-9")}
                placeholder={t("Search permissions, e.g. void, night audit, rates")}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                aria-label={t("Search permissions")}
              />
            </div>

            {groups === null ? (
              <p className="py-10 text-center text-sm text-zinc-400">{t("Loading…")}</p>
            ) : (
              <ul className="mt-3 divide-y divide-zinc-100">
                {shown.map((g) => {
                  const on = g.items.filter((i) => i.on).length
                  const isOpen = Boolean(needle) || open.has(g.doctype)
                  return (
                    <li key={g.doctype}>
                      <button
                        type="button"
                        aria-expanded={isOpen}
                        onClick={() =>
                          setOpen((s) => {
                            const next = new Set(s)
                            if (next.has(g.doctype)) next.delete(g.doctype)
                            else next.add(g.doctype)
                            return next
                          })
                        }
                        className="flex w-full items-center gap-2 py-2.5 text-start text-sm"
                      >
                        {isOpen ? <ChevronDown className="size-4 text-zinc-400" aria-hidden /> : <ChevronRight className="size-4 text-zinc-400 rtl:rotate-180" aria-hidden />}
                        <span className="flex-1 font-medium text-zinc-700">{t(g.doctype)}</span>
                        <span className={cn("text-xs", on ? "text-emerald-700" : "text-zinc-400")}>
                          {t("{on} of {n}", { on, n: g.items.length })}
                        </span>
                      </button>
                      {isOpen && (
                        <div className="grid gap-1.5 pb-3 ps-6 sm:grid-cols-2">
                          {g.items.map((i) => (
                            <label key={i.ptype} className="flex items-center gap-2 text-sm text-zinc-700">
                              <input
                                type="checkbox"
                                checked={i.on}
                                disabled={!editable || busy}
                                onChange={(e) => toggle(g, i.ptype, e.target.checked)}
                              />
                              {t(i.label)}
                              {i.on !== i.default && !current.custom && (
                                <span className="text-xs text-amber-600">{t("changed")}</span>
                              )}
                            </label>
                          ))}
                        </div>
                      )}
                    </li>
                  )
                })}
                {shown.length === 0 && (
                  <li className="py-6 text-center text-sm text-zinc-400">{t("Nothing matches that search.")}</li>
                )}
              </ul>
            )}
          </Card>
        )}
      </div>
    </div>
  )
}
