import { getCategoryLabel } from "@/utils/i18n-labels"

import { isUniqueName, roomLabels, type Area } from "./rooms"

/**
 * What an article can be filtered by. On public pages, null or empty also if the owner didn't release it.
 * rooms: the ids of the released areas it is in, see roomsOf().
 */
export type FilterValues = { manufacturer: string | null; category: string | null; tags: string[]; rooms?: string[] }

/** What visitors can filter a public page by. Lists of uuids. */
export type ReleasedFilters = { show_manufacturer: boolean; public_categories: string[]; public_tags: string[]; public_areas: string[] }
/** A category or tag, with the number of articles on the page that have it. */
export type FilterChoice = { uuid: string; name: string; count: number }
/** An area, with the one directly above it. */
export type AreaChoice = FilterChoice & { parent: string | null }
/** What the owner of a public page can release. */
export type FilterChoices = { manufacturers: number; categories: FilterChoice[]; tags: FilterChoice[]; areas: AreaChoice[] }

/**
 * The choice after a click on the box at index of a list of checkboxes. depth: only in a tree, listed depth first.
 * Shift on a box with others below it ticks those, not the box itself, or takes them back if they all are ticked.
 * Shift elsewhere gives everything since the last click the state of the box.
 */
export function tick(choices: { uuid: string; depth?: number }[], chosen: string[], index: number, checked: boolean, shift: boolean, last: number | null): string[] {
  const depth = choices[index].depth ?? 0
  const next = choices.findIndex((choice, at) => at > index && (choice.depth ?? 0) <= depth)
  const below = choices.slice(index + 1, next < 0 ? choices.length : next).map(({ uuid }) => uuid)
  let range = [choices[index].uuid]
  let state = checked
  if (shift && below.length > 0) {
    range = below
    state = !below.every((uuid) => chosen.includes(uuid))
  } else if (shift && last !== null) {
    range = choices.slice(Math.min(last, index), Math.max(last, index) + 1).map(({ uuid }) => uuid)
  }
  const others = chosen.filter((uuid) => !range.includes(uuid))
  return state ? [...others, ...range] : others
}

/** The filters by a value of the article. A list without rooms has only these. */
export const VALUE_PARAMS = ["manufacturer", "type", "tag"] as const
/** In the address of a page. Each can be there several times. */
export const FILTER_PARAMS = ["room", ...VALUE_PARAMS] as const
export type FilterParam = (typeof FILTER_PARAMS)[number]
/** What was chosen, as keys. The key of "Not specified" is "". */
export type Filters = Record<FilterParam, string[]>
// value: what the address says for it, if not the name.
export type FilterOption = { key: string; name: string; count: number; value?: string }

export const NO_FILTERS: Filters = { room: [], manufacturer: [], type: [], tag: [] }

const NOTHING: FilterValues = { manufacturer: null, category: null, tags: [], rooms: [] }

/** "Ikea" and "IKEA" are the same. */
const keyOf = (name: string | null) => (name ?? "").trim().toLowerCase()

const namesOf = (values: FilterValues, param: FilterParam) =>
  param === "room" ? values.rooms ?? []
    : param === "tag" ? values.tags
      : [(param === "type" ? values.category : values.manufacturer) ?? ""]

/** The values of a kit: those of each of its articles that are on the page. The functions below take such a list per item. */
export const kitValues = (articles: FilterValues[]) => articles.length > 0 ? articles : [NOTHING]

/** Several rooms, manufacturers or types widen the choice, each tag narrows it. */
function fits(values: FilterValues, filters: Filters, param: FilterParam) {
  const keys = namesOf(values, param).map(keyOf)
  if (param === "tag") return filters.tag.every((key) => keys.includes(key))
  return filters[param].length === 0 || keys.some((key) => filters[param].includes(key))
}

/** Whether the item fits all filters. One and the same article of a kit has to. */
export const matchesFilters = (item: FilterValues[], filters: Filters) =>
  item.some((values) => FILTER_PARAMS.every((param) => fits(values, filters, param)))

/** How many items fit all filters but this one, for the button that takes it back. */
export const countWithout = (items: FilterValues[][], filters: Filters, without: FilterParam) =>
  items.filter((item) => item.some((values) => FILTER_PARAMS.every((param) => param === without || fits(values, filters, param)))).length

/** What the search also looks at. */
export const filterTexts = (item: FilterValues[]) =>
  item.flatMap(({ manufacturer, category, tags }) => [manufacturer ?? "", category ? getCategoryLabel(category) : "", ...tags])

/** A room is in the address by its name, or by its id if the name isn't unique. */
function readRooms(params: URLSearchParams, items: FilterValues[][], areas: Area[]) {
  const known = new Set(items.flat().flatMap((values) => values.rooms ?? []))
  const found = params.getAll("room").flatMap((value) => {
    if (known.has(keyOf(value))) return [keyOf(value)]
    const named = areas.filter((area) => keyOf(area.name) === keyOf(value))
    return named.length === 1 && known.has(named[0].id) ? [named[0].id] : []
  })
  return [...new Set(found)]
}

/** The choice in the address. A value that no item on the page has is ignored, for example when it is sold out. */
export function readFilters(params: URLSearchParams, items: FilterValues[][], areas: Area[] = []): Filters {
  const read = (param: FilterParam) => {
    const known = new Set(items.flat().flatMap((values) => namesOf(values, param)).map(keyOf))
    return [...new Set(params.getAll(param).map(keyOf))].filter((key) => known.has(key))
  }
  return { room: readRooms(params, items, areas), manufacturer: read("manufacturer"), type: read("type"), tag: read("tag") }
}

/** Put the choice into the address. A name reads better there than its key. */
export function writeFilters(params: URLSearchParams, filters: Filters, options: Record<FilterParam, FilterOption[]>) {
  for (const param of FILTER_PARAMS) {
    params.delete(param)
    for (const key of filters[param]) {
      const option = options[param].find((other) => other.key === key)
      params.append(param, option?.value ?? option?.name ?? key)
    }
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

/** The rooms in the order of the page, which is that of the tree. Counted like the other options. */
function roomOptions(items: FilterValues[][], filters: Filters, areas: Area[]): FilterOption[] {
  const labels = roomLabels(areas)
  return areas
    .map((area) => ({
      key: area.id,
      name: labels.get(area.id) ?? area.name,
      value: isUniqueName(area, areas) ? area.name : area.id,
      count: countWithout(items.map((item) => item.filter((values) => values.rooms?.includes(area.id))), filters, "room"),
    }))
    .filter(({ key, count }) => count > 0 || filters.room.includes(key))
}

/** For all filters, see optionsFor(). */
export const filterOptions = (items: FilterValues[][], all: FilterValues[][], filters: Filters, areas: Area[] = []): Record<FilterParam, FilterOption[]> => ({
  room: roomOptions(items, filters, areas),
  manufacturer: optionsFor("manufacturer", items, all, filters),
  type: optionsFor("type", items, all, filters),
  tag: optionsFor("tag", items, all, filters),
})
