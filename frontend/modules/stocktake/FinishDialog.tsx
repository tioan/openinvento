import { useState } from "react"
import { FolderInputIcon, PackageXIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { announceArticleQuantity } from "@/utils/article-quantity"

import { errorCode, joinPath, stocktakeApi, stocktakeErrorMessage, type Handled, type Line, type Place, type Stocktake } from "./api"
import { isOpen } from "./lines"
import PlacePicker from "./PlacePicker"
import { usePlaces } from "./use-places"

// So that a lot of them don't take longer than a request may.
const AT_ONCE = 100

type FinishDialogProps = {
  stocktake: Stocktake
  lines: Line[]
  /** Whether another module also records what this person marks as lost. */
  recordsLosses: boolean
  /** Shows changed lines. moved: also what is in them is somewhere else now. */
  onChange: (lines: Line[], moved: boolean) => void
  onOutdated: () => void
  onFinish: () => Promise<void>
  onClose: () => void
}

/** Shows what is still missing before the stocktake is closed, to move it or to give it up. */
export default function FinishDialog({ stocktake, lines, recordsLosses, onChange, onOutdated, onFinish, onClose }: FinishDialogProps) {
  const { t } = useTranslation()
  const { places, error: placesError } = usePlaces(stocktake.inventory)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [skipped, setSkipped] = useState(0)
  const [place, setPlace] = useState<Place | null>(null)
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set())
  const missing = lines.filter(isOpen)
  const lost = lines.filter((line) => line.state === "lost").length
  // Somebody could have found one of them since it was chosen.
  const selected = missing.filter((line) => chosen.has(line.entry))
  const articles = selected.filter((line) => line.type === "article")

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError("")
    setSkipped(0)
    try {
      await action()
    } catch (reason) {
      setError(stocktakeErrorMessage(t, reason))
      if (errorCode(reason) === "stocktake_finished") onOutdated()
    } finally {
      setBusy(false)
    }
  }

  /** Sends them a part at a time. What is done stays done if a later part fails. */
  const handle = (entries: Line[], moved: boolean, send: (uuids: string[]) => Promise<Handled>) => run(async () => {
    for (let from = 0; from < entries.length; from += AT_ONCE) {
      const answer = await send(entries.slice(from, from + AT_ONCE).map((line) => line.entry))
      setSkipped((current) => current + answer.skipped.length)
      onChange(answer.lines, moved)
    }
    setChosen(new Set())
  })

  function markLost() {
    const question = t("stocktake.missing.lostQuestion", { count: articles.length })
    if (!window.confirm(recordsLosses ? `${question} ${t("stocktake.missing.lostRecorded")}` : question)) return
    void handle(articles, false, async (entries) => {
      const answer = await stocktakeApi.markLost(stocktake.uuid, entries)
      for (const { entry, now } of answer.lines) if (now?.quantity !== undefined) announceArticleQuantity({ article: entry, quantity: now.quantity })
      return answer
    })
  }

  function choose(line: Line, checked: boolean) {
    const next = new Set(chosen)
    if (checked) next.add(line.entry)
    else next.delete(line.entry)
    setChosen(next)
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className="flex max-h-[90dvh] flex-col sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("stocktake.finish.title")}</DialogTitle>
          <DialogDescription>{t("stocktake.finish.description")}</DialogDescription>
        </DialogHeader>
        <p className="text-sm font-medium">{missing.length ? t("stocktake.finish.missing", { count: missing.length }) : t("stocktake.finish.nothingMissing")}</p>
        {missing.length > 0 && (
          <>
            <p className="text-sm text-muted-foreground">{t("stocktake.missing.hint")}</p>
            <div className="flex min-h-24 flex-col overflow-hidden rounded-lg border text-sm">
              <label className="flex items-center gap-3 border-b bg-muted/40 px-3 py-2 font-medium">
                <input
                  type="checkbox" className="size-4 shrink-0" checked={selected.length === missing.length} disabled={busy}
                  onChange={(event) => setChosen(new Set(event.target.checked ? missing.map((line) => line.entry) : []))}
                />
                {t("stocktake.missing.all")}
              </label>
              <ul className="min-h-0 divide-y overflow-y-auto" aria-label={t("stocktake.filters.missing")}>
                {missing.map((line) => (
                  <li key={line.id}>
                    <label className="flex items-center gap-3 px-3 py-2">
                      <input type="checkbox" className="size-4 shrink-0" checked={chosen.has(line.entry)} disabled={busy} onChange={(event) => choose(line, event.target.checked)} />
                      <span className="min-w-0 wrap-anywhere">
                        {line.name}
                        <span className="block text-xs text-muted-foreground">{joinPath((line.now ?? { path: line.expected_path }).path) || t("stocktake.noPlace")}</span>
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            </div>
          </>
        )}
        {selected.length > 0 && (
          <div className="grid gap-2" role="group" aria-label={t("stocktake.missing.selected", { count: selected.length })}>
            <div className="flex flex-wrap gap-2">
              <div className="min-w-40 flex-1"><PlacePicker places={places} value={place} label={t("stocktake.start.pickPlace")} disabled={busy} onChange={setPlace} /></div>
              <Button
                type="button" variant="outline" className="h-9" disabled={busy || !place}
                onClick={() => { if (place) void handle(selected, true, (entries) => stocktakeApi.moveMissing(stocktake.uuid, entries, place.uuid)) }}
              >
                <FolderInputIcon />{t("stocktake.missing.move", { count: selected.length })}
              </Button>
            </div>
            {articles.length > 0 && (
              <Button type="button" variant="outline" className="h-auto min-h-9 justify-self-start whitespace-normal" disabled={busy} onClick={markLost}>
                <PackageXIcon />{t("stocktake.missing.lost", { count: articles.length })}
              </Button>
            )}
          </div>
        )}
        <div role="status" className="grid gap-1 text-sm empty:hidden">
          {skipped > 0 && <p>{t("stocktake.missing.skipped", { count: skipped })}</p>}
          {lost > 0 && <p data-lost={lost}>{t("stocktake.missing.markedLost", { count: lost, filter: t("stocktake.filters.lost") })}</p>}
        </div>
        {(error || placesError !== null) && <p role="alert" className="text-sm text-destructive">{error || stocktakeErrorMessage(t, placesError)}</p>}
        <DialogFooter>
          <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("stocktake.finish.goOn")}</Button>
          <Button type="button" disabled={busy} onClick={() => void run(onFinish)}>{t("stocktake.finish.button")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
