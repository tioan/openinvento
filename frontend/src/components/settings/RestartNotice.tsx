import { useTranslation } from "react-i18next"
import { RotateCw } from "lucide-react"

/** Shown while modules were installed, updated or removed since the last start. */
export function RestartNotice() {
  const { t } = useTranslation()
  return (
    <p role="status" className="flex items-start gap-2 rounded-xl border p-3 text-sm">
      <RotateCw className="mt-0.5 size-4 shrink-0" />{t("settings.admin.externalModules.nextStart")}
    </p>
  )
}
