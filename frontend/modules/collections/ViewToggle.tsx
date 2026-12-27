import { useTranslation } from "react-i18next"
import { LayoutGridIcon, TableIcon } from "lucide-react"

import { Button } from "@/components/ui/button"

import type { ViewMode } from "./api"

type Props = {
  value: ViewMode
  label: string
  disabled?: boolean
  onChange: (value: ViewMode) => void
}

/** Cards or table. */
export default function ViewToggle({ value, label, disabled, onChange }: Props) {
  const { t } = useTranslation()
  return (
    <div className="flex gap-1 rounded-lg border p-0.5" role="group" aria-label={label}>
      {(["cards", "table"] as const).map((view) => {
        const Icon = view === "cards" ? LayoutGridIcon : TableIcon
        return (
          <Button key={view} type="button" size="sm" variant={value === view ? "secondary" : "ghost"} aria-pressed={value === view} disabled={disabled} onClick={() => onChange(view)}>
            <Icon />{t(`collections.public.${view}`)}
          </Button>
        )
      })}
    </div>
  )
}
