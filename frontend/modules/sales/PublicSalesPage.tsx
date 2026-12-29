import { useEffect, useState } from "react"
import { flushSync } from "react-dom"
import { useTranslation } from "react-i18next"
import { useParams, useSearchParams } from "react-router"

import FilterFields from "@/components/filtered-list/FilterFields"
import { countWithout, filterOptions, filterTexts, kitValues, matchesFilters, NO_FILTERS, readFilters, writeFilters, type Filters } from "@/components/filtered-list/filters"
import { roomLabels, roomsOf, type Area } from "@/components/filtered-list/rooms"
import { matches, SEARCH_FROM, STEP } from "@/components/filtered-list/search"
import SearchField from "@/components/filtered-list/SearchField"
import ShowMore from "@/components/filtered-list/ShowMore"
import { VisitorLanguage } from "@/components/language-select"
import PoweredBy from "@/components/powered-by"
import { Button } from "@/components/ui/button"
import { MarkdownContent } from "@/components/ui/markdown-content"
import { confirmDiscard } from "@/components/visitor-requests/discard"
import RememberedRequests from "@/components/visitor-requests/RememberedRequests"
import SwitchField from "@/components/visitor-requests/SwitchField"
import { ApiError } from "@/utils/api/base"

import { ASK_PARAM, COLLECTION_PARAM, salesApi, type PublicArticle, type PublicKit, type PublicSales } from "./api"
import CollectionFilter from "./CollectionFilter"
import { useKeepPhotos } from "./photos"
import PublicOfferCard from "./PublicOfferCard"
import { EMPTY_DRAFT, MAX_ITEMS, withItem, withoutItem } from "./purchase-draft"
import { itemName, listNames, requestState } from "./purchase-items"
import { purchaseRequestStore } from "./purchase-request-store"
import PurchaseRequestDialog from "./PurchaseRequestDialog"

const FIRST_STEP = { kits: STEP, articles: STEP }

/** The article itself, or those of a kit that are on the page. */
const articlesOf = (item: PublicArticle | PublicKit, articles: PublicArticle[]) =>
  "items" in item ? item.items.flatMap(({ offer }) => articles.find(({ id }) => id === offer) ?? []) : [item]

/** For the filters. A kit has the values of its articles on the page. */
const valuesOf = (item: PublicArticle | PublicKit, articles: PublicArticle[], areas: Area[]) =>
  kitValues(articlesOf(item, articles).map((article) => ({ ...article, rooms: roomsOf(article.area, areas) })))

const textsOf = (item: PublicArticle | PublicKit, articles: PublicArticle[], areas: Area[]) =>
  [item.name, item.note, ...("items" in item ? item.items.map(({ name }) => name) : []), ...filterTexts(valuesOf(item, articles, areas))]

/** The visitor notices nothing if this fails. */
const countView = (token: string, offer?: string) => void salesApi.countView(token, offer).catch(() => undefined)

/** What is for sale in an inventory at /public/sales/<token>, the same for everyone, signed in or not. */
export default function PublicSalesPage() {
  const { token = "" } = useParams()
  // A new page per link, so one inventory's offers never show under another's link.
  return <PublicSalesView key={token} token={token} />
}

function PublicSalesView({ token }: { token: string }) {
  const { t, i18n } = useTranslation()
  const [sales, setSales] = useState<PublicSales | null>(null)
  const [failure, setFailure] = useState<"notFound" | "error" | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [draft, setDraft] = useState(EMPTY_DRAFT)
  const [formOpen, setFormOpen] = useState(false)
  const [search, setSearch] = useState("")
  // How many kits and articles are on the page. The rest is added as the visitor scrolls.
  const [shown, setShown] = useState(FIRST_STEP)
  const [keepPhotos, setKeepPhotos] = useKeepPhotos()
  const [searchParams, setSearchParams] = useSearchParams()
  // Read once, when the offers are there.
  const [asked] = useState(() => searchParams.get(ASK_PARAM))
  const chosen = draft.lines.map((line) => line.item.id)
  // An id that isn't listed gets everything, without a word about why.
  const collection = sales?.collections.find(({ id }) => id === searchParams.get(COLLECTION_PARAM))

  useEffect(() => {
    let active = true
    salesApi.publicPage(token).then((loaded) => {
      if (!active) return
      setSales(loaded)
      if (loaded.counts_views) countView(token)
      const item = [...loaded.kits, ...loaded.offers.filter((offer) => !offer.only_in_kits)].find(({ id }) => id === asked)
      if (!item || !loaded.requests) return
      setDraft(withItem(EMPTY_DRAFT, item))
      setFormOpen(true)
    }).catch((err: unknown) => {
      if (active) setFailure(err instanceof ApiError && err.status === 404 ? "notFound" : "error")
    })
    return () => { active = false }
  }, [token, attempt, asked])

  // Out of the address, so that reloading or sharing the page doesn't start the request again.
  const hasAsk = searchParams.has(ASK_PARAM)
  useEffect(() => {
    if (!hasAsk) return
    setSearchParams((before) => { before.delete(ASK_PARAM); return before }, { replace: true })
  }, [hasAsk, setSearchParams])

  const title = t("sales.public.pageTitle")
  useEffect(() => {
    const previous = document.title
    document.title = title
    return () => { document.title = previous }
  }, [title])

  const inCollection = {
    kits: sales?.kits.filter((kit) => !collection || collection.items.includes(kit.id)) ?? [],
    articles: sales?.offers.filter((offer) => !collection || collection.items.includes(offer.id)) ?? [],
  }
  const articles = sales?.offers ?? []
  const everything = [...(sales?.kits ?? []), ...articles]
  const areas = sales?.areas ?? []
  const values = (items: (PublicArticle | PublicKit)[]) => items.map((item) => valuesOf(item, articles, areas))
  const filters = readFilters(searchParams, values(everything), areas)
  const fits = (item: PublicArticle | PublicKit) => matchesFilters(valuesOf(item, articles, areas), filters)
  const searched = {
    kits: inCollection.kits.filter((kit) => matches(search, textsOf(kit, articles, areas))),
    articles: inCollection.articles.filter((offer) => matches(search, textsOf(offer, articles, areas))),
  }
  const labels = roomLabels(areas)
  const roomOf = (item: PublicArticle | PublicKit) =>
    [...new Set(articlesOf(item, articles).flatMap(({ area }) => labels.get(area ?? "") ?? []))].join(", ")
  const found = {
    kits: searched.kits.filter(fits),
    articles: searched.articles.filter(fits),
  }
  const options = filterOptions(values([...searched.kits, ...searched.articles]), values(everything), filters, areas)

  /** Change what the address says: only one collection, or everything for "", and filters. The request that is put together stays. */
  function show(changes: { collection?: string; filters?: Filters }, flush = false) {
    setSearchParams((before) => {
      if (changes.collection) before.set(COLLECTION_PARAM, changes.collection)
      else if (changes.collection === "") before.delete(COLLECTION_PARAM)
      if (changes.filters) writeFilters(before, changes.filters, options)
      return before
    }, { preventScrollReset: true, flushSync: flush })
    setShown(FIRST_STEP)
  }

  /** Make sure the card is on the page before the browser follows the link to it. */
  function showCard(id: string) {
    const upTo = (items: { id: string }[], count: number) => Math.max(count, items.findIndex((item) => item.id === id) + 1)
    const target = everything.find((item) => item.id === id)
    if (!target) return
    // Whatever hides it is switched off.
    const leaves = collection && !collection.items.includes(id)
    const filtered = !fits(target)
    if (leaves || filtered) show({ collection: leaves ? "" : undefined, filters: filtered ? NO_FILTERS : undefined }, true)
    const visible = <Item extends PublicArticle | PublicKit>(items: Item[]) => filtered ? items : items.filter(fits)
    const now = {
      kits: visible(leaves ? sales?.kits ?? [] : inCollection.kits),
      articles: visible(leaves ? articles : inCollection.articles),
    }
    flushSync(() => {
      setSearch("")
      setShown((before) => ({ kits: upTo(now.kits, before.kits), articles: upTo(now.articles, before.articles) }))
    })
  }

  function discard() {
    setDraft(EMPTY_DRAFT)
    setFormOpen(false)
  }

  /** "Discard" in the bar. The form asks by itself before it closes. */
  async function askToDiscard() {
    if (await confirmDiscard(t, draft)) discard()
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-5xl flex-col gap-8 px-4 py-8 sm:px-6 sm:py-12">
      {/* Whoever has the link can open the page, but search engines shouldn't list it. */}
      <meta name="robots" content="noindex" />
      <VisitorLanguage />
      {failure ? (
        <div className="m-auto grid max-w-md justify-items-center gap-3 text-center">
          <h1 className="text-2xl font-bold">{t(failure === "notFound" ? "sales.public.notFound" : "sales.public.loadError")}</h1>
          {failure === "notFound" ? (
            <p className="text-muted-foreground">{t("sales.public.notFoundHint")}</p>
          ) : (
            <Button type="button" variant="outline" onClick={() => { setFailure(null); setAttempt((count) => count + 1) }}>{t("sales.public.retry")}</Button>
          )}
        </div>
      ) : !sales ? (
        <p className="m-auto text-sm text-muted-foreground" role="status">{t("sales.public.loading")}</p>
      ) : (
        <>
          <header className="grid gap-4">
            <h1 className="text-3xl font-bold">{title}</h1>
            {sales.description && <div className="max-w-prose wrap-anywhere text-muted-foreground"><MarkdownContent source={sales.description} /></div>}
            {sales.offers.some(({ photos }) => photos.length > 0) && (
              <div className="max-w-prose text-sm">
                <SwitchField label={t("sales.public.keepPhotos")} checked={keepPhotos} onChange={setKeepPhotos}>
                  {t("sales.public.keepPhotosHint", { count: sales.photo_cache_days })}
                </SwitchField>
              </div>
            )}
          </header>
          <RememberedRequests
            store={purchaseRequestStore} path="/public/sales/requests" load={salesApi.requestStatus}
            describe={(request) => ({ title: listNames(i18n.language, request.items.map(itemName)), details: t(`sales.requests.state.${requestState(request)}`) })}
          />
          {sales.offers.length + sales.kits.length === 0 && (
            <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("sales.public.empty")}</p>
          )}
          {sales.collections.length > 0 && (
            <CollectionFilter collections={sales.collections} value={collection?.id ?? ""} onChange={(id) => show({ collection: id })} />
          )}
          {(search || inCollection.articles.length + inCollection.kits.length >= SEARCH_FROM) && (
            <SearchField label={t("sales.search")} value={search} count={found.kits.length + found.articles.length} onChange={(value) => { setSearch(value); setShown(FIRST_STEP) }} />
          )}
          <FilterFields
            options={options} filters={filters} count={search.trim() ? null : found.kits.length + found.articles.length} onChange={(next) => show({ filters: next })}
            roomTotal={countWithout(values([...searched.kits, ...searched.articles]), filters, "room")}
          />
          {(["kits", "articles"] as const).map((key) => found[key].length > 0 && (
            <section key={key} className="grid gap-3" aria-labelledby={`sales-public-${key}`}>
              {/* Without kits there is only one list, which needs no heading for the eye. */}
              <h2 id={`sales-public-${key}`} className={sales.kits.length > 0 ? "text-lg font-semibold" : "sr-only"}>{t(`sales.public.${key}`)}</h2>
              <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {found[key].slice(0, shown[key]).map((item) => (
                  <PublicOfferCard
                    key={item.id} item={item} sales={sales} keepPhotos={keepPhotos} onLink={showCard} room={roomOf(item)}
                    onOpenPhotos={() => { if (sales.counts_views) countView(token, item.id) }}
                    requesting={!sales.requests ? undefined : {
                      collecting: chosen.length > 0,
                      chosen: chosen.includes(item.id),
                      full: chosen.length >= MAX_ITEMS,
                      onChange: (add) => {
                        setDraft(add ? withItem(draft, item) : withoutItem(draft, item.id))
                        // The first one opens the form; more are only chosen on purpose, from there.
                        if (chosen.length === 0) setFormOpen(true)
                      },
                    }}
                  />
                ))}
              </ul>
              {found[key].length > shown[key] && (
                <ShowMore key={shown[key]} onMore={() => setShown((before) => ({ ...before, [key]: before[key] + STEP }))} />
              )}
            </section>
          ))}
          {sales.requests && chosen.length > 0 && !formOpen && (
            <div className="sticky bottom-4 z-10 flex flex-wrap items-center gap-2 rounded-xl border bg-popover p-3 text-popover-foreground shadow-lg">
              <p className="mr-auto text-sm font-medium" role="status">{t("sales.requests.chosen", { count: chosen.length })}</p>
              <Button type="button" onClick={() => setFormOpen(true)}>{t("sales.requests.continue")}</Button>
              <Button type="button" variant="ghost" onClick={() => void askToDiscard()}>{t("visitorRequests.discard")}</Button>
            </div>
          )}
          {sales.requests && formOpen && (
            <PurchaseRequestDialog
              token={token} currency={sales.currency} info={sales.requests} draft={draft} onChange={setDraft}
              canChooseMore={sales.offers.filter((offer) => !offer.only_in_kits).length + sales.kits.length > chosen.length}
              onChooseMore={() => setFormOpen(false)} onClose={discard}
            />
          )}
          {sales.counts_views && <p className="max-w-prose text-xs text-muted-foreground">{t("sales.views.notice")}</p>}
        </>
      )}
      <PoweredBy />
    </main>
  )
}
