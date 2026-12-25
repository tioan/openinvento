import { useEffect, useState } from "react"
import { LogOut, Pencil, ShieldCheck, UserMinus, UserPlus } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Avatar } from "@/components/avatar"
import { RoleDialog } from "@/components/inventory-settings/RoleDialog"
import { RoleSettingsSection } from "@/components/inventory-settings/RoleSettingsSection"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { INVENTORY_ROLES, inventoryApi, type InventoryMembership, type InventoryRole, type InventoryUser, type RoleSettings } from "@/utils/api/inventory"
import { ROLE_REFUSED_EVENT } from "@/utils/api/base"
import { getEnabledModules } from "@/utils/api/modules"

type MembersSectionProps = {
  membership: InventoryMembership
  /** The uuid of the user, or null while it isn't known. */
  ownUuid: string | null
  saving: boolean
  onAdd: (user: string, role: InventoryRole) => Promise<void>
  onRemove: (user: InventoryUser) => void
  onReload: () => Promise<unknown>
}

/** The members of an inventory. Admins invite, remove and choose the roles, everybody else only sees them. */
export function MembersSection({ membership, ownUuid, saving, onAdd, onRemove, onReload }: MembersSectionProps) {
  const { t } = useTranslation()
  const inventory = membership.inventory
  const isAdmin = useCan("admin", inventory.uuid)
  const [selectedUser, setSelectedUser] = useState("")
  // Until somebody chooses one, it is the one of the inventory.
  const [chosenRole, setChosenRole] = useState<InventoryRole | null>(null)
  const [changing, setChanging] = useState<InventoryUser | null>(null)
  const [roleSettings, setRoleSettings] = useState<RoleSettings | null>(null)
  const [hasLoans, setHasLoans] = useState(true)
  const role = chosenRole ?? membership.new_member_role

  useEffect(() => {
    void getEnabledModules().then((modules) => setHasLoans(modules.includes("loans"))).catch(() => {})
  }, [])

  useEffect(() => {
    if (!isAdmin) return
    let isCurrent = true
    // Without them the members can still be managed.
    inventoryApi.getRoleSettings(inventory.uuid).then((loaded) => { if (isCurrent) setRoleSettings(loaded) }).catch(() => {})
    return () => { isCurrent = false }
  }, [inventory.uuid, isAdmin])

  async function add() {
    await onAdd(selectedUser, role)
    setSelectedUser("")
    setChosenRole(null)
  }

  async function saveRole(member: InventoryUser, newRole: InventoryRole) {
    await inventoryApi.changeMemberRole(inventory.uuid, member.uuid, newRole)
    // The own actions come with the list of inventories, which the sidebar loads again.
    if (member.uuid === ownUuid) window.dispatchEvent(new Event(ROLE_REFUSED_EVENT))
    await onReload()
  }

  return <>
    {membership.can_invite && <div className="mb-4 grid gap-2">
      <div className="flex flex-wrap gap-2">
        <select value={selectedUser} onChange={(event) => setSelectedUser(event.target.value)} className="h-9 min-w-48 rounded-md border bg-background px-3 text-sm" aria-label={t("settings.inventory.selectPerson")} disabled={saving || membership.available_users.length === 0}>
          <option value="">{t("settings.inventory.selectPerson")}</option>
          {membership.available_users.map((user) => <option key={user.uuid} value={user.uuid}>{user.name || user.username}</option>)}
        </select>
        <select value={role} onChange={(event) => setChosenRole(event.target.value as InventoryRole)} className="h-9 rounded-md border bg-background px-3 text-sm" aria-label={t("roles.role")} disabled={saving}>
          {INVENTORY_ROLES.map((option) => <option key={option} value={option}>{t(`roles.${option}.name`)}</option>)}
        </select>
        <Button onClick={() => void add()} disabled={saving || !selectedUser}><UserPlus /> {t("settings.inventory.addMember")}</Button>
      </div>
      <p className="text-sm text-muted-foreground">{t(`roles.${role}.description`)}</p>
    </div>}
    {inventory.oidc_managed
      ? <p className="mb-4 flex items-start gap-2 rounded-lg bg-muted/40 p-3 text-sm text-muted-foreground"><ShieldCheck className="mt-0.5 size-4 shrink-0" /><span>{t("settings.inventory.managedBySso")}{membership.members.some((member) => member.role_from_group) && ` ${t("roles.fromGroups")}`}</span></p>
      : isAdmin && !membership.can_invite && <p className="mb-4 text-sm text-muted-foreground">{t("settings.inventory.invitesDisabled")}</p>}

    <div className="overflow-hidden rounded-xl border">
      <table className="w-full text-left text-sm">
        <thead className="bg-muted/40 text-xs uppercase tracking-wide text-muted-foreground"><tr>
          <th className="px-4 py-3 font-medium">{t("settings.admin.name")}</th>
          <th className="hidden px-4 py-3 font-medium sm:table-cell">{t("settings.admin.username")}</th>
          <th className="px-4 py-3 font-medium">{t("roles.role")}</th>
          <th className="px-4 py-3 text-right font-medium">{t("settings.admin.actions")}</th>
        </tr></thead>
        <tbody className="divide-y">
          {membership.members.length === 0 && <tr>
            <td colSpan={4} className="px-4 py-8 text-center text-muted-foreground">{t("settings.inventory.noMembers")}</td>
          </tr>}
          {membership.members.map((user) => {
            const name = user.name || user.username
            const roleName = t(`roles.${user.role ?? "admin"}.name`)
            return <tr key={user.uuid} className="hover:bg-muted/20">
              <td className="px-4 py-3 font-medium"><span className="flex items-center gap-2"><Avatar name={name} image={user.image} /><span className="min-w-0 wrap-anywhere">{name}</span></span></td>
              <td className="hidden px-4 py-3 text-muted-foreground sm:table-cell">{user.username}</td>
              <td className="px-4 py-3">
                {isAdmin && !user.role_from_group
                  ? <Button type="button" variant="ghost" size="sm" className="-ml-2" disabled={saving} aria-label={t("roles.change", { name, role: roleName })} onClick={() => setChanging(user)}>{roleName}<Pencil /></Button>
                  : roleName}
              </td>
              <td className="px-4 py-3 text-right">
                {user.removable !== false && (user.uuid === ownUuid
                  ? <Button type="button" variant="ghost" size="sm" onClick={() => onRemove(user)} disabled={saving}><LogOut />{t("roles.leave")}</Button>
                  : <Button type="button" variant="ghost" size="icon-sm" onClick={() => onRemove(user)} disabled={saving} aria-label={t("settings.inventory.removeMember")}><UserMinus /></Button>)}
              </td>
            </tr>
          })}
        </tbody>
      </table>
    </div>
    {isAdmin && roleSettings && <RoleSettingsSection
      inventoryUuid={inventory.uuid}
      settings={roleSettings}
      onChange={(settings) => { setRoleSettings(settings); void onReload() }}
    />}
    {changing && <RoleDialog
      member={changing}
      isSelf={changing.uuid === ownUuid}
      borrowersCanMore={hasLoans || Boolean(roleSettings?.borrowers_take_stock)}
      onSave={(newRole) => saveRole(changing, newRole)}
      onClose={() => setChanging(null)}
    />}
  </>
}
