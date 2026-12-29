import { useTranslation } from "react-i18next"

import { Input } from "@/components/ui/input"

import type { TextGroup } from "./api"
import CurrencySelect from "./CurrencySelect"
import type { PriceDraft } from "./prices"
import { selectClass } from "./styles"

type Props = {
  draft: PriceDraft
  // Of the inventory. Without one, the first price asks for it.
  currency: string
  group?: TextGroup
  disabled: boolean
  onChange: (changes: Partial<PriceDraft>) => void
}

/** What an article or kit costs: a price, whatever buyers offer, or nothing. */
export default function PriceFields({ draft, currency, group = "sales", disabled, onChange }: Props) {
  const { t } = useTranslation()
  const label = group === "sales" ? "sales.pricePerPiece" : "sales.kits.pricePerKit"
  return (
    <>
      <div className="grid items-start gap-4 sm:grid-cols-2">
        <label className="grid gap-1.5 font-medium">
          {t("sales.price")}
          <select className={selectClass} value={draft.kind} disabled={disabled} onChange={(event) => onChange({ kind: event.target.value as PriceDraft["kind"] })}>
            <option value="price">{t("sales.kindPrice")}</option>
            <option value="offer">{t("sales.makeOffer")}</option>
            <option value="free">{t("sales.giveAway")}</option>
          </select>
        </label>
        {draft.kind === "price" && (
          <label className="grid gap-1.5 font-medium">
            {currency ? t(`${label}In`, { currency }) : t(label)}
            <Input type="number" min={0.01} max={99999999.99} step="0.01" required value={draft.price} disabled={disabled} onChange={(event) => onChange({ price: event.target.value })} />
          </label>
        )}
        {draft.kind === "price" && !currency && (
          <label className="grid gap-1.5 font-medium">
            {t("sales.currency")}
            <CurrencySelect value={draft.currency} disabled={disabled} required onChange={(chosen) => onChange({ currency: chosen })} />
            <span className="font-normal text-muted-foreground">{t("sales.currencyHint")}</span>
          </label>
        )}
      </div>
      {draft.kind === "price" && (
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={draft.negotiable} disabled={disabled} onChange={(event) => onChange({ negotiable: event.target.checked })} />
          {t("sales.negotiable")}
        </label>
      )}
    </>
  )
}
