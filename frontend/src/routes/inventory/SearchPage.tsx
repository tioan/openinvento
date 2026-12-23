import { useEffect, useId, useState, type FormEvent } from "react"
import { LoaderCircle, Search, SlidersHorizontalIcon } from "lucide-react"
import { useTranslation } from "react-i18next"
import { useNavigate, useSearchParams } from "react-router"

import FilterFields from "@/components/filtered-list/FilterFields"
import ShowMore from "@/components/filtered-list/ShowMore"
import { FILTER_PARAMS, writeFilters, type FilterOption, type FilterParam, type Filters } from "@/components/filtered-list/filters"
import MoreFilters from "@/components/inventory/MoreFilters"
import { AreaCard, ArticleCard, BoxCard, ShelfCard } from "@/components/inventory/entity-cards"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useEntrySearch } from "@/hooks/use-entry-search"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import type { SearchResult } from "@/utils/api/inventory"
import { ALL_INVENTORIES, API_NAMES, isSearch, moreFilters, removeMoreFilters, searchRequest } from "@/utils/entry-search"
import { openInventoryOfEntry } from "@/utils/scan-code"

/** Searches and filters entries. Everything that was chosen is in the address, so a search can be bookmarked or sent. */
export default function SearchPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const { inventories, selectedInventoryUuid } = useSelectedInventory()
  const text = searchParams.get("q")?.trim() ?? ""
  const [draft, setDraft] = useState(text)
  // The field follows the address, for example after going back.
  const [followedText, setFollowedText] = useState(text)
  if (followedText !== text) {
    setFollowedText(text)
    setDraft(text)
  }

  const named = searchParams.get("inventory")
  const isKnown = named === ALL_INVENTORIES || inventories.some(({ uuid }) => uuid === named)
  const inventory = inventories.length === 0 ? null : isKnown ? named : selectedInventoryUuid
  const filters = Object.fromEntries(
    FILTER_PARAMS.map((param) => [param, [...new Set(searchParams.getAll(param).map((name) => name.trim().toLowerCase()))]]),
  ) as Filters
  const chosenMore = moreFilters(searchParams).size
  // Opens when the address brings filters, and stays open when they are reset.
  const [moreOpen, setMoreOpen] = useState(chosenMore > 0)
  const [hadMore, setHadMore] = useState(chosenMore > 0)
  if (hadMore !== chosenMore > 0) {
    setHadMore(chosenMore > 0)
    if (chosenMore > 0) setMoreOpen(true)
  }
  const moreId = useId()

  const request = inventory === null ? null : searchRequest(searchParams, inventory)
  const { found, error, loading, loadMore } = useEntrySearch(request)
  const options = Object.fromEntries(
    FILTER_PARAMS.map((param) => [param, found?.filters[API_NAMES[param]] ?? []]),
  ) as Record<FilterParam, FilterOption[]>
  const [openError, setOpenError] = useState("")

  const searches = isSearch(searchParams)
  // Whoever opens the link of a search may have selected another inventory.
  useEffect(() => {
    if (!searches || !inventory || named === inventory) return
    setSearchParams((current) => {
      const next = new URLSearchParams(current)
      next.set("inventory", inventory)
      return next
    }, { replace: true })
  }, [inventory, searches, named, setSearchParams])

  function change(update: (params: URLSearchParams) => void) {
    const next = new URLSearchParams(searchParams)
    update(next)
    setOpenError("")
    setSearchParams(next)
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    change((params) => {
      if (draft.trim()) params.set("q", draft.trim())
      else params.delete("q")
    })
  }

  async function open(entry: SearchResult) {
    try {
      const target = await openInventoryOfEntry({
        uuid: entry.uuid, identifier: entry.identifier, name: entry.name, type: entry.type,
        inventory: { uuid: entry.inventory, name: "" }, matched_by: "identifier",
      })
      if (!target) return
      if (target.inventoryChanged) window.location.assign(target.path)
      else await navigate(target.path)
    } catch (reason) {
      setOpenError(reason instanceof Error ? reason.message : t("search.errors.search"))
    }
  }

  const message = openError || error
  return (
    <BaseScreen title={t("search.searchTitle")} description={t("search.searchDescription")}>
      <form onSubmit={submit} className="flex flex-col gap-3 sm:flex-row">
        <div className="relative min-w-0 flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            type="search"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder={t("search.placeholder")}
            aria-label={t("search.placeholder")}
            className="h-10 pl-9"
            disabled={inventories.length === 0}
          />
        </div>
        {inventories.length > 1 && (
          <select
            value={inventory ?? ""}
            onChange={(event) => change((params) => {
              params.set("inventory", event.target.value)
              // An area, for example, only exists in one of them.
              removeMoreFilters(params)
            })}
            className="h-10 rounded-lg border bg-background px-3 text-sm"
            aria-label={t("search.inventory")}
          >
            <option value={ALL_INVENTORIES}>{t("search.allInventories")}</option>
            {inventories.map(({ uuid, name }) => <option key={uuid} value={uuid}>{name}</option>)}
          </select>
        )}
        <Button type="submit" className="h-10" disabled={!inventory}>
          {loading ? <LoaderCircle className="animate-spin" /> : <Search />}
          {t("search.submit")}
        </Button>
      </form>

      {message && <p role="alert" className="mt-4 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{message}</p>}
      {inventories.length === 0 ? (
        <p className="mt-10 text-center text-sm text-muted-foreground">{t("search.noInventory")}</p>
      ) : !found ? (
        loading && <p className="mt-10 text-center text-sm text-muted-foreground">{t("search.loading")}</p>
      ) : (
        <div className="mt-6 grid gap-6" aria-busy={loading}>
          <FilterFields
            options={options} filters={filters} count={null} typeLabel={t("search.category")}
            onChange={(next) => change((params) => writeFilters(params, next, options))}
          />
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
            <Button type="button" variant="outline" aria-expanded={moreOpen} aria-controls={moreId} onClick={() => setMoreOpen(!moreOpen)}>
              <SlidersHorizontalIcon />{chosenMore > 0 ? `${t("search.more.title")} (${chosenMore})` : t("search.more.title")}
            </Button>
            <p className="text-muted-foreground" role="status">{!loading && t("filteredList.found", { count: found.count })}</p>
          </div>
          <div id={moreId} hidden={!moreOpen}>
            {moreOpen && inventory && <MoreFilters params={searchParams} inventory={inventory} inventories={inventories} types={found.filters.type} onChange={change} />}
          </div>
          {found.results.length === 0 ? (
            <p className="mt-4 text-center text-sm text-muted-foreground">{t("search.empty")}</p>
          ) : (
            <ul className={`grid grid-cols-1 gap-3 transition-opacity sm:grid-cols-2 lg:grid-cols-3 ${loading ? "opacity-60" : ""}`}>
              {found.results.map((entry) => (
                <li key={entry.uuid} className="min-w-0">
                  <ResultCard
                    entry={entry} onOpen={() => void open(entry)}
                    inventoryName={inventory === ALL_INVENTORIES ? inventories.find(({ uuid }) => uuid === entry.inventory)?.name : undefined}
                  />
                </li>
              ))}
            </ul>
          )}
          {!loading && !error && found.results.length < found.count && (
            <ShowMore key={`${found.request} ${found.results.length}`} onMore={loadMore} />
          )}
        </div>
      )}
    </BaseScreen>
  )
}

function ResultCard({ entry, inventoryName, onOpen }: { entry: SearchResult; inventoryName?: string; onOpen: () => void }) {
  const { t } = useTranslation()
  const subtitle = [
    entry.identifier,
    entry.type === "article" ? t("search.quantity", { count: entry.quantity ?? 0 }) : t(`search.types.${entry.type}`),
    inventoryName,
  ].filter(Boolean).join(" · ")
  if (entry.type === "article") {
    return <ArticleCard name={entry.name} subtitle={subtitle} articleIcon={entry.icon} articleImage={entry.image} onOpen={onOpen} />
  }
  const Card = { area: AreaCard, shelf: ShelfCard, box: BoxCard }[entry.type]
  return <Card name={entry.name} subtitle={subtitle} onOpen={onOpen} />
}
