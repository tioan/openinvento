import { useMemo } from "react"
import { useTranslation } from "react-i18next"

import { currencyChoices } from "./prices"
import { selectClass } from "./styles"

type Props = { id?: string; value: string; disabled?: boolean; required?: boolean; onChange: (currency: string) => void }

export default function CurrencySelect({ id, value, disabled, required, onChange }: Props) {
  const { t, i18n } = useTranslation()
  const choices = useMemo(() => currencyChoices(i18n.language), [i18n.language])
  return (
    <select id={id} className={selectClass} value={value} disabled={disabled} required={required} onChange={(event) => onChange(event.target.value)}>
      <option value="" disabled>{t("sales.chooseCurrency")}</option>
      {/* Set through the API, unknown to this browser. */}
      {value && !choices.some(({ code }) => code === value) && <option value={value}>{value}</option>}
      {choices.map(({ code, label }) => <option key={code} value={code}>{label}</option>)}
    </select>
  )
}
