import { useTranslation } from "react-i18next"

import { formatMoney } from "./money"

type Props = { net?: string | null; rate?: string | null; currency: string }

/** Net amount and tax rate as they are on the invoice. Nothing if neither is stated. */
export function TaxSummary({ net, rate, currency }: Props) {
  const { t, i18n } = useTranslation()
  const parts = [
    net != null && t("purchases.tax.netOf", { net: formatMoney(net, currency, i18n.language) }),
    rate != null && t("purchases.tax.rateOf", { rate: Number(rate).toLocaleString(i18n.language) }),
  ].filter(Boolean)
  return parts.length > 0 && <p className="text-muted-foreground">{parts.join(", ")}</p>
}
