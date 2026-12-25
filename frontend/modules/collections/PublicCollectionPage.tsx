import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { useParams, useSearchParams } from "react-router"

import FilterFields from "@/components/filtered-list/FilterFields"
import { filterOptions, filterTexts, kitValues, matchesFilters, readFilters, writeFilters, type Filters } from "@/components/filtered-list/filters"
import { matches, SEARCH_FROM, STEP } from "@/components/filtered-list/search"
import SearchField from "@/components/filtered-list/SearchField"
import ShowMore from "@/components/filtered-list/ShowMore"
import { VisitorLanguage } from "@/components/language-select"
import PoweredBy from "@/components/powered-by"
import { requestState } from "@/components/visitor-requests/decisions"
import RememberedRequests from "@/components/visitor-requests/RememberedRequests"
import { Button } from "@/components/ui/button"
import { ApiError, getApiUrl } from "@/utils/api/base"

import { collectionsApi, type PublicCollection, type PublicCollectionEntry, type PublicOffer } from "./api"
import LoanRequestDialog from "./LoanRequestDialog"
import PublicEntryCard from "./PublicEntryCard"
import { loanRequestStore } from "./loan-request-store"
import { allDays, itemNames } from "./request-items"
import { EMPTY_DRAFT, MAX_ITEMS, useBusyPeriods, withEntry, withoutEntry } from "./request-draft"

/** The entry itself, or the ones of a kit that are on the page. */
const entriesOf = (offer: PublicOffer, entries: PublicCollectionEntry[]) =>
  offer.items ? offer.items.flatMap(({ entry }) => entries.find(({ id }) => id === entry) ?? []) : [offer]

/** The public view of a collection at /public/collections/<token>, the same for everyone, signed in or not. */
export default function PublicCollectionPage() {
  const { token = "" } = useParams()
  // A new page per link, so one collection never shows under another's link.
  return <PublicCollectionView key={token} token={token} />
}

function PublicCollectionView({ token }: { token: string }) {
  const { t, i18n } = useTranslation()
  const [collection, setCollection] = useState<PublicCollection | null>(null)
  const [failure, setFailure] = useState<"notFound" | "error" | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [draft, setDraft] = useState(EMPTY_DRAFT)
  const [formOpen, setFormOpen] = useState(false)
  const [search, setSearch] = useState("")
  // How many cards are on the page. The rest is added as the visitor scrolls.
  const [shown, setShown] = useState(STEP)
  const [searchParams, setSearchParams] = useSearchParams()
  const chosen = draft.lines.map((line) => line.entry.id)
  const busyPeriods = useBusyPeriods(token, collection?.requests?.period_info === "calendar" ? draft.lines.map((line) => line.entry) : [])
  const entries = collection?.entries ?? []
  const offers: PublicOffer[] = [...entries, ...(collection?.kits ?? [])]
  const valuesOf = (offer: PublicOffer) => kitValues(entriesOf(offer, entries))
  const filters = readFilters(searchParams, offers.map(valuesOf))
  const searched = offers.filter((offer) =>
    matches(search, [offer.name, ...(offer.items ?? []).map((item) => item.name), ...filterTexts(valuesOf(offer))]))
  const found = searched.filter((offer) => matchesFilters(valuesOf(offer), filters))
  const options = filterOptions(searched.map(valuesOf), offers.map(valuesOf), filters)

  useEffect(() => {
    let active = true
    collectionsApi.publicView(token).then((loaded) => {
      if (active) setCollection(loaded)
    }).catch((err: unknown) => {
      if (active) setFailure(err instanceof ApiError && err.status === 404 ? "notFound" : "error")
    })
    return () => { active = false }
  }, [token, attempt])

  const name = collection?.name
  useEffect(() => {
    if (!name) return
    const previous = document.title
    document.title = name
    return () => { document.title = previous }
  }, [name])

  /** The filters are part of the address. The request that is put together stays. */
  function changeFilters(next: Filters) {
    setSearchParams((before) => { writeFilters(before, next, options); return before }, { preventScrollReset: true })
    setShown(STEP)
  }

  function discard() {
    setDraft(EMPTY_DRAFT)
    setFormOpen(false)
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-5xl flex-col gap-8 px-4 py-8 sm:px-6 sm:py-12">
      {/* Whoever has the link can open the page, but search engines shouldn't list it. */}
      <meta name="robots" content="noindex" />
      <VisitorLanguage />
      {failure ? (
        <div className="m-auto grid max-w-md justify-items-center gap-3 text-center">
          <h1 className="text-2xl font-bold">{t(failure === "notFound" ? "collections.public.notFound" : "collections.errors.loadOne")}</h1>
          {failure === "notFound" ? (
            <p className="text-muted-foreground">{t("collections.public.notFoundHint")}</p>
          ) : (
            <Button type="button" variant="outline" onClick={() => { setFailure(null); setAttempt((count) => count + 1) }}>{t("collections.retry")}</Button>
          )}
        </div>
      ) : !collection ? (
        <p className="m-auto text-sm text-muted-foreground" role="status">{t("collections.public.loading")}</p>
      ) : (
        <>
          <header className="grid gap-4">
            {collection.cover && <img src={getApiUrl(collection.cover)} alt="" className="max-h-72 w-full rounded-xl border object-cover" />}
            <h1 className="text-3xl font-bold break-words">{collection.name}</h1>
            {collection.description && <p className="max-w-prose whitespace-pre-line break-words text-muted-foreground">{collection.description}</p>}
          </header>
          <RememberedRequests
            store={loanRequestStore} path="/public/collections/requests" load={collectionsApi.requestStatus}
            describe={(request) => ({
              title: itemNames(i18n.language, request.items),
              details: `${allDays(i18n.language, request.items)} · ${t(`collections.requests.state.${requestState(request)}`)}`,
            })}
          />
          {offers.length === 0 ? (
            <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("collections.public.empty")}</p>
          ) : (
            <>
              {(search || offers.length >= SEARCH_FROM) && (
                <SearchField label={t("collections.public.search")} value={search} count={found.length} onChange={(value) => { setSearch(value); setShown(STEP) }} />
              )}
              <FilterFields options={options} filters={filters} count={search.trim() ? null : found.length} onChange={changeFilters} />
              <ul className="grid grid-cols-2 gap-4 empty:hidden sm:grid-cols-3 lg:grid-cols-4">
                {found.slice(0, shown).map((entry) => (
                  <PublicEntryCard
                    key={entry.id}
                    entry={entry}
                    entries={entriesOf(entry, entries)}
                    offers={collection.offers}
                    requesting={!collection.requests ? undefined : {
                      collecting: chosen.length > 0,
                      chosen: chosen.includes(entry.id),
                      full: chosen.length >= MAX_ITEMS,
                      onChange: (add) => {
                        setDraft(add ? withEntry(draft, entry) : withoutEntry(draft, entry.id))
                        // The first entry opens the form; more are only chosen on purpose, from there.
                        if (chosen.length === 0) setFormOpen(true)
                      },
                    }}
                  />
                ))}
              </ul>
              {found.length > shown && <ShowMore key={shown} onMore={() => setShown(shown + STEP)} />}
            </>
          )}
          {collection.requests && chosen.length > 0 && !formOpen && (
            <div className="sticky bottom-4 z-10 flex flex-wrap items-center gap-2 rounded-xl border bg-popover p-3 text-popover-foreground shadow-lg">
              <p className="mr-auto text-sm font-medium" role="status">{t("collections.requests.chosen", { count: chosen.length })}</p>
              <Button type="button" onClick={() => setFormOpen(true)}>{t("collections.requests.continue")}</Button>
              <Button type="button" variant="ghost" onClick={discard}>{t("visitorRequests.discard")}</Button>
            </div>
          )}
          {collection.requests && formOpen && (
            <LoanRequestDialog
              token={token}
              draft={draft}
              busyPeriods={busyPeriods}
              info={collection.requests}
              canChooseMore={offers.length > 1}
              onChange={setDraft}
              onChooseMore={() => setFormOpen(false)}
              onClose={discard}
            />
          )}
        </>
      )}
      <PoweredBy />
    </main>
  )
}
