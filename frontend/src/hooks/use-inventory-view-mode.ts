import { useState } from "react"

export type InventoryViewMode = "grid" | "list" | "gallery" | "compact"

const STORAGE_KEY = "openinvento:inventory-view-mode"

function storedMode(): InventoryViewMode {
  const stored = window.localStorage.getItem(STORAGE_KEY)
  if (stored === "ultra-compact") return "compact"
  return stored === "list" || stored === "gallery" || stored === "compact" ? stored : "grid"
}

export function useInventoryViewMode() {
  const [viewMode, setViewMode] = useState(storedMode)

  function changeViewMode(mode: InventoryViewMode) {
    window.localStorage.setItem(STORAGE_KEY, mode)
    setViewMode(mode)
  }

  return { viewMode, setViewMode: changeViewMode }
}

/** The classes of the element around the cards of entries. */
export const entryListClass = (viewMode: InventoryViewMode) => ({
  grid: "grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-6",
  list: "flex flex-col gap-2",
  gallery: "grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 2xl:grid-cols-6",
  compact: "divide-y rounded-xl border bg-card",
})[viewMode]
