import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { ChevronDown, Printer } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { useBatchPrint } from "@/hooks/use-batch-print"
import type { LabelCodeGrouping, QrCodeSettings } from "@/utils/api/inventory"
import { labelBatchesApi, MAX_BATCH, MAX_NOTE, type LabelBatch } from "@/utils/api/label-batches"
import { isUnanswered } from "@/utils/scan-actions"
import { labelsOnSheets, maxSheets, toNumber, type SheetProblem } from "@/utils/sheet-options"

import BatchPaperFields from "./BatchPaperFields"
import { labelErrorMessage } from "./errors"
import LabelBatchList from "./LabelBatchList"
import NumberField from "./NumberField"
import PrintProgress from "./PrintProgress"

type Props = { inventory: string; defaultGrouping: LabelCodeGrouping; qrSettings: QrCodeSettings | null }

/** Labels that are printed before anybody knows what they are for. Closed at first, so that it loads nothing until then. */
export default function LabelsInAdvance(props: Props) {
  const { t } = useTranslation()
  return (
    <Collapsible className="mb-6 rounded-xl border bg-card" data-testid="labels-in-advance">
      <h2>
        <CollapsibleTrigger className="group flex w-full items-center gap-3 rounded-xl p-4 text-left hover:bg-muted/50">
          <span className="min-w-0 flex-1 font-semibold">{t("labelBatches.title")}</span>
          <ChevronDown className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[panel-open]:rotate-180" />
        </CollapsibleTrigger>
      </h2>
      <CollapsibleContent className="grid gap-6 border-t p-4">
        <p className="text-sm text-muted-foreground">{t("labelBatches.description")}</p>
        <Batches {...props} />
      </CollapsibleContent>
    </Collapsible>
  )
}

function Batches({ inventory, defaultGrouping, qrSettings }: Props) {
  const { t } = useTranslation()
  const [batches, setBatches] = useState<LabelBatch[] | null>(null)
  const [error, setError] = useState("")
  const latestLoad = useRef(0)

  const reload = useCallback(() => {
    // An older answer can arrive after a newer one.
    const load = ++latestLoad.current
    labelBatchesApi.list(inventory)
      .then((loaded) => {
        if (load !== latestLoad.current) return
        setBatches(loaded)
        setError("")
      })
      .catch((reason: unknown) => { if (load === latestLoad.current) setError(labelErrorMessage(t, reason)) })
  }, [inventory, t])
  useEffect(reload, [reload])

  return (
    <>
      <NewBatchForm inventory={inventory} defaultGrouping={defaultGrouping} qrSettings={qrSettings} onCreated={reload} />
      <section className="grid min-w-0 gap-3" aria-labelledby="label-batches">
        <h3 id="label-batches" className="font-medium">{t("labelBatches.list")}</h3>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        {!batches && !error && <p className="text-sm text-muted-foreground">{t("labelBatches.loading")}</p>}
        {batches?.length === 0 && <p className="text-sm text-muted-foreground">{t("labelBatches.none")}</p>}
        {batches && batches.length > 0 && (
          <LabelBatchList batches={batches} defaultGrouping={defaultGrouping} qrSettings={qrSettings} onChanged={reload} />
        )}
      </section>
    </>
  )
}

/** How a field for a number between 1 and max is wrong. */
function amountProblem(text: string, max: number): SheetProblem | null {
  const value = toNumber(text)
  return Number.isInteger(value) && value >= 1 && value <= max ? null : { code: "range", min: 1, max }
}

function NewBatchForm({ inventory, defaultGrouping, qrSettings, onCreated }: Props & { onCreated: () => void }) {
  const { t } = useTranslation()
  const print = useBatchPrint()
  const [unit, setUnit] = useState<"sheets" | "labels">("sheets")
  const [sheets, setSheets] = useState("1")
  const [labels, setLabels] = useState("20")
  const [note, setNote] = useState("")
  const [isBusy, setIsBusy] = useState(false)
  const [error, setError] = useState("")
  const [created, setCreated] = useState<LabelBatch | null>(null)
  // Why there is no file for the codes that were created.
  const [printError, setPrintError] = useState("")

  const { perPage, startNumber } = print.sheet
  const hasSheets = !print.onTape && perPage !== null && perPage > 1
  const bySheets = hasSheets && unit === "sheets"
  const problem = bySheets ? amountProblem(sheets, maxSheets(perPage, startNumber)) : amountProblem(labels, MAX_BATCH)
  const count = bySheets ? labelsOnSheets(toNumber(sheets), perPage, startNumber) : toNumber(labels)
  // A page of an own format can have more labels than a batch.
  const tooMany = !problem && count > MAX_BATCH

  async function printCreated(batch: LabelBatch) {
    const order = print.check()
    if (!order) return
    setPrintError("")
    setIsBusy(true)
    try {
      await print.print(batch, order)
    } catch (reason) {
      print.sheet.refuse(reason)
      setPrintError(labelErrorMessage(t, reason))
    } finally {
      setIsBusy(false)
    }
  }

  async function create(withFile: boolean) {
    const ready = !withFile || print.check() !== null
    if (!ready || problem || tooMany) return
    setError("")
    setPrintError("")
    setCreated(null)
    print.startOver()
    setIsBusy(true)
    try {
      const batch = await labelBatchesApi.create({ inventory, count, note: note.trim() })
      setCreated(batch)
      setNote("")
      if (withFile) await printCreated(batch)
    } catch (reason) {
      setError(isUnanswered(reason) ? t("labelBatches.errors.createNoAnswer") : labelErrorMessage(t, reason))
    } finally {
      setIsBusy(false)
      // After an error too: the codes may have been created although no answer arrived.
      onCreated()
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void create(true)
  }

  return (
    <form className="grid min-w-0 gap-4" onSubmit={submit} aria-label={t("labelBatches.title")}>
      <div className="grid min-w-0 items-start gap-6 md:grid-cols-2">
        <BatchPaperFields print={print} defaultGrouping={defaultGrouping} qrSettings={qrSettings} />
        <div className="grid min-w-0 gap-4">
          {hasSheets && (
            <label className="grid gap-1.5 text-sm font-medium">
              {t("labelBatches.unit")}
              <select className="h-9 w-full min-w-0 rounded-lg border bg-background px-2" value={unit} onChange={(event) => setUnit(event.target.value as typeof unit)}>
                <option value="sheets">{t("labelBatches.units.sheets")}</option>
                <option value="labels">{t("labelBatches.units.labels")}</option>
              </select>
            </label>
          )}
          {bySheets ? (
            <NumberField
              label={t("labelBatches.sheets")} whole value={sheets} onChange={setSheets} problem={problem}
              hint={tooMany ? undefined : t("labelBatches.labelsOnSheets", { count })}
            />
          ) : (
            <NumberField label={t("labelBatches.labels")} whole value={labels} onChange={setLabels} problem={problem} hint={t("labelBatches.atMost", { max: MAX_BATCH })} />
          )}
          {tooMany && <p role="alert" className="text-sm text-destructive">{t("labelBatches.atMost", { max: MAX_BATCH })}</p>}
          <label className="grid gap-1.5 text-sm font-medium">
            {t("labelBatches.note")}
            <Input className="h-9 font-normal" value={note} maxLength={MAX_NOTE} placeholder={t("labelBatches.notePlaceholder")} onChange={(event) => setNote(event.target.value)} />
          </label>
          <div className="flex flex-wrap gap-2 pt-2">
            <Button type="submit" disabled={isBusy || Boolean(problem) || tooMany || (!print.onTape && !print.sheet.formats)}>
              <Printer /> {t(isBusy ? "labelBatches.generating" : "labelBatches.create")}
            </Button>
            {/* For a printer that a module prints on: the list below has a button for it. */}
            {print.onTape && (
              <Button type="button" variant="outline" disabled={isBusy || Boolean(problem)} onClick={() => void create(false)}>
                {t("labelBatches.createOnly")}
              </Button>
            )}
          </div>
          <PrintProgress print={print} />
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <p role="status" className="text-sm empty:hidden">
            {created && !printError && !isBusy && t("labelBatches.created", { count: created.count })}
          </p>
          {created && printError && (
            <div role="alert" className="grid justify-items-start gap-2 rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-sm">
              <p>{t("labelBatches.createdWithoutFile", { count: created.count })}</p>
              <p>{printError}</p>
              <Button type="button" size="sm" variant="outline" disabled={isBusy} onClick={() => void printCreated(created)}>
                {t(print.stopped ? "labelBatches.downloadRest" : "labelBatches.tryAgain")}
              </Button>
            </div>
          )}
        </div>
      </div>
    </form>
  )
}
