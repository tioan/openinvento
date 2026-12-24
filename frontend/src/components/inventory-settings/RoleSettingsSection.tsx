import { useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Switch } from "@/components/ui/switch"
import { inventoryApi, type InventoryRole, type RoleSettings, memberThingKeys } from "@/utils/api/inventory"

const SWITCHES = ["editors_delete", "borrowers_take_stock", "everybody_sees_history", "only_admins_publish"] as const

type RoleSettingsSectionProps = {
  inventoryUuid: string
  settings: RoleSettings
  onChange: (settings: RoleSettings) => void
}

/** What an Admin can change about the roles of an inventory. Every change is saved at once. */
export function RoleSettingsSection({ inventoryUuid, settings, onChange }: RoleSettingsSectionProps) {
  const { t } = useTranslation()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")

  async function save(changes: Parameters<typeof inventoryApi.updateRoleSettings>[1]) {
    setSaving(true)
    setError("")
    try {
      onChange(await inventoryApi.updateRoleSettings(inventoryUuid, changes))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("settings.inventory.saveError"))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="mt-8 grid max-w-2xl gap-5" aria-labelledby="role-settings">
      <h3 id="role-settings" className="text-lg font-semibold">{t("roles.settings.title")}</h3>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <Field>
        <FieldLabel htmlFor="new-member-role">{t("roles.settings.newMemberRole")}</FieldLabel>
        <select
          id="new-member-role" className="h-9 w-48 rounded-lg border bg-background px-2 text-sm" disabled={saving}
          value={settings.new_member_role}
          onChange={(event) => void save({ new_member_role: event.target.value as InventoryRole })}
        >
          {(["viewer", "editor"] as const).map((role) => <option key={role} value={role}>{t(`roles.${role}.name`)}</option>)}
        </select>
        <FieldDescription>{t("roles.settings.newMemberRoleDescription")}</FieldDescription>
      </Field>
      {SWITCHES.map((name) => (
        <Field key={name}>
          <FieldLabel className="flex-row items-center gap-4 font-normal">
            <Switch checked={settings[name]} disabled={saving} onCheckedChange={(checked) => void save({ [name]: checked })} />
            {t(`roles.settings.${name}.label`)}
          </FieldLabel>
          <FieldDescription>{t(`roles.settings.${name}.description`)}</FieldDescription>
          {name === "only_admins_publish" && settings.public_count > 0 && <PublicThings settings={settings} />}
        </Field>
      ))}
    </section>
  )
}

/** The switch closes nothing, so an Admin sees here what somebody else made public. */
function PublicThings({ settings }: { settings: RoleSettings }) {
  const { t } = useTranslation()
  const more = settings.public_count - settings.public.length
  return <div className="rounded-lg border p-3 text-sm">
    <p>{t("roles.settings.publicThings", { count: settings.public_count })}</p>
    <ul className="mt-2 grid gap-1">
      {settings.public.map((thing) => {
        const kind = t(memberThingKeys(thing.kind), { count: 1 })
        return <li key={thing.path}>
          <Link to={thing.path} className="underline underline-offset-4">{thing.name || kind}</Link>
          <span className="text-muted-foreground">{[thing.name && kind, thing.owner].filter(Boolean).map((text) => ` · ${text}`)}</span>
        </li>
      })}
      {more > 0 && <li className="text-muted-foreground">{t("roles.settings.publicMore", { count: more })}</li>}
    </ul>
  </div>
}
