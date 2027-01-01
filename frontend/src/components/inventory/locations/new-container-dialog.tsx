import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { BoxLocationFields, type BoxLocation } from "@/components/inventory/locations/box-location-fields"
import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { NewContainerFields } from "@/components/inventory/locations/new-container-fields"
import { NewLabelNotice, type NewLabel } from "@/components/inventory/codes/new-label-notice"
import { inventoryApi, type Area, type Box, type Shelf } from "@/utils/api/inventory"
import { getAreaOptions } from "@/utils/areas"
import { createWithLabel, labelErrorMessage, type LabelledEntry } from "@/utils/label-assignment"

/** Creates a shelf or a box from a page that isn't the one of its place, so the place is chosen here. */
export function NewContainerDialog({ type, inventory, areas, start, label, onClose, onCreated }: {
  type: "shelf" | "box"
  inventory: string
  areas: Area[]
  start: BoxLocation
  label?: NewLabel
  onClose: () => void
  onCreated: (created: LabelledEntry) => void
}) {
  const { t } = useTranslation()
  const [location, setLocation] = useState(start)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const name = form.get("name")?.toString().trim()
    if (!name || !location.area) return
    setSaving(true)
    setError("")
    try {
      onCreated(await createWithLabel(label?.code, { name, type }, () => inventoryApi.create<Shelf | Box>(type === "shelf" ? "shelves" : "boxes", {
        name, inventory,
        ...(type === "shelf" ? { area: location.area } : location),
        template: form.get("template") ?? undefined,
        label_code_input: label?.code,
      })))
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(labelErrorMessage(t, reason, t("areas.detail.errors.save")))
    } finally {
      setSaving(false)
    }
  }

  return (
    <InventoryModal title={t(`assignLabel.new.${type}`)} open submitting={saving} submitDisabled={areas.length === 0} onClose={onClose} onSubmit={save}>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {label && <NewLabelNotice label={label} />}
      {areas.length === 0 ? <p className="text-sm">{t("assignLabel.needsArea")}</p> : (
        <>
          <NewContainerFields type={type} label={t("areas.detail.fields.name")} maxLength={120} />
          {type === "box" ? <BoxLocationFields areas={areas} value={location} onChange={setLocation} /> : (
            <label className="grid gap-1.5 text-sm font-medium">
              {t("areas.detail.fields.area")}
              <select
                name="area"
                required
                value={location.area}
                onChange={(event) => setLocation({ area: event.target.value, shelf: null, parent_box: null })}
                className="h-10 min-w-0 rounded-lg border bg-background px-3 font-normal"
              >
                {!location.area && <option value="">{t("assignLabel.pickArea")}</option>}
                {getAreaOptions(areas).map((option) => <option key={option.area.uuid} value={option.area.uuid}>{option.label}</option>)}
              </select>
            </label>
          )}
        </>
      )}
    </InventoryModal>
  )
}
