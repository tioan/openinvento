import { useState, type FormEvent, type ReactNode } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import type { PieceName, PurchaseLine } from "./api"
import { suggestedPieces } from "./drafts"
import GoingPieces from "./GoingPieces"
import { dialogClass, errorClass } from "./styles"

type Props = {
  title: string
  description: string
  confirm: string
  // What goes away. They decide how many pieces could leave the stock.
  lines: PurchaseLine[]
  // The recorded pieces of their articles.
  piecesInStock: Record<string, PieceName[]>
  busy: boolean
  error: string
  // Another question, for example the reason. The button that closes the dialog then says dismiss.
  children?: ReactNode
  dismiss?: string
  // With the recorded pieces that leave the stock.
  onConfirm: (removeStock: boolean, pieces: string[]) => void
  onClose: () => void
}

/** How many pieces the server would take out of each article: those the lines had added and that weren't returned, as far as they are still there. */
function removablePieces(lines: PurchaseLine[]) {
  const left = new Map<string, number>()
  const leaving = new Map<string, number>()
  for (const { entry, stock, free, stock_added, returns } of lines) {
    if (!entry || stock === null) continue
    const available = left.get(entry) ?? Math.max(free ?? stock, 0)
    const returned = returns.reduce((sum, { stock_removed }) => sum + stock_removed, 0)
    const taken = Math.min(available, Math.max(stock_added - returned, 0))
    left.set(entry, available - taken)
    leaving.set(entry, (leaving.get(entry) ?? 0) + taken)
  }
  return leaving
}

/** Asks whether only the record goes or also the pieces it had put into the stock. */
export default function RemoveDialog({ title, description, confirm, lines, piecesInStock, busy, error, children, dismiss, onConfirm, onClose }: Props) {
  const { t } = useTranslation()
  const leaving = removablePieces(lines)
  const pieces = [...leaving.values()].reduce((sum, count) => sum + count, 0)
  const [removeStock, setRemoveStock] = useState(false)
  // By the article, as soon as the member changes what is suggested.
  const [chosen, setChosen] = useState<Record<string, string[]>>({})
  const gone = lines.flatMap((line) => line.pieces).filter((piece) => piece.gone && piece.returned === null).length
  const questions = [...leaving].filter(([entry, count]) => count > 0 && piecesInStock[entry]?.length).map(([entry, count]) => {
    const own = lines.filter((line) => line.entry === entry)
    const bought = new Set(own.flatMap((line) => line.pieces.flatMap(({ piece }) => piece ?? [])))
    return {
      entry, count, bought, name: own[0].entry_name, pieces: piecesInStock[entry],
      selected: chosen[entry] ?? suggestedPieces(piecesInStock[entry], bought, count),
    }
  })
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onConfirm(removeStock, removeStock ? questions.flatMap(({ selected }) => selected) : [])
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className={`${dialogClass} sm:max-w-md`}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <form className="grid min-w-0 gap-4" onSubmit={handleSubmit}>
          {children}
          {pieces > 0 && (
            <fieldset className="grid gap-2" disabled={busy}>
              <legend className="mb-1.5 font-medium">{t("purchases.remove.stock")}</legend>
              <label className="flex items-start gap-2">
                <input type="radio" name="remove-stock" className="mt-1" checked={!removeStock} onChange={() => setRemoveStock(false)} />
                {t(children ? "purchases.cancelled.stockStays" : "purchases.remove.onlyRecord")}
              </label>
              <label className="flex items-start gap-2">
                <input type="radio" name="remove-stock" className="mt-1" checked={removeStock} onChange={() => setRemoveStock(true)} />
                {t("purchases.remove.withPieces", { count: pieces })}
              </label>
              {removeStock && questions.map(({ entry, name, ...question }) => (
                <GoingPieces
                  key={entry} {...question} title={t("purchases.pieces.whichOf", { name })}
                  onChange={(selected) => setChosen((current) => ({ ...current, [entry]: selected }))}
                />
              ))}
            </fieldset>
          )}
          {gone > 0 && <p>{t("purchases.remove.gone", { count: gone })}</p>}
          {error && <p role="alert" className={errorClass}>{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{dismiss ?? t("purchases.cancel")}</Button>
            <Button type="submit" variant="destructive" disabled={busy}>{confirm}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
