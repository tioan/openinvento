import { useState } from "react"
import { useTranslation } from "react-i18next"

import { ColumnCheckboxes } from "@/components/inventory/shared/EntryTable"
import { useSearchFilters } from "@/hooks/use-search-filters"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { useTableColumns } from "@/hooks/use-table-columns"
import type { ListActionProps } from "@/slots/slot-manager"
import { bulkApi } from "@/utils/api/bulk"
import { BulkDialog } from "./BulkDialog"

/** Downloads the selected entries as a table. It begins with the columns of the table in the search. */
export function ExportDialog({ entries, onClose, onDeselect }: ListActionProps) {
  const { t } = useTranslation()
  const { selectedInventoryUuid } = useSelectedInventory()
  const { filters, error } = useSearchFilters(selectedInventoryUuid)
  const [columns, setColumns] = useState(useTableColumns().columns)
  return (
    <BulkDialog
      title={t("bulk.export.action")}
      description={t("bulk.export.description", { count: entries.length })}
      submitLabel={t("bulk.export.submit")}
      loadError={error}
      disabled={false}
      submit={() => bulkApi.exportCsv(entries, ["name", ...columns])}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      <fieldset className="grid max-h-72 gap-x-4 overflow-y-auto sm:grid-cols-2">
        <legend className="sr-only">{t("bulk.export.columns")}</legend>
        <ColumnCheckboxes columns={columns} fields={filters?.columns ?? []} onChange={setColumns} />
      </fieldset>
    </BulkDialog>
  )
}
