import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import type { SlotProps } from "@/slots/slot-manager"

import { purchasesApi, type InventoryValue } from "./api"
import ValueSums from "./ValueSums"

/** On the dashboard: what the inventory is worth. Nothing for members without access or before purchases are set up. */
export default function DashboardValue({ inventoryUuid }: SlotProps["dashboard"]) {
  const { t } = useTranslation()
  const [value, setValue] = useState<InventoryValue | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    purchasesApi.access(inventoryUuid)
      .then(({ can_see }) => can_see ? purchasesApi.value(inventoryUuid) : null)
      .then((loaded) => { if (active) setValue(loaded) })
      .catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [inventoryUuid])

  // Nobody knows then whether there may be a card, so the error doesn't say what failed.
  if (failed) return <p role="alert" className="text-sm text-destructive">{t("purchases.errors.card")}</p>
  if (!value) return null
  return (
    <section className="grid gap-3 rounded-xl border bg-background p-5 text-sm shadow-sm" aria-labelledby="dashboard-value">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 id="dashboard-value" className="font-semibold">{t("purchases.value.ofInventory")}</h2>
        <Link to="/app/purchases?view=value" className="text-primary hover:underline">{t("purchases.value.byArea")}</Link>
      </div>
      <ValueSums totals={value.total} inventory={inventoryUuid} />
    </section>
  )
}
