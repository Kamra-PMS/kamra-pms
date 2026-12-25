import { useCallback, useEffect, useState } from "react"
import { DatabaseBackup } from "lucide-react"
import { call } from "../lib/api"
import { serverError } from "../lib/resource"
import { useT, t as translate } from "../lib/i18n"
import { Button } from "./ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card"

type Backup = { name: string; taken_on: string; size_mb: number; with_files: boolean }
type BackupList =
  | { cloud: true; backups: [] }
  | {
      cloud: false
      backups: Backup[]
      can_back_up: boolean
      kept_hours: number
      restore_docker: string
      restore_bench: string
    }

/** The backups on this server, and the command that goes back to the chosen one.
 *  The restore runs on the server, not from here: it replaces the live database. */
export function Backups() {
  const { t } = useT()
  const [data, setData] = useState<BackupList | null>(null)
  const [picked, setPicked] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setData(await call<BackupList>("kamra.health.list_site_backups"))
      setError(null)
    } catch (e) {
      setError(serverError(e))
    }
  }, [])
  useEffect(() => {
    void load()
  }, [load])

  const backUp = async () => {
    setBusy(true)
    try {
      await call("kamra.health.take_site_backup", { with_files: 1 })
      await load()
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-3">
        <CardTitle>{t("Backups")}</CardTitle>
        {data && !data.cloud && data.can_back_up && (
          <Button variant="outline" disabled={busy} onClick={() => void backUp()}>
            <DatabaseBackup className="size-4" aria-hidden />
            {busy ? t("Backing up…") : t("Back up now")}
          </Button>
        )}
      </CardHeader>
      <CardContent className="space-y-3 text-sm text-zinc-600">
        {error && <p className="text-rose-800">{translate(error)}</p>}
        {data?.cloud && (
          <p>{t("Kamra Cloud looks after the backups of this site. To go back to an earlier day, contact Kamra support.")}</p>
        )}
        {data && !data.cloud && (
          <>
            {data.backups.length === 0 ? (
              <p>{t("No backups on this server yet.")}</p>
            ) : (
              <fieldset className="max-h-72 divide-y divide-zinc-100 overflow-y-auto">
                <legend className="mb-1">{t("Choose a backup to see how to go back to it.")}</legend>
                {data.backups.map((b) => (
                  <label key={b.name} className="flex cursor-pointer items-center gap-3 py-2">
                    <input
                      type="radio"
                      name="backup"
                      checked={picked === b.name}
                      onChange={() => setPicked(b.name)}
                    />
                    <span className="flex-1 font-medium text-zinc-800">{b.taken_on}</span>
                    <span className="text-xs text-zinc-500">
                      {b.size_mb} MB · {b.with_files ? t("with files") : t("database only")}
                    </span>
                  </label>
                ))}
              </fieldset>
            )}
            {picked && (
              <div className="space-y-2 rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2">
                <p>
                  {t("Bookings, payments and changes made after this backup will be replaced. The site as it is now is backed up first.")}
                </p>
                <p className="text-xs font-medium uppercase tracking-wider text-zinc-400">
                  {t("Docker (self-host)")}
                </p>
                <code className="block break-all font-mono text-xs text-zinc-800">
                  {data.restore_docker} {picked}
                </code>
                <p className="text-xs font-medium uppercase tracking-wider text-zinc-400">{t("Bench")}</p>
                <code className="block break-all font-mono text-xs text-zinc-800">
                  {data.restore_bench} {picked}
                </code>
              </div>
            )}
            <p className="text-xs text-zinc-500">
              {t("Older backups are deleted from this server when a new one is taken. Hours kept:")} {data.kept_hours}.{" "}
              {t("Copy them to another place too.")}
            </p>
          </>
        )}
      </CardContent>
    </Card>
  )
}
