import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

import { purchasesApi, purchasesErrorMessage, type Purchase, type PurchaseLine } from "./api"
import { today } from "./money"
import { dialogClass, errorClass } from "./styles"

type Props = { line: PurchaseLine; currency: string; onReturned: (purchase: Purchase) => void; onClose: () => void }

/** Pieces go back to the shop: how many, when, and how much money came back. */
export default function ReturnDialog({ line, currency, onReturned, onClose }: Props) {
  const { t } = useTranslation()
  const [quantity, setQuantity] = useState(String(line.left))
  const [refund, setRefund] = useState("")
  const [day, setDay] = useState(today)
  const [note, setNote] = useState("")
  const [removeStock, setRemoveStock] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError("")
    try {
      onReturned(await purchasesApi.returnPieces(line.id, {
        quantity: Number(quantity), refund: refund || "0", returned_on: day || null, note: note.trim(), remove_stock: removeStock,
      }))
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }} disablePointerDismissal>
      <DialogContent className={`${dialogClass} sm:max-w-md`}>
        <form className="grid min-w-0 gap-4" onSubmit={handleSubmit} onChange={() => setError("")}>
          <DialogHeader>
            <DialogTitle className="break-words">{t("purchases.returns.title", { name: line.entry_name })}</DialogTitle>
            <DialogDescription>{t("purchases.returns.hint")}</DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-3">
            <label className="grid content-start gap-1.5 font-medium">
              {t("purchases.returns.quantity", { left: line.left })}
              <Input type="number" min={1} max={line.left} step={1} required value={quantity} disabled={busy} onChange={(event) => setQuantity(event.target.value)} />
            </label>
            <label className="grid content-start gap-1.5 font-medium">
              {t("purchases.returns.refund", { currency })}
              <Input type="number" min={0} max={99999999.99} step="0.01" value={refund} disabled={busy} onChange={(event) => setRefund(event.target.value)} />
            </label>
          </div>
          <p className="text-muted-foreground">{t("purchases.returns.refundHint")}</p>
          <label className="grid gap-1.5 font-medium">
            {t("purchases.returns.date")}
            <Input type="date" value={day} disabled={busy} onChange={(event) => setDay(event.target.value)} />
          </label>
          <label className="grid gap-1.5 font-medium">
            {t("purchases.fields.note")}
            <Input maxLength={500} value={note} disabled={busy} onChange={(event) => setNote(event.target.value)} />
          </label>
          {line.stock !== null && (
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-1" checked={removeStock} disabled={busy} onChange={(event) => setRemoveStock(event.target.checked)} />
              <span>
                {t("purchases.returns.removeStock")}
                <span className="block text-muted-foreground">{t("purchases.returns.removeStockHint", { stock: line.stock })}</span>
              </span>
            </label>
          )}
          {error && <p role="alert" className={errorClass}>{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("purchases.cancel")}</Button>
            <Button type="submit" disabled={busy}>{busy ? t("purchases.saving") : t("purchases.returns.confirm")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
