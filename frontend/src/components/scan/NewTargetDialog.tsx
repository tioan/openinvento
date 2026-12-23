import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import type { CodeLookupMatch } from "@/utils/api/inventory"
import { canMoveTo } from "@/utils/scan-actions"

export type TargetChoice = "move" | "switch" | null

type NewTargetDialogProps = { scanned: CodeLookupMatch; target: CodeLookupMatch; onAnswer: (choice: TargetChoice) => void }

/** While everything goes to one place, another place was scanned: it goes there too, or it is the next place. */
export function NewTargetDialog({ scanned, target, onAnswer }: NewTargetDialogProps) {
  const { t } = useTranslation()
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onAnswer(null) }}>
      <DialogContent showCloseButton={false} className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="wrap-anywhere">{scanned.name}</DialogTitle>
          <DialogDescription>{t("scanActions.newTarget.question")}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-2 *:h-auto *:min-h-11 *:whitespace-normal">
          <Button type="button" onClick={() => onAnswer("switch")}>{t("scanActions.newTarget.switch", { place: scanned.name })}</Button>
          {canMoveTo(scanned, target) && (
            <Button type="button" variant="outline" onClick={() => onAnswer("move")}>{t("scanActions.newTarget.move", { name: scanned.name, place: target.name })}</Button>
          )}
          <Button type="button" variant="ghost" onClick={() => onAnswer(null)}>{t("scanActions.cancel")}</Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
