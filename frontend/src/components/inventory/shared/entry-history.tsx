import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { ChevronDown } from "lucide-react"

import { HistoryList } from "@/components/inventory/shared/history-list"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { useCan } from "@/hooks/use-can"
import { historyApi, type EntryHistory } from "@/utils/api/history"
import { attachmentsChange, labelChange, photosChange } from "@/utils/entry-changes"
import { authorText } from "@/utils/history"
import { cn } from "cn"

type Props = {
  entryUuid: string
  createdAt: string
  /** The time of the last change the page knows, so that the card loads again after saving. */
  updatedAt: string
  className?: string
}

/** Who created an entry, who changed it last, and all changes behind a click. */
export function EntryHistoryCard(props: Props) {
  // Entry pages stay mounted when navigating to another entry; a new card keeps one entry's history off the next.
  const isAllowed = useCan("history")
  return isAllowed ? <HistoryCard key={props.entryUuid} {...props} /> : null
}

function HistoryCard({ entryUuid, createdAt, updatedAt, className }: Props) {
  const { t, i18n } = useTranslation()
  const [history, setHistory] = useState<EntryHistory | null>(null)
  const [open, setOpen] = useState(false)
  const [failed, setFailed] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [savedApart, setSavedApart] = useState(0)

  useEffect(() => {
    const stops = [attachmentsChange, labelChange, photosChange].map((change) => change.listen(entryUuid, () => setSavedApart((count) => count + 1)))
    return () => stops.forEach((stop) => stop())
  }, [entryUuid])

  useEffect(() => {
    let active = true
    // Also when it is opened: cards of modules can have changed the stock since.
    historyApi.ofEntry(entryUuid)
      .then((loaded) => { if (active) { setHistory(loaded); setFailed(false) } })
      .catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [entryUuid, updatedAt, open, savedApart])

  async function loadMore() {
    if (!history) return
    setLoadingMore(true)
    try {
      const next = await historyApi.ofEntry(entryUuid, history.results.at(-1)?.id)
      // Unless the first page was loaded again in the meantime.
      setHistory((current) => current === history ? { ...next, created: current.created, last_change: current.last_change, results: [...current.results, ...next.results] } : current)
      setFailed(false)
    } catch {
      setFailed(true)
    } finally {
      setLoadingMore(false)
    }
  }

  if (history && !history.is_recording && history.results.length === 0) return null
  const day = (time: string) => new Date(time).toLocaleDateString(i18n.language, { dateStyle: "medium" })
  const created = history?.created

  return (
    <Collapsible open={open} onOpenChange={setOpen} className={cn("grid gap-3 rounded-xl border bg-muted/15 p-4 sm:p-5", className)}>
      <CollapsibleTrigger type="button" className="flex w-full items-center justify-between gap-3 text-left">
        <span className="grid gap-1">
          <span className="text-sm font-semibold">{t("history.title")}</span>
          <span className="text-xs text-muted-foreground wrap-anywhere">
            {created
              ? t("history.createdBy", { name: authorText(created, t), date: day(created.at) })
              : t("history.createdOn", { date: day(createdAt) })}
          </span>
          {history?.last_change && (
            <span className="text-xs text-muted-foreground wrap-anywhere">
              {t("history.lastChangedBy", { name: authorText(history.last_change, t), date: day(history.last_change.at) })}
            </span>
          )}
        </span>
        <ChevronDown className={cn("size-4 shrink-0 transition-transform", open && "rotate-180")} />
      </CollapsibleTrigger>
      <CollapsibleContent className="grid gap-4">
        {history && !history.is_recording && <p className="text-sm text-muted-foreground">{t("history.notRecording")}</p>}
        {history && (history.results.length === 0
          ? <p className="text-sm text-muted-foreground">{t("history.empty")}</p>
          : <HistoryList rows={history.results} />)}
        {failed && <p role="alert" className="text-sm text-destructive">{t("history.loadError")}</p>}
        {history?.more && (
          <Button type="button" variant="outline" size="sm" className="w-fit" disabled={loadingMore} onClick={() => void loadMore()}>
            {t("history.more")}
          </Button>
        )}
      </CollapsibleContent>
    </Collapsible>
  )
}
