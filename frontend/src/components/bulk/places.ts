import type { EntryType } from "@/slots/slot-manager"
import { inventoryApi, type InventoryEntry } from "@/utils/api/inventory"

export type Place = Pick<InventoryEntry, "uuid" | "name" | "type" | "parent">

/** Where entries of a type can be (INVENTORY_ENTRY_TYPE_CONFIG in the backend). Articles can also have no place. */
const PLACES: Record<EntryType, EntryType[]> = {
  area: ["area"],
  shelf: ["area"],
  box: ["area", "shelf", "box"],
  article: ["area", "shelf", "box"],
}

/** All places of the open inventory. */
export const loadPlaces = async (): Promise<Place[]> =>
  (await Promise.all([inventoryApi.listAreas(), inventoryApi.listShelves(), inventoryApi.listBoxes()])).flat()

/** The place and those it is in, from the outside in. */
function chainOf(place: Place, byId: Map<string, Place>) {
  const chain: Place[] = []
  let node: Place | undefined = place
  while (node && !chain.includes(node)) {
    chain.unshift(node)
    node = node.parent ? byId.get(node.parent) : undefined
  }
  return chain
}

/** The places where entries of all these types can be, with what they are in. Nothing can go into what is `moving`. */
export function placeOptions(places: Place[], types: EntryType[], moving: ReadonlySet<string> = new Set()) {
  const byId = new Map(places.map((place) => [place.uuid, place]))
  return places
    .filter(({ type }) => types.every((each) => PLACES[each].includes(type)))
    .map((place) => ({ place, chain: chainOf(place, byId) }))
    .filter(({ chain }) => !chain.some(({ uuid }) => moving.has(uuid)))
    .map(({ place, chain }) => ({ id: place.uuid, label: chain.map(({ name }) => name).join(" / ") }))
    .sort((a, b) => a.label.localeCompare(b.label, undefined, { numeric: true }))
}
