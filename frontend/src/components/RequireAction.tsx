import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"

import { useCan } from "@/hooks/use-can"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import type { InventoryAction } from "@/utils/api/inventory"

/** Shows a page only if the role in the selected inventory allows it. Its address can be opened by hand. */
export function RequireAction({ action, children }: { action: InventoryAction; children: ReactNode }) {
  const { t } = useTranslation()
  const { selectedInventory } = useSelectedInventory()
  const isAllowed = useCan(action)
  // Nothing before the inventories are loaded, so that nobody is refused who may see it.
  if (!selectedInventory) return null
  if (!isAllowed) return <BaseScreen title="" headingless><p className="text-sm text-muted-foreground">{t("roles.pageRefused")}</p></BaseScreen>
  return children
}
