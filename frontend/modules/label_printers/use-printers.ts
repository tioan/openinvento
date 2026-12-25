import { useEffect, useState } from "react"

import type { LabelLayout } from "@/utils/api/inventory"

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

/** What was chosen the last time on this device. printer is "" if labels should only be downloaded. */
export type Choice = { printer?: string; layout?: LabelLayout; name?: boolean }

const key = (inventory: string) => `openinvento:label-printers:${inventory}`

export function lastChoice(inventory: string): Choice {
  try {
    const choice: unknown = JSON.parse(localStorage.getItem(key(inventory)) ?? "{}")
    return choice && typeof choice === "object" ? choice : {}
  } catch {
    return {}
  }
}

export function rememberChoice(inventory: string, choice: Choice) {
  try {
    localStorage.setItem(key(inventory), JSON.stringify({ ...lastChoice(inventory), ...choice }))
  } catch {
    // Private windows may refuse it. Then the first printer is preselected the next time.
  }
}
