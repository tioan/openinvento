import type { TFunction } from "i18next"

import { deleteData, downloadFile, fetchData, patchData, postData } from "@/utils/api/base"
import { pieceError } from "@/utils/pieces"
import { isUnanswered, scanErrorMessage } from "@/utils/scan-actions"
import { getNotFoundReason } from "@/utils/scan-code"

export type Person = { uuid: string; name: string }
export type PersonWithImage = Person & { image: string | null }

export type Stocktake = {
  uuid: string
  inventory: string
  name: string
  scope: "place" | "inventory"
  // null for the whole inventory, and after the place was deleted.
  place: string | null
  place_name: string
  started_at: string
  started_by: PersonWithImage | null
  finished_at: string | null
  finished_by: PersonWithImage | null
  // found: how many of the expected ones are ticked off.
  counts: { expected: number; found: number; unexpected: number; missing: number; lost: number }
  // Only Admins may finish it if the inventory says so.
  can_finish: boolean
}

/** "open" while it is running, "missing" after the end. "lost" was given up. The others are not there for a reason. */
export type LineState = "open" | "found" | "missing" | "lost" | "lent_out" | "out_of_stock" | "moved_away" | "deleted"

/** One checked box or article. */
export type Line = {
  id: number
  entry: string
  name: string
  type: "box" | "article"
  identifier: string
  // Whether it was on the list at the start.
  expected: boolean
  // Where it was then: the uuid of the place, and the names from the outside in.
  expected_in: string | null
  expected_path: string[]
  found_at: string | null
  found_by: Person | null
  found_how: "" | "scan" | "hand" | "place"
  seen_in: string | null
  seen_in_name: string
  state: LineState
  // Found in another place than where it belongs.
  elsewhere: boolean
  // What this stocktake changed itself. from is where it was before, null for no place.
  moved: { from: string | null; from_name: string; to: string | null; to_name: string; by: Person | null; at: string } | null
  // before is the stock before the first count, with what is lent out. gone: the recorded pieces that are missing.
  count: { counted: number; lent: number; before: number; change: number; gone: string[]; by: Person | null; at: string } | null
  // Given up by somebody, also if it was found after that. before is the stock before it.
  lost: { pieces: number; before: number; lent: number; by: Person | null; at: string } | null
  // How it is now. null if it is gone, and after the end.
  now: Now | null
}

/** Only articles have numbers. here is the stock without what is lent out, and ask says whether to count it. */
export type Now = { parent: string | null; path: string[]; quantity?: number; lent?: number; here?: number; ask?: boolean }

export type LinesAnswer = {
  as_of: string
  full: boolean
  stocktake: Stocktake
  lines: Line[]
  // Lines that nobody has found and that aren't open either, by their id.
  states: Record<string, LineState>
  // The ids of all lines that weren't on the list.
  unexpected: number[]
  // Whether what this person marks as lost is also recorded in the purchases.
  records_losses: boolean
}

/** skipped: the entries that somebody has found or changed in the meantime. */
export type Handled = { lines: Line[]; skipped: string[] }

type Named = { uuid: string; name: string }

/** When an entry was last checked. For a place, that a stocktake of all of it was finished. */
export type EntryChecks = {
  checked: { at: string; by: Person | null; how: Line["found_how"]; stocktake: Named } | null
  // The last stocktake didn't find it.
  missing: { at: string; lost: boolean; stocktake: Named } | null
  // One that this box or place belongs to.
  running: Named | null
  // Whether the user may start one here.
  can_start: boolean
}

/** elsewhere compares it with the place of this scan, line.elsewhere with that of the first one. */
export type FoundResult = { line: Line; already: boolean; elsewhere: boolean }

export type Place = { uuid: string; name: string; type: "area" | "shelf" | "box"; path: string[] }

type Placed = Named & { parent: string | null }

const base = "/api/stocktake/stocktakes/"

export const stocktakeApi = {
  list: (inventory: string) => fetchData<Stocktake[]>(`${base}?inventory=${encodeURIComponent(inventory)}`),
  canStart: async (inventory: string) =>
    (await fetchData<{ can_start: boolean }>(`${base}can-start/?inventory=${encodeURIComponent(inventory)}`)).can_start,
  start: (payload: { inventory: string; place: string | null; name: string; anyway?: boolean }) => postData<Stocktake>(base, payload),
  rename: (uuid: string, name: string) => patchData<Stocktake>(`${base}${uuid}/`, { name }),
  remove: (uuid: string) => deleteData<void>(`${base}${uuid}/`),
  lines: (uuid: string, since: string | null) =>
    fetchData<LinesAnswer>(`${base}${uuid}/lines/${since ? `?since=${encodeURIComponent(since)}` : ""}`),
  found: async (uuid: string, payload: { entries: string[]; seen_in: string | null; how: "scan" | "hand" | "place" }) =>
    (await postData<{ results: FoundResult[] }>(`${base}${uuid}/found/`, payload)).results,
  // The line is null if the entry wasn't on the list: then there is nothing left of it.
  notFound: async (uuid: string, entry: string) =>
    (await postData<{ line: Line | null }>(`${base}${uuid}/not-found/`, { entry })).line,
  // expected_parent: only if it is there now. Moving it back to moved.from undoes a move.
  move: async (uuid: string, entry: string, parent: string | null, expected_parent: string | null) =>
    (await postData<{ line: Line }>(`${base}${uuid}/move/`, { entry, parent, expected_parent })).line,
  count: async (uuid: string, payload: { entry: string; counted: number; previous: number | null; expected: number | null; gone: string[] }) =>
    (await postData<{ line: Line }>(`${base}${uuid}/count/`, payload)).line,
  undoCount: async (uuid: string, entry: string) => (await postData<{ line: Line }>(`${base}${uuid}/count/undo/`, { entry })).line,
  pieceBack: async (uuid: string, entry: string, piece: string) =>
    (await postData<{ line: Line }>(`${base}${uuid}/piece-back/`, { entry, piece })).line,
  // Neither ticks them off. Moving one back to moved.from undoes the move.
  moveMissing: (uuid: string, entries: string[], parent: string | null, expected_parent?: string | null) =>
    postData<Handled>(`${base}${uuid}/missing/move/`, { entries, parent, expected_parent }),
  markLost: (uuid: string, entries: string[]) => postData<Handled>(`${base}${uuid}/missing/lost/`, { entries }),
  undoLost: async (uuid: string, entry: string) => (await postData<Handled>(`${base}${uuid}/missing/lost/undo/`, { entry })).lines[0],
  download: (uuid: string) => downloadFile(`${base}${uuid}/csv/`, "stocktake.csv"),
  finish: (uuid: string) => postData<Stocktake>(`${base}${uuid}/finish/`),
  checks: (entry: string) => fetchData<EntryChecks>(`/api/stocktake/entries/${entry}/`),
  /** All areas, shelves and boxes of an inventory, each with the names of what it is in. */
  places: async (inventory: string): Promise<Place[]> => {
    const types = ["area", "shelf", "box"] as const
    const lists = await Promise.all(types.map((type) =>
      fetchData<Placed[]>(`/api/entries/?inventory=${encodeURIComponent(inventory)}&type=${type}`)))
    const byId = new Map(lists.flat().map((entry) => [entry.uuid, entry]))
    const pathOf = (entry: Placed) => {
      const names: string[] = []
      const seen = new Set([entry.uuid])
      for (let place = byId.get(entry.parent ?? ""); place && !seen.has(place.uuid); place = byId.get(place.parent ?? "")) {
        seen.add(place.uuid)
        names.unshift(place.name)
      }
      return names
    }
    return lists.flatMap((entries, index) => entries.map((entry) => (
      { uuid: entry.uuid, name: entry.name, type: types[index], path: pathOf(entry) }
    )))
  },
}

export const joinPath = (names: string[]) => names.join(" › ")

export const errorCode = (reason: unknown) => pieceError(reason).code

/** The running stocktakes that keep a new one from being started. */
export function overlappingStocktakes(reason: unknown) {
  const { code, params } = pieceError(reason)
  return code === "stocktake_overlaps" ? params?.stocktakes as Named[] : null
}

export function stocktakeErrorMessage(t: TFunction, reason: unknown) {
  if (isUnanswered(reason)) return t("stocktake.errors.noAnswer")
  const { code, params } = pieceError(reason)
  if (getNotFoundReason(reason)?.kind === "unknown") return t("stocktake.errors.codeUnknown")
  switch (code) {
    case "stocktake_finished":
    case "stocktake_entry_not_found":
    case "stocktake_undo_first":
    case "stocktake_loss_recorded":
      return t(`stocktake.errors.${code}`)
    case "stocktake_stock_changed":
      return t("stocktake.errors.stocktake_stock_changed", { count: Number(params?.expected) })
    case "invalid_parameter":
      return t(["seen_in", "place", "parent"].includes(String(params?.parameter)) ? "stocktake.errors.placeGone" : "stocktake.errors.failed")
    case "not_enough_stock":
    case "parent_not_allowed":
    case "entry_moved_meanwhile":
      return scanErrorMessage(t, reason)
    default:
      return reason instanceof Error ? reason.message : t("stocktake.errors.failed")
  }
}
