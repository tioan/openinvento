import { useState, type FormEvent, type ReactNode } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import type { ListActionProps, ListActionResult } from "@/slots/slot-manager"
import { getRefusedEntries } from "@/utils/api/bulk"
import { entryUseLines } from "@/utils/delete-in-use"

type Props = Omit<ListActionProps, "entries"> & {
  title: string
  description: string
  submitLabel: string
  /** Why the content couldn't be loaded. */
  loadError?: string
  /** Why the server refuses this already before it is sent. */
  checkError?: unknown
  disabled: boolean
  /** Whether the selection ends afterwards, because the entries are somewhere else. */
  endsSelection?: boolean
  destructive?: boolean
  /** Without a result, nothing has changed. */
  submit: (form: HTMLFormElement) => Promise<ListActionResult | void>
  /** For errors that only a module can translate. */
  errorMessage?: (reason: unknown) => string
  children: ReactNode
}

/** The frame of an action for selected entries: sends it, and names the entries the server refuses. */
export function BulkDialog({ title, description, submitLabel, loadError, checkError, disabled, endsSelection = false, destructive = false, submit, errorMessage, onClose, onDeselect, children }: Props) {
  const { t } = useTranslation()
  const [saving, setSaving] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setFailure(null)
    try {
      const result = await submit(event.currentTarget)
      if (!result) return onClose(false)
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
      onClose(endsSelection, result)
    } catch (reason) {
      setFailure(reason)
      setSaving(false)
    }
  }

  // The check runs again after an attempt, so it knows better.
  const reason = checkError ?? failure
  const error = reason ? errorMessage?.(reason) ?? (reason instanceof Error ? reason.message : t("bulk.failed")) : loadError
  const refused = getRefusedEntries(reason)
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose(false) }}>
      <DialogContent className="max-h-[85dvh] overflow-y-auto">
        <form onSubmit={(event) => void send(event)} className="grid min-w-0 gap-4">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>{description}</DialogDescription>
          </DialogHeader>
          {children}
          {error && <div role="alert" className="grid gap-2 text-sm wrap-anywhere text-destructive">
            <p>{error}</p>
            {refused && refused.names.length > 0 && <p>
              {refused.more > 0 ? t("deleteInUse.andMore", { names: refused.names.join(", "), number: refused.more }) : refused.names.join(", ")}
            </p>}
            {refused && entryUseLines(refused.uses).map((line) => <p key={line}>{line}</p>)}
          </div>}
          {refused && <Button type="button" variant="outline" size="sm" className="w-fit" onClick={() => {
            onDeselect(refused.uuids)
            setFailure(null)
          }}>{t("bulk.deselect", { count: refused.uuids.length })}</Button>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={saving} onClick={() => onClose(false)}>{t("actions.cancel")}</Button>
            <Button type="submit" variant={destructive ? "destructive" : "default"} disabled={saving || disabled}>{submitLabel}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
