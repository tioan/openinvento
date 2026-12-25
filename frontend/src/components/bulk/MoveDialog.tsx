import { useMemo, useState } from "react"
import { useTranslation } from "react-i18next"

import { SearchableOptionPicker } from "@/components/inventory/searchable-option-picker"
import { useLoaded } from "@/hooks/use-loaded"
import type { EntryType, ListActionProps } from "@/slots/slot-manager"
import { bulkApi } from "@/utils/api/bulk"
import { inventoryApi, type InventoryEntry } from "@/utils/api/inventory"
import { BulkDialog } from "./BulkDialog"

type Place = Pick<InventoryEntry, "uuid" | "name" | "type" | "parent">

/** Where entries of a type can be (INVENTORY_ENTRY_TYPE_CONFIG in the backend). Articles can also have no place. */
const PLACES: Record<EntryType, EntryType[]> = {
  area: [],
  shelf: ["area"],
  box: ["area", "shelf", "box"],
  article: ["area", "shelf", "box"],
}
const NO_PLACE = "none"

const loadPlaces = async (): Promise<Place[]> =>
  (await Promise.all([inventoryApi.listAreas(), inventoryApi.listShelves(), inventoryApi.listBoxes()])).flat()

/** The place and those it is in, from the outside in. */
function chainOf(place: Place, byId: Map<string, Place>) {
  const chain: Place[] = []
  let node: Place | undefined = place
  while (node && !chain.includes(node)) {
    chain.unshift(node)
    node = node.parent ? byId.get(node.parent) : undefined
  }
  return chain
}

/** Moves the selected entries to one place. What is in a selected box or shelf stays in it. */
export function MoveDialog({ entries, onClose, onDeselect }: ListActionProps) {
  const { t } = useTranslation()
  const { data: places, error: loadError } = useLoaded(loadPlaces)
  const [chosen, setChosen] = useState("")

  const options = useMemo(() => {
    const byId = new Map(places?.map((place) => [place.uuid, place]))
    const selected = new Set(entries.map(({ uuid }) => uuid))
    const found = [...byId.values()]
      .filter(({ type }) => entries.every((entry) => PLACES[entry.type].includes(type)))
      .map((place) => ({ place, chain: chainOf(place, byId) }))
      // Nothing can go into itself.
      .filter(({ chain }) => !chain.some(({ uuid }) => selected.has(uuid)))
      .map(({ place, chain }) => ({ id: place.uuid, label: chain.map(({ name }) => name).join(" / ") }))
      .sort((a, b) => a.label.localeCompare(b.label, undefined, { numeric: true }))
    return entries.every(({ type }) => type === "article") ? [{ id: NO_PLACE, label: t("bulk.move.noPlace") }, ...found] : found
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
