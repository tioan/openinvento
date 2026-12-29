import { ChevronDown } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import type { BatchPrint } from "@/hooks/use-batch-print"
import type { LabelCodeGrouping, QrCodeSettings } from "@/utils/api/inventory"

import GroupingField from "./GroupingField"
import SheetOptionsFields from "./SheetOptionsFields"
import TapeFields from "./TapeFields"

/** On what the codes of a batch are printed, when it is created and when it is printed again. */
export default function BatchPaperFields({ print, defaultGrouping, qrSettings }: {
  print: BatchPrint
  defaultGrouping: LabelCodeGrouping
  qrSettings: QrCodeSettings | null
}) {
  const { t } = useTranslation()
  return (
    <div className="grid min-w-0 gap-4">
      <label className="grid gap-1.5 text-sm font-medium">
        {t("labelBatches.paper")}
        <select className="h-9 w-full min-w-0 rounded-lg border bg-background px-2" value={print.onTape ? "tape" : "sheet"} onChange={(event) => print.setPaper(event.target.value as "sheet" | "tape")}>
          <option value="sheet">{t("labelBatches.papers.sheet")}</option>
          {/* Labels need the tapes from the server; without them only the PDF is offered. */}
          {print.tapes && <option value="tape">{t("labelBatches.papers.tape")}</option>}
        </select>
      </label>
      {print.onTape && print.tapes && print.media ? (
        <TapeFields
          options={print.tapes.media}
          media={print.media}
          layout={print.layout}
          chooseMedia={!print.printerDecides}
          onMediaChange={print.setMediaId}
          onLayoutChange={print.setLayout}
        />
      ) : <SheetOptionsFields sheet={print.sheet} />}
      {qrSettings?.include_url && (
        <p className="rounded-lg border bg-muted/40 p-3 text-xs text-muted-foreground">{t("manageCodes.urlHint", { url: qrSettings.base_url })}</p>
      )}
      <Collapsible className="grid gap-3">
        <CollapsibleTrigger type="button" className="group flex items-center gap-1 text-sm font-medium text-muted-foreground hover:text-foreground">
          <ChevronDown className="size-4 transition-transform group-data-[panel-open]:rotate-180" />
          {t("manageCodes.advanced")}
        </CollapsibleTrigger>
        <CollapsibleContent>
          <GroupingField value={print.grouping} defaultGrouping={defaultGrouping} onChange={print.setGrouping} />
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}
