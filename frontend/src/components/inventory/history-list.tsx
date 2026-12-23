import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"

import type { HistoryRow } from "@/utils/api/history"
import { authorText, changeText } from "@/utils/history"

/** Changes, newest first. entryOf adds which entry each one is about. */
export function HistoryList<Row extends HistoryRow>({ rows, entryOf }: { rows: Row[]; entryOf?: (row: Row) => ReactNode }) {
  const { t, i18n } = useTranslation()
  return (
    <ol className="grid gap-3">
      {rows.map((row) => (
        <li key={row.id} className="grid gap-0.5 border-l-2 pl-3 text-sm wrap-anywhere">
          {entryOf && <div className="font-medium">{entryOf(row)}</div>}
          {row.changes.length === 0
            ? <p>{t(`history.kinds.${row.kind}`)}</p>
            : row.changes.map((change, index) => <p key={index} className="whitespace-pre-line">{changeText(change, t, i18n.language)}</p>)}
          <p className="text-xs text-muted-foreground">
            <time dateTime={row.at}>{new Date(row.at).toLocaleString(i18n.language, { dateStyle: "medium", timeStyle: "short" })}</time>
            {" · "}{authorText(row, t)}
          </p>
        </li>
      ))}
    </ol>
  )
}
