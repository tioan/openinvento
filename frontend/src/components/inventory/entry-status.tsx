import { useCallback, useEffect, useState } from "react"
import { Archive, Wrench } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { StatusDialog } from "@/components/bulk/StatusDialog"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { useLoaded } from "@/hooks/use-loaded"
import { inventoryApi, type CodeLookupMatch, type InventoryEntry } from "@/utils/api/inventory"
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
export function StatusNotice({ entry, readOnly = false, onOpen, onChanged }: {
  entry: Pick<InventoryEntry, "uuid" | "status" | "status_on" | "archived"> & { status_note?: string }
  /** For an entry of another inventory, whose places can't be offered. */
  readOnly?: boolean
  /** Runs before the dialog opens. Without true, it stays closed. */
  onOpen?: () => boolean
  onChanged?: () => void
}) {
  const { t, i18n } = useTranslation()
  const canEdit = useCan("edit") && !readOnly
  const [open, setOpen] = useState(false)
  if (entry.status === "active") return null

  const status = t(`entryStatus.names.${entry.status}`)
  const text = entry.status_on ? t("entryStatus.since", { status, date: dayText(entry.status_on, i18n.language) }) : status
  const Icon = entry.archived ? Archive : Wrench
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-muted p-3 text-sm in-data-[slot=sheet-content]:mb-0">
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

/** For a new article: that something with its barcode is archived. */
export function HadBefore({ matches }: { matches: CodeLookupMatch[] }) {
  const { t, i18n } = useTranslation()
  const archived = matches.filter((match) => match.archived)
  if (archived.length === 0) return null
  return (
    <p role="status" className="text-xs wrap-anywhere text-muted-foreground">
      {t("entryStatus.hadBefore")}{" "}
      {archived.map(({ uuid, type, name, status, status_on }, index) => {
        const names = t(`entryStatus.names.${status}`)
        return <span key={uuid}>
          {index > 0 && ", "}
          {type in ENTRY_PATHS ? <Link className="underline" to={`/app/${ENTRY_PATHS[type as keyof typeof ENTRY_PATHS]}/${uuid}`}>{name}</Link> : name}
          {" · "}{status_on ? t("entryStatus.since", { status: names, date: dayText(status_on, i18n.language) }) : names}
        </span>
      })}
    </p>
  )
}

/** The same for the barcodes of a form, which are looked up here. */
export function BarcodesHadBefore({ barcodes, inventory }: { barcodes: string[]; inventory: string }) {
  const [found, setFound] = useState<{ request: string; matches: CodeLookupMatch[] } | null>(null)
  const request = JSON.stringify(barcodes)
  useEffect(() => {
    // Not every character that is typed. The shortest barcodes have eight digits.
    const codes = (JSON.parse(request) as string[]).filter((code) => code.length >= 8)
    if (codes.length === 0) return
    let active = true
    // Only a hint, so nothing is said if it can't be looked up. An unknown code is the usual case.
    const timer = setTimeout(() => void Promise.all(codes.map((code) => inventoryApi.lookupCode(code, inventory).then(({ matches }) => matches, () => []))).then((all) => {
      const matches = new Map(all.flat().filter((match) => match.matched_by === "barcode" && match.inventory.uuid === inventory).map((match) => [match.uuid, match]))
      if (active) setFound({ request, matches: [...matches.values()] })
    }), 300)
    return () => { active = false; clearTimeout(timer) }
  }, [request, inventory])
  return found?.request === request ? <HadBefore matches={found.matches} /> : null
}
