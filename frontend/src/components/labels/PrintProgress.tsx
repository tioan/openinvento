import { useTranslation } from "react-i18next"

import type { BatchPrint } from "@/hooks/use-batch-print"

/** Many labels for tape come in several files. */
export default function PrintProgress({ print: { progress, stopped } }: { print: BatchPrint }) {
  const { t } = useTranslation()
  return (
    <>
      <p role="status" className="text-sm text-muted-foreground empty:hidden">
        {progress && progress.parts > 1 && t("labelBatches.progress", progress)}
      </p>
      {!progress && stopped && <p className="text-sm text-muted-foreground">{t("labelBatches.stopped", { count: stopped.number - 1 })}</p>}
    </>
  )
}
