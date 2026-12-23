import { getCategoryLabel } from "@/utils/i18n-labels"

/** What an article can be filtered by. On public pages, null or empty also if the owner didn't release it. */
export type FilterValues = { manufacturer: string | null; category: string | null; tags: string[] }

/** What visitors can filter a public page by. Lists of uuids. */
export type ReleasedFilters = { show_manufacturer: boolean; public_categories: string[]; public_tags: string[] }
/** A category or tag, with the number of articles on the page that have it. */
export type FilterChoice = { uuid: string; name: string; count: number }
/** What the owner of a public page can release. */
export type FilterChoices = { manufacturers: number; categories: FilterChoice[]; tags: FilterChoice[] }

/** In the address of a page. Each can be there several times. */
export const FILTER_PARAMS = ["manufacturer", "type", "tag"] as const
export type FilterParam = (typeof FILTER_PARAMS)[number]
/** What was chosen, as keys. The key of "Not specified" is "". */
export type Filters = Record<FilterParam, string[]>
export type FilterOption = { key: string; name: string; count: number }

export const NO_FILTERS: Filters = { manufacturer: [], type: [], tag: [] }

const NOTHING: FilterValues = { manufacturer: null, category: null, tags: [] }

/** "Ikea" and "IKEA" are the same. */
const keyOf = (name: string | null) => (name ?? "").trim().toLowerCase()

const namesOf = (values: FilterValues, param: FilterParam) =>
  param === "tag" ? values.tags : [(param === "type" ? values.category : values.manufacturer) ?? ""]

/** The values of a kit: those of each of its articles that are on the page. The functions below take such a list per item. */
export const kitValues = (articles: FilterValues[]) => articles.length > 0 ? articles : [NOTHING]

/** Several manufacturers or types widen the choice, each tag narrows it. */
function fits(values: FilterValues, filters: Filters, param: FilterParam) {
  const keys = namesOf(values, param).map(keyOf)
  if (param === "tag") return filters.tag.every((key) => keys.includes(key))
  return filters[param].length === 0 || filters[param].includes(keys[0])
}

/** Whether the item fits all filters. One and the same article of a kit has to. */
export const matchesFilters = (item: FilterValues[], filters: Filters) =>
  item.some((values) => FILTER_PARAMS.every((param) => fits(values, filters, param)))

/** What the search also looks at. */
export const filterTexts = (item: FilterValues[]) =>
  item.flatMap(({ manufacturer, category, tags }) => [manufacturer ?? "", category ? getCategoryLabel(category) : "", ...tags])

/** The choice in the address. A value that no item on the page has is ignored, for example when it is sold out. */
export function readFilters(params: URLSearchParams, items: FilterValues[][]): Filters {
  const read = (param: FilterParam) => {
    const known = new Set(items.flat().flatMap((values) => namesOf(values, param)).map(keyOf))
    return [...new Set(params.getAll(param).map(keyOf))].filter((key) => known.has(key))
  }
  return { manufacturer: read("manufacturer"), type: read("type"), tag: read("tag") }
}

/** Put the choice into the address. A name reads better there than its key. */
export function writeFilters(params: URLSearchParams, filters: Filters, options: Record<FilterParam, FilterOption[]>) {
  for (const param of FILTER_PARAMS) {
    params.delete(param)
    for (const key of filters[param]) params.append(param, options[param].find((option) => option.key === key)?.name ?? key)
  }
}

/**
 * What can be chosen, the most frequent first and "Not specified" last. The count is the number of items with this
 * value that fit the other filters. all: every item on the page, items: the ones that are searched.
 */
function optionsFor(param: FilterParam, items: FilterValues[][], all: FilterValues[][], filters: Filters): FilterOption[] {
  const spellings = new Map<string, Map<string, number>>()
  for (const name of all.flat().flatMap((values) => namesOf(values, param))) {
    const names = spellings.get(keyOf(name)) ?? new Map<string, number>()
    spellings.set(keyOf(name), names.set(name, (names.get(name) ?? 0) + 1))
  }
  // Without any value, there is nothing to choose.
  if (![...spellings.keys()].some(Boolean)) return []
  // More tags narrow the choice, so theirs count too.
  const others = FILTER_PARAMS.filter((other) => other !== param || param === "tag")
  const counts = new Map<string, number>()
  for (const item of items) {
    const fitting = item.filter((values) => others.every((other) => fits(values, filters, other)))
    for (const key of new Set(fitting.flatMap((values) => namesOf(values, param)).map(keyOf))) counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  return [...spellings]
    .map(([key, names]) => ({ key, name: [...names].sort((a, b) => b[1] - a[1])[0][0], count: counts.get(key) ?? 0 }))
    .filter(({ key, count }) => count > 0 || filters[param].includes(key))
    .sort((a, b) => Number(!a.key) - Number(!b.key) || b.count - a.count || a.name.localeCompare(b.name))
}

/** For all filters, see optionsFor(). */
export const filterOptions = (items: FilterValues[][], all: FilterValues[][], filters: Filters): Record<FilterParam, FilterOption[]> => ({
  manufacturer: optionsFor("manufacturer", items, all, filters),
  type: optionsFor("type", items, all, filters),
  tag: optionsFor("tag", items, all, filters),
})
