import { useTranslation } from "react-i18next"

import type { ViewNumbers } from "./api"

/** One line with how often something was looked at. */
export default function ViewCount({ numbers, period = "month" }: { numbers?: ViewNumbers; period?: keyof ViewNumbers }) {
  const { t } = useTranslation()
  const { views, visitors } = numbers?.[period] ?? { views: 0, visitors: 0 }
  return (
    <p className="text-muted-foreground">
      {t(`sales.views.${period}`, { views: t("sales.views.views", { count: views }), visitors: t("sales.views.visitors", { count: visitors }) })}
    </p>
  )
}
