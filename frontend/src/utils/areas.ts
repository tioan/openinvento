// Helpers for areas inside areas

import type { Area, InventoryEntry } from "@/utils/api/inventory"

// What it takes to put areas in order. The search filters only have this of them.
type AreaNode = Pick<Area, "uuid" | "name" | "parent">

// The area and the areas around it, from the outermost to the area itself. Areas missing from the list end the path.
function getAreaChain<T extends AreaNode>(area: T, byId: Map<string, T>) {
  const chain: T[] = []
  let node: T | undefined = area
  while (node && !chain.includes(node)) {
    chain.unshift(node)
    node = node.parent ? byId.get(node.parent) : undefined
  }
  return chain
}

// Name by name from the outside in, so every area is followed by the areas inside it.
function compareChains(first: AreaNode[], second: AreaNode[]) {
  for (let level = 0; level < Math.min(first.length, second.length); level++) {
    const order = first[level].name.localeCompare(second[level].name, undefined, { numeric: true })
      || first[level].uuid.localeCompare(second[level].uuid)
    if (order !== 0) return order
  }
  return first.length - second.length
}

/**
 * Options for a list or select of areas, sorted by path. The label is the path, for example "Space / Workshop", so
 * areas with the same name can be told apart. The depth is 0 at the top level.
 */
export function getAreaOptions<T extends AreaNode>(areas: T[]) {
  const byId = new Map(areas.map((area) => [area.uuid, area]))
  return areas
    .map((area) => ({ area, chain: getAreaChain(area, byId) }))
    .sort((first, second) => compareChains(first.chain, second.chain))
    .map(({ area, chain }) => ({ area, chain, label: chain.map((item) => item.name).join(" / "), depth: chain.length - 1 }))
}

/** The options for the parent of an area: not the area itself and nothing inside it. Without areaId, all of them. */
export function getParentAreaOptions(areas: Area[], areaId?: string) {
  return getAreaOptions(areas).filter((option) => option.chain.every((item) => item.uuid !== areaId))
}

/** What is inside an area. The entries are the area and everything below it, as listEntries({ within }) returns them. */
export function getAreaContents(areaId: string, entries: Pick<InventoryEntry, "uuid" | "type" | "parent">[]) {
  const parent = entries.find((entry) => entry.uuid === areaId)?.parent ?? null
  const inside = entries.filter((entry) => entry.uuid !== areaId)
  const count = (type: InventoryEntry["type"]) => inside.filter((entry) => entry.type === type).length
  return {
    parent,
    total: inside.length,
    areas: count("area"),
    shelves: count("shelf"),
    boxes: count("box"),
    articles: count("article"),
    // Whether what is directly in the area may move to its parent. At the top level only areas and articles can be.
    canKeep: parent !== null
      || inside.every((entry) => entry.parent !== areaId || entry.type === "area" || entry.type === "article"),
  }
}
