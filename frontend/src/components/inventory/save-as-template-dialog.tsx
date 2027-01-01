import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { useNavigate } from "react-router"
import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { inventoryApi, type EntryTemplate, type InventoryEntry } from "@/utils/api/inventory"
import { templateError } from "@/utils/templates"

const NAME_MAX_LENGTH = 100

type Original = Pick<InventoryEntry, "uuid" | "name">

/** Asks for a name and stores an entry of any type as a template. Closed while entry is null. */
export function SaveAsTemplateDialog({ entry, onClose }: { entry: Original | null; onClose: () => void }) {
  // Mounted again each time it opens, so that it starts with the name of the entry.
  return entry && <OpenDialog entry={entry} onClose={onClose} />
}

function OpenDialog({ entry, onClose }: { entry: Original; onClose: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [saved, setSaved] = useState<EntryTemplate | null>(null)

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saved) {
      navigate("/app/inventory-settings/templates")
      return
    }
    const name = new FormData(event.currentTarget).get("name")?.toString().trim()
    if (!name) return
    setSaving(true)
    setError("")
    try {
      setSaved(await inventoryApi.saveAsTemplate(entry.uuid, name))
    } catch (reason) {
      setError(templateError(reason, t))
    } finally {
      setSaving(false)
    }
  }

  return (
    <InventoryModal
      title={t(saved ? "templates.saved" : "templates.saveAs")}
      open
      submitting={saving}
      submitLabel={saved ? t("templates.manage") : undefined}
      cancelLabel={saved ? t("actions.close") : undefined}
      onClose={onClose}
      onSubmit={save}
    >
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {saved ? (
        <p role="status" className="text-sm break-words">{t("templates.savedText", { name: saved.name })}</p>
      ) : (
        <>
          <label className="grid gap-1.5 text-sm font-medium">
            {t("templates.name")}
            <input
              autoFocus
              name="name"
              maxLength={NAME_MAX_LENGTH}
              required
              defaultValue={entry.name.slice(0, NAME_MAX_LENGTH)}
              className="h-10 rounded-lg border bg-background px-3 font-normal"
            />
          </label>
          <p className="text-xs text-muted-foreground">{t("templates.saveAsHint")}</p>
        </>
      )}
    </InventoryModal>
  )
}
