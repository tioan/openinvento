import { useState } from "react"

// Columns of the search API that aren't category fields. The name is always the first one.
export const COLUMNS = ["type", "location", "category", "quantity", "tags", "identifier", "label_code", "barcodes", "description", "inventory", "created", "updated", "status", "status_on", "status_note"] as const

const STORAGE_KEY = "openinvento:search-table-columns"
const DEFAULT = ["type", "location", "category", "quantity", "tags"]

/** The columns of the table with search results, chosen on this device. */
export function useTableColumns() {
  const [columns, setColumns] = useState<string[]>(() => {
    try {
      const stored: unknown = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? "")
      if (Array.isArray(stored)) return stored.filter((name) => COLUMNS.includes(name) || (typeof name === "string" && /^field\.[-\w]+$/.test(name)))
    } catch { /* Nothing was chosen yet. */ }
    return DEFAULT
  })
  return {
    columns,
    setColumns: (next: string[]) => {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
      setColumns(next)
    },
  }
}
