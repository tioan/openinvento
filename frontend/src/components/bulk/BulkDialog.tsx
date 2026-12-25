import { useState, type FormEvent, type ReactNode } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { getRefusedEntries, type BulkResult, type RefusedEntries } from "@/utils/api/bulk"
import type { BulkActionProps } from "./actions"

type Props = Omit<BulkActionProps, "entries"> & {
  title: string
  description: string
  submitLabel: string
  /** Why the content couldn't be loaded. */
  loadError?: string
  disabled: boolean
  /** Whether the selection ends afterwards, because the entries are somewhere else. */
  endsSelection?: boolean
  submit: () => Promise<BulkResult>
  children: ReactNode
}

/** The frame of an action for selected entries: sends it, and names the entries the server refuses. */
export function BulkDialog({ title, description, submitLabel, loadError, disabled, endsSelection = false, submit, onClose, onDeselect, children }: Props) {
  const { t } = useTranslation()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [refused, setRefused] = useState<RefusedEntries | null>(null)

  async function send(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError("")
    setRefused(null)
    try {
      const result = await submit()
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
      onClose(endsSelection, result)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("bulk.failed"))
      setRefused(getRefusedEntries(reason))
      setSaving(false)
    }
  }

  const more = refused ? refused.uuids.length - refused.names.length : 0
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose(false) }}>
      <DialogContent className="max-h-[85dvh] overflow-y-auto">
        <form onSubmit={(event) => void send(event)} className="grid min-w-0 gap-4">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>{description}</DialogDescription>
          </DialogHeader>
          {children}
          {(error || loadError) && <div role="alert" className="grid gap-2 text-sm wrap-anywhere text-destructive">
            <p>{error || loadError}</p>
            {refused && refused.names.length > 0 && <p>
              {more > 0 ? t("deleteInUse.andMore", { names: refused.names.join(", "), number: more }) : refused.names.join(", ")}
            </p>}
          </div>}
          {refused && <Button type="button" variant="outline" size="sm" className="w-fit" onClick={() => {
            onDeselect(refused.uuids)
            setError("")
            setRefused(null)
          }}>{t("bulk.deselect", { count: refused.uuids.length })}</Button>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={saving} onClick={() => onClose(false)}>{t("actions.cancel")}</Button>
            <Button type="submit" disabled={saving || disabled}>{submitLabel}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
