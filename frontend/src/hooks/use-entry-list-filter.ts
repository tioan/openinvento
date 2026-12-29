import { useEffect, useState } from "react"
import { useSearchParams } from "react-router"

import { FILTER_PARAMS, filterOptions, matchesFilters, readFilters, writeFilters, type Filters, type FilterValues } from "@/components/filtered-list/filters"
import { matches } from "@/components/filtered-list/search"
import { inventoryApi, type InventoryEntry } from "@/utils/api/inventory"

const textOf = (value: unknown) => typeof value === "string" ? value.trim().replace(/\s+/g, " ") : ""

function filterValues(entry: InventoryEntry, categories: Map<string, string>): FilterValues {
  return {
    // A field of the category comes after the global one with the same key.
    manufacturer: textOf(shownValues(entry).findLast(({ key }) => key === "manufacturer")?.value) || null,
    category: (entry.category && categories.get(entry.category)) || null,
    tags: (entry.tags ?? []).map(({ name }) => name),
  }
}

/** The values of the fields that the page of the entry shows, those of its category last. */
function shownValues(entry: InventoryEntry) {
  const fields = [...entry.category_fields ?? []].sort((a, b) => Number(a.category !== null) - Number(b.category !== null))
  return fields.flatMap((field) => {
    const found = entry.field_values?.find((value) => value.field === field.uuid)
    return found ? [{ key: field.key, type: field.field_type, value: found.value }] : []
  })
}

/** What the search looks at, the same as the search page. */
const searchTexts = (entry: InventoryEntry) => [
  entry.name, entry.description ?? "", entry.identifier, entry.label_code ?? "",
  ...(entry.barcodes ?? []).map(({ value }) => value),
  ...shownValues(entry).filter(({ type }) => type === "text" || type === "barcode").map(({ value }) => textOf(value)),
]

/**
 * Searches and filters a list of entries that a page has already loaded. The choice is in the address, so it is still
 * there after going back from an entry.
 */
export function useEntryListFilter(entries: InventoryEntry[]) {
  const [params, setParams] = useSearchParams()
  const [categories, setCategories] = useState<Map<string, string>>(new Map())
  const hasCategories = entries.some(({ category }) => category)
  useEffect(() => {
    if (!hasCategories) return
    let active = true
    // Without the names, there is just no filter by category.
    inventoryApi.listCategories().then(
      (found) => { if (active) setCategories(new Map(found.map(({ uuid, name }) => [uuid, name]))) },
      () => undefined,
    )
    return () => { active = false }
  }, [hasCategories])

  const text = params.get("q") ?? ""
  const items = entries.map((entry) => [filterValues(entry, categories)])
  const filters = readFilters(params, items)
  const searched = entries.map((entry) => !text.trim() || matches(text.trim(), searchTexts(entry)))
  const options = filterOptions(items.filter((_, index) => searched[index]), items, filters)
  const found = new Set(entries.filter((_, index) => searched[index] && matchesFilters(items[index], filters)).map(({ uuid }) => uuid))

  const change = (update: (next: URLSearchParams) => void) => setParams((current) => {
    const next = new URLSearchParams(current)
    update(next)
    return next
  }, { replace: true })

  return {
    text, filters, options, found,
    total: entries.length,
    active: text.trim() !== "" || FILTER_PARAMS.some((param) => filters[param].length > 0),
    setText: (value: string) => change((next) => { if (value) next.set("q", value); else next.delete("q") }),
    setFilters: (value: Filters) => change((next) => writeFilters(next, value, options)),
  }
}

export type EntryListFilterState = ReturnType<typeof useEntryListFilter>

/** The found entries and everything they are in, so that a page can still show where they are. */
export function withAncestors(entries: InventoryEntry[], found: Set<string>) {
  const parents = new Map(entries.map(({ uuid, parent }) => [uuid, parent]))
  const shown = new Set(found)
  for (const uuid of found) {
    for (let parent = parents.get(uuid); parent && !shown.has(parent); parent = parents.get(parent)) shown.add(parent)
  }
  return shown
}
