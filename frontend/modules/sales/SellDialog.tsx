import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

import { salesApi, salesErrorMessage, type Offer, type Sale } from "./api"
import { formatMoney } from "./prices"

type Props = {
  entryUuid: string
  offer: Pick<Offer, "price" | "pieces_for_sale" | "sellable_pieces">
  currency: string
  // Shown where it isn't clear which article it is.
  name?: string
  onSold: (sale: Sale) => void
  onClose: () => void
}

/** Records that pieces were sold, at the asking price or another one. */
export default function SellDialog({ entryUuid, offer, currency, name, onSold, onClose }: Props) {
  const { t, i18n } = useTranslation()
  const [quantity, setQuantity] = useState("1")
  const [price, setPrice] = useState(offer.price ?? "")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const total = Number(quantity) * Number(price)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      onSold(await salesApi.sell(entryUuid, { quantity: Number(quantity), price }))
    } catch (err) {
      setError(salesErrorMessage(err, t, "sales.errors.sell"))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose() }}>
      <DialogContent>
        <form className="grid gap-4" onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>{name ? t("sales.sellTitle", { name }) : t("sales.sell")}</DialogTitle>
            <DialogDescription>{t("sales.sellHint")}</DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-3">
            <label className="grid content-start gap-1.5">
              {t("sales.pieces")}
              <Input type="number" min={1} max={offer.sellable_pieces} step={1} required value={quantity} disabled={saving} onChange={(event) => setQuantity(event.target.value)} />
            </label>
            <label className="grid content-start gap-1.5">
              {currency ? t("sales.pricePerPieceIn", { currency }) : t("sales.pricePerPiece")}
              <Input type="number" min={0} max={99999999.99} step="0.01" required value={price} disabled={saving} onChange={(event) => setPrice(event.target.value)} />
            </label>
          </div>
          <p className="text-muted-foreground">
            {t("sales.ofForSale", { count: offer.pieces_for_sale })}
            {Number(quantity) > 1 && total > 0 && <> · {t("sales.total", { total: formatMoney(total, currency, i18n.language) })}</>}
          </p>
          {offer.sellable_pieces < offer.pieces_for_sale && <p>{t("sales.lentOut", { count: offer.sellable_pieces })}</p>}
          {error && <p role="alert" className="text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={saving} onClick={onClose}>{t("sales.cancel")}</Button>
            <Button type="submit" disabled={saving}>{saving ? t("sales.saving") : t("sales.sell")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
