import { useTranslation } from "react-i18next"

import { Combobox, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxList } from "@/components/ui/combobox"

import type { Place } from "./api"
import { labelOf } from "./use-places"

type PlacePickerProps = { places: Place[]; value: Place | null; label: string; disabled?: boolean; onChange: (place: Place | null) => void }

export default function PlacePicker({ places, value, label, disabled = false, onChange }: PlacePickerProps) {
  const { t } = useTranslation()
  return (
    <Combobox<Place> items={places} value={value} onValueChange={onChange} itemToStringValue={(item) => item.uuid} itemToStringLabel={labelOf} disabled={disabled || places.length === 0}>
      <ComboboxInput className="h-9 w-full" aria-label={label} placeholder={label} showClear />
      <ComboboxContent>
        <ComboboxEmpty>{t("stocktake.start.noPlaces")}</ComboboxEmpty>
        <ComboboxList>
          {(item: Place) => <ComboboxItem key={item.uuid} value={item}>{labelOf(item)}</ComboboxItem>}
        </ComboboxList>
      </ComboboxContent>
    </Combobox>
  )
}
