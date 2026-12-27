import { useState } from "react"

import { useLabelPrinterOptions } from "@/hooks/use-label-printer-options"
import { useSheetChoice } from "@/hooks/use-sheet-choice"
import type { LabelCodeGrouping, LabelLayout } from "@/utils/api/inventory"
import { labelBatchesApi, type LabelBatch, type SheetOptions, type TapeOptions } from "@/utils/api/label-batches"
import { openPdf, saveFile } from "@/utils/open-pdf"

export type PrintOrder = { paper: "sheet"; sheet: SheetOptions; grouping?: LabelCodeGrouping } | { paper: "tape"; tape: TapeOptions }

/** Labels for tape come in parts. This is the part to go on with. */
type Part = { batch: string; number: number; after: number | null }

/** On what the free codes of a batch are printed, and getting the file with them. */
export function useBatchPrint() {
  const sheet = useSheetChoice()
  const tapes = useLabelPrinterOptions()
  const [paper, setPaper] = useState<PrintOrder["paper"]>("sheet")
  const [mediaId, setMediaId] = useState("")
  const [wantedLayout, setLayout] = useState<LabelLayout>("large")
  const [grouping, setGrouping] = useState<LabelCodeGrouping | undefined>(undefined)
  // The label size of the printer that a module prints on. It wins over the choice here.
  const [printerMediaId, setPrinterMediaId] = useState<string | null>(null)
  const [progress, setProgress] = useState<{ part: number; parts: number } | null>(null)
  // Where a download stopped, so that the next try doesn't save the parts before it again.
  const [stopped, setStopped] = useState<Part | null>(null)

  const printerMedia = tapes?.media.find(({ id }) => id === printerMediaId)
  const media = printerMedia ?? tapes?.media.find(({ id }) => id === (mediaId || tapes.default_media)) ?? tapes?.media[0] ?? null
  const layout = media && !media.layouts.includes(wantedLayout) ? media.layouts[0] : wantedLayout
  const onTape = paper === "tape" && tapes !== null && media !== null

  /** What was chosen, or null after marking what is missing or wrong. */
  function check(): PrintOrder | null {
    if (onTape) return { paper: "tape", tape: { media: media.id, layout, grouping } }
    const options = sheet.check()
    return options && { paper: "sheet", sheet: options, grouping }
  }

  async function saveParts(batch: LabelBatch, tape: TapeOptions, maxLabels: number) {
    let part: Part = stopped?.batch === batch.uuid ? stopped : { batch: batch.uuid, number: 1, after: null }
    // Not what is left of another batch.
    setStopped(null)
    const parts = Math.max(part.number, Math.ceil(batch.unassigned / maxLabels))
    try {
      for (;;) {
        setProgress({ part: part.number, parts: Math.max(part.number, parts) })
        const { file, next } = await labelBatchesApi.tape(batch.uuid, tape, part.after)
        const suffix = part.number > 1 || next !== null ? `-${part.number}` : ""
        saveFile(file, file.type === "application/zip" ? `openinvento-labels${suffix}.zip` : `openinvento-label${suffix}.png`)
        if (next === null) break
        part = { ...part, number: part.number + 1, after: next }
      }
      setStopped(null)
    } catch (reason) {
      setStopped(part.number > 1 ? part : null)
      throw reason
    } finally {
      setProgress(null)
    }
  }

  /** Gets the file with the free codes and opens or saves it. */
  async function print(batch: LabelBatch, order: PrintOrder) {
    if (order.paper === "tape") return saveParts(batch, order.tape, tapes?.max_labels ?? batch.count)
    openPdf(await labelBatchesApi.sheet(batch.uuid, order.sheet, order.grouping), "openinvento-labels.pdf")
    // This file has all of them.
    setStopped(null)
  }

  return {
    sheet, tapes, onTape, media, layout, grouping, progress,
    // A file for sheets has all free codes, so there it is no rest.
    stopped: onTape ? stopped : null,
    printerDecides: printerMedia !== undefined,
    /** Forgets where the download of the last batch stopped. */
    startOver: () => setStopped(null),
    setPaper, setMediaId, setLayout, setGrouping, setPrinterMediaId, check, print,
  }
}

export type BatchPrint = ReturnType<typeof useBatchPrint>
