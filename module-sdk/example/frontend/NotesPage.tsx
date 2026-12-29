import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import BaseScreen from "@/layouts/BaseScreen"

import { notesApi, type Note } from "./api"

const PATHS: Record<string, string> = { article: "articles", box: "boxes", area: "areas" }

/** All notes, below /app/example-notes. */
export default function NotesPage() {
  const { t } = useTranslation()
  const [notes, setNotes] = useState<Note[] | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    notesApi.list()
      .then((loaded) => { if (active) setNotes(loaded) })
      .catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [])

  return (
    <BaseScreen title={t("modules.example_notes.name")} description={t("modules.example_notes.description")}>
      {failed && <p role="alert" className="notes:text-destructive">{t("modules.example_notes.error")}</p>}
      {notes?.length === 0 && <p className="notes:text-muted-foreground">{t("modules.example_notes.empty")}</p>}
      <ul className="notes:grid notes:gap-3 notes:sm:grid-cols-2">
        {notes?.map((note) => (
          <li key={note.id} className="notes:rounded-xl notes:border notes:border-border notes:p-4">
            <p className="notes:break-words">{note.text}</p>
            <p className="notes:mt-1 notes:text-sm notes:text-muted-foreground">
              {note.entry_type in PATHS
                ? <Link className="notes:underline" to={`/app/${PATHS[note.entry_type]}/${note.entry}`}>{note.entry_name}</Link>
                : note.entry_name}
            </p>
          </li>
        ))}
      </ul>
    </BaseScreen>
  )
}
