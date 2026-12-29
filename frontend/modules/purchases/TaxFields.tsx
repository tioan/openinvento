import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import { formatMoney } from "./money"
import { taxHint, type TaxDraft } from "./tax"

type Props = {
  // What the amounts are for, for example "Postage". Left out where they are part of a line.
  label?: string
  // What was paid with the tax, in cents, or null while it isn't known.
  gross: number | null
  value: TaxDraft
  currency: string
  disabled: boolean
  onChange: (value: TaxDraft) => void
  onGross: (amount: string) => void
}

/** Net amount and tax rate next to an amount that was paid. Suggests a missing one and says if they don't match. */
export default function TaxFields({ label, gross, value, currency, disabled, onChange, onGross }: Props) {
  const { t, i18n } = useTranslation()
  const hint = taxHint(gross, value)

  function accept() {
    if (hint?.kind === "gross") onGross(hint.value)
    if (hint?.kind === "net") onChange({ ...value, net: hint.value })
    if (hint?.kind === "rate") onChange({ ...value, rate: hint.value })
  }

  const shown = !hint ? "" : hint.kind === "rate" ? `${Number(hint.value).toLocaleString(i18n.language)} %` : formatMoney(hint.value, currency, i18n.language)
  return (
    <div className="grid gap-1.5">
      <div className="grid grid-cols-2 gap-3">
        <label className="grid min-w-0 content-end gap-1.5 font-medium">
          {t(label ? "purchases.tax.netFor" : "purchases.tax.net", { label, currency })}
          <Input type="number" min={0} max={99999999.99} step="0.01" value={value.net} disabled={disabled} onChange={(event) => onChange({ ...value, net: event.target.value })} />
        </label>
        <label className="grid min-w-0 content-end gap-1.5 font-medium">
          {t(label ? "purchases.tax.rateFor" : "purchases.tax.rate", { label })}
          <Input type="number" min={0} max={100} step="0.01" value={value.rate} disabled={disabled} onChange={(event) => onChange({ ...value, rate: event.target.value })} />
        </label>
      </div>
      {hint && (hint.kind === "mismatch"
        ? <p role="status">{t("purchases.tax.mismatch", { value: shown })}</p>
        : (
          <p className="flex flex-wrap items-center gap-x-2 text-muted-foreground">
            {t(`purchases.tax.suggest.${hint.kind}`)}
            <Button type="button" variant="link" className="h-auto p-0" disabled={disabled} onClick={accept}>{t("purchases.tax.use", { value: shown })}</Button>
          </p>
        ))}
    </div>
  )
}
