import { useEffect, useMemo, useState } from "react"
import { useTranslation } from "react-i18next"

import { SearchableOptionPicker } from "@/components/inventory/shared/searchable-option-picker"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import type { ListActionProps } from "@/slots/slot-manager"
import { bulkApi, type InventoryCheck } from "@/utils/api/bulk"
import { BulkDialog } from "./BulkDialog"
import { otherInventories } from "./other-inventories"
import { placeOptions, type Place } from "./places"
import { SelectField } from "./SelectField"

const NO_PLACE = "none"

/** Moves the selected entries to another inventory, after showing what doesn't fit there. */
export function InventoryDialog({ entries, onClose, onDeselect }: ListActionProps) {
  const { t } = useTranslation()
  const { inventories, selectedInventoryUuid } = useSelectedInventory()
  const targets = otherInventories(inventories, selectedInventoryUuid)
  const [target, setTarget] = useState(targets.length === 1 ? targets[0].uuid : "")
  const [places, setPlaces] = useState<Place[] | null>(null)
  const [chosen, setChosen] = useState("")
  const [check, setCheck] = useState<InventoryCheck | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [confirmed, setConfirmed] = useState(false)
  const [error, setError] = useState<unknown>(null)

  // The list can load again while the dialog is open. Only other entries need a new check.
  const key = entries.map(({ uuid }) => uuid).join()
  useEffect(() => {
    if (!target) return
    let active = true
    Promise.all([bulkApi.checkInventory(key.split(","), target), bulkApi.listPlaces(target)]).then(
      ([loaded, found]) => { if (active) { setCheck(loaded); setPlaces(found) } },
      (reason: unknown) => { if (active) setError(reason) },
    )
    return () => { active = false; setCheck(null); setPlaces(null); setConfirmed(false); setError(null) }
  }, [key, target, attempt])

  const options = useMemo(() => {
    if (!places || !check) return []
    const found = placeOptions(places, check.top_types)
    return check.top_types.every((type) => type === "article" || type === "area") ? [{ id: NO_PLACE, label: t("bulk.move.noPlace") }, ...found] : found
  }, [places, check, t])
  const isChosen = options.some(({ id }) => id === chosen)
  const lost = check ? [
    ...check.lost.categories.map(({ name, count }) => t("bulk.inventory.lostCategory", { name, count })),
    ...check.lost.fields.map(({ name, count }) => t("bulk.inventory.lostField", { name, count })),
  ] : []

  async function submit() {
    try {
      return await bulkApi.moveToInventory(entries, target, chosen === NO_PLACE ? null : chosen, confirmed)
    } catch (reason) {
      // Something may have changed since the check.
      setAttempt((current) => current + 1)
      throw reason
    }
  }

  return (
    <BulkDialog
      title={t("bulk.inventory.action")}
      description={t("bulk.inventory.description", { count: entries.length })}
      submitLabel={t("bulk.move.submit")}
      checkError={error}
      disabled={!isChosen || (lost.length > 0 && !confirmed)}
      endsSelection
      submit={submit}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      <SelectField label={t("bulk.inventory.label")} value={target} onChange={(value) => { setTarget(value); setChosen("") }}>
        {!target && <option value="">{t("bulk.inventory.choose")}</option>}
        {targets.map(({ uuid, name }) => <option key={uuid} value={uuid}>{name}</option>)}
      </SelectField>
      {target && !check && !error && <p className="text-sm text-muted-foreground">{t("bulk.loading")}</p>}
      {check && <>
        <SearchableOptionPicker
          label={t("bulk.move.place")}
          placeholder={t("bulk.move.search")}
          emptyLabel={t("bulk.move.none")}
          options={options}
          // Without a choice, the picker shows this text.
          value={isChosen ? chosen : t("bulk.move.choose")}
          onChange={setChosen}
        />
        <div className="grid gap-1 text-sm wrap-anywhere">
          {check.nested > 0 && <p>{t("bulk.inventory.nested", { count: check.nested })}</p>}
          {check.new_tags.length > 0 && <p>{t("bulk.inventory.newTags", { names: check.new_tags.join(", ") })}</p>}
          <p className="text-muted-foreground">{t("bulk.inventory.stays")}</p>
        </div>
      </>}
      {lost.length > 0 && <div className="grid gap-2 rounded-lg border border-destructive/40 p-3 text-sm wrap-anywhere">
        <p className="font-medium">{t("bulk.inventory.lost")}</p>
        <ul className="grid list-disc gap-1 pl-5">{lost.map((line, index) => <li key={index}>{line}</li>)}</ul>
        <label className="flex items-start gap-2">
          <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} className="mt-0.5 size-4 shrink-0 accent-destructive" />
          {t("bulk.inventory.confirm")}
        </label>
      </div>}
    </BulkDialog>
  )
}
