import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { inventoryApi, type InventoryWithoutAdmin } from "@/utils/api/inventory"

/** Inventories whose last Admin is gone. An instance administrator makes one of the members Admin. Usually empty. */
export function InventoriesWithoutAdmin() {
  const { t } = useTranslation()
  const [inventories, setInventories] = useState<InventoryWithoutAdmin[]>([])
  const [chosen, setChosen] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")

  useEffect(() => {
    let isCurrent = true
    // The rest of the page is about the users, and works without this.
    inventoryApi.listInventoriesWithoutAdmin().then((loaded) => { if (isCurrent) setInventories(loaded.inventories) }).catch(() => {})
    return () => { isCurrent = false }
  }, [])

  async function save(inventory: InventoryWithoutAdmin) {
    setSaving(true)
    setError("")
    try {
      await inventoryApi.nameAdmin(inventory.uuid, chosen[inventory.uuid])
      setInventories((current) => current.filter(({ uuid }) => uuid !== inventory.uuid))
    } catch {
      setError(t("roles.withoutAdmin.failed"))
    } finally {
      setSaving(false)
    }
  }

  if (inventories.length === 0) return null
  return (
    <section className="mb-8 grid gap-3 rounded-xl border p-4" aria-labelledby="without-admin">
      <div>
        <h3 id="without-admin" className="font-semibold">{t("roles.withoutAdmin.title")}</h3>
        <p className="text-sm text-muted-foreground">{t("roles.withoutAdmin.description")}</p>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {inventories.map((inventory) => (
        <div key={inventory.uuid} className="flex flex-wrap items-center gap-2">
          <span className="min-w-40 flex-1 font-medium wrap-anywhere">{inventory.name}</span>
          {inventory.members.every((member) => member.role_from_group)
            ? <p className="basis-full text-sm text-muted-foreground">{t("roles.withoutAdmin.fromGroups")}</p>
            : <><select
            className="h-9 rounded-lg border bg-background px-2 text-sm" disabled={saving}
            aria-label={t("roles.withoutAdmin.select", { name: inventory.name })}
            value={chosen[inventory.uuid] ?? ""}
            onChange={(event) => setChosen((current) => ({ ...current, [inventory.uuid]: event.target.value }))}
          >
            <option value="">{t("roles.withoutAdmin.choose")}</option>
            {inventory.members.filter((member) => !member.role_from_group).map((member) => <option key={member.uuid} value={member.uuid}>{`${member.name || member.username} (${t(`roles.${member.role}.name`)})`}</option>)}
          </select>
          <Button size="sm" disabled={saving || !chosen[inventory.uuid]} onClick={() => void save(inventory)}>{t("roles.withoutAdmin.save")}</Button></>}
        </div>
      ))}
    </section>
  )
}
