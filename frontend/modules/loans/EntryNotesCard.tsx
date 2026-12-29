import { useEffect, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { NoteField, NoteText } from "@/components/notes"
import { Button } from "@/components/ui/button"
import type { SlotProps } from "@/slots/slot-manager"

import { announceLoans, loansApi, type EntryLendingNotes, type LendingNotes } from "./api"

/** On the page of an article or box: what visitors and members should know about borrowing it. */
export default function EntryNotesCard({ entryUuid, entryType }: SlotProps["entry-details"]) {
  if (entryType !== "article" && entryType !== "box") return null
  // The page stays mounted when it changes to another entry. The notes of the old one must not stay.
  return <EntryNotes key={entryUuid} entryUuid={entryUuid} />
}

function EntryNotes({ entryUuid }: { entryUuid: string }) {
  const { t } = useTranslation()
  const [notes, setNotes] = useState<EntryLendingNotes | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  // The form; null while the notes are only shown.
  const [draft, setDraft] = useState<LendingNotes | null>(null)
  const [saving, setSaving] = useState(false)
  const [saveFailed, setSaveFailed] = useState(false)

  useEffect(() => {
    let active = true
    loansApi.ofEntry(entryUuid)
      .then((loaded) => { if (active) setNotes(loaded.notes) })
      .catch(() => { if (active) setLoadFailed(true) })
    return () => { active = false }
  }, [entryUuid])

  if (!notes) return loadFailed ? <p role="alert" className="text-sm text-destructive">{t("loans.errors.load")}</p> : null

  const hasNotes = notes.public_note !== "" || notes.internal_note !== ""
  if (!notes.can_edit && !hasNotes) return null
  const current = notes

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!draft) return
    setSaving(true)
    setSaveFailed(false)
    try {
      setNotes(await loansApi.setNotes(entryUuid, {
        ...(current.can_publish && { public_note: draft.public_note.trim() }),
        internal_note: draft.internal_note.trim(),
      }))
      setDraft(null)
      // The dialogs to lend it out on the same page show the notes too.
      announceLoans(entryUuid)
    } catch {
      setSaveFailed(true)
    } finally {
      setSaving(false)
    }
  }

  const change = (changes: Partial<LendingNotes>) => setDraft((previous) => previous && { ...previous, ...changes })
  const unsaved = draft !== null && (draft.public_note.trim() !== notes.public_note || draft.internal_note.trim() !== notes.internal_note)

  return (
    <section className="grid gap-3 rounded-xl border bg-muted/15 p-4 text-sm sm:p-5" aria-labelledby={`loan-notes-${entryUuid}`}>
      <h2 id={`loan-notes-${entryUuid}`} className="font-semibold">{t("modules.loans.name")}</h2>
      {draft ? (
        <form className="grid gap-4" onSubmit={(event) => void save(event)}>
          <NoteField kind="visitors" className="font-medium" value={draft.public_note} disabled={saving} locked={!notes.can_publish} placeholder={t("loans.lendingNotes.visitorsPlaceholder")} onChange={(public_note) => change({ public_note })} />
          <NoteField kind="internal" className="font-medium" value={draft.internal_note} disabled={saving} placeholder={t("loans.lendingNotes.internalPlaceholder")} onChange={(internal_note) => change({ internal_note })} />
          {saveFailed && <p role="alert" className="text-destructive">{t("loans.errors.notesSave")}</p>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={saving || !unsaved}>{t(saving ? "saving" : "save")}</Button>
            <Button type="button" variant="outline" disabled={saving} onClick={() => { setDraft(null); setSaveFailed(false) }}>{t("actions.cancel")}</Button>
          </div>
        </form>
      ) : (
        <>
          <NoteText kind="visitors" text={notes.public_note} />
          <NoteText kind="internal" text={notes.internal_note} />
          {!hasNotes && <p className="text-muted-foreground">{t("loans.lendingNotes.empty")}</p>}
          {notes.can_edit && (
            <div><Button type="button" variant="outline" size="sm" onClick={() => setDraft({ public_note: notes.public_note, internal_note: notes.internal_note })}>{t("loans.lendingNotes.edit")}</Button></div>
          )}
        </>
      )}
    </section>
  )
}
