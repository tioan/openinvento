import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Trash2 } from "lucide-react"

import { askConfirm } from "@/components/confirm/confirm"
import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { ApiError } from "@/utils/api/base"
import { getModuleSettings, updateModuleSettings, type ModuleSettingField, type ModuleSettingValue } from "@/utils/api/modules"

/** The form for the settings that a module lists in its module.json, for the instance or for one inventory. */
export function ModuleSettingsForm({ module, inventoryUuid }: { module: string; inventoryUuid?: string }) {
  const { t } = useTranslation()
  const [fields, setFields] = useState<ModuleSettingField[] | null>(null)
  // Only what was changed, so that saving leaves everything else as it is.
  const [changes, setChanges] = useState<Record<string, ModuleSettingValue>>({})
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    getModuleSettings(module, inventoryUuid).then(
      (loaded) => { if (active) setFields(loaded) },
      () => { if (active) setError(t("settings.moduleSettings.failed")) },
    )
    return () => { active = false }
  }, [module, inventoryUuid, t])

  // Translations live in the locale files; module.json only has the English fallback texts.
  const text = (field: ModuleSettingField, part: string, fallback: string) =>
    t(`modules.${module}.settings.${field.key}.${part}`, { defaultValue: fallback })

  function change(key: string, value: ModuleSettingValue) {
    setSaved(false)
    setChanges((current) => ({ ...current, [key]: value }))
  }

  async function save(values: Record<string, ModuleSettingValue>) {
    setSaving(true)
    setSaved(false)
    setError("")
    try {
      setFields(await updateModuleSettings(module, values, inventoryUuid))
      setChanges((current) => Object.fromEntries(Object.entries(current).filter(([key]) => !(key in values))))
      setSaved(true)
    } catch (reason) {
      const params = reason instanceof ApiError ? (reason.payload as { params?: { parameter?: string } } | null)?.params : undefined
      const wrong = fields?.find((field) => field.key === params?.parameter)
      setError(wrong
        ? t("settings.moduleSettings.invalid", { label: text(wrong, "label", wrong.label) })
        : t("settings.moduleSettings.failed"))
    } finally {
      setSaving(false)
    }
  }

  /** The trash button of a secret deletes at once, without "Save settings", so it asks. */
  async function removeSecret(key: string, label: string) {
    if (!await askConfirm({
      title: t("settings.moduleSettings.removeSecretQuestion.title"),
      text: t("settings.moduleSettings.removeSecretQuestion.text", { label }),
      action: t("actions.remove"),
      destructive: true,
    })) return
    void save({ [key]: null })
  }

  if (!fields) return <p className="text-sm text-muted-foreground">{error || t("settings.moduleSettings.loading")}</p>

  function control(field: ModuleSettingField, id: string, label: string) {
    const changed = changes[field.key]
    if (field.type === "secret") {
      return <div className="flex gap-2">
        <Input id={id} type="password" autoComplete="new-password" maxLength={1000} value={typeof changed === "string" ? changed : ""} onChange={(event) => change(field.key, event.target.value)} />
        {(field.has_value || field.needs_value) && <Button type="button" variant="outline" size="icon" disabled={saving} aria-label={t("settings.moduleSettings.removeSecret", { label })} onClick={() => void removeSecret(field.key, label)}><Trash2 /></Button>}
      </div>
    }
    const value = changed === undefined ? field.value : changed
    if (field.type === "select") {
      return <select id={id} className="h-9 w-full rounded-lg border bg-background px-2 text-sm" value={typeof value === "string" ? value : ""} onChange={(event) => change(field.key, event.target.value || null)}>
        {(field.value === null || value === null) && <option value="">{t("settings.moduleSettings.notSet")}</option>}
        {field.options.map((option) => <option key={option.value} value={option.value}>{text(field, `options.${option.value}`, option.label)}</option>)}
      </select>
    }
    if (field.type === "number") {
      return <Input id={id} type="number" step="any" className="w-32" min={field.min ?? undefined} max={field.max ?? undefined} value={typeof value === "number" ? value : ""} onChange={(event) => change(field.key, event.target.value === "" ? null : event.target.valueAsNumber)} />
    }
    return <Input id={id} maxLength={1000} value={typeof value === "string" ? value : ""} onChange={(event) => change(field.key, event.target.value)} />
  }

  // An empty secret means that nobody entered a new one.
  const secrets = new Set(fields.filter((field) => field.type === "secret").map((field) => field.key))
  const toSave = Object.fromEntries(Object.entries(changes).filter(([key, value]) => !(secrets.has(key) && value === "")))

  return (
    <form className="grid max-w-xl gap-5" onSubmit={(event) => { event.preventDefault(); void save(toSave) }}>
      {fields.map((field) => {
        const id = `module-setting-${module}-${field.key}`
        const label = text(field, "label", field.label)
        const description = text(field, "description", field.description)
        return <Field key={field.key}>
          {field.type === "bool"
            ? <FieldLabel className="flex-row items-center gap-4 font-normal">
                <Switch checked={Boolean(changes[field.key] ?? field.value)} disabled={saving} onCheckedChange={(checked) => change(field.key, checked)} />
                {label}
              </FieldLabel>
            : <>
                <FieldLabel htmlFor={id}>{label}</FieldLabel>
                {control(field, id, label)}
              </>}
          {description && <FieldDescription>{description}</FieldDescription>}
          {field.type === "secret" && field.has_value && <FieldDescription>{t("settings.moduleSettings.secretSaved")}</FieldDescription>}
          {field.type === "secret" && field.needs_value && <FieldDescription className="text-destructive">{t("settings.moduleSettings.secretUnreadable")}</FieldDescription>}
        </Field>
      })}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex items-center gap-3">
        <Button type="submit" size="sm" disabled={saving || Object.keys(toSave).length === 0}>{t("settings.moduleSettings.save")}</Button>
        {saved && <p role="status" className="text-sm text-muted-foreground">{t("settings.moduleSettings.saved")}</p>}
      </div>
    </form>
  )
}
