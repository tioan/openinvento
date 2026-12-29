import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { PrinterIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { useLabelPrinterOptions } from "@/hooks/use-label-printer-options"
import type { MorePrintActionProps } from "@/slots/slot-manager"
import { inventoryApi, type LabelLayout } from "@/utils/api/inventory"

import { labelPrintersApi, type Printers, type PrintOrder } from "./api"
import { CopiesField, NotRunning, PrinterField, selectClass } from "./fields"
import JobState from "./JobState"
import { usePrintJob } from "./use-print-job"
import { lastChoice, rememberChoice } from "./use-printers"

type Props = Pick<MorePrintActionProps, "entryUuids" | "inventoryUuid"> & { printers: Printers }

/** On the page of an entry: a button, and a dialog that already has what was chosen the last time. */
export default function EntryPrintButton(props: Props) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  return (
    <>
      {/* The page of an article is a form, which a button without a type would send. */}
      <Button type="button" variant="outline" onClick={() => setOpen(true)}><PrinterIcon /> {t("labelPrinters.printLabel")}</Button>
      {open && <PrintDialog {...props} onClose={() => setOpen(false)} />}
    </>
  )
}

function PrintDialog({ entryUuids, inventoryUuid, printers, onClose }: Props & { onClose: () => void }) {
  const { t } = useTranslation()
  const labelOptions = useLabelPrinterOptions()
  const [choice, setChoice] = useState(() => lastChoice(inventoryUuid))
  const [copies, setCopies] = useState(1)
  const { job, error, busy, start, cancel } = usePrintJob()

  const printer = printers.printers.find(({ uuid }) => uuid === choice.printer) ?? printers.printers[0]
  const layouts = labelOptions?.media.find(({ id }) => id === printer.media)?.layouts ?? []
  const layout = choice.layout && layouts.includes(choice.layout) ? choice.layout : layouts[0]
  const name = choice.name ?? false

  async function print() {
    const order: PrintOrder = { printer: printer.uuid, inventory: inventoryUuid, uuids: entryUuids, copies, layout, name, content: "label_code" }
    rememberChoice(inventoryUuid, { printer: printer.uuid, layout, name })
    await start(order, (uuid) => labelPrintersApi.print(uuid, order))
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t("labelPrinters.printLabel")}</DialogTitle>
          <DialogDescription>{t("labelPrinters.printHint")}</DialogDescription>
        </DialogHeader>
        <div className="grid min-w-0 gap-4">
          <PrinterField printers={printers.printers} value={printer.uuid} onChange={(value) => setChoice({ ...choice, printer: value })} />
          {layouts.length > 1 && (
            <label className="grid gap-1.5 text-sm font-medium">
              {t("manageCodes.labelLayout")}
              <select className={selectClass} value={layout} onChange={(event) => setChoice({ ...choice, layout: event.target.value as LabelLayout })}>
                {layouts.map((value) => <option key={value} value={value}>{t(`manageCodes.labelLayouts.${value}.name`)}</option>)}
              </select>
            </label>
          )}
          <label className="flex items-center gap-2 text-sm font-medium">
            <input type="checkbox" checked={name} onChange={(event) => setChoice({ ...choice, name: event.target.checked })} />
            {t("manageCodes.printName")}
          </label>
          <CopiesField value={copies} onChange={setCopies} />
          {layout && <Preview entry={entryUuids[0]} media={printer.media} layout={layout} name={name} />}
          <NotRunning running={printers.running} />
          <JobState job={job} error={error} onCancel={() => void cancel()} onAgain={() => void print()} />
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>{t("labelPrinters.close")}</Button>
          <Button type="button" onClick={() => void print()} disabled={busy || !layout || printers.running === false}>
            <PrinterIcon /> {t("labelPrinters.print")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** The label as it will come out. Without a label code yet, it shows a sample code of the same length. */
function Preview({ entry, media, layout, name }: { entry: string; media: string; layout: LabelLayout; name: boolean }) {
  const { t } = useTranslation()
  const [url, setUrl] = useState("")
  useEffect(() => {
    let active = true
    let shown = ""
    inventoryApi.generateLabelPrinterPreview({ uuid: entry, media, layout, name, content: "label_code", preview: true })
      .then(({ image }) => {
        if (!active) return
        shown = URL.createObjectURL(image)
        setUrl(shown)
      })
      // Only a preview. What is wrong with the label is said when it is printed.
      .catch(() => { if (active) setUrl("") })
    return () => { active = false; if (shown) URL.revokeObjectURL(shown) }
  }, [entry, media, layout, name])
  if (!url) return null
  return (
    <span className="block w-fit max-w-full overflow-x-auto rounded-sm border bg-white px-1 py-1.5">
      <img src={url} alt={t("labelPrinters.preview")} className="block h-20 w-auto max-w-none [image-rendering:pixelated]" />
    </span>
  )
}
