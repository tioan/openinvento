import { useState } from "react"
import { useTranslation } from "react-i18next"

import { useLoaded } from "@/hooks/use-loaded"
import type { ListActionProps } from "@/slots/slot-manager"
import { bulkApi } from "@/utils/api/bulk"
import { inventoryApi } from "@/utils/api/inventory"
import { getCategoryLabel } from "@/utils/i18n-labels"
import { BulkDialog } from "./BulkDialog"
import { SelectField } from "./SelectField"

const NO_CATEGORY = "none"

/** Puts the selected entries into another category, or into none. */
export function CategoryDialog({ entries, onClose, onDeselect }: ListActionProps) {
  const { t } = useTranslation()
  const { data: categories, error } = useLoaded(inventoryApi.listCategories)
  const [chosen, setChosen] = useState("")

  return (
    <BulkDialog
      title={t("bulk.category.title")}
      description={t("bulk.category.description", { count: entries.length })}
      submitLabel={t("bulk.change")}
      loadError={error}
      disabled={!chosen}
      submit={() => bulkApi.changeCategory(entries, chosen === NO_CATEGORY ? null : chosen)}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      <SelectField label={t("bulk.category.label")} value={chosen} onChange={setChosen} disabled={!categories}>
        <option value="" disabled>{t(categories || error ? "bulk.category.choose" : "bulk.loading")}</option>
        <option value={NO_CATEGORY}>{t("bulk.category.none")}</option>
        {categories?.map(({ uuid, name }) => <option key={uuid} value={uuid}>{getCategoryLabel(name)}</option>)}
      </SelectField>
    </BulkDialog>
  )
}
