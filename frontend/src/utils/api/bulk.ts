import type { ListActionEntry, ListActionResult } from "@/slots/slot-manager"
import { ApiError, postData } from "@/utils/api/base"
import type { ArticleFieldValue } from "@/utils/api/inventory"

/** The most entries one request can change (MAX_ENTRIES in backend/inventory/bulk.py). */
export const MAX_BULK_ENTRIES = 500

const change = (action: string, entries: ListActionEntry[], data: Record<string, unknown>) =>
  postData<ListActionResult>(`/api/entries/bulk/${action}/`, { entries: entries.map(({ uuid }) => uuid), ...data })

/** Changes of many entries at once. All of them change or none. */
export const bulkApi = {
  move: (entries: ListActionEntry[], parent: string | null) => change("move", entries, { parent }),
  changeTags: (entries: ListActionEntry[], add: string[], remove: string[]) => change("tags", entries, { add, remove }),
  changeCategory: (entries: ListActionEntry[], category: string | null) => change("category", entries, { category }),
  setField: (entries: ListActionEntry[], { field, value, notify_on_date }: ArticleFieldValue) => change("field", entries, { field, value, notify_on_date }),
  removeField: (entries: ListActionEntry[], field: string) => change("field", entries, { field, remove: true }),
  /** Only what is given changes. A minimum quantity of null removes it. */
  changeStock: (entries: ListActionEntry[], settings: { stock_tracking?: boolean; minimum_quantity?: number | null }) => change("stock", entries, settings),
}

export type RefusedEntries = { uuids: string[]; names: string[] }

/** The entries an error is about: all their IDs, and the names of the first ones if the server gives any. */
export function getRefusedEntries(reason: unknown): RefusedEntries | null {
  if (!(reason instanceof ApiError) || !reason.payload || typeof reason.payload !== "object") return null
  const { params } = reason.payload as { params?: { uuids?: string[]; entries?: { name: string }[] } }
  return params?.uuids ? { uuids: params.uuids, names: params.entries?.map(({ name }) => name) ?? [] } : null
}
