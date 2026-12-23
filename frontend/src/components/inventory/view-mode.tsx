import { ImagesIcon, LayoutGridIcon, ListIcon, TableIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import type { InventoryViewMode } from "@/hooks/use-inventory-view-mode"

// In the order of the buttons, the same on every page.
const ICONS = { grid: LayoutGridIcon, list: ListIcon, gallery: ImagesIcon, table: TableIcon }

type Props = {
  viewMode: InventoryViewMode | "table"
  setViewMode: (mode: InventoryViewMode) => void
  // Only for pages that can show a table.
  onTable?: () => void
}

/** The buttons for how entries are shown. */
export function InventoryViewToggle({ viewMode, setViewMode, onTable }: Props) {
  const { t } = useTranslation()
  const modes = [...(["grid", "list", "gallery"] as const), ...(onTable ? (["table"] as const) : [])]
  return (
    <div className="flex items-center gap-1" role="group" aria-label={t("inventory.view.label")}>
      {modes.map((mode) => {
        const Icon = ICONS[mode]
        const label = t(`inventory.view.${mode}`)
        return (
          <Button key={mode} type="button" size="icon" variant={viewMode === mode ? "secondary" : "ghost"} title={label} aria-label={label} aria-pressed={viewMode === mode} onClick={() => { if (mode === "table") onTable?.(); else setViewMode(mode) }}>
            <Icon />
          </Button>
        )
      })}
    </div>
  )
}
