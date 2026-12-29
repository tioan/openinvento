import { useCallback, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { Link, useSearchParams } from "react-router"
import { ImageIcon, SettingsIcon } from "lucide-react"

import CardPhoto from "@/components/card-photo"
import Choice from "@/components/choice"
import FilterFields from "@/components/filtered-list/FilterFields"
import { NoteText } from "@/components/notes"
import { filterOptions, filterTexts, matchesFilters, readFilters, writeFilters, type Filters } from "@/components/filtered-list/filters"
import { matches, SEARCH_FROM, STEP } from "@/components/filtered-list/search"
import SearchField from "@/components/filtered-list/SearchField"
import ShowMore from "@/components/filtered-list/ShowMore"
import PublicPageActions from "@/components/public-link/PublicPageActions"
import { askConfirm } from "@/components/confirm/confirm"
import { Button, buttonVariants } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import BaseScreen from "@/layouts/BaseScreen"
import { cn } from "@/lib/utils"
import { getSmallPhotoUrl } from "@/utils/api/base"

import { publicSalesUrl, salesApi, salesErrorMessage, type Hold, type ListedKit, type ListedOffer, type PurchaseRequest, type PurchaseRequestItem, type Sale, type SalesSettings, type ViewTotals } from "./api"
import CostOfSale from "./CostOfSale"
import HoldDialog from "./HoldDialog"
import HoldList from "./HoldList"
import KitOffers from "./KitOffers"
import { kitContents, paidLabel, priceLabel } from "./prices"
import PurchaseRequests from "./PurchaseRequests"
import { hasPublicSection, salesLists, SETTINGS_PATH, useSalesList } from "./sections"
import SellDialog from "./SellDialog"
import { soldPieces } from "./sold-pieces"
import { selectClass } from "./styles"
import { useSalesData } from "./useSalesData"
import { useSelectedInventoryUuid } from "./useSelectedInventory"
import ViewCount from "./ViewCount"

type Loaded = { settings: SalesSettings; offers: ListedOffer[]; kits: ListedKit[]; sales: Sale[]; requests: PurchaseRequest[]; views: ViewTotals }

async function loadAll(inventory: string): Promise<Loaded> {
  const [settings, offers, kits, sales, views] = await Promise.all([
    salesApi.settings(inventory), salesApi.offers(inventory), salesApi.kits(inventory), salesApi.sales(inventory),
    salesApi.views(inventory),
  ])
  const requests = settings.permissions.can_decide ? await salesApi.requests(inventory) : []
  return { settings, offers, kits, sales, requests, views }
}

/** What is for sale in the selected inventory, and what was sold. */
export default function SalesPage() {
  const inventory = useSelectedInventoryUuid()
  // New lists per inventory, so one inventory's sales never show under another.
  return inventory ? <InventorySales key={inventory} inventory={inventory} /> : <SalesScreen />
}

function SalesScreen({ actions, children }: { actions?: ReactNode; children?: ReactNode }) {
  const { t } = useTranslation()
  return (
    <BaseScreen title={t("modules.sales.name")} description={t("sales.pageDescription")} actions={actions}>
      {children}
    </BaseScreen>
  )
}

function InventorySales({ inventory }: { inventory: string }) {
  const { t, i18n } = useTranslation()
  const canEdit = useCan("edit", inventory)
  // Without this, visitors can only be shown less.
  const canPublish = useCan("publish", inventory)
  const load = useCallback(() => loadAll(inventory), [inventory])
  const { loaded, loadError, error, busy, run } = useSalesData(load)
  const [selling, setSelling] = useState<{ offer: ListedOffer; hold?: Hold } | null>(null)
  const [holding, setHolding] = useState<ListedOffer | null>(null)
  const [search, setSearch] = useState("")
  const [byViews, setByViews] = useState(false)
  // The filters are part of the address, so they are still there on the way back from an article.
  const [searchParams, setSearchParams] = useSearchParams()
  const [shownOffers, setShownOffers] = useState(STEP)
  const [shownSales, setShownSales] = useState(STEP)
  const lists = loaded ? salesLists(loaded.kits, loaded.settings.permissions.can_offer) : []
  const [list, openList] = useSalesList(lists)

  async function undo(sale: Sale) {
    const names = { count: sale.quantity, name: sale.entry_name }
    // Nothing can go back into the stock of an article that is gone: the sale is only deleted.
    const question = !sale.can_restore
      ? { title: t("sales.undoQuestion.titleGone"), text: t("sales.undoQuestion.textGone", names), action: t("actions.delete") }
      : { title: t("sales.undoQuestion.title"), text: t(sale.kit_id === null ? "sales.undoQuestion.text" : "sales.kits.undoQuestion.text", names), action: t("sales.undo") }
    if (!await askConfirm({ ...question, destructive: true })) return
    void run(() => salesApi.undo(sale.id), "sales.errors.undo")
  }

  async function calculateCost(sale: Sale) {
    // Without a saved amount, nothing gets lost.
    if (sale.cost && !await askConfirm({
      title: t("sales.cost.againQuestion.title"),
      text: t("sales.cost.againQuestion.text"),
      action: t("sales.cost.again"),
      destructive: true,
    })) return
    void run(() => salesApi.calculateCost(sale.id), "sales.errors.cost")
  }

  async function release(hold: Hold) {
    if (!await askConfirm({
      title: t("sales.releaseQuestion.title"),
      text: t("sales.releaseQuestion.text"),
      action: t("sales.release"),
    })) return
    void run(() => salesApi.release(hold.id), "sales.errors.save")
  }

  function reload() {
    setSelling(null)
    setHolding(null)
    void run(async () => undefined, "sales.errors.load")
  }

  if (!loaded) {
    return (
      <SalesScreen>
        {loadError !== null
          ? <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">{salesErrorMessage(loadError, t, "sales.errors.load")}</p>
          : <p className="text-sm text-muted-foreground">{t("sales.loading")}</p>}
      </SalesScreen>
    )
  }

  const { settings } = loaded
  const { currency, permissions } = settings
  const canOffer = permissions.can_offer
  const all = loaded.offers.map((offer) => [offer])
  const filters = readFilters(searchParams, all)
  const searched = loaded.offers.filter((offer) =>
    matches(search, [offer.entry_name, offer.note, offer.internal_note, ...offer.kits.map((kit) => kit.name), ...filterTexts([offer])]))
  const options = filterOptions(searched.map((offer) => [offer]), all, filters)
  const offers = searched.filter((offer) => matchesFilters([offer], filters))
  const viewsOf = (offer: ListedOffer) => loaded.views.offers[offer.entry]?.month.views ?? 0
  if (byViews && settings.count_views) offers.sort((a, b) => viewsOf(b) - viewsOf(a))
  function changeFilters(next: Filters) {
    setSearchParams((before) => { writeFilters(before, next, options); return before }, { preventScrollReset: true })
    setShownOffers(STEP)
  }
  const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" })
  // Requests only name what is asked for; the note is kept at the offer.
  const internalNoteOf = ({ entry, kit_id }: PurchaseRequestItem) =>
    (kit_id === null ? loaded.offers.find((offer) => offer.entry === entry) : loaded.kits.find((kit) => kit.id === kit_id)?.offer)?.internal_note ?? ""

  const link = settings.is_public && settings.public_token ? publicSalesUrl(settings.public_token) : null
  const hasSettings = permissions.can_manage || hasPublicSection(settings, canPublish)
  const actions = (hasSettings || link) && (
    <div className="flex flex-wrap gap-2">
      {hasSettings && <Link to={SETTINGS_PATH} className={cn(buttonVariants({ variant: "outline" }))}><SettingsIcon />{t("sales.toSettings")}</Link>}
      {link && <PublicPageActions link={link} />}
    </div>
  )

  return (
    <SalesScreen actions={actions}>
      <div className="flex w-full flex-col gap-8 text-sm">
        {error && <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-destructive">{error}</p>}

        {canEdit && !canOffer && <p className="rounded-lg border p-3">{settings.owner ? t("sales.cantOfferOwner", { name: settings.owner.name }) : t("sales.cantOffer")}</p>}

        {permissions.can_decide && (settings.requests_enabled || loaded.requests.length > 0) && (
          <PurchaseRequests inventory={inventory} requests={loaded.requests} currency={currency} busy={busy} internalNoteOf={internalNoteOf} run={(action, fallbackKey) => void run(action, fallbackKey)} />
        )}

        <div className="grid gap-4">
          <Choice label={t("sales.lists.label")} options={lists} value={list} textOf={(name) => t(`sales.lists.${name}`)} onChange={openList} />

          {list === "offers" && (
            <section className="grid gap-3" aria-labelledby="sales-offers">
              <h2 id="sales-offers" className="sr-only">{t("sales.offers")}</h2>
              {(search || loaded.offers.length >= SEARCH_FROM) && (
                <SearchField label={t("sales.search")} value={search} count={offers.length} onChange={(value) => { setSearch(value); setShownOffers(STEP) }} />
              )}
              <FilterFields options={options} filters={filters} count={search.trim() ? null : offers.length} onChange={changeFilters} />
              {settings.count_views && loaded.offers.length > 1 && (
                <label className="grid max-w-sm gap-1.5">
                  <span className="font-medium">{t("sales.views.sort")}</span>
                  <select className={selectClass} value={byViews ? "views" : "name"} onChange={(event) => { setByViews(event.target.value === "views"); setShownOffers(STEP) }}>
                    <option value="name">{t("sales.views.byName")}</option>
                    <option value="views">{t("sales.views.byViews")}</option>
                  </select>
                </label>
              )}
              {loaded.offers.length === 0 ? (
                <p className="rounded-xl border border-dashed p-8 text-center text-muted-foreground">{t("sales.noOffers")}</p>
              ) : (
                <ul className="grid gap-2">
                  {offers.slice(0, shownOffers).map((offer) => {
                    const image = getSmallPhotoUrl(offer.image)
                    return (
                      <li key={offer.entry} className="flex flex-wrap items-center gap-3 rounded-xl border bg-card p-3">
                        {image
                          ? <CardPhoto src={image} className="size-12 shrink-0 rounded-lg object-cover" />
                          : <span className="grid size-12 shrink-0 place-items-center rounded-lg bg-muted/40"><ImageIcon className="size-5 text-muted-foreground" /></span>}
                        <div className="min-w-0 flex-1 basis-40">
                          <Link to={`/app/articles/${offer.entry}`} className="block truncate font-medium hover:text-primary">{offer.entry_name}</Link>
                          <p>{priceLabel(offer, currency, t, i18n.language)}</p>
                          <p className="text-muted-foreground">
                            {offer.pieces_for_sale === 0 ? t("sales.nothingLeft") : t("sales.countForSale", { count: offer.pieces_for_sale, quantity: offer.quantity })}
                          </p>
                          {offer.sellable_pieces < offer.unheld_pieces && <p className="text-muted-foreground">{t("sales.lentOut", { count: offer.sellable_pieces })}</p>}
                          {offer.only_in_kits && <p>{t("sales.kits.onlyInKits")}</p>}
                          {offer.kits.length > 0 && <p className="break-words text-muted-foreground">{t("sales.kits.partOf")} {offer.kits.map((kit) => kit.name).join(", ")}</p>}
                          <NoteText kind="internal" clamp className="text-muted-foreground" text={offer.internal_note} />
                          {settings.count_views && (offer.image || loaded.views.offers[offer.entry]) && <ViewCount numbers={loaded.views.offers[offer.entry]} />}
                        </div>
                        {canOffer && <Button type="button" variant="outline" disabled={busy || offer.only_in_kits || offer.sellable_pieces === 0} aria-label={t("sales.sellTitle", { name: offer.entry_name })} onClick={() => setSelling({ offer })}>{t("sales.sell")}</Button>}
                        {canOffer && <Button type="button" variant="outline" disabled={busy || offer.only_in_kits || offer.unheld_pieces === 0} aria-label={t("sales.holdTitle", { name: offer.entry_name })} onClick={() => setHolding(offer)}>{t("sales.hold")}</Button>}
                        <HoldList offer={offer} busy={busy} readOnly={!canOffer} onSell={(hold) => setSelling({ offer, hold })} onRelease={(hold) => void release(hold)} />
                      </li>
                    )
                  })}
                </ul>
              )}
              {offers.length > shownOffers && <ShowMore key={shownOffers} onMore={() => setShownOffers(shownOffers + STEP)} />}
            </section>
          )}

          {list === "kits" && (
            <KitOffers inventory={inventory} kits={loaded.kits} views={settings.count_views ? loaded.views.kits : undefined} currency={currency} busy={busy} canOffer={canOffer} run={(action, fallbackKey) => void run(action, fallbackKey)} />
          )}

          {list === "sold" && (
            <section className="grid gap-3" aria-labelledby="sales-sold">
              <h2 id="sales-sold" className="sr-only">{t("sales.sold")}</h2>
              {loaded.sales.some((sale) => typeof sale.difference === "string") && <p className="text-muted-foreground">{t("sales.cost.differenceHint")}</p>}
              {loaded.sales.length === 0 ? (
                <p className="rounded-xl border border-dashed p-8 text-center text-muted-foreground">{t("sales.noSales")}</p>
              ) : (
                <ul className="divide-y rounded-xl border bg-card">
                  {loaded.sales.slice(0, shownSales).map((sale) => (
                    <li key={sale.id} className="flex flex-wrap items-center gap-3 p-3">
                      <div className="min-w-0 flex-1 basis-40">
                        {sale.can_restore && sale.entry
                          ? <Link to={`/app/articles/${sale.entry}`} className="block truncate font-medium hover:text-primary">{sale.entry_name}</Link>
                          : <p className="truncate font-medium">{sale.entry_name}</p>}
                        <p className="text-muted-foreground">
                          {t(sale.kit_id === null ? "sales.saleLine" : "sales.kits.saleLine", { count: sale.quantity, price: paidLabel(sale.price, sale.currency, t, i18n.language), date: date.format(new Date(sale.sold_at)) })}
                        </p>
                        {sale.items.length > 0 && <p className="break-words text-muted-foreground">{kitContents(sale.items)}</p>}
                        {soldPieces(sale).count > 0 && <p className="wrap-anywhere text-muted-foreground">{t("sales.whichSold.sold", soldPieces(sale))}</p>}
                        <CostOfSale sale={sale} busy={busy} onCalculate={canEdit ? () => void calculateCost(sale) : undefined} />
                      </div>
                      {canOffer && <Button type="button" variant="ghost" disabled={busy} aria-label={t("sales.undoTitle", { name: sale.entry_name })} onClick={() => void undo(sale)}>{t("sales.undo")}</Button>}
                    </li>
                  ))}
                </ul>
              )}
              {loaded.sales.length > shownSales && <ShowMore key={shownSales} onMore={() => setShownSales(shownSales + STEP)} />}
            </section>
          )}
        </div>

        {selling && (
          <SellDialog
            target={selling.hold ? `holds/${selling.hold.id}` : `entries/${selling.offer.entry}`}
            offer={selling.offer} hold={selling.hold} kits={selling.offer.kits} currency={currency} name={selling.offer.entry_name} internalNote={selling.offer.internal_note}
            onSold={reload} onClose={() => setSelling(null)}
          />
        )}
        {holding && (
          <HoldDialog offer={holding} name={holding.entry_name} internalNote={holding.internal_note} hold={(data) => salesApi.hold(holding.entry, data)} onHeld={reload} onClose={() => setHolding(null)} />
        )}
      </div>
    </SalesScreen>
  )
}
