import { useTranslation } from "react-i18next"
import { SearchableOptionPicker } from "@/components/inventory/shared/searchable-option-picker"
import type { EntryTemplate } from "@/utils/api/inventory"

/** Chooses the template for a new entry. Not shown without any. value is a uuid, or empty for none. */
export function TemplatePicker({ templates, value, onChange }: {
  templates: EntryTemplate[] | null
  value: string
  onChange: (template: EntryTemplate | null) => void
}) {
  const { t } = useTranslation()
  if (!templates?.length) return null
  return (
    <SearchableOptionPicker
      label={t("templates.template")}
      options={[{ id: "", label: t("templates.none") }, ...templates.map(({ uuid, name }) => ({ id: uuid, label: name }))]}
      value={value}
      onChange={(uuid) => onChange(templates.find((template) => template.uuid === uuid) ?? null)}
      placeholder={t("templates.search")}
      emptyLabel={t("templates.notFound")}
    />
  )
}
