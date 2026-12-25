import type { EntryType, ListActionEntry, ListActionResult } from "@/slots/slot-manager"
import { ApiError, downloadFileWith, postData } from "@/utils/api/base"
import type { ArticleFieldValue } from "@/utils/api/inventory"
import type { EntryUses } from "@/utils/delete-in-use"

/** The most entries one request can change (MAX_ENTRIES in backend/inventory/bulk.py). */
export const MAX_BULK_ENTRIES = 500

/** What deleting would do: `count` entries go, `nested` of them only because of what they are in. */
export type DeletionCheck = { count: number; nested: number; by_type: Partial<Record<EntryType, number>>; uses: EntryUses }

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
  exportCsv: (entries: ListActionEntry[], columns: string[]) =>
    downloadFileWith("/api/entries/bulk/export/", { entries: entries.map(({ uuid }) => uuid), columns }, "entries.csv"),
  checkDeletion: (entries: string[], keepBoxContents: boolean) =>
    postData<DeletionCheck>("/api/entries/bulk/delete/", { entries, keep_box_contents: keepBoxContents, check_only: true }),
  /** `count` is the one of the check. The server refuses if it is another one by now. */
  remove: (entries: ListActionEntry[], count: number, keepBoxContents: boolean, includeBusy: boolean) =>
    change("delete", entries, { expected_count: count, keep_box_contents: keepBoxContents, include_busy: includeBusy }),
}

export type RefusedEntries = { uuids: string[]; names: string[] }

/** The entries an error is about: all their IDs, and the names of the first ones if the server gives any. */
export function getRefusedEntries(reason: unknown): RefusedEntries | null {
  if (!(reason instanceof ApiError) || !reason.payload || typeof reason.payload !== "object") return null
  const { params } = reason.payload as { params?: { uuids?: string[]; entries?: { name: string }[] } }
  return params?.uuids ? { uuids: params.uuids, names: params.entries?.map(({ name }) => name) ?? [] } : null
}
