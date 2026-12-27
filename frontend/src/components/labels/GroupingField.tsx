import { Link } from "react-router"
import { useTranslation } from "react-i18next"

import type { LabelCodeGrouping } from "@/utils/api/inventory"
import { LABEL_CODE_GROUPINGS, groupingPattern } from "@/utils/label-code"

/** How the printed label codes are grouped. undefined is the default of the inventory. */
export default function GroupingField({ value, defaultGrouping, onChange }: {
  value: LabelCodeGrouping | undefined
  defaultGrouping: LabelCodeGrouping
  onChange: (value: LabelCodeGrouping | undefined) => void
}) {
  const { t } = useTranslation()
  return (
    <div className="grid gap-1.5">
      <label className="grid gap-1.5 text-sm font-medium">
        {t("manageCodes.grouping")}
        <select
          className="h-9 w-full min-w-0 rounded-lg border bg-background px-2 font-mono"
          value={value ?? ""}
          onChange={(event) => onChange((event.target.value || undefined) as LabelCodeGrouping | undefined)}
        >
          <option value="">{t("manageCodes.defaultGrouping", { grouping: groupingPattern(defaultGrouping) })}</option>
          {LABEL_CODE_GROUPINGS.map((grouping) => <option key={grouping} value={grouping}>{groupingPattern(grouping)}</option>)}
        </select>
      </label>
      <p className="text-xs text-muted-foreground">
        {t("manageCodes.groupingHint")}{" "}
        <Link to="/app/inventory-settings#label-codes" className="underline underline-offset-2">{t("manageCodes.changeDefaultGrouping")}</Link>
      </p>
    </div>
  )
}
