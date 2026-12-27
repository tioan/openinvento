import { useEffect, useId, useState, type ComponentProps, type FormEvent, type ReactNode } from "react"
import { BookmarkIcon, DownloadIcon, LoaderCircle, Search, SlidersHorizontalIcon } from "lucide-react"
import { useTranslation } from "react-i18next"
import { useNavigate, useSearchParams } from "react-router"

import FilterFields from "@/components/filtered-list/FilterFields"
import ShowMore from "@/components/filtered-list/ShowMore"
import { FILTER_PARAMS, writeFilters, type FilterOption, type FilterParam, type Filters } from "@/components/filtered-list/filters"
import { EntrySelection } from "@/components/inventory/EntrySelection"
import { ColumnChooser, EntryTable } from "@/components/inventory/EntryTable"
import MoreFilters from "@/components/inventory/MoreFilters"
import { SavedFilterDialog } from "@/components/inventory/SavedFilterDialog"
import { AreaCard, ArticleCard, BoxCard, ShelfCard } from "@/components/inventory/entity-cards"
import { InventoryViewToggle } from "@/components/inventory/view-mode"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useEntrySearch } from "@/hooks/use-entry-search"
import { useSearchFilters } from "@/hooks/use-search-filters"
import { entryListClass } from "@/hooks/use-inventory-view-mode"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { useTableColumns } from "@/hooks/use-table-columns"
import BaseScreen from "@/layouts/BaseScreen"
import { inventoryApi, setSelectedInventory, type SearchResult } from "@/utils/api/inventory"
import { ALL_INVENTORIES, API_NAMES, isSearch, moreFilters, removeMoreFilters, searchRequest, searchView, type SearchView } from "@/utils/entry-search"
import { ENTRY_STATUSES } from "@/utils/entry-status"
import { openInventoryOfEntry } from "@/utils/scan-code"
import { queryToSave } from "@/utils/saved-filters"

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

  const view = searchView(searchParams)
  const table = view === "table"
  const { columns, setColumns } = useTableColumns()
  const fieldColumns = useSearchFilters(table ? inventory : null).filters?.columns ?? []
  const [exporting, setExporting] = useState(false)
  const [saving, setSaving] = useState(false)
  // The inventory in whose sidebar the filter is. For a search in all of them, it's the selected one.
  const savedIn = inventory === ALL_INVENTORIES ? selectedInventoryUuid : inventory

  const request = inventory === null ? null : searchRequest(searchParams, inventory, columns)
  const { found, error, loading, loadMore, loadAll } = useEntrySearch(request)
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
        status: entry.status, status_on: entry.status_on, archived: entry.archived,
        // A single match is what was looked for, so the page marks it.
        serial_number: entry.serial_numbers.length === 1 ? entry.serial_numbers[0] : undefined,
      })
      if (!target) return
      if (target.inventoryChanged) window.location.assign(target.path)
      else await navigate(target.path)
    } catch (reason) {
      setOpenError(reason instanceof Error ? reason.message : t("search.errors.search"))
    }
  }

  async function exportResults() {
    if (!request) return
    setExporting(true)
    setOpenError("")
    try {
      const exported = new URLSearchParams(request)
      exported.delete("columns")
      for (const column of ["name", ...columns]) exported.append("columns", column)
      await inventoryApi.exportSearch(exported.toString())
    } catch (reason) {
      setOpenError(reason instanceof Error ? reason.message : t("search.errors.search"))
    } finally {
      setExporting(false)
    }
  }

  function changeView(next: SearchView) {
    change((params) => {
      if (next === "grid") params.delete("view")
      else params.set("view", next)
      // Only the table can show or change it.
      if (next !== "table") params.delete("sort")
    })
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
            {!loading && found.archived > 0 && (
              <Button type="button" variant="link" className="h-auto p-0 whitespace-normal" onClick={() => change((params) => {
                for (const status of ENTRY_STATUSES) params.append("status", status)
              })}>{t("entryStatus.archivedMatch", { count: found.archived })}</Button>
            )}
            <div className="flex flex-wrap items-center gap-2 sm:ml-auto">
              {searches && <Button type="button" variant="outline" onClick={() => setSaving(true)}><BookmarkIcon />{t("search.saved.save")}</Button>}
              {table && <ColumnChooser columns={columns} fields={fieldColumns} onChange={setColumns} />}
              {table && (
                // The search API needs something to search for, or it would export everything by mistake.
                <Button type="button" variant="outline" disabled={exporting || loading || !searches || found.count === 0} title={searches ? undefined : t("search.table.exportHint")} onClick={() => void exportResults()}>
                  <DownloadIcon />{t("search.table.export")}
                </Button>
              )}
              <InventoryViewToggle
                viewMode={view} onTable={() => changeView("table")}
                setViewMode={(mode) => changeView(mode === "compact" ? "list" : mode)}
              />
            </div>
          </div>
          <div id={moreId} hidden={!moreOpen}>
            {moreOpen && inventory && <MoreFilters params={searchParams} inventory={inventory} inventories={inventories} types={found.filters.type} statuses={found.filters.status} onChange={change} />}
          </div>
          {/* The actions work with the places, tags and fields of the open inventory. */}
          {inventory !== selectedInventoryUuid && found.count > 0 && <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            {t(inventory === ALL_INVENTORIES ? "search.selection.all" : "search.selection.other")}
            {inventory && inventory !== ALL_INVENTORIES && (
              <Button type="button" variant="outline" size="sm" onClick={() => {
                setSelectedInventory(inventory)
                // The mounted layout only loads the selected inventory on load, like the inventory switcher.
                window.location.reload()
              }}>{t("search.selection.open", { name: inventories.find(({ uuid }) => uuid === inventory)?.name })}</Button>
            )}
          </p>}
          <Results key={inventory} entries={found.results} selection={inventory === selectedInventoryUuid ? { count: found.count, loadAll } : null}>
            {found.results.length === 0 ? (
              <p className="mt-4 text-center text-sm text-muted-foreground">{t("search.empty")}</p>
            ) : table ? (
              <div className={`min-w-0 transition-opacity ${loading ? "opacity-60" : ""}`}>
                <EntryTable
                  entries={found.results} columns={columns} fields={fieldColumns} sort={searchParams.get("sort") ?? ""} onOpen={(entry) => void open(entry)}
                  onSort={(sort) => change((params) => { if (sort) params.set("sort", sort); else params.delete("sort") })}
                />
              </div>
            ) : (
              <ul className={`${entryListClass(view)} transition-opacity ${loading ? "opacity-60" : ""}`}>
                {found.results.map((entry) => (
                  <li key={entry.uuid} className="min-w-0">
                    <ResultCard
                      entry={entry} view={view} onOpen={() => void open(entry)}
                      inventoryName={inventory === ALL_INVENTORIES ? inventories.find(({ uuid }) => uuid === entry.inventory)?.name : undefined}
                    />
                  </li>
                ))}
              </ul>
            )}
            {!loading && !error && found.results.length < found.count && (
              <ShowMore key={`${found.request} ${found.results.length}`} onMore={loadMore} />
            )}
          </Results>
        </div>
      )}
      {saving && savedIn && (
        <SavedFilterDialog
          inventory={savedIn} query={queryToSave(searchParams)} onClose={() => setSaving(false)}
          inventoryName={inventories.find(({ uuid }) => uuid === savedIn)?.name ?? ""}
        />
      )}
    </BaseScreen>
  )
}

/** The results, which can be selected if they are of the open inventory. */
function Results({ entries, selection, children }: { entries: SearchResult[]; selection: ComponentProps<typeof EntrySelection>["found"] | null; children: ReactNode }) {
  return (
    <div className="grid min-w-0 justify-items-stretch gap-6">
      {selection ? <EntrySelection entries={entries} found={selection} places>{children}</EntrySelection> : children}
    </div>
  )
}

function ResultCard({ entry, view, inventoryName, onOpen }: { entry: SearchResult; view: Exclude<SearchView, "table">; inventoryName?: string; onOpen: () => void }) {
  const { t } = useTranslation()
  const place = entry.columns?.location
  const subtitle = [
    view === "gallery" ? typeof place === "string" && place : entry.identifier,
    entry.type === "article" ? t("search.quantity", { count: entry.quantity ?? 0 }) : t(`search.types.${entry.type}`),
    entry.serial_numbers.length > 0 && t("search.serialNumbers", {
      numbers: entry.serial_numbers
        .map((found) => found.gone ? `${found.serial_number} (${t("articles.pieces.noLongerInStock")})` : found.serial_number)
        .join(", "),
    }),
    inventoryName,
  ].filter(Boolean).join(" · ")
  if (entry.type === "article") {
    return <ArticleCard uuid={entry.uuid} viewMode={view} name={entry.name} subtitle={subtitle} articleIcon={entry.icon} articleImage={entry.image} status={entry.status} onOpen={onOpen} />
  }
  const Card = { area: AreaCard, shelf: ShelfCard, box: BoxCard }[entry.type]
  return <Card uuid={entry.uuid} viewMode={view} name={entry.name} subtitle={subtitle} status={entry.status} onOpen={onOpen} />
}
