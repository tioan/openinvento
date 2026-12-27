import type { EntryType, ListActionEntry, ListActionResult } from "@/slots/slot-manager"
import { ApiError, downloadFileWith, fetchData, postData } from "@/utils/api/base"
import type { ArticleFieldValue, InventoryEntry } from "@/utils/api/inventory"
import type { EntryUses } from "@/utils/delete-in-use"
import type { EntryStatus } from "@/utils/entry-status"

/** The most entries one request can change (MAX_ENTRIES in backend/inventory/bulk.py). */
export const MAX_BULK_ENTRIES = 500

/**
 * What deleting would do: `count` entries go, `nested` of them only because of what they are in. With areas in the
 * selection, `can_keep_area_contents` says whether everything directly in them may move to the place they are in.
 */
export type DeletionCheck = {
  count: number; nested: number; by_type: Partial<Record<EntryType, number>>; uses: EntryUses; can_keep_area_contents?: boolean
}

/** Whether the contents of the selected boxes and areas move up instead of being deleted with them. */
export type KeptContents = { boxes: boolean; areas: boolean }

type Lost = { name: string; count: number }[]

/** What moving to another inventory would do: `nested` go along because of what they are in. What is `lost` needs a confirmation. */
export type InventoryCheck = { count: number; nested: number; top_types: EntryType[]; new_tags: string[]; lost: { categories: Lost; fields: Lost } }

/** What happens to the contents of a place that gets archived, or that comes back: they stay (and move up), or get the same status. */
export type StatusContents = "move_up" | "along"

/**
 * What another status would do. `inside` counts the contents that the choice is about. `uses` needs a confirmation,
 * `promises` refuses it. What is in `need_place` was in something that is hidden by now.
 */
export type StatusCheck = {
  inside: number; uses: EntryUses; promises: EntryUses; can_move_up: boolean; need_place: { uuid: string; name: string; type: EntryType }[]
}

export type StatusChange = { status: EntryStatus; date?: string | null; note?: string; contents: StatusContents; include_busy: boolean; parent?: string }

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
  checkStatus: (entries: string[], status: EntryStatus, contents: StatusContents) =>
    postData<StatusCheck>("/api/entries/bulk/status/", { entries, status, contents, check_only: true }),
  changeStatus: (entries: ListActionEntry[], data: StatusChange) => change("status", entries, data),
  checkInventory: (entries: string[], inventory: string) =>
    postData<InventoryCheck>("/api/entries/bulk/inventory/", { entries, inventory, check_only: true }),
  moveToInventory: (entries: ListActionEntry[], inventory: string, parent: string | null, dropUnmatched: boolean) =>
    change("inventory", entries, { inventory, parent, drop_unmatched: dropUnmatched }),
  /** The places of any inventory, not only of the one that is open. */
  listPlaces: async (inventory: string) => (await Promise.all(["area", "shelf", "box"].map((type) =>
    fetchData<Pick<InventoryEntry, "uuid" | "name" | "type" | "parent">[]>(`/api/entries/?inventory=${encodeURIComponent(inventory)}&type=${type}`)))).flat(),
  exportCsv: (entries: ListActionEntry[], columns: string[]) =>
    downloadFileWith("/api/entries/bulk/export/", { entries: entries.map(({ uuid }) => uuid), columns }, "entries.csv"),
  checkDeletion: (entries: string[], keep: KeptContents) =>
    postData<DeletionCheck>("/api/entries/bulk/delete/", { entries, keep_box_contents: keep.boxes, keep_area_contents: keep.areas, check_only: true }),
  /** `count` is the one of the check. The server refuses if it is another one by now. */
  remove: (entries: ListActionEntry[], count: number, keep: KeptContents, includeBusy: boolean) =>
    change("delete", entries, { expected_count: count, keep_box_contents: keep.boxes, keep_area_contents: keep.areas, include_busy: includeBusy }),
}

/** `uuids` have to leave the selection, so that the rest goes through. `names` are the first ones it is about, with `more` after them. */
export type RefusedEntries = { uuids: string[]; names: string[]; more: number; uses: EntryUses }

/** What an error says about entries. */
export function getRefusedEntries(reason: unknown): RefusedEntries | null {
  if (!(reason instanceof ApiError) || !reason.payload || typeof reason.payload !== "object") return null
  const { params } = reason.payload as { params?: { uuids?: string[]; count?: number; entries?: { name: string }[]; uses?: EntryUses } }
  if (!params?.uuids) return null
  const names = params.entries?.map(({ name }) => name) ?? []
  return { uuids: params.uuids, names, more: names.length > 0 ? (params.count ?? names.length) - names.length : 0, uses: params.uses ?? {} }
}
