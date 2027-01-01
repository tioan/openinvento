import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { labelBatchesApi, type LabelBatch } from "@/utils/api/label-batches"

import { labelErrorMessage } from "./errors"

/** Asks before the free codes of a batch stop working. */
export default function VoidBatchDialog({ batch, onClose, onVoided }: { batch: LabelBatch; onClose: () => void; onVoided: () => void }) {
  const { t } = useTranslation()
  const [isVoiding, setIsVoiding] = useState(false)
  const [error, setError] = useState("")

  async function voidBatch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setIsVoiding(true)
    setError("")
    try {
      await labelBatchesApi.remove(batch.uuid)
      onVoided()
    } catch (reason) {
      setError(labelErrorMessage(t, reason))
      setIsVoiding(false)
    }
  }

  return (
    <InventoryModal
      title={t("labelBatches.void.title")}
      open
      submitting={isVoiding}
      submitLabel={t("labelBatches.void.submit")}
      submittingLabel={t("labelBatches.void.submitting")}
      destructive
      onClose={onClose}
      onSubmit={(event) => void voidBatch(event)}
    >
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <p className="text-sm">{t(batch.unassigned > 0 ? "labelBatches.void.free" : "labelBatches.void.noneFree", { count: batch.unassigned })}</p>
      {batch.assigned > 0 && <p className="text-sm">{t("labelBatches.void.assigned", { count: batch.assigned })}</p>}
    </InventoryModal>
  )
}
