import { useCallback } from "react"

import type { InventoryAction } from "@/utils/api/inventory"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"

/**
 * Whether the role of the user allows an action, in the selected inventory or in another one. The server says which
 * actions these are; nothing is worked out here. For an entry, give its own inventory: a scan can lead to any of them.
 *
 * Before the inventories are loaded, nothing is allowed, so a button never appears and goes away again.
 */
export function useCan(action: InventoryAction, inventoryUuid?: string | null) {
  return useAccess()(action, inventoryUuid)
}

/** The same as a function, for lists whose entries can be from several inventories. */
export function useAccess() {
  const { inventories, selectedInventoryUuid } = useSelectedInventory()
  return useCallback((action: InventoryAction, inventoryUuid?: string | null) => {
    const uuid = inventoryUuid ?? selectedInventoryUuid
    return inventories.find((inventory) => inventory.uuid === uuid)?.actions?.includes(action) ?? false
  }, [inventories, selectedInventoryUuid])
}
