import type { TFunction } from "i18next"

import type { KeptModuleAction } from "@/slots/slot-manager"
import { ApiError } from "@/utils/api/base"
import type { CodeLookupMatch, InventoryEntry } from "@/utils/api/inventory"
import { pieceError, pieceErrorMessage } from "@/utils/pieces"

/** What the scanner does with each further code while an action is kept. */
export type KeptAction = { kind: "stock"; change: number } | { kind: "move"; target: CodeLookupMatch } | { kind: "module"; action: KeptModuleAction }

/**
 * Handed over to the scanner page in the state of the history: this entry waits for its new place, the next codes go
 * to this place, or the scanner just opens. With external, it waits for a barcode scanner instead of the camera.
 */
export type ScanRequest = ({ moving: CodeLookupMatch } | { target: CodeLookupMatch } | { next: true }) & { external?: boolean }

/** Handed over to the page of the codes, which starts with these entries selected. */
export type PrintRequest = { printCodesOf: string[] }

/** Handed over to the page of an entry that was opened by scanning its label with the camera of the phone. */
export type ScannedState = { scanned: CodeLookupMatch }

// Like INVENTORY_ENTRY_TYPE_CONFIG of the server, which has the last word. It also allows articles in articles,
// which nothing in the app uses, so scanning another article is more likely a mistake than a place.
const PLACES: Record<InventoryEntry["type"], InventoryEntry["type"][]> = {
  area: ["area"],
  shelf: ["area"],
  box: ["area", "shelf", "box"],
  article: ["area", "shelf", "box"],
}

export const fitsInto = (type: InventoryEntry["type"], place: InventoryEntry["type"]) => PLACES[type].includes(place)

const placesFor = (entry: CodeLookupMatch) => PLACES[entry.type as InventoryEntry["type"]] ?? []

export const canMove = (entry: CodeLookupMatch) => placesFor(entry).length > 0

export const isPlace = (entry: CodeLookupMatch) => ["area", "shelf", "box"].includes(entry.type)

export const canMoveTo = (entry: CodeLookupMatch, target: CodeLookupMatch) =>
  entry.uuid !== target.uuid
  && entry.inventory.uuid === target.inventory.uuid
  && placesFor(entry).includes(target.type as InventoryEntry["type"])

/** Whether the server may have done what was asked although no answer of it arrived. */
export const isUnanswered = (reason: unknown) =>
  // fetch() fails with a TypeError. An error of a proxy says nothing about the server behind it.
  reason instanceof TypeError || (reason instanceof ApiError && reason.status >= 500)

export function scanErrorMessage(t: TFunction, reason: unknown) {
  if (isUnanswered(reason)) return t("scanActions.errors.noAnswer")
  const { code, params } = pieceError(reason)
  switch (code) {
    case "not_enough_stock":
      return t("scanActions.errors.notEnough", { quantity: params?.quantity })
    case "parent_not_allowed":
      return t("scanActions.errors.notAllowed")
    case "entry_moved_meanwhile":
      return t("scanActions.errors.movedMeanwhile")
    case "invalid_parameter":
      return t(params?.parameter === "parent" ? "scanActions.errors.placeGone" : "scanActions.errors.amount")
    case "not_found":
      return t("scanActions.errors.entryGone")
    default:
      return pieceErrorMessage(t, reason, t("scanActions.errors.failed"))
  }
}
