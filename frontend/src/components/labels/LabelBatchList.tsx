import { useState } from "react"
import { useTranslation } from "react-i18next"
import { Printer, Trash2 } from "lucide-react"

import { Button } from "@/components/ui/button"
import type { LabelCodeGrouping, QrCodeSettings } from "@/utils/api/inventory"
import type { LabelBatch } from "@/utils/api/label-batches"

import PrintBatchDialog from "./PrintBatchDialog"
import VoidBatchDialog from "./VoidBatchDialog"

/** The batches of an inventory, the newest first. */
export default function LabelBatchList({ batches, defaultGrouping, qrSettings, onChanged }: {
  batches: LabelBatch[]
  defaultGrouping: LabelCodeGrouping
  qrSettings: QrCodeSettings | null
  onChanged: () => void
}) {
  const { t, i18n } = useTranslation()
  const [opened, setOpened] = useState<{ action: "print" | "void"; batch: LabelBatch } | null>(null)

  function close() {
    // Only this one: a download can finish after its dialog was closed and another one was opened.
    setOpened((current) => current === opened ? null : current)
    onChanged()
  }

  return (
    <>
      <ul className="divide-y rounded-lg border">
        {batches.map((batch) => {
          const date = new Date(batch.created_at).toLocaleString(i18n.language, { dateStyle: "medium", timeStyle: "short" })
          return (
            <li key={batch.uuid} className="flex flex-wrap items-center gap-3 p-3" data-testid="label-batch">
              <div className="min-w-0 flex-1 basis-48">
                <p className="text-sm font-medium">{t("labelBatches.assignedOf", { assigned: batch.assigned, total: batch.count, free: batch.unassigned })}</p>
                <p className="text-xs wrap-anywhere text-muted-foreground">{batch.created_by ? `${date} · ${batch.created_by}` : date}</p>
                {batch.note && <p className="text-sm wrap-anywhere">{batch.note}</p>}
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="outline" size="sm" disabled={batch.unassigned === 0} aria-label={t("labelBatches.printAgainFrom", { date })}
                  onClick={() => setOpened({ action: "print", batch })}
                >
                  <Printer /> {t("labelBatches.printAgain")}
                </Button>
                <Button variant="destructive" size="sm" aria-label={t("labelBatches.void.buttonFrom", { date })} onClick={() => setOpened({ action: "void", batch })}>
                  <Trash2 /> {t("labelBatches.void.button")}
                </Button>
              </div>
            </li>
          )
        })}
      </ul>
      {opened?.action === "print" && <PrintBatchDialog batch={opened.batch} defaultGrouping={defaultGrouping} qrSettings={qrSettings} onClose={close} />}
      {opened?.action === "void" && <VoidBatchDialog batch={opened.batch} onClose={() => setOpened(null)} onVoided={close} />}
    </>
  )
}
