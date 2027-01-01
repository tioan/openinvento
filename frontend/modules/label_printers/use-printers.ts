import { useEffect, useState } from "react"

import { labelPrintersApi, type Printers } from "./api"

/** The printers of an inventory, or null while they are loaded or if that failed. */
export function usePrinters(inventory: string): Printers | null {
  const [loaded, setLoaded] = useState<{ inventory: string; printers: Printers } | null>(null)
  useEffect(() => {
    let active = true
    labelPrintersApi.printers(inventory)
      .then((printers) => { if (active) setLoaded({ inventory, printers }) })
      // Without the list there is no button. The download still works.
      .catch(() => { if (active) setLoaded(null) })
    return () => { active = false }
  }, [inventory])
  return loaded?.inventory === inventory ? loaded.printers : null
}

const key = (inventory: string) => `openinvento:label-printers:${inventory}`

/** The printer that was chosen the last time on this device, "" if labels should only be downloaded. */
export function lastPrinter(inventory: string): string | undefined {
  try {
    const choice: unknown = JSON.parse(localStorage.getItem(key(inventory)) ?? "{}")
    return choice && typeof choice === "object" ? (choice as { printer?: string }).printer : undefined
  } catch {
    return undefined
  }
}

export function rememberPrinter(inventory: string, printer: string) {
  try {
    localStorage.setItem(key(inventory), JSON.stringify({ printer }))
  } catch {
    // Private windows may refuse it. Then the first printer is preselected the next time.
  }
}
