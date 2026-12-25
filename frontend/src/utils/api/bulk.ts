import type { ListActionEntry } from "@/slots/slot-manager"
import { ApiError, postData } from "@/utils/api/base"

/** The most entries one request can change (MAX_ENTRIES in backend/inventory/bulk.py). */
export const MAX_BULK_ENTRIES = 500

/** `carried`: entries that moved along inside of a selected box. */
export type BulkResult = { changed: number; unchanged: number; carried?: number }

const change = (action: string, entries: ListActionEntry[], data: Record<string, unknown>) =>
  postData<BulkResult>(`/api/entries/bulk/${action}/`, { entries: entries.map(({ uuid }) => uuid), ...data })

/** Changes of many entries at once. All of them change or none. */
export const bulkApi = {
  move: (entries: ListActionEntry[], parent: string | null) => change("move", entries, { parent }),
  changeTags: (entries: ListActionEntry[], add: string[], remove: string[]) => change("tags", entries, { add, remove }),
}

export type RefusedEntries = { uuids: string[]; names: string[] }

/** The entries an error is about: all their IDs, and the names of the first ones if the server gives any. */
export function getRefusedEntries(reason: unknown): RefusedEntries | null {
  if (!(reason instanceof ApiError) || !reason.payload || typeof reason.payload !== "object") return null
  const { params } = reason.payload as { params?: { uuids?: string[]; entries?: { name: string }[] } }
  return params?.uuids ? { uuids: params.uuids, names: params.entries?.map(({ name }) => name) ?? [] } : null
}
