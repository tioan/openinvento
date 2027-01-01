import { useId, useState } from "react"
import { useTranslation } from "react-i18next"
import { FunnelIcon, SearchIcon } from "lucide-react"

import FilterFields from "@/components/filtered-list/FilterFields"
import { FILTER_PARAMS } from "@/components/filtered-list/filters"
import { SEARCH_FROM } from "@/components/filtered-list/search"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { EntryListFilterState } from "@/hooks/use-entry-list-filter"

/** The search field of a list of entries, and its filters behind a button. Short lists don't have it. */
export function EntryListFilter({ state }: { state: EntryListFilterState }) {
  const { t } = useTranslation()
  const id = useId()
  const chosen = FILTER_PARAMS.reduce((sum, param) => sum + state.filters[param].length, 0)
  // Opens when the address brings filters, and stays open when they are reset.
  const [open, setOpen] = useState(chosen > 0)
  const [hadChosen, setHadChosen] = useState(chosen > 0)
  if (hadChosen !== chosen > 0) {
    setHadChosen(chosen > 0)
    if (chosen > 0) setOpen(true)
  }
  if (state.total < SEARCH_FROM && !state.active) return null

  const hasFilters = FILTER_PARAMS.some((param) => state.options[param].length > 0)
  return (
    <div className="mb-6 grid gap-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <div className="relative w-full min-w-0 sm:max-w-sm sm:flex-1">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            type="search" className="pl-8" value={state.text} placeholder={t("search.placeholder")} aria-label={t("search.placeholder")}
            onChange={(event) => state.setText(event.target.value)}
          />
        </div>
        {hasFilters && (
          <Button type="button" variant="outline" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
            <FunnelIcon />{chosen > 0 ? `${t("filteredList.label")} (${chosen})` : t("filteredList.label")}
          </Button>
        )}
        <p className="text-muted-foreground" role="status">{state.active && t("filteredList.found", { count: state.found.size })}</p>
      </div>
      <div id={id} hidden={!open || !hasFilters} className="rounded-xl border p-4">
        <FilterFields options={state.options} filters={state.filters} count={null} typeLabel={t("search.category")} onChange={state.setFilters} />
      </div>
    </div>
  )
}
