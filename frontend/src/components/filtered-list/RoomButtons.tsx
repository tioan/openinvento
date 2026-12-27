import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

import type { FilterOption } from "./filters"

type Props = {
  options: FilterOption[]
  chosen: string[]
  // How many items there are in any room or none.
  total: number
  onChange: (keys: string[]) => void
}

/** A row of buttons for the rooms: "All" takes the choice back, the others add up. */
export default function RoomButtons({ options, chosen, total, onChange }: Props) {
  const { t } = useTranslation()
  const button = (key: string, name: string, count: number, pressed: boolean, keys: string[]) => (
    <Button key={key} type="button" size="sm" variant={pressed ? "default" : "outline"} className="max-w-full" aria-pressed={pressed} onClick={() => onChange(keys)}>
      <span className="truncate">{name} ({count})</span>
    </Button>
  )
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={t("filteredList.room")}>
      {button("", t("filteredList.all"), total, chosen.length === 0, [])}
      {options.map(({ key, name, count }) => {
        const pressed = chosen.includes(key)
        return button(key, name, count, pressed, pressed ? chosen.filter((other) => other !== key) : [...chosen, key])
      })}
    </div>
  )
}
