import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import { purchasesApi, purchasesErrorMessage, type Purchase, type PurchaseFields } from "./api"
import { cleanFields, totalCents } from "./drafts"
import { ReceiptFootFields, ReceiptHeadFields } from "./FieldsEditor"
import { formatMoney, toCents } from "./money"
import { errorClass } from "./styles"
import { warrantyEnd, type WarrantyDraft } from "./warranty"
import WarrantyInput from "./WarrantyInput"

type Props = { purchase: Purchase; shops: string[]; onSaved: (purchase: Purchase) => void; onCancel: () => void }

/** Corrects what is on the receipt. Article and quantity of a line stay; the page says how to change those. */
export default function EditForm({ purchase, shops, onSaved, onCancel }: Props) {
  const { t, i18n } = useTranslation()
  const [fields, setFields] = useState<PurchaseFields>(() => ({
    shop: purchase.shop, purchased_on: purchase.purchased_on, order_number: purchase.order_number, currency: purchase.currency,
    postage: purchase.postage, discount: purchase.discount, note: purchase.note,
  }))
  // By the id of the line. Empty means unknown.
  const [amounts, setAmounts] = useState(() => new Map(purchase.lines.map((line) => [line.id, line.amount ?? ""])))
  const [warranties, setWarranties] = useState(() => new Map<number, WarrantyDraft>(
    purchase.lines.map((line) => [line.id, line.warranty_until ? { unit: "date", value: line.warranty_until } : { unit: "months", value: "" }]),
  ))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const change = (changes: Partial<PurchaseFields>) => setFields((current) => ({ ...current, ...changes }))
  const total = totalCents([...amounts.values()].map((amount) => amount === "" ? null : toCents(amount)), fields)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const undated = purchase.lines.findIndex(({ id }) => {
      const warranty = warranties.get(id)
      return warranty?.value && warrantyEnd(warranty, fields.purchased_on) === null
    })
    if (undated >= 0) {
      setError(t("purchases.errors.warrantyDate", { line: undated + 1 }))
      return
    }
    setBusy(true)
    setError("")
    try {
      onSaved(await purchasesApi.change(purchase.uuid, {
        ...cleanFields(fields),
        lines: [...amounts].map(([id, amount]) => {
          const warranty = warranties.get(id)
          return { id, amount: amount === "" ? null : amount, warranty_until: warranty ? warrantyEnd(warranty, fields.purchased_on) : null }
        }),
      }))
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
      setBusy(false)
    }
  }

  return (
    <form className="grid gap-5 rounded-xl border bg-card p-4" onSubmit={handleSubmit}>
      <ReceiptHeadFields fields={fields} shops={shops} disabled={busy} onChange={change} />
      <fieldset className="grid gap-3" disabled={busy}>
        <legend className="mb-1.5 font-medium">{t("purchases.prices")}</legend>
        {purchase.lines.map((line) => (
          <label key={line.id} className="grid gap-1.5 sm:grid-cols-[1fr_10rem] sm:items-center">
            <span className="min-w-0 break-words">{t("purchases.line.priceOf", { count: line.quantity, name: line.entry_name, currency: fields.currency })}</span>
            <Input type="number" min={0} max={99999999.99} step="0.01" value={amounts.get(line.id) ?? ""} onChange={(event) => setAmounts((current) => new Map(current).set(line.id, event.target.value))} />
          </label>
        ))}
        <p className="text-muted-foreground">{t("purchases.pricesHint")}</p>
      </fieldset>
      <details>
        <summary className="cursor-pointer font-medium">{t("purchases.warranty.title")}</summary>
        <div className="mt-3 grid gap-3">
          {purchase.lines.map((line) => (
            <WarrantyInput
              key={line.id} label={line.entry_name} value={warranties.get(line.id) ?? { unit: "months", value: "" }} purchasedOn={fields.purchased_on} disabled={busy}
              onChange={(warranty) => setWarranties((current) => new Map(current).set(line.id, warranty))}
            />
          ))}
        </div>
      </details>
      <ReceiptFootFields fields={fields} disabled={busy} onChange={change} />
      <p className="font-semibold">{total === null ? t("purchases.totalUnknown") : t("purchases.total", { total: formatMoney(total / 100, fields.currency, i18n.language) })}</p>
      {error && <p role="alert" className={errorClass}>{error}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={busy}>{busy ? t("purchases.saving") : t("purchases.save")}</Button>
        <Button type="button" variant="outline" disabled={busy} onClick={onCancel}>{t("purchases.cancel")}</Button>
      </div>
    </form>
  )
}
