import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { NewContainerFields } from "@/components/inventory/locations/new-container-fields"
import { NewLabelNotice, type NewLabel } from "@/components/inventory/codes/new-label-notice"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { inventoryApi, type Area } from "@/utils/api/inventory"
import { getParentAreaOptions } from "@/utils/areas"
import { createWithLabel, labelErrorMessage, type LabelledEntry } from "@/utils/label-assignment"

/**
 * Creates an area, or changes the name and the parent area of one. Closed while target is null. A target without an
 * area is a new one, in the parent area if one is given, and can start with a template. areas are all areas, to choose
 * the parent from. A new area can get a label that was printed in advance.
 */
export function AreaDialog({ target, areas, label, onClose, onSaved }: {
  target: { area?: Area; parent?: string } | null
  areas: Area[]
  label?: NewLabel
  onClose: () => void
  onSaved: (saved: LabelledEntry) => Promise<void> | void
}) {
  const { t } = useTranslation()
  const { selectedInventory: inventory } = useSelectedInventory()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const area = target?.area

  function close() {
    setError("")
    onClose()
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!target || !inventory) return
    const form = new FormData(event.currentTarget)
    const name = form.get("name")?.toString().trim()
    if (!name) return
    const parent = form.get("parent")?.toString() || null
    setSaving(true)
    setError("")
    try {
      // The parent only if it was changed here, so a rename never moves the area.
      const saved = area
        ? await inventoryApi.update<Area>("areas", area.uuid, { name, ...(parent !== area.parent ? { parent } : {}) })
        : await createWithLabel(label?.code, { name, type: "area" }, () => inventoryApi.create<Area>("areas", {
            name, parent, inventory: inventory.uuid, template: form.get("template") ?? undefined, label_code_input: label?.code,
          }))
      close()
      await onSaved(saved)
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(labelErrorMessage(t, reason, t("areas.errors.save")))
    } finally {
      setSaving(false)
    }
  }

  return (
    <InventoryModal
      title={area ? t("areas.editArea") : t("areas.newArea")}
      open={target !== null}
      submitting={saving}
      onClose={close}
      onSubmit={save}
    >
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {label && target && !area && <NewLabelNotice label={label} />}
      {target && !area ? <NewContainerFields type="area" label={t("areas.areaName")} placeholder={t("areas.namePlaceholder")} /> : <label className="grid gap-1.5 text-sm font-medium">
        {t("areas.areaName")}
        <input
          autoFocus
          name="name"
          defaultValue={area?.name}
          className="h-10 rounded-lg border bg-background px-3 font-normal outline-none focus:ring-2 focus:ring-ring"
          placeholder={t("areas.namePlaceholder")}
          required
        />
      </label>}
      <label className="grid gap-1.5 text-sm font-medium">
        {t("areas.parentArea")}
        {/* A long path must not make the dialog wider than it is. */}
        <select
          name="parent"
          defaultValue={(area ? area.parent : target?.parent) ?? ""}
          className="h-10 min-w-0 rounded-lg border bg-background px-3 font-normal"
        >
          <option value="">{t("areas.noParentArea")}</option>
          {getParentAreaOptions(areas, area?.uuid).map((option) => <option key={option.area.uuid} value={option.area.uuid}>{option.label}</option>)}
        </select>
      </label>
    </InventoryModal>
  )
}
