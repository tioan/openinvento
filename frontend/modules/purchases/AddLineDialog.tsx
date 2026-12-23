import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import { isCommercial, purchasesApi, purchasesErrorMessage, type Purchase } from "./api"
import { isComplete, lacksWarrantyDate, newLine, toNewLine } from "./drafts"
import LineEditor from "./LineEditor"
import { dialogClass, errorClass } from "./styles"
import { useFormChoices } from "./useFormChoices"

type Props = { purchase: Purchase; onAdded: (purchase: Purchase) => void; onClose: () => void }

/** Adds a forgotten article to a saved purchase, or one whose quantity was wrong. */
export default function AddLineDialog({ purchase, onAdded, onClose }: Props) {
  const { t } = useTranslation()
  const { choices, error: loadError } = useFormChoices(purchase.inventory)
  const [line, setLine] = useState(() => newLine())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!isComplete(line)) {
      setError(t("purchases.errors.lineIncomplete", { line: purchase.lines.length + 1 }))
      return
    }
    if (lacksWarrantyDate(line, purchase.purchased_on)) {
      setError(t("purchases.errors.warrantyDate", { line: purchase.lines.length + 1 }))
      return
    }
    setBusy(true)
    setError("")
    try {
      onAdded(await purchasesApi.addLine(purchase.uuid, toNewLine(line, purchase.purchased_on, isCommercial(purchase))))
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }} disablePointerDismissal>
      <DialogContent className={`${dialogClass} sm:max-w-2xl`}>
        <form className="grid min-w-0 gap-4" onSubmit={handleSubmit}>
          <DialogHeader><DialogTitle>{t("purchases.line.add")}</DialogTitle></DialogHeader>
          {choices
            ? <LineEditor line={line} commercial={isCommercial(purchase)} currency={purchase.currency} purchasedOn={purchase.purchased_on} choices={choices} disabled={busy} onChange={(changes) => setLine((current) => ({ ...current, ...changes }))} />
            : loadError === null && <p className="text-muted-foreground">{t("purchases.loading")}</p>}
          {(error || loadError !== null) && <p role="alert" className={errorClass}>{error || purchasesErrorMessage(loadError, t, "purchases.errors.load")}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("purchases.cancel")}</Button>
            <Button type="submit" disabled={busy || !choices}>{busy ? t("purchases.saving") : t("purchases.line.add")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
