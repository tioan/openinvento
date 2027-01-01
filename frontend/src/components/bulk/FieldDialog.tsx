import { useState } from "react"
import { useTranslation } from "react-i18next"

import { CategoryFields } from "@/components/inventory/categories/category-fields"
import { useLoaded } from "@/hooks/use-loaded"
import type { ListActionProps } from "@/slots/slot-manager"
import { bulkApi } from "@/utils/api/bulk"
import { inventoryApi, type CategoryField } from "@/utils/api/inventory"
import { readFieldValue } from "@/utils/field-values"
import { getCategoryLabel, getFieldLabel } from "@/utils/i18n-labels"
import { BulkDialog } from "./BulkDialog"
import { SelectField } from "./SelectField"

/** Different on each entry. The server refuses them too. */
const isOwnValue = ({ field_type, key }: CategoryField) => field_type === "barcode" || key === "serial_number"

const loadFields = () => Promise.all([inventoryApi.listCategoryFields(), inventoryApi.listCategories()])

/** Gives the selected entries the same value in one field, or removes the field from them. */
export function FieldDialog({ entries, onClose, onDeselect }: ListActionProps) {
  const { t } = useTranslation()
  const { data, error } = useLoaded(loadFields)
  const [chosen, setChosen] = useState("")
  const [mode, setMode] = useState("set")
  const [fields, categories] = data ?? [[], []]

  // The minimum quantity has an action of its own, and only articles have a stock.
  const available = fields.filter((field) => !isOwnValue(field) && field.key !== "minimum_quantity"
    && (field.key !== "stock_level" || entries.every(({ type }) => type === "article")))
  const field = available.find(({ uuid }) => uuid === chosen)
  const categoryName = (uuid: string) => getCategoryLabel(categories.find((category) => category.uuid === uuid)?.name ?? "")

  async function submit(form: HTMLFormElement) {
    if (!field) throw new Error(t("bulk.field.choose"))
    if (mode === "remove") return bulkApi.removeField(entries, field.uuid)
    const [value] = readFieldValue(form, field)
    if (!value || value.value === null || String(value.value).trim() === "") throw new Error(t("bulk.field.empty"))
    return bulkApi.setField(entries, value)
  }

  return (
    <BulkDialog
      title={t("bulk.field.title")}
      description={t("bulk.field.description", { count: entries.length })}
      submitLabel={t("bulk.change")}
      loadError={error}
      disabled={!field}
      submit={submit}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      <SelectField label={t("bulk.field.label")} value={chosen} onChange={setChosen} disabled={!data}>
        <option value="" disabled>{t(data || error ? "bulk.field.choose" : "bulk.loading")}</option>
        {available.map((each) => (
          <option key={each.uuid} value={each.uuid}>{getFieldLabel(each)}{each.category && ` (${categoryName(each.category)})`}</option>
        ))}
      </SelectField>
      {field && <SelectField label={t("bulk.field.mode")} value={mode} onChange={setMode}>
        <option value="set">{t("bulk.field.set")}</option>
        <option value="remove">{t("bulk.field.remove")}</option>
      </SelectField>}
      {field && mode === "set" && <CategoryFields key={field.uuid} fields={[field]} />}
    </BulkDialog>
  )
}
