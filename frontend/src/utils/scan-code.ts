import { ApiError, getErrorCode } from "@/utils/api/base"
import {
  getSelectedInventoryUuid,
  inventoryApi,
  setSelectedInventory,
  type CodeLookupMatch,
} from "@/utils/api/inventory"

// A label can contain a bare code or a scan URL: {SCAN_BASE_URL or APP_URL}/i/{label code} or, for labels
// printed with the identifier, {SCAN_BASE_URL or APP_URL}/i/{inventory identifier}/{identifier}.
// A bare code is looked up as a label code, an identifier, a product barcode (EAN, ISBN, PZN) or a serial number;
// the last two can match several entries.

export type ScanTarget = { labelCode: string } | { inventoryIdentifier: string; identifier: string }

/**
 * Reads the label code, or the inventory and entry, from a scan URL, or returns null for anything else,
 * which is then treated as a bare code. The host is ignored on purpose: labels stay readable after the
 * instance moves, and the result is only ever looked up here. Scanning never navigates to that host.
 */
export function parseScanUrl(value: string): ScanTarget | null {
  let url: URL
  try {
    url = new URL(value)
  } catch {
    return null
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return null

  // /I/ as well: all-uppercase URLs make for smaller QR codes. Identifiers stay case-sensitive.
  const match = url.pathname.match(/^\/[iI]\/([^/]+)(?:\/([^/]+))?$/)
  if (!match) return null
  try {
    if (match[2] === undefined) return { labelCode: decodeURIComponent(match[1]) }
    return { inventoryIdentifier: decodeURIComponent(match[1]), identifier: decodeURIComponent(match[2]) }
  } catch {
    return null // malformed percent-encoding
  }
}

export async function lookupScannedCode(code: string, selectedInventory: string | null) {
  const target = parseScanUrl(code)
  if (!target) {
    const { matches } = await inventoryApi.lookupCode(code, selectedInventory ?? "")
    // The number can be the barcode and a serial number of the same entry. The serial number names the piece.
    const bySerialNumber = new Set(matches.filter((match) => match.matched_by === "serial_number").map((match) => match.uuid))
    return { matches: matches.filter((match) => match.matched_by === "serial_number" || !bySerialNumber.has(match.uuid)) }
  }
  return "labelCode" in target
    ? inventoryApi.lookupLabelCode(target.labelCode)
    : inventoryApi.lookupCodeInInventory(target.identifier, target.inventoryIdentifier)
}

/** A label that was printed in advance and doesn't belong to an entry yet. */
export type FreeLabel = { code: string; inventory: CodeLookupMatch["inventory"] }

/** Why no entry was found for a code. */
export type NotFoundReason = { kind: "unknown" } | ({ kind: "label_unassigned" } & FreeLabel)

/** The reason, or null if the lookup failed for another one, for example because the server didn't answer. */
export function getNotFoundReason(reason: unknown): NotFoundReason | null {
  switch (getErrorCode(reason)) {
    case "code_not_found":
      return { kind: "unknown" }
    case "label_unassigned": {
      const { params } = (reason as ApiError).payload as { params: FreeLabel }
      return { kind: "label_unassigned", code: params.code, inventory: params.inventory }
    }
    default:
      return null
  }
}

/**
 * Selects the inventory of a found entry and returns the page that shows the entry, or null if
 * there is none. A code can belong to another inventory than the selected one, and entry pages only
 * load entries of the selected inventory, so it has to be selected first.
 * inventoryChanged tells the caller that an already mounted layout still shows the old inventory.
 */
export async function openInventoryOfEntry(result: CodeLookupMatch) {
  const inventoryChanged = getSelectedInventoryUuid() !== result.inventory.uuid
  if (inventoryChanged) setSelectedInventory(result.inventory.uuid)

  const path = getEntryPath(result)
  return path ? { path, inventoryChanged } : null
}

/** The page of an article, which marks the piece that was found. */
export function articlePath(uuid: string, piece?: string | null) {
  return `/app/articles/${uuid}${piece ? `?piece=${piece}` : ""}`
}

function getEntryPath(result: CodeLookupMatch) {
  switch (result.type) {
    case "article":
      return articlePath(result.uuid, result.serial_number?.piece)
    case "area":
      return `/app/areas/${result.uuid}`
    case "shelf":
      return `/app/shelves/${result.uuid}`
    case "box":
      return `/app/boxes/${result.uuid}`
    default:
      return null
  }
}
