import type { ListActionEntry } from "@/slots/slot-manager"

/** Entries that somebody scanned one after another, to do something with all of them. Kept until the tab is closed. */
export type CollectedEntry = ListActionEntry

/** Handed over to the page of the collected entries in the state of the history. */
export type CollectRequest = { collect: CollectedEntry[] }

const keyOf = (inventory: string) => `openinvento:collected:${inventory}`

export function loadCollected(inventory: string): CollectedEntry[] {
  try {
    const stored: unknown = JSON.parse(sessionStorage.getItem(keyOf(inventory)) ?? "[]")
    return Array.isArray(stored) ? stored as CollectedEntry[] : []
  } catch {
    return []
  }
}

export function storeCollected(inventory: string, entries: CollectedEntry[]) {
  try {
    sessionStorage.setItem(keyOf(inventory), JSON.stringify(entries.map(({ uuid, name, type }) => ({ uuid, name, type }))))
  } catch { /* Without storage, the list only lasts as long as the page. */ }
}
