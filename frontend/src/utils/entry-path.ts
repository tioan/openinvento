import type { EntityPath, InventoryEntry } from "@/utils/api/inventory"

/** The part of an address that stands for a type, in the app and in the API. */
export const ENTRY_PATHS = { area: "areas", shelf: "shelves", box: "boxes", article: "articles" } satisfies Record<InventoryEntry["type"], EntityPath>

/** The page of an entry of any type. */
export const entryPagePath = (type: InventoryEntry["type"], uuid: string) => `/app/${ENTRY_PATHS[type]}/${uuid}`
