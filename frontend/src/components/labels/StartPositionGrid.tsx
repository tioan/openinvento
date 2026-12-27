import { useTranslation } from "react-i18next"
import { cn } from "cn"

/**
 * The first page. A click chooses the first free label. A long page scrolls in its box, so that the labels stay large
 * enough for a finger. The number field next to it does the same for the keyboard, so the labels aren't tab stops.
 */
export default function StartPositionGrid({ columns, rows, start, onChange }: {
  columns: number
  rows: number
  start: number
  onChange: (start: number) => void
}) {
  const { t } = useTranslation()
  return (
    <div role="group" aria-label={t("labelBatches.sheet.firstPage")} className="max-h-64 max-w-sm overflow-auto rounded-lg border bg-muted/40 p-2" data-testid="start-position">
      <div className="grid gap-1" style={{ gridTemplateColumns: `repeat(${columns}, minmax(1.75rem, 1fr))` }}>
        {Array.from({ length: columns * rows }, (_, index) => index + 1).map((position) => (
          <button
            key={position}
            type="button"
            tabIndex={-1}
            aria-pressed={position === start}
            aria-label={t("labelBatches.sheet.startAt", { position })}
            onClick={() => onChange(position)}
            className={cn(
              "h-8 rounded-sm border text-xs tabular-nums transition-colors",
              position < start && "border-dashed bg-transparent text-muted-foreground/60 hover:bg-muted",
              position === start && "border-primary bg-primary text-primary-foreground",
              position > start && "bg-background hover:bg-muted",
            )}
          >
            {position}
          </button>
        ))}
      </div>
    </div>
  )
}
