import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

import { salesErrorMessage, type EntryKit, type Hold, type NewSale, type Stock, type TextGroup } from "./api"
import { formatMoney } from "./prices"

type Props = {
  offer: Stock & { price: string | null }
  group?: TextGroup
  // Set to sell what is held there.
  hold?: Hold
  // The kits an article is in, which may not be complete afterwards.
  kits?: EntryKit[]
  currency: string
  // Shown where it isn't clear what it is about.
  name?: string
  sell: (sale: NewSale) => Promise<unknown>
  onSold: () => void
  onClose: () => void
}

/** Records that pieces or kits were sold, at the asking price or another one. */
export default function SellDialog({ offer, group = "sales", hold, kits = [], currency, name, sell, onSold, onClose }: Props) {
  const { t, i18n } = useTranslation()
  const [quantity, setQuantity] = useState(String(hold?.quantity ?? 1))
  const [price, setPrice] = useState(offer.price ?? "")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const priceLabel = group === "sales" ? "sales.pricePerPiece" : "sales.kits.pricePerKit"
  const total = Number(quantity) * Number(price)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      await sell({ quantity: Number(quantity), price })
      onSold()
    } catch (err) {
      setError(salesErrorMessage(err, t, "sales.errors.sell", group))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose() }}>
      <DialogContent>
        <form className="grid gap-4" onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>{name ? t("sales.sellTitle", { name }) : t("sales.sell")}</DialogTitle>
            <DialogDescription>{t(`${group}.sellHint`)}</DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-3">
            <label className="grid content-start gap-1.5">
              {t(group === "sales" ? "sales.pieces" : "sales.kits.sold")}
              <Input type="number" min={1} max={hold ? hold.quantity : offer.sellable_pieces} step={1} required value={quantity} disabled={saving} onChange={(event) => setQuantity(event.target.value)} />
            </label>
            <label className="grid content-start gap-1.5">
              {currency ? t(`${priceLabel}In`, { currency }) : t(priceLabel)}
              <Input type="number" min={0} max={99999999.99} step="0.01" required value={price} disabled={saving} onChange={(event) => setPrice(event.target.value)} />
            </label>
          </div>
          <p className="text-muted-foreground">
            {hold ? t(`${group}.held`, { count: hold.quantity }) : t(group === "sales" ? "sales.ofForSale" : "sales.kits.countForSale", { count: offer.unheld_pieces })}
            {Number(quantity) > 1 && total > 0 && <> · {t("sales.total", { total: formatMoney(total, currency, i18n.language) })}</>}
          </p>
          {hold?.note && <p className="break-words">{hold.note}</p>}
          {!hold && offer.sellable_pieces < offer.unheld_pieces && <p>{t(`${group}.lentOut`, { count: offer.sellable_pieces })}</p>}
          {kits.length > 0 && <p className="break-words">{t("sales.kits.sellAloneHint", { names: kits.map((kit) => kit.name).join(", ") })}</p>}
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
