import { useEffect, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { StickyNoteIcon, Trash2Icon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useCan } from "@/hooks/use-can"

import { notesApi, type Note } from "./api"

/** On the page of an article or box. */
export default function NotesCard({ entryUuid }: { entryUuid: string }) {
  const { t } = useTranslation()
  // The page of an entry is always in the selected inventory.
  const canEdit = useCan("edit")
  const [notes, setNotes] = useState<Note[]>([])
  const [text, setText] = useState("")
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    notesApi.list(entryUuid)
      .then((loaded) => { if (active) setNotes(loaded) })
      .catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [entryUuid])

  async function change(action: () => Promise<unknown>) {
    setFailed(false)
    try {
      await action()
      setNotes(await notesApi.list(entryUuid))
    } catch {
      setFailed(true)
    }
  }

  function add(event: FormEvent) {
    event.preventDefault()
    void change(async () => {
      await notesApi.create(entryUuid, text.trim())
      setText("")
    })
  }

  return (
    <section className="notes:grid notes:gap-3 notes:rounded-xl notes:border notes:border-border notes:p-4">
      <h2 className="notes:flex notes:items-center notes:gap-2 notes:font-semibold">
        <StickyNoteIcon className="notes:size-4" />{t("modules.example_notes.name")}
      </h2>
      {notes.length === 0 && <p className="notes:text-sm notes:text-muted-foreground">{t("modules.example_notes.empty")}</p>}
      <ul className="notes:grid notes:gap-2">
        {notes.map((note) => (
          <li key={note.id} className="notes:flex notes:items-center notes:justify-between notes:gap-2 notes:text-sm">
            <span className="notes:min-w-0 notes:break-words">{note.text}</span>
            {canEdit && <Button type="button" variant="ghost" size="icon" aria-label={t("modules.example_notes.delete")} onClick={() => void change(() => notesApi.delete(note.id))}>
              <Trash2Icon />
            </Button>}
          </li>
        ))}
      </ul>
      {canEdit && <form onSubmit={add} className="notes:flex notes:gap-2">
        <Input value={text} maxLength={500} aria-label={t("modules.example_notes.text")} onChange={(event) => setText(event.target.value)} />
        <Button type="submit" disabled={!text.trim()}>{t("modules.example_notes.add")}</Button>
      </form>}
      {failed && <p role="alert" className="notes:text-sm notes:text-destructive">{t("modules.example_notes.error")}</p>}
    </section>
  )
}
