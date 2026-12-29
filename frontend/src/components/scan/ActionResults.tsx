import { Undo2 } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import type { ActionResult } from "./use-entry-actions"

/** What was done since the scanner was opened, the latest first. */
export function ActionResults({ results, onUndo }: { results: ActionResult[]; onUndo: (result: ActionResult) => void }) {
  const { t } = useTranslation()
  return (
    // Always there, so that screen readers announce the first result too.
    <ul aria-live="polite" aria-label={t("scanActions.results")} className={results.length ? "mt-4 divide-y rounded-lg border" : undefined}>
      {results.map((result) => (
        <li key={result.id} data-result={result.state} className="flex items-center gap-3 p-3 text-sm">
          <div className="min-w-0 flex-1 wrap-anywhere">
            <p className={result.state === "undone" ? "text-muted-foreground line-through" : result.state === "failed" ? "text-destructive" : undefined}>
              {result.text}
            </p>
            {result.state === "undone" && <p className="text-xs text-muted-foreground">{t("scanActions.undone")}</p>}
            {result.error && <p className="text-xs text-destructive">{result.error}</p>}
          </div>
          {result.undo && (
            <Button type="button" variant="outline" size="sm" disabled={result.state === "undoing"} onClick={() => onUndo(result)}>
              <Undo2 /> {t("scanActions.undo")}
            </Button>
          )}
        </li>
      ))}
    </ul>
  )
}
