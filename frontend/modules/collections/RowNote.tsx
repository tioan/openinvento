import { useTranslation } from "react-i18next"

import type { RowNotes } from "./api"

/** In the lists of a collection: what visitors read about borrowing an entry or kit, in one line. */
export default function RowNote({ row }: { row: RowNotes }) {
  const { t } = useTranslation()
  const text = row.own_note ? row.public_note : row.general_note
  if (text) return <span className="block truncate text-xs text-muted-foreground">{t("notes.visitors")}: {text}</span>
  // The collection takes the general note away.
  return row.own_note && row.general_note ? <span className="block text-xs text-muted-foreground">{t("collections.notes.none")}</span> : null
}
