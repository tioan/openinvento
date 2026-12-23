import { useId } from "react"
import { useTranslation } from "react-i18next"

import { Input } from "@/components/ui/input"

import { selectClass } from "./styles"
import { warrantyEnd, warrantyText, type WarrantyDraft } from "./warranty"

type Props = {
  label: string
  value: WarrantyDraft
  // Months count from this day.
  purchasedOn: string | null
  disabled?: boolean
  onChange: (value: WarrantyDraft) => void
}

/** The warranty in months or with its last day. The last day is what is saved. */
export default function WarrantyInput({ label, value, purchasedOn, disabled, onChange }: Props) {
  const { t, i18n } = useTranslation()
  const input = useId()
  const until = warrantyEnd(value, purchasedOn)
  return (
    <div className="grid content-start gap-1.5">
      <label htmlFor={input} className="min-w-0 font-medium break-words">{label}</label>
      <div className="grid grid-cols-2 gap-3">
        <select
          className={selectClass} aria-label={t("purchases.warranty.unit", { label })} value={value.unit} disabled={disabled}
          onChange={(event) => onChange({ unit: event.target.value as WarrantyDraft["unit"], value: event.target.value === "date" ? until ?? "" : "" })}
        >
          <option value="months">{t("purchases.warranty.months")}</option>
          <option value="date">{t("purchases.warranty.date")}</option>
        </select>
        {value.unit === "months"
          ? <Input key="months" id={input} type="number" min={1} max={1200} step={1} value={value.value} disabled={disabled} onChange={(event) => onChange({ ...value, value: event.target.value })} />
          : <Input key="date" id={input} type="date" value={value.value} disabled={disabled} onChange={(event) => onChange({ ...value, value: event.target.value })} />}
      </div>
      {value.unit === "months" && value.value !== "" && (
        <p className="text-muted-foreground">
          {until ? warrantyText(t, until, i18n.language) : purchasedOn === null && t("purchases.warranty.needsDate")}
        </p>
      )}
    </div>
  )
}
