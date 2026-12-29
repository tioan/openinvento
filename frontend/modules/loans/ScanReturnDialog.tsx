import { useRef, useState } from "react"
import { MessageSquarePlusIcon, RotateCcwIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import type { ScanActionResult } from "@/slots/slot-manager"
import type { CodeLookupMatch } from "@/utils/api/inventory"

import { quantityName, type EntryLoan, type EntryLoans } from "./api"
import { returnable, useEntryLoans } from "./use-entry-loans"

type ScanReturnDialogProps = {
  entry: CodeLookupMatch
  state: EntryLoans
  onDone: (result: ScanActionResult) => void
  onClose: () => void
}

/** Shows what is out of a scanned entry and returns it. Asks even for a single loan, since there is no way back. */
export default function ScanReturnDialog({ entry, state, onDone, onClose }: ScanReturnDialogProps) {
  const { t } = useTranslation()
  const { giveBack, errorMessage, formatDay, dialog } = useEntryLoans(entry)
  const titleRef = useRef<HTMLHeadingElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function handleReturn(loan: EntryLoan, withNote: boolean) {
    setBusy(true)
    setError("")
    try {
      const result = await giveBack(loan, withNote)
      if (result) onDone(result)
    } catch (reason) {
      setError(errorMessage(reason, "loans.errors.return"))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent showCloseButton={false} initialFocus={titleRef} className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <DialogHeader>
          <DialogTitle ref={titleRef} tabIndex={-1} className="outline-none">{t("loans.scan.return")}</DialogTitle>
          <DialogDescription>{t("loans.scan.noUndo")}</DialogDescription>
        </DialogHeader>
        {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 wrap-anywhere text-destructive">{error}</p>}
        <ul className="divide-y rounded-lg border">
          {returnable(state).map((loan) => (
            <li key={loan.id} className="grid gap-3 p-3">
              <div className="wrap-anywhere">
                <p className="font-medium">{quantityName({ entry_name: entry.name, quantity: loan.quantity })}</p>
                {!loan.is_own && <p className="text-muted-foreground">
                  {loan.lent_by_name ? t("loans.scan.status.byName", { name: loan.lent_by_name }) : t("loans.scan.status.bySomeone")}
                </p>}
                <p className="text-muted-foreground">{t("loans.due")}: {loan.due_at ? formatDay(loan.due_at) : t("loans.noDueDate")}</p>
                {loan.kit_name && <p className="text-muted-foreground">{t("loans.scan.partOfKit", { name: loan.kit_name })}</p>}
                {loan.notes && <p className="text-muted-foreground">{t("loans.notesLabel")}: {loan.notes}</p>}
              </div>
              <div className="grid grid-cols-2 gap-2">
                <Button type="button" className="h-11" disabled={busy} onClick={() => void handleReturn(loan, false)}>
                  <RotateCcwIcon />{t("loans.scan.return")}
                </Button>
                <Button type="button" className="h-11" variant="outline" disabled={busy} onClick={() => void handleReturn(loan, true)}>
                  <MessageSquarePlusIcon />{t("loans.returnNote.withNote")}
                </Button>
              </div>
            </li>
          ))}
        </ul>
        <DialogFooter>
          <Button type="button" variant="outline" className="min-h-11" disabled={busy} onClick={onClose}>{t("actions.cancel")}</Button>
        </DialogFooter>
        {dialog}
      </DialogContent>
    </Dialog>
  )
}
