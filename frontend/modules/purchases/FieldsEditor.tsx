import { useId, useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { MarkdownEditor } from "@/components/ui/markdown-editor"

import type { CommercialFields, PurchaseFields } from "./api"
import CurrencySelect from "./CurrencySelect"
import { toCents } from "./money"
import TaxFields from "./TaxFields"

type Props = {
  fields: PurchaseFields
  disabled: boolean
  onChange: (changes: Partial<PurchaseFields>) => void
  // Null in a private inventory, which shows none of these fields.
  commercial: CommercialFields | null
  onCommercial: (changes: Partial<CommercialFields>) => void
}

/** Where and when. The shops of earlier purchases are suggested. */
export function ReceiptHeadFields({ fields, disabled, shops, onChange, commercial, onCommercial }: Props & { shops: string[] }) {
  const { t } = useTranslation()
  const shopList = useId()
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="grid content-start gap-1.5 font-medium">
        {t("purchases.fields.shop")}
        <Input required maxLength={200} list={shopList} autoComplete="off" value={fields.shop} disabled={disabled} onChange={(event) => onChange({ shop: event.target.value })} />
        <datalist id={shopList}>{shops.map((shop) => <option key={shop} value={shop} />)}</datalist>
      </label>
      <label className="grid content-start gap-1.5 font-medium">
        {t("purchases.fields.date")}
        <Input type="date" value={fields.purchased_on ?? ""} disabled={disabled} onChange={(event) => onChange({ purchased_on: event.target.value || null })} />
        <span className="font-normal text-muted-foreground">{t("purchases.fields.dateHint")}</span>
      </label>
      <label className="grid content-start gap-1.5 font-medium">
        {t("purchases.fields.orderNumber")}
        <Input maxLength={100} value={fields.order_number} disabled={disabled} onChange={(event) => onChange({ order_number: event.target.value })} />
      </label>
      <label className="grid content-start gap-1.5 font-medium">
        {t("purchases.fields.currency")}
        <CurrencySelect value={fields.currency} disabled={disabled} onChange={(currency) => onChange({ currency })} />
      </label>
      {commercial && (
        <>
          <label className="grid content-start gap-1.5 font-medium">
            {t("purchases.fields.invoiceNumber")}
            <Input maxLength={100} value={commercial.invoice_number} disabled={disabled} onChange={(event) => onCommercial({ invoice_number: event.target.value })} />
          </label>
          <label className="grid content-start gap-1.5 font-medium">
            {t("purchases.fields.invoiceDate")}
            <Input type="date" value={commercial.invoice_date ?? ""} disabled={disabled} onChange={(event) => onCommercial({ invoice_date: event.target.value || null })} />
          </label>
        </>
      )}
    </div>
  )
}

/** What is at the bottom of a receipt. The discount only shows once it is needed. */
export function ReceiptFootFields({ fields, disabled, onChange, commercial, onCommercial }: Props) {
  const { t } = useTranslation()
  const [showDiscount, setShowDiscount] = useState(Number(fields.discount) > 0)
  return (
    <div className="grid gap-3">
      <div className="grid grid-cols-2 items-start gap-3">
        <label className="grid gap-1.5 font-medium">
          {t("purchases.fields.postage", { currency: fields.currency })}
          <Input type="number" min={0} max={99999999.99} step="0.01" value={fields.postage} disabled={disabled} onChange={(event) => onChange({ postage: event.target.value })} />
        </label>
        {showDiscount ? (
          <label className="grid gap-1.5 font-medium">
            {t("purchases.fields.discount", { currency: fields.currency })}
            <Input type="number" min={0} max={99999999.99} step="0.01" value={fields.discount} disabled={disabled} onChange={(event) => onChange({ discount: event.target.value })} />
          </label>
        ) : (
          <Button type="button" variant="outline" className="mt-6.5 justify-self-start" disabled={disabled} onClick={() => setShowDiscount(true)}>{t("purchases.fields.addDiscount")}</Button>
        )}
      </div>
      <p className="text-muted-foreground">{t(showDiscount ? "purchases.fields.discountHint" : "purchases.fields.postageHint")}</p>
      {commercial && toCents(fields.postage) > 0 && (
        <TaxFields
          label={t("purchases.postage")} gross={toCents(fields.postage)} currency={fields.currency} disabled={disabled}
          value={{ net: commercial.postage_net ?? "", rate: commercial.postage_tax_rate ?? "" }}
          onChange={({ net, rate }) => onCommercial({ postage_net: net, postage_tax_rate: rate })} onGross={(postage) => onChange({ postage })}
        />
      )}
      {commercial && toCents(fields.discount) > 0 && (
        <>
          <TaxFields
            label={t("purchases.discount")} gross={toCents(fields.discount)} currency={fields.currency} disabled={disabled}
            value={{ net: commercial.discount_net ?? "", rate: commercial.discount_tax_rate ?? "" }}
            onChange={({ net, rate }) => onCommercial({ discount_net: net, discount_tax_rate: rate })} onGross={(discount) => onChange({ discount })}
          />
          <p className="text-muted-foreground">{t("purchases.tax.discountHint")}</p>
        </>
      )}
      <div className="grid gap-1.5 font-medium">
        <p>{t("purchases.fields.note")}</p>
        {/* Without the button for the preview: these fields are in a dialog too. The group turns the field off. */}
        <fieldset disabled={disabled} className="min-w-0 font-normal">
          <MarkdownEditor label={t("purchases.fields.note")} rows={3} maxLength={2000} value={fields.note} onChange={(note) => onChange({ note })} initiallyEditing showApplyButton={false} />
        </fieldset>
      </div>
    </div>
  )
}
