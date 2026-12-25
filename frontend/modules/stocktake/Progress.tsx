import { useTranslation } from "react-i18next"

/** How many of the expected entries were found. */
export default function Progress({ found, expected }: { found: number; expected: number }) {
  const { t } = useTranslation()
  return (
    <div className="grid gap-1.5">
      <p className="text-sm font-medium" data-progress={`${found}/${expected}`}>{t("stocktake.progress", { found, expected })}</p>
      <div className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden="true">
        <div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${expected ? (found / expected) * 100 : 0}%` }} />
      </div>
    </div>
  )
}
