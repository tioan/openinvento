import { useTranslation } from "react-i18next"
import { Trash2Icon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import type { LineKind } from "./api"
import { lineCents, type LineDraft } from "./drafts"
import EntryPicker from "./EntryPicker"
import { formatMoney } from "./money"
import { selectClass } from "./styles"
import type { FormChoices } from "./useFormChoices"

type Props = {
  line: LineDraft
  // Shown as "Line 2"; left out where there is only one.
  number?: number
  currency: string
  choices: FormChoices
  disabled: boolean
  onChange: (changes: Partial<LineDraft>) => void
  onRemove?: () => void
}

const KINDS: LineKind[] = ["new", "stock", "document"]

/** One article of a purchase: which one, how many, for how much, and what happens to the stock. */
export default function LineEditor({ line, number, currency, choices, disabled, onChange, onRemove }: Props) {
  const { t, i18n } = useTranslation()
  const quantity = Number(line.quantity)
  const cents = lineCents(line)
  const title = number === undefined ? t("purchases.line.title") : t("purchases.line.number", { number })

  return (
    <fieldset className="grid min-w-0 gap-3 rounded-xl border p-3" disabled={disabled}>
      <legend className="px-1 font-medium">{title}</legend>
      <label className="grid gap-1.5 font-medium">
        {t("purchases.line.kind")}
        <select className={selectClass} value={line.kind} onChange={(event) => onChange({ kind: event.target.value as LineKind })}>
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
          placeholder={t("purchases.line.chooseArticle")} empty={t("purchases.line.nothingFound")} onChange={(entry) => onChange({ entry })}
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
