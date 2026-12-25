import { useState } from "react"
import { useTranslation } from "react-i18next"

import { Input } from "@/components/ui/input"
import type { ListActionProps } from "@/slots/slot-manager"
import { bulkApi } from "@/utils/api/bulk"
import { BulkDialog } from "./BulkDialog"
import { SelectField } from "./SelectField"

/** Switches the stock tracking of the selected articles, and sets or removes their minimum quantity. */
export function StockDialog({ entries, onClose, onDeselect }: ListActionProps) {
  const { t } = useTranslation()
  const [tracking, setTracking] = useState("keep")
  const [mode, setMode] = useState("keep")
  const [minimum, setMinimum] = useState("")

  return (
    <BulkDialog
      title={t("bulk.stock.title")}
      description={t("bulk.stock.description", { count: entries.length })}
      submitLabel={t("bulk.change")}
      disabled={(tracking === "keep" && mode === "keep") || (mode === "set" && minimum === "")}
      submit={() => bulkApi.changeStock(entries, {
        ...(tracking === "keep" ? {} : { stock_tracking: tracking === "on" }),
        ...(mode === "keep" ? {} : { minimum_quantity: mode === "set" ? Number(minimum) : null }),
      })}
      onClose={onClose}
      onDeselect={onDeselect}
    >
      <SelectField label={t("bulk.stock.tracking")} value={tracking} onChange={setTracking}>
        <option value="keep">{t("bulk.stock.keep")}</option>
        <option value="on">{t("bulk.stock.on")}</option>
        <option value="off">{t("bulk.stock.off")}</option>
      </SelectField>
      <SelectField label={t("bulk.stock.minimum")} value={mode} onChange={setMode}>
        <option value="keep">{t("bulk.stock.keep")}</option>
        <option value="set">{t("bulk.stock.set")}</option>
        <option value="remove">{t("bulk.stock.remove")}</option>
      </SelectField>
      {mode === "set" && <Input type="number" min={0} step="any" value={minimum} onChange={(event) => setMinimum(event.target.value)} aria-label={t("bulk.stock.new")} placeholder={t("bulk.stock.new")} />}
    </BulkDialog>
  )
}
