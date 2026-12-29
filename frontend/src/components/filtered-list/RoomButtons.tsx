import { useTranslation } from "react-i18next"

import { Choices } from "@/components/choice"

import type { FilterOption } from "./filters"

type Props = {
  options: FilterOption[]
  chosen: string[]
  // How many items there are in any room or none.
  total: number
  onChange: (keys: string[]) => void
}

// No room has this key.
const ALL = ""

/** A row of buttons for the rooms: "All" takes the choice back, the others add up. */
export default function RoomButtons({ options, chosen, total, onChange }: Props) {
  const { t } = useTranslation()
  const textOf = (key: string) => {
    if (key === ALL) return `${t("filteredList.all")} (${total})`
    const room = options.find((option) => option.key === key)
    return `${room?.name ?? ""} (${room?.count ?? 0})`
  }
  return (
    <Choices
      size="sm" label={t("filteredList.room")} options={[ALL, ...options.map(({ key }) => key)]} values={chosen.length === 0 ? [ALL] : chosen} textOf={textOf}
      onChange={(keys, pressed) => onChange(pressed === ALL ? [] : keys.filter((key) => key !== ALL))}
    />
  )
}
