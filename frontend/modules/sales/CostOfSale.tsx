import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

import type { Sale } from "./api"
import { costLabel, differenceLabel } from "./costs"

type Props = {
  sale: Sale
  busy: boolean
  // Left out where the role isn't enough.
  onCalculate?: () => void
}

/** What a sale had cost and the difference to its price. Nothing for members who may not see purchases. */
export default function CostOfSale({ sale, busy, onCalculate }: Props) {
  const { t, i18n } = useTranslation()
  if (sale.cost === undefined) return null
  return (
    <p className="flex flex-wrap items-center gap-x-3">
      <span>{costLabel(sale, t, i18n.language)}</span>
      {sale.difference !== null && <span>{differenceLabel(sale.difference, sale.cost_currency, t, i18n.language)}</span>}
      {sale.can_restore && onCalculate && (
        <Button type="button" variant="link" className="px-0" disabled={busy} aria-label={t("sales.cost.againTitle", { name: sale.entry_name })} onClick={onCalculate}>
          {t("sales.cost.again")}
        </Button>
      )}
    </p>
  )
}
