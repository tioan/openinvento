import { useTranslation } from "react-i18next"
import { CircleCheckIcon, ClockIcon } from "lucide-react"

import type { Status } from "./table"

/** Whether an entry is available or lent out. Nothing while the loans module is disabled. */
export default function Availability({ status }: { status: Status | null }) {
  const { t } = useTranslation()
  if (status === "available") {
    return <span className="flex items-center gap-1.5 text-emerald-700 dark:text-emerald-400"><CircleCheckIcon className="size-4 shrink-0" />{t("collections.public.available")}</span>
  }
  if (status === "lent_out") {
    return <span className="flex items-center gap-1.5 text-muted-foreground"><ClockIcon className="size-4 shrink-0" />{t("collections.public.lentOut")}</span>
  }
  return null
}
