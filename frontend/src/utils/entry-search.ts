import { FILTER_PARAMS, type FilterParam } from "@/components/filtered-list/filters"

// The address of the search page has everything that was chosen. Its names are those of the search API, except that
// "type" is the category, like on the public pages with the same filters, "kind" the type of entry, and the filters of
// modules start with "module.".

export const ALL_INVENTORIES = "all"

export const API_NAMES: Record<FilterParam, "manufacturer" | "category" | "tag"> = { manufacturer: "manufacturer", type: "category", tag: "tag" }

const isMoreFilter = (name: string) => ["kind", "status", "within", "place", "stock", "image", "attachment"].includes(name) || /^(field|module|created|updated|quantity)\./.test(name)

/** The names of the chosen filters that have no counts. From and to are one filter. */
export const moreFilters = (page: URLSearchParams) =>
  new Set([...page].filter(([name, value]) => value && isMoreFilter(name)).map(([name]) => name.replace(/^(field\..+|created|updated|quantity)\.\w+$/, "$1")))

export function removeMoreFilters(page: URLSearchParams) {
  for (const name of new Set(page.keys())) if (isMoreFilter(name)) page.delete(name)
}

export const isSearch = (page: URLSearchParams) =>
  Boolean(page.get("q")?.trim()) || FILTER_PARAMS.some((param) => page.has(param)) || moreFilters(page).size > 0

export type SearchView = "grid" | "list" | "gallery" | "table"

export function searchView(page: URLSearchParams): SearchView {
  const view = page.get("view")
  return view === "list" || view === "gallery" || view === "table" ? view : "grid"
}

/** The parameters of the search API for an address of the search page. The columns are those of the table. */
export function searchRequest(page: URLSearchParams, inventory: string, columns: string[]) {
  const request = new URLSearchParams({ inventory })
  const text = page.get("q")?.trim()
  if (text) request.set("q", text)
  for (const param of FILTER_PARAMS) for (const name of page.getAll(param)) request.append(API_NAMES[param], name)
  for (const [name, value] of page) {
    if (value && isMoreFilter(name)) request.append(name === "kind" ? "type" : name.replace(/^module\./, ""), value)
  }
  const view = searchView(page)
  // It shows where things are instead of their codes.
  if (view === "gallery") request.append("columns", "location")
  if (view === "table") {
    const sort = page.get("sort")
    if (sort) request.set("sort", sort)
    for (const column of columns) request.append("columns", column)
  }
  return request.toString()
}
