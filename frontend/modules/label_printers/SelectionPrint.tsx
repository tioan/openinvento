import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { PrinterIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import type { MorePrintActionProps } from "@/slots/slot-manager"

import { labelPrintersApi, type Printers, type PrintOrder } from "./api"
import { CopiesField, NotRunning, PrinterField } from "./fields"
import JobState from "./JobState"
import { usePrintJob } from "./use-print-job"
import { lastChoice, rememberChoice } from "./use-printers"

// As on the server.
const MAX_LABELS = 200

/** Above the download on the code page (through CodePagePrint) and in the dialog for contents. The printer decides the label size there. */
export default function SelectionPrint({ entryUuids, inventoryUuid, options, onMediaChange, onPrinted, printers }: MorePrintActionProps & {
  options: NonNullable<MorePrintActionProps["options"]>
  printers: Printers
}) {
  const { t } = useTranslation()
  const [chosen, setChosen] = useState(() => lastChoice(inventoryUuid).printer)
  const [copies, setCopies] = useState(1)
  const { job, error, busy, start, cancel } = usePrintJob()

  // "" is the choice to only download. A printer that is gone is replaced by the first one.
  const printer = chosen === "" ? undefined : printers.printers.find(({ uuid }) => uuid === chosen) ?? printers.printers[0]
  const media = printer?.media ?? null
  useEffect(() => {
    onMediaChange?.(media)
    return () => onMediaChange?.(null)
  }, [media, onMediaChange])

  const count = entryUuids.length * copies

  async function print() {
    if (!printer) return
    const order: PrintOrder = { printer: printer.uuid, inventory: inventoryUuid, uuids: entryUuids, copies, ...options }
    // A list of contents isn't what is chosen for the next label of an entry.
    rememberChoice(inventoryUuid, { printer: printer.uuid, ...(options.contents ? {} : { layout: options.layout, name: options.name }) })
    await start(order, (uuid) => labelPrintersApi.print(uuid, order))
    onPrinted?.()
  }

  return (
    <div className="grid gap-3 rounded-lg border p-3">
      <PrinterField
        printers={printers.printers}
        value={printer?.uuid ?? ""}
        withoutPrinter={t("labelPrinters.onlyDownload")}
        onChange={(value) => { setChosen(value); rememberChoice(inventoryUuid, { printer: value }) }}
      />
      {printer && <>
        <CopiesField value={copies} onChange={setCopies} />
        {count > MAX_LABELS && <p role="alert" className="text-sm text-destructive">{t("labelPrinters.tooMany", { max: MAX_LABELS, count })}</p>}
        <NotRunning running={printers.running} />
        <Button type="button" onClick={() => void print()} disabled={busy || count === 0 || count > MAX_LABELS || printers.running === false}>
          <PrinterIcon /> {t("labelPrinters.printOn", { printer: printer.name })}
        </Button>
        <JobState job={job} error={error} onCancel={() => void cancel()} onAgain={() => void print()} />
      </>}
    </div>
  )
}
