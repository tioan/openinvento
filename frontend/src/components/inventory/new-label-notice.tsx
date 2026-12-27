import { Tag, X } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

/** A label that a form for a new entry assigns when it is saved. */
export type NewLabel = {
  code: string
  /** The code as it is printed. */
  shown: string
  /** Creates the entry without it. */
  onDrop: () => void
}

/** Says in the form which label the new entry gets. */
export function NewLabelNotice({ label }: { label: NewLabel }) {
  const { t } = useTranslation()
  return (
    <div data-new-label={label.code} className="flex items-center gap-3 rounded-lg bg-muted py-1 pr-1 pl-3 text-sm">
      <Tag className="size-4 shrink-0 text-primary" />
      <p className="min-w-0 flex-1 wrap-anywhere">{t("assignLabel.willBelong", { code: label.shown })}</p>
      <Button type="button" variant="ghost" size="icon" aria-label={t("assignLabel.without")} title={t("assignLabel.without")} onClick={label.onDrop}><X /></Button>
    </div>
  )
}
