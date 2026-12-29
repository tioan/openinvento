import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { PrinterIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import type { MorePrintActionProps } from "@/slots/slot-manager"
import { isUnanswered } from "@/utils/scan-actions"

import { labelPrintersApi, newUuid, requestErrorText, type BatchOrder, type PrintJob, type Printers } from "./api"
import { NotRunning, PrinterField } from "./fields"
import JobState from "./JobState"
import { usePrintJob } from "./use-print-job"
import { lastChoice, rememberChoice } from "./use-printers"

// As on the server.
const MAX_LABELS = 200

type Props = Pick<MorePrintActionProps, "inventoryUuid" | "onMediaChange" | "onPrinted"> & {
  batch: NonNullable<MorePrintActionProps["batch"]>
  options: NonNullable<MorePrintActionProps["options"]>
  printers: Printers
}

/** The part to go on with after an error. If the server didn't answer, the same uuid keeps it from being printed twice. */
type Rest = { about: string; after?: number; uuid: string }

/** The free codes of a batch, each once. The server puts at most 200 into a job, so a large batch gets several. */
export default function BatchPrint({ batch, inventoryUuid, options, onMediaChange, onPrinted, printers }: Props) {
  const { t } = useTranslation()
  const [chosen, setChosen] = useState(() => lastChoice(inventoryUuid).printer)
  const [jobs, setJobs] = useState<PrintJob[]>([])
  const [error, setError] = useState("")
  const [starting, setStarting] = useState(false)
  const [rest, setRest] = useState<Rest | null>(null)
  // What was printed last. The same again would print every code twice.
  const [printed, setPrinted] = useState("")
  const busy = useRef(false)

  // "" is the choice to only download. A printer that is gone is replaced by the first one.
  const printer = chosen === "" ? undefined : printers.printers.find(({ uuid }) => uuid === chosen) ?? printers.printers[0]
  const media = printer?.media ?? null
  useEffect(() => {
    onMediaChange?.(media)
    return () => onMediaChange?.(null)
  }, [media, onMediaChange])

  const order: BatchOrder | null = printer
    ? { printer: printer.uuid, inventory: inventoryUuid, batch: batch.uuid, layout: options.layout, grouping: options.grouping }
    : null
  const about = JSON.stringify(order)

  async function print() {
    // Two quick taps are one.
    if (!order || busy.current) return
    busy.current = true
    setStarting(true)
    setError("")
    rememberChoice(inventoryUuid, { printer: order.printer })
    if (!rest) setJobs([])
    // Another printer or layout goes on with the codes that are left as well. It is another job, though.
    let part: Rest = rest?.about === about ? rest : { about, after: rest?.after, uuid: newUuid() }
    try {
      for (;;) {
        const job = await labelPrintersApi.printBatch(part.uuid, { ...order, after: part.after })
        setJobs((current) => [...current, job])
        if (typeof job.next_after !== "number") break
        part = { about, after: job.next_after, uuid: newUuid() }
      }
      setRest(null)
      setPrinted(about)
    } catch (reason) {
      setRest(isUnanswered(reason) ? part : { ...part, uuid: newUuid() })
      setError(requestErrorText(t, reason))
    } finally {
      busy.current = false
      setStarting(false)
    }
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
        <NotRunning running={printers.running} />
        <Button type="button" onClick={() => void print()} disabled={starting || batch.unassigned === 0 || printed === about || printers.running === false}>
          <PrinterIcon /> {rest && jobs.length > 0 ? t("labelPrinters.printRest") : t("labelPrinters.printOn", { printer: printer.name })}
        </Button>
        {jobs.length > 1 && <p className="text-sm text-muted-foreground">{t("labelPrinters.severalJobs", { count: jobs.length, max: MAX_LABELS })}</p>}
        {jobs.map((job) => <CreatedJob key={job.uuid} created={job} />)}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      </>}
    </div>
  )
}

function CreatedJob({ created }: { created: PrintJob }) {
  const { job, error, start, cancel } = usePrintJob(created)
  // Printing a job again makes a new one. If that fails, the failed one is still the one to repeat.
  const [failed, setFailed] = useState<PrintJob | null>(null)
  const shown = job ?? (error ? failed : null)

  function printAgain() {
    if (!shown) return
    setFailed(shown)
    void start(["again", shown.uuid], (uuid) => labelPrintersApi.again(uuid, shown.uuid))
  }

  return <div className="grid justify-items-start gap-2"><JobState job={shown} error={error} onCancel={() => void cancel()} onAgain={printAgain} /></div>
}
