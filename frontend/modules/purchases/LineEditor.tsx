import { useTranslation } from "react-i18next"
import { Trash2Icon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import type { LineKind } from "./api"
import { lineCents, type LineDraft } from "./drafts"
import EntryPicker from "./EntryPicker"
import { formatMoney } from "./money"
import PiecesEditor from "./PiecesEditor"
import { selectClass } from "./styles"
import { useArticleDetails } from "./useArticleDetails"
import type { FormChoices } from "./useFormChoices"
import TaxFields from "./TaxFields"
import WarrantyInput from "./WarrantyInput"

type Props = {
  line: LineDraft
  // Shown as "Line 2"; left out where there is only one.
  number?: number
  currency: string
  // The warranty in months counts from this day.
  purchasedOn: string | null
  choices: FormChoices
  disabled: boolean
  onChange: (changes: Partial<LineDraft>) => void
  onRemove?: () => void
  // Asks for net amount and tax rate as well.
  commercial: boolean
}

const KINDS: LineKind[] = ["new", "stock", "document"]

/** One article of a purchase: which one, how many, for how much, and what happens to the stock. */
export default function LineEditor({ line, number, currency, purchasedOn, choices, disabled, onChange, onRemove, commercial }: Props) {
  const { t, i18n } = useTranslation()
  const quantity = Number(line.quantity)
  const cents = lineCents(line)
  const existing = line.kind !== "new" && line.entry !== ""
  const { details, failed } = useArticleDetails(existing ? line.entry : "", ({ article_warranty_months: months }) => {
    if (months && line.warranty.value === "") onChange({ warranty: { unit: "months", value: String(months) }, warrantyFilled: true })
  })
  // Recorded pieces belong to an article and to a kind of line. Typed numbers stay.
  const newPieces = line.pieces.filter(({ piece }) => piece === null)
  const noWarranty = line.warrantyFilled ? { warranty: { ...line.warranty, value: "" }, warrantyFilled: false } : {}
  const title = number === undefined ? t("purchases.line.title") : t("purchases.line.number", { number })

  return (
    <fieldset className="grid min-w-0 gap-3 rounded-xl border p-3" disabled={disabled}>
      <legend className="px-1 font-medium">{title}</legend>
      <label className="grid gap-1.5 font-medium">
        {t("purchases.line.kind")}
        <select className={selectClass} value={line.kind} onChange={(event) => onChange({ kind: event.target.value as LineKind, pieces: newPieces, ...(event.target.value === "new" ? noWarranty : {}) })}>
          {KINDS.map((kind) => <option key={kind} value={kind}>{t(`purchases.line.kinds.${kind}`)}</option>)}
        </select>
        <span className="font-normal text-muted-foreground">{t(`purchases.line.kindHints.${line.kind}`)}</span>
      </label>

      {line.kind === "new" ? (
        <>
          <label className="grid gap-1.5 font-medium">
            {t("purchases.line.name")}
            <Input required maxLength={255} value={line.name} onChange={(event) => onChange({ name: event.target.value })} />
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <EntryPicker
              label={t("purchases.line.place")} options={choices.places} value={line.parent} disabled={disabled}
              placeholder={t("purchases.line.noPlace")} empty={t("purchases.line.nothingFound")} onChange={(parent) => onChange({ parent })}
            />
            <label className="grid content-start gap-1.5 font-medium">
              {t("purchases.line.category")}
              <select className={selectClass} value={line.category} onChange={(event) => onChange({ category: event.target.value })}>
                <option value="">{t("purchases.line.noCategory")}</option>
                {choices.categories.map(({ uuid, label }) => <option key={uuid} value={uuid}>{label}</option>)}
              </select>
            </label>
          </div>
        </>
      ) : (
        <EntryPicker
          label={t("purchases.line.article")} options={choices.articles} value={line.entry} disabled={disabled}
          placeholder={t("purchases.line.chooseArticle")} empty={t("purchases.line.nothingFound")} onChange={(entry) => onChange({ entry, pieces: newPieces, ...noWarranty })}
        />
      )}

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <label className="grid content-start gap-1.5 font-medium">
          {t("purchases.line.quantity")}
          <Input type="number" min={1} max={1000000} step={1} required value={line.quantity} onChange={(event) => onChange({ quantity: event.target.value })} />
        </label>
        <label className="grid content-start gap-1.5 font-medium">
          {t("purchases.line.price", { currency })}
          <Input
            type="number" min={0} max={99999999.99} step="0.01" required={!line.priceUnknown} disabled={disabled || line.priceUnknown}
            value={line.priceUnknown ? "" : line.price} onChange={(event) => onChange({ price: event.target.value })}
          />
        </label>
        <label className="col-span-2 grid content-start gap-1.5 font-medium sm:col-span-1">
          {t("purchases.line.priceFor")}
          <select className={selectClass} value={line.priceFor} disabled={disabled || line.priceUnknown} onChange={(event) => onChange({ priceFor: event.target.value as LineDraft["priceFor"] })}>
            <option value="line">{t("purchases.line.forAll")}</option>
            <option value="piece">{t("purchases.line.forOne")}</option>
          </select>
        </label>
      </div>
      {cents !== null && quantity > 1 && (
        <p className="text-muted-foreground">
          {line.priceFor === "line"
            ? t("purchases.line.makesEach", { price: formatMoney(cents / 100 / quantity, currency, i18n.language) })
            : t("purchases.line.makesAll", { price: formatMoney(cents / 100, currency, i18n.language) })}
        </p>
      )}
      {commercial && (
        <TaxFields
          gross={cents} value={line.tax} currency={currency} disabled={disabled}
          onChange={(tax) => onChange({ tax })} onGross={(price) => onChange({ price, priceFor: "line", priceUnknown: false })}
        />
      )}
      <WarrantyInput
        label={t("purchases.warranty.label")} value={line.warranty} purchasedOn={purchasedOn}
        onChange={(warranty) => onChange({ warranty, warrantyFilled: false })}
      />
      {(line.kind === "new" || line.entry !== "") && (
        <details>
          <summary className="cursor-pointer font-medium">{t("purchases.pieces.optional")}</summary>
          <div className="mt-3">
            {!existing || details ? (
              <PiecesEditor
                kind={line.kind} pieces={line.pieces} max={quantity || 0} recorded={existing ? details?.pieces ?? [] : []}
                fieldNumber={existing ? details?.field_serial_number ?? null : null} typed={line.typedPiece}
                onChange={(pieces) => onChange({ pieces })} onType={(typedPiece) => onChange({ typedPiece })}
              />
            ) : <p className="text-muted-foreground">{t(failed ? "purchases.pieces.loadError" : "purchases.pieces.loading")}</p>}
          </div>
        </details>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={line.priceUnknown} onChange={(event) => onChange({ priceUnknown: event.target.checked })} />
          {t("purchases.line.priceUnknown")}
        </label>
        {onRemove && (
          <Button type="button" variant="ghost" size="sm" aria-label={t("purchases.line.removeNumber", { number })} onClick={onRemove}>
            <Trash2Icon />{t("purchases.line.remove")}
          </Button>
        )}
      </div>
    </fieldset>
  )
}
