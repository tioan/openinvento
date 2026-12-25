import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"

import { Avatar } from "@/components/avatar"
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
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Avatar name={row.user_deleted ? null : row.user} image={row.user_image} className="size-5" />
            <span>
              <time dateTime={row.at}>{new Date(row.at).toLocaleString(i18n.language, { dateStyle: "medium", timeStyle: "short" })}</time>
              {" · "}{authorText(row, t)}
              {row.together_with > 0 && <>{" · "}{t("history.togetherWith", { count: row.together_with })}</>}
            </span>
          </p>
        </li>
      ))}
    </ol>
  )
}
