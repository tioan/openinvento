/**
 * A released area of a public page, see backend/modules/public_filters.py. Visitors call it a room.
 * The pages list parents before their children.
 */
export type Area = { id: string; name: string; parent: string | null }

/** The ids of the rooms an item is in: its area and all around it, the nearest first. */
export function roomsOf(area: string | null | undefined, areas: Area[]) {
  const byId = new Map(areas.map((other) => [other.id, other]))
  const rooms: string[] = []
  for (let next = byId.get(area ?? ""); next && !rooms.includes(next.id); next = byId.get(next.parent ?? "")) rooms.push(next.id)
  return rooms
}

/** By id, the room with all around it: "House › Kitchen". */
export function roomPaths(areas: Area[]) {
  const names = new Map(areas.map((area) => [area.id, area.name]))
  return new Map(areas.map((area) => [area.id, roomsOf(area.id, areas).reverse().map((id) => names.get(id)).join(" › ")]))
}

/** Whether no other room has this name. */
export const isUniqueName = (area: Area, areas: Area[]) =>
  areas.every((other) => other.id === area.id || other.name.toLowerCase() !== area.name.toLowerCase())

/** By id, what buttons and lists call a room: its name, or the whole path if the name alone doesn't tell it apart. */
export function roomLabels(areas: Area[]) {
  const paths = roomPaths(areas)
  return new Map(areas.map((area) => [area.id, isUniqueName(area, areas) ? area.name : paths.get(area.id) ?? area.name]))
}
