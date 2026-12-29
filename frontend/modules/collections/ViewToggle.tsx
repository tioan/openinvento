import { useTranslation } from "react-i18next"
import { LayoutGridIcon, TableIcon } from "lucide-react"

import { Button } from "@/components/ui/button"

import type { ViewMode } from "./api"

type Props = {
  value: ViewMode
  label: string
  onChange: (value: ViewMode) => void
}

/** Cards or table. It looks like the buttons for how entries are shown, with the names next to the icons: a visitor has no hint to hover for. */
export default function ViewToggle({ value, label, onChange }: Props) {
  const { t } = useTranslation()
  return (
    <div className="flex items-center gap-1" role="group" aria-label={label}>
      {(["cards", "table"] as const).map((view) => {
        const Icon = view === "cards" ? LayoutGridIcon : TableIcon
        return (
          <Button key={view} type="button" size="sm" variant={value === view ? "secondary" : "ghost"} aria-pressed={value === view} onClick={() => onChange(view)}>
            <Icon />{t(`collections.public.${view}`)}
          </Button>
        )
      })}
    </div>
  )
}
