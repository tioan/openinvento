import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { HistoryList } from "@/components/inventory/history-list"
import { Button } from "@/components/ui/button"
import { HISTORY_KINDS, historyApi, type InventoryHistory, type InventoryHistoryRow } from "@/utils/api/history"

// Shelves have no page of their own, they are shown on the page of their area.
function entryPath(row: InventoryHistoryRow) {
  if (!row.exists) return null
  switch (row.entry_type) {
    case "area": return `/app/areas/${row.entry}`
    case "shelf": return row.parent ? `/app/areas/${row.parent}` : null
    case "box": return `/app/boxes/${row.entry}`
    case "article": return `/app/articles/${row.entry}`
  }
}

function EntryName({ row }: { row: InventoryHistoryRow }) {
  const path = entryPath(row)
  return path ? <Link to={path} className="underline-offset-4 hover:underline">{row.entry_name}</Link> : row.entry_name
}

/** The changes of all entries of an inventory, also of deleted ones. */
export default function InventoryHistorySection({ inventoryUuid }: { inventoryUuid: string }) {
  const { t } = useTranslation()
  const [kind, setKind] = useState("")
  const [user, setUser] = useState("")
  const [history, setHistory] = useState<InventoryHistory | null>(null)
  const [failed, setFailed] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)

  useEffect(() => {
    let active = true
    historyApi.ofInventory(inventoryUuid, { kind, user })
      .then((loaded) => { if (active) { setHistory(loaded); setFailed(false) } })
      .catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [inventoryUuid, kind, user])

  async function loadMore() {
    if (!history) return
    setLoadingMore(true)
    try {
      const next = await historyApi.ofInventory(inventoryUuid, { kind, user, before: history.results.at(-1)?.id })
      // Unless a filter was changed in the meantime.
      setHistory((current) => current === history ? { ...next, results: [...current.results, ...next.results] } : current)
      setFailed(false)
    } catch {
      setFailed(true)
    } finally {
      setLoadingMore(false)
    }
  }

  const selectClass = "h-9 w-full rounded-lg border bg-background px-2 text-sm text-foreground"
  return (
    <section className="grid max-w-3xl gap-5">
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1.5 text-sm text-muted-foreground">
          {t("history.filterKind")}
          <select className={selectClass} value={kind} onChange={(event) => setKind(event.target.value)}>
            <option value="">{t("history.all")}</option>
            {HISTORY_KINDS.map((name) => <option key={name} value={name}>{t(`history.kinds.${name}`)}</option>)}
          </select>
        </label>
        <label className="grid gap-1.5 text-sm text-muted-foreground">
          {t("history.filterPerson")}
          <select className={selectClass} value={user} onChange={(event) => setUser(event.target.value)}>
            <option value="">{t("history.everybody")}</option>
            {history?.people.map((person) => <option key={person.uuid} value={person.uuid}>{person.name}</option>)}
          </select>
        </label>
      </div>
      {history && !history.is_recording && <p className="text-sm text-muted-foreground">{t("history.notRecording")}</p>}
      {failed && <p role="alert" className="text-sm text-destructive">{t("history.loadError")}</p>}
      {history && (history.results.length === 0
        ? <p className="text-sm text-muted-foreground">{t("history.empty")}</p>
        : <HistoryList rows={history.results} entryOf={(row) => <EntryName row={row} />} />)}
      {history?.more && (
        <Button type="button" variant="outline" className="w-fit" disabled={loadingMore} onClick={() => void loadMore()}>
          {t("history.more")}
        </Button>
      )}
    </section>
  )
}
