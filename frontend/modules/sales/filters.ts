import { getCategoryLabel } from "@/utils/i18n-labels"

import type { PublicArticle, PublicKit } from "./api"

type Item = PublicArticle | PublicKit
type Values = Pick<PublicArticle, "manufacturer" | "category" | "tags">

/** In the address of the public page. Each can be there several times. */
export const FILTER_PARAMS = ["manufacturer", "type", "tag"] as const
export type FilterParam = (typeof FILTER_PARAMS)[number]
/** What the visitor chose, as keys. The key of "Not specified" is "". */
export type Filters = Record<FilterParam, string[]>
export type FilterOption = { key: string; name: string; count: number }

const NOTHING: Values = { manufacturer: null, category: null, tags: [] }

/** "Ikea" and "IKEA" are the same. */
const keyOf = (name: string | null) => (name ?? "").trim().toLowerCase()

const namesOf = (values: Values, param: FilterParam) =>
  param === "tag" ? values.tags : [(param === "type" ? values.category : values.manufacturer) ?? ""]

/** The values of an article, or of each article of a kit that is on the page. */
function valuesOf(item: Item, articles: PublicArticle[]): Values[] {
  if (!("items" in item)) return [item]
  const found = item.items.flatMap(({ offer }) => articles.find(({ id }) => id === offer) ?? [])
  return found.length > 0 ? found : [NOTHING]
}

/** Several manufacturers or types widen the choice, each tag narrows it. */
function fits(values: Values, filters: Filters, param: FilterParam) {
  const keys = namesOf(values, param).map(keyOf)
  if (param === "tag") return filters.tag.every((key) => keys.includes(key))
  return filters[param].length === 0 || filters[param].includes(keys[0])
}

/** Whether the item fits all filters. One and the same article of a kit has to. */
export const matchesFilters = (item: Item, articles: PublicArticle[], filters: Filters) =>
  valuesOf(item, articles).some((values) => FILTER_PARAMS.every((param) => fits(values, filters, param)))

/** What the search also looks at. */
export const filterTexts = (item: Item, articles: PublicArticle[]) =>
  valuesOf(item, articles).flatMap(({ manufacturer, category, tags }) => [manufacturer ?? "", category ? getCategoryLabel(category) : "", ...tags])

/** The choice in the address. A value that nothing on the page has is ignored, for example when it is sold out. */
export function readFilters(params: URLSearchParams, articles: PublicArticle[], kits: PublicKit[]): Filters {
  const all = [...articles, ...kits].flatMap((item) => valuesOf(item, articles))
  const read = (param: FilterParam) => {
    const known = new Set(all.flatMap((values) => namesOf(values, param)).map(keyOf))
    return [...new Set(params.getAll(param).map(keyOf))].filter((key) => known.has(key))
  }
  return { manufacturer: read("manufacturer"), type: read("type"), tag: read("tag") }
}

/**
 * What can be chosen, the most frequent first and "Not specified" last. The count is the number of items with this
 * value that fit the other filters. all: every item on the page, items: the ones that are searched.
 */
export function filterOptions(param: FilterParam, items: Item[], all: Item[], articles: PublicArticle[], filters: Filters): FilterOption[] {
  const spellings = new Map<string, Map<string, number>>()
  for (const name of all.flatMap((item) => valuesOf(item, articles)).flatMap((values) => namesOf(values, param))) {
    const names = spellings.get(keyOf(name)) ?? new Map<string, number>()
    spellings.set(keyOf(name), names.set(name, (names.get(name) ?? 0) + 1))
  }
  // Without any value, there is nothing to choose.
  if (![...spellings.keys()].some(Boolean)) return []
  // More tags narrow the choice, so theirs count too.
  const others = FILTER_PARAMS.filter((other) => other !== param || param === "tag")
  const counts = new Map<string, number>()
  for (const item of items) {
    const fitting = valuesOf(item, articles).filter((values) => others.every((other) => fits(values, filters, other)))
    for (const key of new Set(fitting.flatMap((values) => namesOf(values, param)).map(keyOf))) counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  return [...spellings]
    .map(([key, names]) => ({ key, name: [...names].sort((a, b) => b[1] - a[1])[0][0], count: counts.get(key) ?? 0 }))
    .filter(({ key, count }) => count > 0 || filters[param].includes(key))
    .sort((a, b) => Number(!a.key) - Number(!b.key) || b.count - a.count || a.name.localeCompare(b.name))
}
