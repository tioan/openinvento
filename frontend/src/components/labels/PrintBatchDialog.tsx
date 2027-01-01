import { useMemo, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { InventoryModal } from "@/components/inventory/shared/inventory-modal"
import { useBatchPrint } from "@/hooks/use-batch-print"
import Slot from "@/slots/Slot"
import type { LabelCodeGrouping, QrCodeSettings } from "@/utils/api/inventory"
import type { LabelBatch } from "@/utils/api/label-batches"

import BatchPaperFields from "./BatchPaperFields"
import { labelErrorMessage } from "./errors"
import PrintProgress from "./PrintProgress"

const NO_ENTRIES: string[] = []

/** Prints the free codes of a batch again, as a file or on a printer of a module. */
export default function PrintBatchDialog({ batch, defaultGrouping, qrSettings, onClose }: {
  batch: LabelBatch
  defaultGrouping: LabelCodeGrouping
  qrSettings: QrCodeSettings | null
  onClose: () => void
}) {
  const { t } = useTranslation()
  const print = useBatchPrint()
  const [isPrinting, setIsPrinting] = useState(false)
  const [error, setError] = useState("")
  const slotBatch = useMemo(() => ({ uuid: batch.uuid, unassigned: batch.unassigned }), [batch])

  async function printAgain(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError("")
    const order = print.check()
    if (!order) return
    setIsPrinting(true)
    try {
      await print.print(batch, order)
      onClose()
    } catch (reason) {
      if (!print.sheet.refuse(reason)) setError(labelErrorMessage(t, reason))
    } finally {
      setIsPrinting(false)
    }
  }

  return (
    <InventoryModal
      title={t("labelBatches.printTitle")}
      open
      submitting={isPrinting}
      submitDisabled={!print.onTape && !print.sheet.formats}
      submitLabel={t(print.stopped ? "labelBatches.downloadRest" : print.onTape ? "manageCodes.downloadLabels" : "labelBatches.createPdf")}
      submittingLabel={t("labelBatches.generating")}
      cancelLabel={t("labelBatches.close")}
      onClose={onClose}
      onSubmit={(event) => void printAgain(event)}
    >
      <p className="text-sm text-muted-foreground">{t("labelBatches.printHint", { count: batch.unassigned })}</p>
      <BatchPaperFields print={print} defaultGrouping={defaultGrouping} qrSettings={qrSettings} />
      {print.onTape && (
        <Slot
          name="more-print-actions"
          entryUuids={NO_ENTRIES}
          batch={slotBatch}
          inventoryUuid={batch.inventory}
          options={{ layout: print.layout, name: false, content: "label_code", grouping: print.grouping }}
          onMediaChange={print.setPrinterMediaId}
        />
      )}
      <PrintProgress print={print} />
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </InventoryModal>
  )
}
