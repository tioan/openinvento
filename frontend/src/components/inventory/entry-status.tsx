import { useCallback, useEffect, useState } from "react"
import { Archive, Wrench } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { StatusDialog } from "@/components/bulk/StatusDialog"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { useLoaded } from "@/hooks/use-loaded"
import { inventoryApi, type InventoryEntry } from "@/utils/api/inventory"
import { ENTRY_PATHS } from "@/utils/entry-path"
import { dayText, isArchivedStatus, type EntryStatus } from "@/utils/entry-status"

type DialogProps = { entry: string; initial?: EntryStatus; onClose: (changed: boolean) => void }

/** Changes the status of one entry, starting with what it has now. */
export function EntryStatusDialog({ entry: uuid, initial, onClose }: DialogProps) {
  const load = useCallback(() => inventoryApi.getEntry<InventoryEntry>(uuid), [uuid])
  const { data: entry, error } = useLoaded(load)
  if (error) return <p role="alert" className="text-sm text-destructive">{error}</p>
  if (!entry) return null
  const isActive = entry.status === "active"
  return <StatusDialog
    entries={[entry]} current={entry} initial={initial ?? (isActive ? undefined : entry.status)}
    onClose={(_done, result) => onClose(Boolean(result))} onDeselect={() => {}}
  />
}

/** On the page of an entry that isn't active: what became of it, and the way back. */
export function StatusNotice({ entry, onOpen, onChanged }: {
  entry: InventoryEntry
  /** Runs before the dialog opens. Without true, it stays closed. */
  onOpen?: () => boolean
  onChanged?: () => void
}) {
  const { t, i18n } = useTranslation()
  const canEdit = useCan("edit")
  const [open, setOpen] = useState(false)
  if (entry.status === "active") return null

  const status = t(`entryStatus.names.${entry.status}`)
  const text = entry.status_on ? t("entryStatus.since", { status, date: dayText(entry.status_on, i18n.language) }) : status
  const Icon = entry.archived ? Archive : Wrench
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-muted p-3 text-sm">
      <div role="status" className="flex min-w-0 items-start gap-2 wrap-anywhere">
        <Icon className="mt-0.5 size-4 shrink-0" />
        <p>
          <span className="font-medium">{entry.archived ? t("entryStatus.archivedAs", { status: text }) : text}</span>
          {entry.status_note && <span className="block text-muted-foreground">{entry.status_note}</span>}
        </p>
      </div>
      {canEdit && <Button variant="outline" size="sm" onClick={() => { if (!onOpen || onOpen()) setOpen(true) }}>{t("entryStatus.setActive")}</Button>}
      {open && <EntryStatusDialog entry={entry.uuid} initial="active" onClose={(changed) => { setOpen(false); if (changed) onChanged?.() }} />}
    </div>
  )
}

/** Below the contents of a place, or of the inventory without one: what is hidden there because it's archived. */
export function ArchivedContents({ place }: { place: string | null }) {
  const { t } = useTranslation()
  const [loaded, setLoaded] = useState<{ place: string | null; entries: InventoryEntry[] } | null>(null)
  useEffect(() => {
    let active = true
    const load = () => {
      inventoryApi.listEntries({ archived: "only", ...(place ? { within: place } : { root: true }) }).then(
        (entries) => { if (active) setLoaded({ place, entries: entries.filter(({ parent }) => parent === place) }) },
        // The page itself says when nothing can be loaded.
        () => {},
      )
    }
    load()
    window.addEventListener("openinvento:inventory-moved", load)
    return () => { active = false; window.removeEventListener("openinvento:inventory-moved", load) }
  }, [place])

  const entries = loaded?.place === place ? loaded.entries.filter(({ status }) => isArchivedStatus(status)) : []
  if (entries.length === 0) return null
  return (
    <details className="mt-4 text-sm text-muted-foreground">
      <summary className="w-fit cursor-pointer">{t("entryStatus.archivedHere", { count: entries.length })}</summary>
      <ul className="mt-2 grid gap-1 pl-4">
        {entries.map(({ uuid, name, type, status }) => <li key={uuid} className="wrap-anywhere">
          <Link className="text-foreground underline-offset-4 hover:underline" to={`/app/${ENTRY_PATHS[type]}/${uuid}`}>{name}</Link>
          {" · "}{t(`entryStatus.names.${status}`)}
        </li>)}
      </ul>
    </details>
  )
}
