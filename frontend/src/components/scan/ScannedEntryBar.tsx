import { useEffect, useState } from "react"
import { ScanLine, X } from "lucide-react"
import { useTranslation } from "react-i18next"
import { useLocation, useNavigate } from "react-router"

import { Button } from "@/components/ui/button"
import Slot from "@/slots/Slot"
import { inventoryApi, type CodeLookupMatch } from "@/utils/api/inventory"
import type { ScannedState, ScanRequest } from "@/utils/scan-actions"
import { ActionResults } from "./ActionResults"
import { EntryActions } from "./EntryActions"
import { useEntryActions } from "./use-entry-actions"

/** On top of the page of an entry that was opened by scanning its label with the camera of the phone. */
export function ScannedEntryBar() {
  const scanned = (useLocation().state as Partial<ScannedState> | null)?.scanned
  // The page says itself what became of something archived, and offers the way back.
  return scanned && !scanned.archived ? <Bar key={scanned.uuid} entry={scanned} /> : null
}

function Bar({ entry }: { entry: CodeLookupMatch }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { results, changeStock, undo, reportDone, dialog } = useEntryActions()
  // Null until it is known, because the order of the buttons depends on it.
  const [stockTracking, setStockTracking] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    inventoryApi.getEntryWithPlaces(entry).catch(() => null).then((details) => {
      if (active) setStockTracking(details?.entry.stock_tracking ?? false)
    })
    return () => { active = false }
  }, [entry])

  async function takeOrAdd(change: number, back?: string[]) {
    setBusy(true)
    setError("")
    const outcome = await changeStock(entry, change, back)
    if (typeof outcome === "object") setError(outcome.error)
    setBusy(false)
  }

  // The place is scanned on the page with the scanner.
  const scanNext = (request: ScanRequest) => void navigate("/app/codemanagement", { state: request })

  if (stockTracking === null) return null
  return (
    <section aria-label={t("scanActions.scanned")} className="rounded-xl border bg-card p-4">
      <div className="mb-3 flex items-center gap-2">
        <ScanLine className="size-4 shrink-0 text-muted-foreground" />
        <h2 className="min-w-0 flex-1 text-sm font-medium wrap-anywhere">{entry.name}</h2>
        <Button type="button" variant="ghost" size="icon" aria-label={t("scanActions.hide")} onClick={() => void navigate(".", { replace: true, state: null })}><X /></Button>
      </div>
      {error && <p role="alert" className="mb-3 rounded-lg bg-destructive/10 p-3 text-sm wrap-anywhere text-destructive">{error}</p>}
      <div className="sm:max-w-md">
        <EntryActions
          entry={entry}
          stockTracking={stockTracking}
          busy={busy}
          onStock={(change, back) => void takeOrAdd(change, back)}
          onMove={() => scanNext({ moving: entry })}
          onPutIn={() => scanNext({ target: entry })}
        >
          <Slot name="scan-actions" entry={entry} busy={busy} keep={false} onDone={reportDone} />
        </EntryActions>
      </div>
      <ActionResults results={results} onUndo={(result) => void undo(result)} />
      {dialog}
    </section>
  )
}
