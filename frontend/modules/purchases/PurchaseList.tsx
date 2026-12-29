import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import { purchasesApi, purchasesErrorMessage, type Purchase, type PurchaseFilters, type PurchasePage } from "./api"
import { formatDay, formatMoney } from "./money"
import { errorClass, selectClass } from "./styles"

const noFilters: PurchaseFilters = { search: "", shop: "", year: "" }

type Props = { inventory: string; onOpen: (purchase: string) => void; onShops: (shops: string[]) => void }

/** The purchases of an inventory, the latest first, with a search and filters. */
export default function PurchaseList({ inventory, onOpen, onShops }: Props) {
  const { t } = useTranslation()
  const [filters, setFilters] = useState(noFilters)
  const [shown, setShown] = useState<{ filters: PurchaseFilters; last: PurchasePage; purchases: Purchase[] } | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [loadingMore, setLoadingMore] = useState(false)
  const filtered = Object.values(filters).some((value) => value.trim() !== "")

  useEffect(() => {
    let active = true
    // Typing waits a moment, so not every letter is a request.
    const timeout = window.setTimeout(() => {
      purchasesApi.list(inventory, filters).then((page) => {
        if (!active) return
        setShown({ filters, last: page, purchases: page.purchases })
        setError(null)
        onShops(page.shops)
      }).catch((err: unknown) => {
        if (active) setError(err)
      })
    }, filters.search ? 250 : 0)
    return () => { active = false; window.clearTimeout(timeout) }
  }, [inventory, filters, onShops])

  async function loadMore() {
    if (!shown) return
    setLoadingMore(true)
    try {
      const page = await purchasesApi.list(inventory, shown.filters, shown.last.page + 1)
      // Unless the filters have changed in the meantime.
      setShown((current) => {
        if (current !== shown) return current
        const known = new Set(shown.purchases.map(({ uuid }) => uuid))
        return { ...shown, last: page, purchases: [...shown.purchases, ...page.purchases.filter(({ uuid }) => !known.has(uuid))] }
      })
    } catch (err) {
      setError(err)
    }
    setLoadingMore(false)
  }

  const change = (changes: Partial<PurchaseFilters>) => setFilters((current) => ({ ...current, ...changes }))
  const failure = error !== null && <p role="alert" className={errorClass}>{purchasesErrorMessage(error, t, "purchases.errors.load")}</p>
  if (!shown) return failure || <p className="text-muted-foreground">{t("purchases.loading")}</p>

  return (
    <div className="grid gap-4">
      {failure}
      {(filtered || shown.last.count > 0) && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-[1fr_12rem_8rem]">
          <Input type="search" className="col-span-2 h-9 sm:col-span-1" aria-label={t("purchases.search")} placeholder={t("purchases.search")} value={filters.search} onChange={(event) => change({ search: event.target.value })} />
          <select className={selectClass} aria-label={t("purchases.fields.shop")} value={filters.shop} onChange={(event) => change({ shop: event.target.value })}>
            <option value="">{t("purchases.allShops")}</option>
            {shown.last.shops.map((shop) => <option key={shop} value={shop}>{shop}</option>)}
          </select>
          <select className={selectClass} aria-label={t("purchases.year")} value={filters.year} onChange={(event) => change({ year: event.target.value })}>
            <option value="">{t("purchases.allYears")}</option>
            {shown.last.years.map((year) => <option key={year} value={year}>{year}</option>)}
          </select>
        </div>
      )}
      {shown.purchases.length === 0 ? (
        <p className="rounded-xl border border-dashed p-8 text-center text-muted-foreground">{t(filtered ? "purchases.nothingFound" : "purchases.none")}</p>
      ) : (
        <ul className="divide-y rounded-xl border bg-card">
          {shown.purchases.map((purchase) => <PurchaseRow key={purchase.uuid} purchase={purchase} onOpen={onOpen} />)}
        </ul>
      )}
      {shown.last.page < shown.last.pages && (
        <Button type="button" variant="outline" className="justify-self-center" disabled={loadingMore || shown.filters !== filters} onClick={() => void loadMore()}>
          {t("purchases.showMore", { shown: shown.purchases.length, count: shown.last.count })}
        </Button>
      )}
    </div>
  )
}

function PurchaseRow({ purchase, onOpen }: { purchase: Purchase; onOpen: (purchase: string) => void }) {
  const { t, i18n } = useTranslation()
  const articles = purchase.lines.map(({ quantity, entry_name }) => quantity > 1 ? `${quantity} × ${entry_name}` : entry_name)
  return (
    <li>
      <button type="button" className="flex w-full flex-wrap items-baseline justify-between gap-x-4 gap-y-1 p-3 text-left hover:bg-muted/50" onClick={() => onOpen(purchase.uuid)}>
        <span className="min-w-0 flex-1 basis-48">
          <span className="block font-medium break-words">{purchase.shop}</span>
          <span className="line-clamp-2 break-words text-muted-foreground">{articles.join(", ") || t("purchases.noLines")}</span>
        </span>
        <span className="text-muted-foreground">{purchase.purchased_on ? formatDay(purchase.purchased_on, i18n.language) : t("purchases.noDate")}</span>
        <span className="font-medium">{purchase.cancelled ? t("purchases.cancelled.short") : purchase.total === null ? t("purchases.priceUnknown") : formatMoney(purchase.total, purchase.currency, i18n.language)}</span>
      </button>
    </li>
  )
}
