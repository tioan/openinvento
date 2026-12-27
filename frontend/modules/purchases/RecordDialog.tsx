import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { PlusIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { announceArticleQuantity } from "@/utils/article-quantity"

import { purchasesApi, purchasesErrorMessage, type CommercialFields, type Purchase, type PurchaseFields, type PurchaseKind } from "./api"
import { cleanCommercial, cleanFields, isComplete, lacksWarrantyDate, lineCents, newLine, notAddedYet, toNewLine, totalCents, type LineDraft } from "./drafts"
import { ReceiptFootFields, ReceiptHeadFields } from "./FieldsEditor"
import LineEditor from "./LineEditor"
import { formatMoney, today } from "./money"
import ReceiptInput from "./ReceiptInput"
import { hasReceipt, noReceipt, saveReceipts } from "./receipts"
import { dialogClass, errorClass } from "./styles"
import { noCommercialFields } from "./tax"
import { useFormChoices } from "./useFormChoices"

type Props = {
  inventory: string
  currency: string
  kind?: PurchaseKind
  // The article the form starts with, and the date from its own field.
  article?: { uuid: string; date: string | null }
  // With the purchase as soon as it is saved, even if a receipt is still missing.
  onClose: (purchase: Purchase | null) => void
}

/** Records a purchase: shop and date, the lines, then postage, discount and receipt, in the order of a receipt. */
export default function RecordDialog({ inventory, currency, kind, article, onClose }: Props) {
  const { t, i18n } = useTranslation()
  const { choices, error: loadError } = useFormChoices(inventory)
  const [fields, setFields] = useState<PurchaseFields>(() => ({
    shop: "", purchased_on: article ? article.date : today(inventory), order_number: "", currency, postage: "", discount: "", note: "",
  }))
  const [lines, setLines] = useState<LineDraft[]>(() => [newLine(article ? { kind: "document", entry: article.uuid } : {})])
  const [commercial, setCommercial] = useState(kind === "commercial" ? noCommercialFields : null)
  const [receipt, setReceipt] = useState(noReceipt)
  // The purchase is saved first. If a receipt fails then, only the receipt is sent again.
  const [saved, setSaved] = useState<Purchase | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  const total = totalCents(lines.map(lineCents), fields)
  const changeFields = (changes: Partial<PurchaseFields>) => setFields((current) => ({ ...current, ...changes }))
  const changeCommercial = (changes: Partial<CommercialFields>) => setCommercial((current) => current && { ...current, ...changes })
  const changeLine = (key: number, changes: Partial<LineDraft>) =>
    setLines((current) => current.map((line) => line.key === key ? { ...line, ...changes } : line))

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    // A form in a portal still belongs to the page's form for React.
    event.stopPropagation()
    const missing = lines.findIndex((line) => !isComplete(line))
    if (missing >= 0) {
      setError(t("purchases.errors.lineIncomplete", { line: missing + 1 }))
      return
    }
    const undated = lines.findIndex((line) => lacksWarrantyDate(line, fields.purchased_on))
    if (undated >= 0) {
      setError(t("purchases.errors.warrantyDate", { line: undated + 1 }))
      return
    }
    const notAdded = lines.map(({ typedPiece, pieces, quantity }) => notAddedYet(typedPiece, pieces, Number(quantity)))
    const withTyped = notAdded.findIndex((typed) => typed !== "")
    if (withTyped >= 0) {
      setError(t("purchases.errors.pieceNotAddedInLine", { line: withTyped + 1, typed: notAdded[withTyped] }))
      return
    }
    setBusy(true)
    setError("")
    let purchase = saved
    try {
      if (!purchase) {
        purchase = await purchasesApi.record(inventory, {
          ...cleanFields(fields), ...(commercial && cleanCommercial(commercial, fields)),
          lines: lines.map((line) => toNewLine(line, fields.purchased_on, commercial !== null)),
        })
        setSaved(purchase)
        for (const line of purchase.lines) {
          if (line.entry && line.stock !== null && (line.stock_added > 0 || line.pieces.length > 0)) announceArticleQuantity({ article: line.entry, quantity: line.stock })
        }
      }
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
      setBusy(false)
      return
    }
    const { left, error: receiptError } = await saveReceipts(purchase.uuid, receipt)
    if (receiptError === null) {
      onClose(purchase)
      return
    }
    setReceipt(left)
    setError(purchasesErrorMessage(receiptError, t, "purchases.errors.receipt"))
    setBusy(false)
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose(saved) }} disablePointerDismissal>
      <DialogContent className={`${dialogClass} sm:max-w-2xl`}>
        <form className="grid min-w-0 gap-5" onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>{t("purchases.record")}</DialogTitle>
            <DialogDescription>{t("purchases.recordHint")}</DialogDescription>
          </DialogHeader>

          {!choices ? (
            loadError !== null
              ? <p role="alert" className={errorClass}>{purchasesErrorMessage(loadError, t, "purchases.errors.load")}</p>
              : <p className="text-muted-foreground">{t("purchases.loading")}</p>
          ) : (
            <>
              {!saved && (
                <>
                  <ReceiptHeadFields fields={fields} shops={choices.shops} disabled={busy} onChange={changeFields} commercial={commercial} onCommercial={changeCommercial} />
                  {lines.map((line, index) => (
                    <LineEditor
                      key={line.key} line={line} number={index + 1} currency={fields.currency} purchasedOn={fields.purchased_on} choices={choices} disabled={busy} commercial={commercial !== null}
                      onChange={(changes) => changeLine(line.key, changes)}
                      onRemove={lines.length > 1 ? () => setLines((current) => current.filter(({ key }) => key !== line.key)) : undefined}
                    />
                  ))}
                  <Button type="button" variant="outline" className="justify-self-start" disabled={busy || lines.length >= 200} onClick={() => setLines((current) => [...current, newLine()])}>
                    <PlusIcon />{t("purchases.line.add")}
                  </Button>
                  <ReceiptFootFields fields={fields} disabled={busy} onChange={changeFields} commercial={commercial} onCommercial={changeCommercial} />
                  <p>
                    <span className="block font-semibold">
                      {total === null ? t("purchases.totalOpen") : t("purchases.total", { total: formatMoney(total / 100, fields.currency, i18n.language) })}
                    </span>
                    <span className="text-muted-foreground">{t("purchases.totalHint")}</span>
                  </p>
                </>
              )}
              {saved && <p role="status">{t("purchases.receipts.savedWithout")}</p>}
              <ReceiptInput value={receipt} disabled={busy} onChange={setReceipt} />
            </>
          )}

          {error && <p role="alert" className={errorClass}>{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={() => onClose(saved)}>{t(saved ? "purchases.receipts.without" : "purchases.cancel")}</Button>
            <Button type="submit" disabled={busy || !choices || (saved !== null && !hasReceipt(receipt))}>
              {busy ? t("purchases.saving") : t(saved ? "purchases.receipts.tryAgain" : "purchases.save")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
