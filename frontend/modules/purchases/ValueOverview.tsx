import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { purchasesApi, purchasesErrorMessage, type ValueTotals } from "./api"
import { errorClass } from "./styles"
import { useReloading } from "./useReloading"
import { formatSums } from "./value"
import ValueSums from "./ValueSums"

/** What the inventory is worth, and each of its areas. */
export default function ValueOverview({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const { data, error } = useReloading(() => purchasesApi.value(inventory), inventory)
  return (
    <div className="grid gap-4 text-sm">
      <Link to="/app/purchases" className="justify-self-start text-primary hover:underline">{t("purchases.backToList")}</Link>
      <h2 className="text-lg font-semibold">{t("purchases.value.ofInventory")}</h2>
      {error !== null && <p role="alert" className={errorClass}>{purchasesErrorMessage(error, t, "purchases.value.loadError")}</p>}
      {!data ? error === null && <p className="text-muted-foreground">{t("purchases.loading")}</p> : (
        <>
          <div className="rounded-xl border bg-card p-4"><ValueSums totals={data.total} inventory={inventory} /></div>
          <p className="text-muted-foreground">{t("purchases.value.hint")}</p>
          {data.areas.length > 0 && (
            <ul className="divide-y rounded-xl border bg-card" aria-label={t("purchases.value.byArea")}>
              {data.areas.map((area) => <AreaRow key={area.uuid} name={area.name} to={`/app/areas/${area.uuid}`} totals={area} />)}
              {data.elsewhere.articles > 0 && <AreaRow name={t("purchases.value.noArea")} totals={data.elsewhere} />}
            </ul>
          )}
        </>
      )}
    </div>
  )
}

function AreaRow({ name, to, totals }: { name: string; to?: string; totals: ValueTotals }) {
  const { t, i18n } = useTranslation()
  const { purchase, replacement, notes } = totals
  const sums = formatSums(purchase, i18n.language)
  const missing = (["without_price", "at_least"] as const).filter((note) => notes[note] > 0)
  return (
    <li className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 p-3">
      <div className="min-w-0 flex-1 basis-40">
        {to ? <Link to={to} className="font-medium break-words hover:text-primary">{name}</Link> : <span className="font-medium">{name}</span>}
        {missing.map((note) => <p key={note} className="text-muted-foreground">{t(`purchases.value.notes.${note}`, { count: notes[note] })}</p>)}
      </div>
      <div className="ml-auto text-right">
        <p className="font-medium wrap-anywhere">
          {totals.articles === 0 ? "–" : purchase.length === 0 ? t("purchases.value.unknown") : notes.at_least > 0 ? t("purchases.value.atLeast", { amount: sums }) : sums}
        </p>
        {replacement.length > 0 && <p className="text-muted-foreground wrap-anywhere">{t("purchases.value.replacementShort", { amount: formatSums(replacement, i18n.language) })}</p>}
      </div>
    </li>
  )
}
