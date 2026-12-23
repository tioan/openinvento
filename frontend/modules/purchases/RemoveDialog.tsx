import { useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import type { PurchaseLine } from "./api"
import { errorClass } from "./styles"

type Props = {
  title: string
  description: string
  confirm: string
  // What goes away. They decide how many pieces could leave the stock.
  lines: PurchaseLine[]
  busy: boolean
  error: string
  onConfirm: (removeStock: boolean) => void
  onClose: () => void
}

/** How many pieces the server would take out: those the lines had added and that weren't returned, as far as they are still there. */
function removablePieces(lines: PurchaseLine[]) {
  const left = new Map<string, number>()
  let pieces = 0
  for (const { entry, stock, free, stock_added, returns } of lines) {
    if (!entry || stock === null) continue
    const available = left.get(entry) ?? Math.max(free ?? stock, 0)
    const returned = returns.reduce((sum, { stock_removed }) => sum + stock_removed, 0)
    const taken = Math.min(available, Math.max(stock_added - returned, 0))
    left.set(entry, available - taken)
    pieces += taken
  }
  return pieces
}

/** Asks whether only the record goes or also the pieces it had put into the stock. */
export default function RemoveDialog({ title, description, confirm, lines, busy, error, onConfirm, onClose }: Props) {
  const { t } = useTranslation()
  const pieces = removablePieces(lines)
  const [removeStock, setRemoveStock] = useState(false)
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {pieces > 0 && (
          <fieldset className="grid gap-2" disabled={busy}>
            <legend className="mb-1.5 font-medium">{t("purchases.remove.stock")}</legend>
            <label className="flex items-start gap-2">
              <input type="radio" name="remove-stock" className="mt-1" checked={!removeStock} onChange={() => setRemoveStock(false)} />
              {t("purchases.remove.onlyRecord")}
            </label>
            <label className="flex items-start gap-2">
              <input type="radio" name="remove-stock" className="mt-1" checked={removeStock} onChange={() => setRemoveStock(true)} />
              {t("purchases.remove.withPieces", { count: pieces })}
            </label>
          </fieldset>
        )}
        {error && <p role="alert" className={errorClass}>{error}</p>}
        <DialogFooter>
          <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("purchases.cancel")}</Button>
          <Button type="button" variant="destructive" disabled={busy} onClick={() => onConfirm(removeStock)}>{confirm}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
