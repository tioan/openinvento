import { useState } from "react"

/** Which rows of a list are ticked. Rows that can't be ticked any more, for example after a reload, don't count. */
export function useSelection<Row extends { id: number }>(selectable: Row[]) {
  const [ids, setIds] = useState<number[]>([])
  return {
    selected: selectable.filter((row) => ids.includes(row.id)),
    // Ticking a single row is no shorter than its own button.
    enabled: selectable.length > 1,
    toggle: (id: number, checked: boolean) => setIds((current) => checked ? [...current, id] : current.filter((other) => other !== id)),
    clear: () => setIds([]),
  }
}
