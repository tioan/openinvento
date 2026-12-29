import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { useParams, useSearchParams } from "react-router"

import FilterFields from "@/components/filtered-list/FilterFields"
import { countWithout, FILTER_PARAMS, filterOptions, filterTexts, kitValues, matchesFilters, readFilters, writeFilters, type Filters } from "@/components/filtered-list/filters"
import { roomLabels, roomPaths, roomsOf } from "@/components/filtered-list/rooms"
import { matches, SEARCH_FROM, STEP } from "@/components/filtered-list/search"
import SearchField from "@/components/filtered-list/SearchField"
import ShowMore from "@/components/filtered-list/ShowMore"
import { VisitorLanguage } from "@/components/language-select"
import PoweredBy from "@/components/powered-by"
import { requestState } from "@/components/visitor-requests/decisions"
import { confirmDiscard } from "@/components/visitor-requests/discard"
import RememberedRequests from "@/components/visitor-requests/RememberedRequests"
import { Button } from "@/components/ui/button"
import { MarkdownContent } from "@/components/ui/markdown-content"
import { ApiError, getApiUrl } from "@/utils/api/base"

import { collectionsApi, type PublicCollection, type PublicCollectionEntry, type PublicOffer, type ViewMode } from "./api"
import LoanRequestDialog from "./LoanRequestDialog"
import PublicEntryCard from "./PublicEntryCard"
import PublicGroupCard from "./PublicGroupCard"
import { arrange, gather } from "./grouping"
import PublicTable, { type PublicRow } from "./PublicTable"
import type { Requesting } from "./RequestButton"
import { readSort, readStatus, shownColumns, sortParam, sortRows, type Sort, type Status } from "./table"
import ViewToggle from "./ViewToggle"
import { loanRequestStore } from "./loan-request-store"
import { allDays, statusItemName } from "./request-items"
import { EMPTY_DRAFT, MAX_ITEMS, useBusyPeriods, withEntry, withoutEntry } from "./request-draft"

// In the address: the search, the view if it isn't the one the owner chose, and the order and status of the table.
const SEARCH_PARAM = "q"
const VIEW_PARAM = "view"
const SORT_PARAM = "sort"
const STATUS_PARAM = "status"
// Rows are cheaper than cards with their photos, so more of them are added at once.
const ROW_STEP = 100

const readView = (value: string | null): ViewMode | null => value === "cards" || value === "table" ? value : null

/** An entry that has identical ones on the page. */
const isPiece = (offer: PublicOffer): offer is PublicCollectionEntry => !!offer.group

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
  // How many cards and rows are on the page. The rest is added as the visitor scrolls.
  const [shown, setShown] = useState(STEP)
  const [rowsShown, setRowsShown] = useState(ROW_STEP)
  const [searchParams, setSearchParams] = useSearchParams()
  const chosen = draft.lines.map((line) => line.entry.id)
  const busyPeriods = useBusyPeriods(token, collection?.requests?.period_info === "calendar" ? draft.lines.map((line) => line.entry) : [])
  const entries = collection?.entries ?? []
  const areas = collection?.areas ?? []
  const labels = roomLabels(areas)
  const paths = roomPaths(areas)
  // Identical entries next to each other, in the order in which their group lists them.
  const arranged = arrange(entries, i18n.language, {
    group: (entry) => entry.group, room: (entry) => paths.get(entry.area ?? "") ?? "", code: (entry) => entry.identifier ?? "",
  })
  const offers: PublicOffer[] = [...arranged, ...(collection?.kits ?? [])]
  const view = readView(searchParams.get(VIEW_PARAM)) ?? collection?.start_view ?? "cards"
  // Kept here while typing: the address follows too late for a field to take its value from it.
  const [search, setSearch] = useState(() => searchParams.get(SEARCH_PARAM) ?? "")
  const sort = readSort(searchParams.get(SORT_PARAM))
  // Only the table has a control for the status.
  const status = view === "table" ? readStatus(searchParams.get(STATUS_PARAM)) : null
  const valuesOf = (offer: PublicOffer) => kitValues(entriesOf(offer, entries).map((entry) => ({ ...entry, rooms: roomsOf(entry.area, areas) })))
  const filters = readFilters(searchParams, offers.map(valuesOf), areas)
  // The field above the cards looks at everything, the one in the table at names only.
  const isSearched = (offer: PublicOffer) => matches(search, [
    offer.name, offer.identifier ?? "", ...(offer.items ?? []).map((item) => item.name), ...(view === "cards" ? [offer.note, ...filterTexts(valuesOf(offer))] : []),
  ])
  const searched = offers.filter((offer) => isSearched(offer) && (!status || offer.availability === status))
  const found = searched.filter((offer) => matchesFilters(valuesOf(offer), filters))
  const options = filterOptions(searched.map(valuesOf), offers.map(valuesOf), filters, areas)
  const active = !!search || !!status || FILTER_PARAMS.some((param) => filters[param].length > 0)

  function rowOf(offer: PublicOffer): PublicRow {
    const articles = entriesOf(offer, entries)
    const inAreas = [...new Set(articles.flatMap(({ area }) => area && paths.has(area) ? [area] : []))]
    return {
      id: offer.id,
      name: offer.name,
      offer,
      rooms: inAreas.map((id) => ({ label: labels.get(id) ?? "", path: paths.get(id) ?? "" })).sort((one, other) => one.path.localeCompare(other.path)),
      tags: [...new Set(articles.flatMap(({ tags }) => tags))].sort((one, other) => one.localeCompare(other)),
      status: offer.availability,
    }
  }
  const roomOf = (offer: PublicOffer) => rowOf(offer).rooms.map(({ label }) => label).join(", ")

  useEffect(() => {
    let active = true
    collectionsApi.publicView(token).then((loaded) => {
      if (active) setCollection(loaded)
    }).catch((err: unknown) => {
      if (active) setFailure(err instanceof ApiError && err.status === 404 ? "notFound" : "error")
    })
    return () => { active = false }
  }, [token, attempt])

  // Back and forward change the address without the field.
  useEffect(() => {
    const read = () => setSearch(new URLSearchParams(window.location.search).get(SEARCH_PARAM) ?? "")
    window.addEventListener("popstate", read)
    return () => window.removeEventListener("popstate", read)
  }, [])

  const name = collection?.name
  useEffect(() => {
    if (!name) return
    const previous = document.title
    document.title = name
    return () => { document.title = previous }
  }, [name])

  /** What is chosen is part of the address. The request that is put together stays. */
  function changeAddress(change: (params: URLSearchParams) => void, replace = false) {
    // From the address as it is, not as last rendered: right after "reset", typing would bring back what was reset.
    setSearchParams(() => {
      const params = new URLSearchParams(window.location.search)
      change(params)
      return params
    }, { preventScrollReset: true, replace })
    setShown(STEP)
    setRowsShown(ROW_STEP)
  }

  const set = (params: URLSearchParams, name: string, value: string | null) => {
    if (value) params.set(name, value)
    else params.delete(name)
  }
  // Typing doesn't fill the history.
  const changeSearch = (value: string) => {
    setSearch(value)
    changeAddress((params) => set(params, SEARCH_PARAM, value), true)
  }
  const changeFilters = (next: Filters) => changeAddress((params) => writeFilters(params, next, options))
  const changeView = (next: ViewMode) => changeAddress((params) => set(params, VIEW_PARAM, next === collection?.start_view ? null : next))
  const changeSort = (next: Sort) => changeAddress((params) => set(params, SORT_PARAM, sortParam(next)))
  const changeStatus = (next: Status | null) => changeAddress((params) => set(params, STATUS_PARAM, next))
  const reset = () => {
    setSearch("")
    changeAddress((params) => [SEARCH_PARAM, STATUS_PARAM, ...FILTER_PARAMS].forEach((name) => params.delete(name)))
  }

  const requesting = !collection?.requests ? undefined : (offer: PublicOffer): Requesting => ({
    collecting: chosen.length > 0,
    chosen: chosen.includes(offer.id),
    full: chosen.length >= MAX_ITEMS,
    onChange: (add) => {
      setDraft(add ? withEntry(draft, offer) : withoutEntry(draft, offer.id))
      // The first entry opens the form; more are only chosen on purpose, from there.
      if (chosen.length === 0) setFormOpen(true)
    },
  })

  /** How many the table would show for each status. */
  function statusCounts() {
    const fitting = offers.filter((offer) => isSearched(offer) && matchesFilters(valuesOf(offer), filters))
    const count = (wanted: Status) => fitting.filter((offer) => offer.availability === wanted).length
    return { available: count("available"), lent_out: count("lent_out") }
  }

  // What the page shows at once: a card, or in the table a row, or a group of identical entries.
  const cards = gather(found, (offer) => offer.group)
  const groups = view === "table" ? gather(sortRows(found.map(rowOf), sort, i18n.language), (row) => row.offer.group) : []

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
            {collection.description && <div className="max-w-prose wrap-anywhere text-muted-foreground"><MarkdownContent source={collection.description} /></div>}
          </header>
          <RememberedRequests
            store={loanRequestStore} path="/public/collections/requests" load={collectionsApi.requestStatus}
            describe={(request) => ({
              title: new Intl.ListFormat(i18n.language).format(request.items.map(statusItemName)),
              details: `${allDays(i18n.language, request.items)} · ${t(`collections.requests.state.${requestState(request)}`)}`,
            })}
          />
          {offers.length === 0 ? (
            <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("collections.public.empty")}</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                {view === "cards" && (search || offers.length >= SEARCH_FROM) ? (
                  <div className="min-w-0 flex-1"><SearchField label={t("collections.public.search")} value={search} count={found.length} onChange={changeSearch} /></div>
                ) : (
                  <p className="text-sm text-muted-foreground" role="status">{view === "table" && active && t("filteredList.found", { count: found.length })}</p>
                )}
                <ViewToggle value={view} label={t("collections.public.view")} onChange={changeView} />
              </div>
              <FilterFields
                options={options} filters={filters} count={view === "table" || search.trim() ? null : found.length} onChange={changeFilters}
                roomTotal={countWithout(searched.map(valuesOf), filters, "room")}
                // The table has the tags and the reset button below its headings.
                hide={view === "table" ? ["tag"] : []} reset={view === "cards"}
              />
              {view === "table" ? (
                <>
                  <PublicTable
                    groups={groups.slice(0, rowsShown)} columns={shownColumns(offers.map(rowOf))} sort={sort} onSort={changeSort}
                    offers={collection.offers} requesting={requesting}
                    filters={{
                      name: search, onName: changeSearch,
                      rooms: options.room, chosenRooms: filters.room, onRooms: (room) => changeFilters({ ...filters, room }),
                      tags: options.tag, chosenTags: filters.tag, onTags: (tag) => changeFilters({ ...filters, tag }),
                      status, statusCounts: statusCounts(), onStatus: changeStatus,
                      active, onReset: reset,
                    }}
                  />
                  {groups.length > rowsShown && <ShowMore key={rowsShown} onMore={() => setRowsShown(rowsShown + ROW_STEP)} />}
                </>
              ) : (
                <>
                  <ul className="grid grid-cols-2 gap-4 empty:hidden sm:grid-cols-3 lg:grid-cols-4">
                    {cards.slice(0, shown).map((card) => {
                      const pieces = card.filter(isPiece)
                      if (pieces.length > 0) {
                        return <PublicGroupCard key={pieces[0].group} pieces={pieces} offers={collection.offers} roomOf={roomOf} requesting={requesting} />
                      }
                      const [entry] = card
                      return (
                        <PublicEntryCard
                          key={entry.id}
                          entry={entry}
                          entries={entriesOf(entry, entries)}
                          offers={collection.offers}
                          room={roomOf(entry)}
                          requesting={requesting?.(entry)}
                        />
                      )
                    })}
                  </ul>
                  {cards.length > shown && <ShowMore key={shown} onMore={() => setShown(shown + STEP)} />}
                </>
              )}
            </>
          )}
          {collection.requests && chosen.length > 0 && !formOpen && (
            <div className="sticky bottom-4 z-10 flex flex-wrap items-center gap-2 rounded-xl border bg-popover p-3 text-popover-foreground shadow-lg">
              <p className="mr-auto text-sm font-medium" role="status">{t("collections.requests.chosen", { count: chosen.length })}</p>
              <Button type="button" onClick={() => setFormOpen(true)}>{t("collections.requests.continue")}</Button>
              <Button type="button" variant="ghost" onClick={() => void askToDiscard()}>{t("visitorRequests.discard")}</Button>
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
