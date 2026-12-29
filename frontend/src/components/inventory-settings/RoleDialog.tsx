import { useState } from "react"
import { useTranslation } from "react-i18next"
import { TriangleAlert } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { INVENTORY_ROLES, type InventoryRole, type InventoryUser, memberThingKeys } from "@/utils/api/inventory"

type RoleDialogProps = {
  member: InventoryUser
  isSelf: boolean
  /** Whether a Borrower may do more than a Viewer here. */
  borrowersCanMore: boolean
  /** Throws if the server refuses it. */
  onSave: (role: InventoryRole) => Promise<void>
  onClose: () => void
}

/** Choosing the role of a member: what each role may do, and what ends for this person with a lower one. */
export function RoleDialog({ member, isSelf, borrowersCanMore, onSave, onClose }: RoleDialogProps) {
  const { t } = useTranslation()
  const present = member.role ?? "admin"
  const [role, setRole] = useState<InventoryRole>(present)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const rank = (name: InventoryRole) => INVENTORY_ROLES.indexOf(name)
  const ending = rank(role) < rank("editor") ? (member.things ?? []).filter((thing) => thing.needs_edit) : []
  const name = member.name || member.username

  async function save() {
    setSaving(true)
    setError("")
    try {
      await onSave(role)
      onClose()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("settings.inventory.saveError"))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("roles.dialogTitle", { name })}</DialogTitle>
          <DialogDescription>{t("roles.dialogDescription")}</DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={(event) => { event.preventDefault(); void save() }}>
          <fieldset className="grid gap-2" disabled={saving}>
            <legend className="sr-only">{t("roles.role")}</legend>
            {INVENTORY_ROLES.map((option) => (
              <label key={option} className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-checked:border-primary has-checked:bg-muted/40">
                <input type="radio" name="role" className="mt-1" value={option} checked={role === option} onChange={() => setRole(option)} />
                <span className="grid gap-0.5">
                  <span className="font-medium">{t(`roles.${option}.name`)}</span>
                  <span className="text-muted-foreground">
                    {t(`roles.${option}.description`)}
                    {option === "borrower" && !borrowersCanMore && ` ${t("roles.borrowerWithoutLoans")}`}
                  </span>
                </span>
              </label>
            ))}
          </fieldset>
          {ending.length > 0 && <Warning>
            <p>{t("roles.ending", { name })}</p>
            <ul className="mt-1 list-disc pl-5">
              {ending.map((thing) => <li key={thing.kind}>{t(memberThingKeys(thing.kind), { count: thing.count })}</li>)}
            </ul>
          </Warning>}
          {isSelf && present === "admin" && role !== "admin" && <Warning>{t("roles.ownRole")}</Warning>}
          {error && <p role="alert" className="text-destructive">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>{t("roles.cancel")}</Button>
            <Button type="submit" disabled={saving || role === present}>{t("roles.save")}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function Warning({ children }: { children: React.ReactNode }) {
  return <div role="status" className="flex items-start gap-2 rounded-lg bg-muted/60 p-3">
    <TriangleAlert className="mt-0.5 size-4 shrink-0 text-destructive" />
    <div>{children}</div>
  </div>
}
