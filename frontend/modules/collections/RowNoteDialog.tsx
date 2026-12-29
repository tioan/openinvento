import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { NoteField } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { MarkdownContent } from "@/components/ui/markdown-content"
import SwitchField from "@/components/visitor-requests/SwitchField"

import { collectionErrorMessage, type CollectionDetail, type RowNoteChange, type RowNotes } from "./api"

type RowNoteDialogProps = {
  // Of the entry or kit.
  name: string
  row: RowNotes
  // Whether the user may show visitors something new.
  canPublish: boolean
  save: (changes: RowNoteChange) => Promise<CollectionDetail>
  onSaved: (collection: CollectionDetail) => void
  onClose: () => void
}

/** What visitors of a collection read about borrowing one entry or kit: the general note, or a text of the collection. */
export default function RowNoteDialog({ name, row, canPublish, save, onSaved, onClose }: RowNoteDialogProps) {
  const { t } = useTranslation()
  const [own, setOwn] = useState(row.own_note)
  const [text, setText] = useState(row.public_note)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  // Without the role to publish, an own note can only take the general one away: a text would be something new.
  const ownLocked = !canPublish && !own && row.public_note !== ""
  // Nothing to save: nothing was changed yet, or the role lets the member change nothing here.
  const unchanged = own === row.own_note && (!canPublish || text.trim() === row.public_note)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      onSaved(await save({ own_note: own, ...(canPublish && { public_note: text.trim() }) }))
    } catch (err) {
      setError(collectionErrorMessage(err, t, "collections.errors.note"))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <form className="grid gap-4 text-sm" onSubmit={(event) => void handleSubmit(event)}>
          <DialogHeader>
            <DialogTitle className="wrap-anywhere">{t("collections.notes.titleFor", { name })}</DialogTitle>
            <DialogDescription>{t("collections.notes.description")}</DialogDescription>
          </DialogHeader>
          <div className="grid gap-1">
            <p className="font-medium">{t("collections.notes.general")}</p>
            {row.general_note
              ? <div className="wrap-anywhere text-muted-foreground"><MarkdownContent source={row.general_note} /></div>
              : <p className="text-muted-foreground">{t("collections.notes.noGeneral")}</p>}
          </div>
          <SwitchField checked={own} disabled={saving || ownLocked} onChange={setOwn} label={t("collections.notes.own")}>{t("collections.notes.ownHint")}</SwitchField>
          {own && <NoteField kind="visitors" className="font-medium" value={text} disabled={saving} locked={!canPublish} preview={false} placeholder={t("loans.lendingNotes.visitorsPlaceholder")} onChange={setText} />}
          {ownLocked && <p className="text-muted-foreground">{t("notes.visitorsLocked")}</p>}
          {error && <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={saving} onClick={onClose}>{t("collections.cancel")}</Button>
            <Button type="submit" disabled={saving || unchanged}>{t(saving ? "saving" : "collections.save")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
