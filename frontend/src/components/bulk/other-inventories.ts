import type { Inventory } from "@/utils/api/inventory"

/** Where the user can move entries to. The server decides, also by the role (backend/account_auth/roles.py). */
export const otherInventories = (inventories: Inventory[], selected: string | null) =>
  inventories.filter(({ uuid, actions }) => uuid !== selected && actions?.includes("edit"))
