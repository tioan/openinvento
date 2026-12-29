import { ALL_INVENTORIES } from "@/utils/entry-search"
import type { SavedFilter } from "@/utils/api/inventory"

export const SAVED_FILTERS_CHANGED_EVENT = "openinvento:saved-filters-changed"

/** What is stored of the address of the search page. The inventory is stored apart, except for a search in all of them. */
export function queryToSave(page: URLSearchParams) {
  const query = new URLSearchParams(page)
  if (query.get("inventory") !== ALL_INVENTORIES) query.delete("inventory")
  return query.toString()
}

export function savedFilterPath({ query, inventory }: Pick<SavedFilter, "query" | "inventory">) {
  const params = new URLSearchParams(query)
  if (!params.has("inventory")) params.set("inventory", inventory)
  return `/app/search?${params.toString()}`
}
