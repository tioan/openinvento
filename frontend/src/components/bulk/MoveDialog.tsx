import { useMemo, useState } from "react"
import { useTranslation } from "react-i18next"

import { SearchableOptionPicker } from "@/components/inventory/shared/searchable-option-picker"
import { useLoaded } from "@/hooks/use-loaded"
import type { ListActionProps } from "@/slots/slot-manager"
import { bulkApi } from "@/utils/api/bulk"
import { inventoryApi } from "@/utils/api/inventory"
import { BulkDialog } from "./BulkDialog"
import { placeOptions, type Place } from "./places"

const NO_PLACE = "none"

const loadPlaces = async (): Promise<Place[]> =>
  (await Promise.all([inventoryApi.listAreas(), inventoryApi.listShelves(), inventoryApi.listBoxes()])).flat()

/** Moves the selected entries to one place. What is in a selected box or shelf stays in it. */
export function MoveDialog({ entries, onClose, onDeselect }: ListActionProps) {
  const { t } = useTranslation()
  const { data: places, error: loadError } = useLoaded(loadPlaces)
  const [chosen, setChosen] = useState("")

  const options = useMemo(() => {
    const found = placeOptions(places ?? [], entries.map(({ type }) => type), new Set(entries.map(({ uuid }) => uuid)))
    // Only articles can have no place, and areas can be at the top level.
    if (!entries.every(({ type }) => type === "article" || type === "area")) return found
    const label = entries.every(({ type }) => type === "area") ? t("areas.noParentArea") : t("bulk.move.noPlace")
    return [{ id: NO_PLACE, label }, ...found]
  }, [entries, places, t])
  const isChosen = options.some(({ id }) => id === chosen)

  return (
    <BulkDialog
      title={t("bulk.move.title")}
      description={t("bulk.move.description", { count: entries.length })}
      submitLabel={t("bulk.move.submit")}
      loadError={loadError}
      disabled={!isChosen}
      endsSelection
      submit={() => bulkApi.move(entries, chosen === NO_PLACE ? null : chosen)}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      <SearchableOptionPicker
        label={t("bulk.move.place")}
        placeholder={t("bulk.move.search")}
        emptyLabel={places || loadError ? t("bulk.move.none") : t("bulk.loading")}
        options={options}
        // Without a choice, the picker shows this text.
        value={isChosen ? chosen : t("bulk.move.choose")}
        onChange={setChosen}
      />
      {entries.some(({ type }) => type !== "article") && <p className="text-sm text-muted-foreground">{t("bulk.move.contents")}</p>}
    </BulkDialog>
  )
}
