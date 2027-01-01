import { useEffect, useId, useState, type FormEvent } from "react"
import { ListPlus, Plus, Save } from "lucide-react"
import { useTranslation } from "react-i18next"

import { CategoryFields } from "@/components/inventory/categories/category-fields"
import { FieldFacts } from "@/components/inventory/categories/field-facts"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { inventoryApi, type InventoryEntry } from "@/utils/api/inventory"
import { ENTRY_PATHS } from "@/utils/entry-path"
import { isFieldValueChanged, readFieldValue } from "@/utils/field-values"
import { getFieldLabel } from "@/utils/i18n-labels"

// Only articles have a stock.
const STOCK_FIELDS = ["minimum_quantity", "stock_level"]

/** The field values of an area, a shelf or a box. Articles have them in the form of their page. */
export function EntryFields({ entry: uuid }: { entry: string }) {
  const { t } = useTranslation()
  const canEdit = useCan("edit")
  const id = useId()
  const [entry, setEntry] = useState<InventoryEntry | null>(null)
  const [shown, setShown] = useState<string[]>([])
  const [changed, setChanged] = useState(false)
  const [saving, setSaving] = useState(false)
  // A new key gives the inputs the stored values again.
  const [version, setVersion] = useState(0)
  const [error, setError] = useState("")

  function show(loaded: InventoryEntry) {
    setEntry(loaded)
    setShown((loaded.field_values ?? []).map((value) => value.field))
    setChanged(false)
    setVersion((current) => current + 1)
  }

  useEffect(() => {
    let active = true
    inventoryApi.getEntry<InventoryEntry>(uuid)
      .then((loaded) => { if (active && loaded) show(loaded) })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : t("entryFields.loadError")) })
    return () => { active = false }
  }, [uuid, t])

  const values = entry?.field_values ?? []
  const fields = entry?.category_fields ?? []
  const shownFields = fields.filter((field) => shown.includes(field.uuid))
  const available = fields.filter((field) => !shown.includes(field.uuid) && !STOCK_FIELDS.includes(field.key))

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!entry) return
    const form = event.currentTarget
    setSaving(true)
    setError("")
    try {
      show(await inventoryApi.update<InventoryEntry>(ENTRY_PATHS[entry.type], entry.uuid, {
        // Only those that were changed: somebody else can have changed the others since.
        field_values: shownFields.flatMap((field) => {
          const stored = values.find((value) => value.field === field.uuid)
          return readFieldValue(form, field, stored).filter((value) => isFieldValueChanged(value, stored))
        }),
        field_values_remove_input: values.filter((value) => !shown.includes(value.field)).map((value) => value.field),
      }))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("entryFields.saveError"))
    } finally {
      setSaving(false)
    }
  }

  if (!error && (canEdit ? fields : values).length === 0) return null

  return (
    <section className="grid gap-4 rounded-xl border bg-muted/15 p-4 sm:p-5" aria-labelledby={`${id}-heading`}>
      <h2 id={`${id}-heading`} className="flex items-center gap-2 text-sm font-semibold"><ListPlus className="size-4" />{t("entryFields.title")}</h2>
      {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm break-words text-destructive">{error}</p>}
      {!canEdit && <FieldFacts fields={fields} values={values} />}
      {canEdit && available.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {available.map((field) => (
            <Button key={field.uuid} type="button" variant="outline" size="xs" className="rounded-full px-3 py-3.5" aria-label={t("articles.page.addGlobalField", { field: getFieldLabel(field) })} onClick={() => { setShown((current) => [...current, field.uuid]); setChanged(true) }}>
              <Plus className="size-3" />{getFieldLabel(field)}
            </Button>
          ))}
        </div>
      )}
      {canEdit && (shownFields.length > 0 || changed) && (
        <form className="grid gap-4" onSubmit={(event) => void save(event)} onChange={() => setChanged(true)}>
          <CategoryFields key={version} fields={shownFields} values={values} onRemoveField={(field) => { setShown((current) => current.filter((item) => item !== field.uuid)); setChanged(true) }} />
          {changed && <Button type="submit" size="sm" className="justify-self-start" disabled={saving}><Save />{t(saving ? "saving" : "save")}</Button>}
        </form>
      )}
    </section>
  )
}
