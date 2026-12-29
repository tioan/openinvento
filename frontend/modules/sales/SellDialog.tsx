import { useEffect, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { NoteText } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

import { salesApi, salesErrorMessage, type EntryKit, type Hold, type RecordedPieces, type SaleTarget, type Stock, type TextGroup } from "./api"
import CostToSell from "./CostToSell"
import { formatMoney } from "./prices"
import { isComplete, NO_CHOICE, type Choice } from "./sold-pieces"
import SoldPieces from "./SoldPieces"

type Props = {
  target: SaleTarget
  offer: Stock & { price: string | null }
  group?: TextGroup
  // Set to sell what is held there.
  hold?: Hold
  // The kits an article is in, which may not be complete afterwards.
  kits?: EntryKit[]
  currency: string
  // Shown where it isn't clear what it is about.
  name?: string
  // What the members wrote down about the offer.
  internalNote?: string
  onSold: () => void
  onClose: () => void
}

/** Records that pieces or kits were sold, at the asking price or another one. */
export default function SellDialog({ target, offer, group = "sales", hold, kits = [], currency, name, internalNote = "", onSold, onClose }: Props) {
  const { t, i18n } = useTranslation()
  const [quantity, setQuantity] = useState(String(hold?.quantity ?? 1))
  const [price, setPrice] = useState(offer.price ?? "")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  // The articles with recorded pieces; null until they are loaded.
  const [recorded, setRecorded] = useState<RecordedPieces[] | null>(null)
  const [loadError, setLoadError] = useState<unknown>(null)
  const [choices, setChoices] = useState<Record<string, Choice>>({})
  const priceLabel = group === "sales" ? "sales.pricePerPiece" : "sales.kits.pricePerKit"
  const total = Number(quantity) * Number(price)
  const questions = (recorded ?? []).map((article) => ({
    article, count: Number(quantity) * article.quantity, choice: choices[article.entry] ?? NO_CHOICE,
  })).filter(({ count }) => count > 0)
  const pieces = questions.flatMap(({ choice }) => choice.pieces)
  const isPossible = Number.isInteger(Number(quantity)) && Number(quantity) > 0
    && questions.every(({ choice, count }) => choice.pieces.length <= count)

  useEffect(() => {
    let active = true
    salesApi.recordedPieces(target).then((loaded) => {
      if (active) setRecorded(loaded)
    }).catch((err: unknown) => {
      if (active) setLoadError(err)
    })
    return () => { active = false }
  }, [target])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      await salesApi.sell(target, { quantity: Number(quantity), price, pieces })
      onSold()
    } catch (err) {
      setError(salesErrorMessage(err, t, "sales.errors.sell", group))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose() }}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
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
          <NoteText kind="internal" text={internalNote} />
          {!hold && offer.sellable_pieces < offer.unheld_pieces && <p>{t(`${group}.lentOut`, { count: offer.sellable_pieces })}</p>}
          {kits.length > 0 && <p className="break-words">{t("sales.kits.sellAloneHint", { names: kits.map((kit) => kit.name).join(", ") })}</p>}
          {questions.map(({ article, count, choice }) => (
            <SoldPieces
              key={article.entry} article={article} count={count} showName={group === "sales.kits"} choice={choice} disabled={saving}
              onChange={(next) => setChoices((previous) => ({ ...previous, [article.entry]: next }))}
            />
          ))}
          {isPossible && recorded !== null && <CostToSell target={target} quantity={Number(quantity)} pieces={pieces} />}
          {loadError !== null && <p role="alert" className="text-destructive">{salesErrorMessage(loadError, t, "sales.errors.pieces", group)}</p>}
          {error && <p role="alert" className="text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={saving} onClick={onClose}>{t("sales.cancel")}</Button>
            <Button type="submit" disabled={saving || recorded === null || !questions.every(({ choice, count }) => isComplete(choice, count))}>{saving ? t("sales.saving") : t("sales.sell")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
