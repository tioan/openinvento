import { useEffect, useState } from "react"

import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { inventoryApi, type EntryTemplate, type InventoryEntry } from "@/utils/api/inventory"

/** The templates of the inventory for a type. Null while they load. Without them, the forms work as if there were none. */
export function useEntryTemplates(type: InventoryEntry["type"]) {
  const { selectedInventoryUuid: inventory } = useSelectedInventory()
  const [loaded, setLoaded] = useState<{ of: string; templates: EntryTemplate[] } | null>(null)
  const of = `${inventory} ${type}`

  useEffect(() => {
    if (!inventory) return
    let active = true
    inventoryApi.listTemplates(inventory, type).then(
      (templates) => { if (active) setLoaded({ of, templates }) },
      () => { if (active) setLoaded({ of, templates: [] }) },
    )
    return () => { active = false }
  }, [inventory, of, type])

  return loaded?.of === of ? loaded.templates : null
}
