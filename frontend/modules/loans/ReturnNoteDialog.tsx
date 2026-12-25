import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import { loansApi, quantityName, type Loan } from "./api"
import ReturnNoteFields from "./ReturnNoteFields"

type ReturnNoteDialogProps = {
  // A returned loan.
  loan: Loan
  // Called after each step that is stored, so trying again after an error repeats nothing.
  onChange: (loan: Loan) => void
  onClose: () => void
}

/** Adds or changes note and photos of something that is already back. */
export default function ReturnNoteDialog({ loan, onChange, onClose }: ReturnNoteDialogProps) {
  const { t } = useTranslation()
  const [draft, setDraft] = useState({ note: loan.return_note, photos: [] as { file: File; url: string }[] })
  const [removed, setRemoved] = useState<number[]>([])
  const [saving, setSaving] = useState(false)
  const [reading, setReading] = useState(false)
  const [failed, setFailed] = useState(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setFailed(false)
    let current = loan
    const store = (change: Partial<Loan>) => {
      current = { ...current, ...change }
      onChange(current)
    }
    try {
      if (draft.note.trim() !== loan.return_note) store(await loansApi.setReturnNote(loan.id, draft.note.trim()))
      // First, so there is room for the new ones.
      for (const { id } of loan.photos.filter((photo) => removed.includes(photo.id))) {
        await loansApi.deletePhoto(id)
        store({ photos: current.photos.filter((photo) => photo.id !== id) })
      }
      for (const photo of draft.photos) {
        store({ photos: [...current.photos, await loansApi.addPhoto(loan.id, photo.file)] })
        setDraft((now) => ({ ...now, photos: now.photos.filter((other) => other !== photo) }))
      }
      onClose()
    } catch {
      setFailed(true)
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose() }}>
      <DialogContent showCloseButton={false} className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t("loans.returnNote.edit")}</DialogTitle>
          <DialogDescription className="break-words">{quantityName(loan)}</DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={(event) => void handleSubmit(event)}>
          {failed && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-destructive" role="alert">{t("loans.errors.returnNote")}</p>}
          <ReturnNoteFields
            name={loan.entry_name}
            draft={draft}
            disabled={saving}
            onChange={setDraft}
            onReading={setReading}
            stored={loan.photos.filter((photo) => !removed.includes(photo.id))}
            onRemoveStored={({ id }) => setRemoved((current) => [...current, id])}
          />
          <DialogFooter>
            <Button type="button" variant="outline" className="max-sm:min-h-11" disabled={saving} onClick={onClose}>{t("actions.cancel")}</Button>
            <Button type="submit" className="max-sm:min-h-11" disabled={saving || reading}>{t(saving ? "loans.saving" : "save")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
