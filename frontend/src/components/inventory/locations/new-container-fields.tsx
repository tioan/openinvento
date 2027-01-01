import { useState } from "react"
import { useTranslation } from "react-i18next"
import { TemplatePicker } from "@/components/inventory/shared/template-picker"
import { useEntryTemplates } from "@/hooks/use-entry-templates"
import type { EntryTemplate, InventoryEntry } from "@/utils/api/inventory"
import { templateExtras } from "@/utils/templates"

/**
 * The name of a new area, shelf or box and the template it starts with, as the inputs "name" and "template" of a form.
 * The server adds the rest of the template to the entry.
 */
export function NewContainerFields({ type, label, placeholder, maxLength }: {
  type: Exclude<InventoryEntry["type"], "article">
  label: string
  placeholder?: string
  maxLength?: number
}) {
  const { t, i18n } = useTranslation()
  const templates = useEntryTemplates(type)
  const [name, setName] = useState("")
  const [template, setTemplate] = useState<EntryTemplate | null>(null)
  const extras = template ? templateExtras(template, t, i18n.language) : ""

  function choose(chosen: EntryTemplate | null) {
    // A name that was typed stays.
    if (name === "" || name === template?.entry_name) setName(chosen?.entry_name ?? "")
    setTemplate(chosen)
  }

  return (
    <>
      <TemplatePicker templates={templates} value={template?.uuid ?? ""} onChange={choose} />
      <label className="grid gap-1.5 text-sm font-medium">
        {label}
        <input
          autoFocus
          name="name"
          required
          maxLength={maxLength}
          placeholder={placeholder}
          value={name}
          onChange={(event) => setName(event.target.value)}
          className="h-10 rounded-lg border bg-background px-3 font-normal outline-none focus:ring-2 focus:ring-ring"
        />
      </label>
      {template && <input type="hidden" name="template" value={template.uuid} />}
      {extras && <p data-template-extras className="text-sm text-muted-foreground">{t("templates.alsoIncluded", { extras })}</p>}
    </>
  )
}
