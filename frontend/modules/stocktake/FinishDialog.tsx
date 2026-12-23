import { useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import { joinPath, stocktakeErrorMessage, type Line } from "./api"
import { isOpen } from "./lines"

type FinishDialogProps = { lines: Line[]; onFinish: () => Promise<void>; onClose: () => void }

/** Shows what is still missing before the stocktake is closed. */
export default function FinishDialog({ lines, onFinish, onClose }: FinishDialogProps) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const missing = lines.filter(isOpen)

  async function finish() {
    setBusy(true)
    setError("")
    try {
      await onFinish()
    } catch (reason) {
      setError(stocktakeErrorMessage(t, reason))
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent className="flex max-h-[90dvh] flex-col sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("stocktake.finish.title")}</DialogTitle>
          <DialogDescription>{t("stocktake.finish.description")}</DialogDescription>
        </DialogHeader>
        <p className="text-sm font-medium">{missing.length ? t("stocktake.finish.missing", { count: missing.length }) : t("stocktake.finish.nothingMissing")}</p>
        {missing.length > 0 && (
          <ul className="min-h-0 divide-y overflow-y-auto rounded-lg border text-sm" aria-label={t("stocktake.filters.missing")}>
            {missing.map((line) => (
              <li key={line.id} className="px-3 py-2 wrap-anywhere">
                {line.name}
                <span className="block text-xs text-muted-foreground">{joinPath((line.now ?? { path: line.expected_path }).path) || t("stocktake.noPlace")}</span>
              </li>
            ))}
          </ul>
        )}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>{t("stocktake.finish.goOn")}</Button>
          <Button type="button" disabled={busy} onClick={() => void finish()}>{t("stocktake.finish.button")}</Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
