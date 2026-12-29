import { useTranslation } from "react-i18next"

import { NoteText } from "@/components/notes"

import type { RowNotes } from "./api"

/**
 * Under a row in the lists of a collection: what visitors read about borrowing the entry or kit. It has the whole
 * width of the row, because next to the buttons of a row a phone would leave it a few characters.
 */
export default function RowNote({ row, className }: { row: RowNotes; className?: string }) {
  const { t } = useTranslation()
  const text = row.own_note ? row.public_note : row.general_note
  // The size of the rendered text, so that the label is not smaller than what it names.
  if (text) return <NoteText kind="visitors" clamp className={`text-sm text-muted-foreground ${className ?? ""}`} text={text} />
  // The collection takes the general note away.
  return row.own_note && row.general_note ? <p className={`text-xs text-muted-foreground ${className ?? ""}`}>{t("collections.notes.none")}</p> : null
}
