import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { FileDown } from "lucide-react"

import { Button } from "@/components/ui/button"
import type { SheetChoice } from "@/hooks/use-sheet-choice"
import { labelBatchesApi, type SheetFormat } from "@/utils/api/label-batches"
import { openPdf } from "@/utils/open-pdf"
import { OWN_FORMAT } from "@/utils/sheet-options"
import { SHEET_MEASURES } from "@/utils/sheet-settings"

import { labelErrorMessage } from "./errors"
import NumberField from "./NumberField"
import StartPositionGrid from "./StartPositionGrid"

const KINDS: SheetFormat["kind"][] = ["sheet", "roll", "paper"]
// More labels than this on a page are too many to click on. The number field still works.
const MAX_GRID = 500

/** Which paper labels are printed on and where on it. For labels printed in advance and for those of entries. */
export default function SheetOptionsFields({ sheet }: { sheet: SheetChoice }) {
  const { t, i18n } = useTranslation()
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState("")
  const { formats, format, perPage, attempts } = sheet
  const fields = useRef<HTMLDivElement>(null)

  // On a phone, the button is so far below the fields that nothing would seem to happen.
  useEffect(() => {
    if (attempts > 0) fields.current?.querySelector<HTMLElement>("[aria-invalid=true]")?.focus()
  }, [attempts])

  const own = format === null
  const number = (value: number) => value.toLocaleString(i18n.language)
  const size = (sheetFormat: SheetFormat) => t("labelBatches.sheet.size", { width: number(sheetFormat.label_width), height: number(sheetFormat.label_height) })
  const columns = format?.columns ?? Number(sheet.own.columns)
  const rows = format?.rows ?? Number(sheet.own.rows)

  async function downloadTestPage() {
    setError("")
    const options = sheet.check()
    if (!options) return
    setIsLoading(true)
    try {
      openPdf(await labelBatchesApi.testPage(options), "openinvento-test-page.pdf")
    } catch (reason) {
      if (!sheet.refuse(reason)) setError(labelErrorMessage(t, reason))
    } finally {
      setIsLoading(false)
    }
  }

  if (sheet.loadError) return <p role="alert" className="text-sm text-destructive">{sheet.loadError}</p>
  if (!formats) return <p className="text-sm text-muted-foreground">{t("labelBatches.sheet.loading")}</p>

  return (
    <div ref={fields} className="grid min-w-0 gap-4">
      <div className="grid gap-1.5">
        <label className="grid gap-1.5 text-sm font-medium">
          {t("labelBatches.sheet.format")}
          <select className="h-9 w-full min-w-0 rounded-lg border bg-background px-2" value={sheet.id} onChange={(event) => sheet.setFormat(event.target.value)}>
            {KINDS.map((kind) => (
              <optgroup key={kind} label={t(`labelBatches.sheet.kinds.${kind}`)}>
                {formats.formats.filter((known) => known.kind === kind).map((known) => (
                  <option key={known.id} value={known.id}>{known.name.endsWith("mm") ? known.name : `${known.name} (${size(known)})`}</option>
                ))}
              </optgroup>
            ))}
            <optgroup label={t("labelBatches.sheet.kinds.own")}>
              <option value={OWN_FORMAT}>{t("labelBatches.sheet.ownFormat")}</option>
            </optgroup>
          </select>
        </label>
        {format && (
          <p className="text-xs text-muted-foreground">
            {size(format)}{format.kind === "roll" ? "" : ` · ${t("labelBatches.sheet.perPage", { total: format.columns * format.rows, columns: format.columns, rows: format.rows })}`}
            {format.similar.length > 0 && <> · {t("labelBatches.sheet.similar", { names: format.similar.join(", ") })}</>}
          </p>
        )}
        {format && !format.measured && format.kind !== "paper" && <p className="text-xs text-muted-foreground">{t("labelBatches.sheet.notMeasured")}</p>}
      </div>

      {own && (
        <fieldset className="grid min-w-0 gap-3 rounded-lg border p-3">
          <legend className="px-1 text-sm font-medium">{t("labelBatches.sheet.ownFormat")}</legend>
          <p className="text-xs text-muted-foreground">{t("labelBatches.sheet.ownHint")}</p>
          <div className="grid grid-cols-2 items-start gap-3">
            {SHEET_MEASURES.map((field) => (
              <NumberField
                key={field}
                label={t(`labelBatches.sheet.measures.${field}`)}
                unit={field === "columns" || field === "rows" ? undefined : "mm"}
                whole={field === "columns" || field === "rows"}
                value={sheet.own[field]}
                problem={sheet.problemOf(field)}
                onChange={(value) => sheet.setOwn({ [field]: value })}
              />
            ))}
          </div>
        </fieldset>
      )}

      {perPage !== null && perPage > 1 && (
        <div className="grid min-w-0 gap-2">
          <NumberField
            label={t("labelBatches.sheet.start")}
            hint={t("labelBatches.sheet.startHint")}
            whole
            value={sheet.start}
            problem={sheet.problemOf("start")}
            onChange={sheet.setStart}
          />
          {perPage <= MAX_GRID && (
            <StartPositionGrid columns={columns} rows={rows} start={sheet.startNumber} onChange={(position) => sheet.setStart(String(position))} />
          )}
        </div>
      )}

      <fieldset className="grid min-w-0 gap-2">
        <legend className="mb-1.5 text-sm font-medium">{t("labelBatches.sheet.shift")}</legend>
        <div className="grid grid-cols-2 items-start gap-3">
          <NumberField
            label={t("labelBatches.sheet.shiftRight")} unit="mm" value={sheet.shift.right}
            problem={sheet.problemOf("shift_right")} onChange={(right) => sheet.setShift({ right })}
          />
          <NumberField
            label={t("labelBatches.sheet.shiftDown")} unit="mm" value={sheet.shift.down}
            problem={sheet.problemOf("shift_down")} onChange={(down) => sheet.setShift({ down })}
          />
        </div>
        <p className="text-xs text-muted-foreground">{t("labelBatches.sheet.shiftHint")}</p>
      </fieldset>

      <div className="grid justify-items-start gap-1.5">
        <Button type="button" variant="outline" size="sm" disabled={isLoading} onClick={() => void downloadTestPage()}>
          <FileDown /> {t("labelBatches.sheet.testPage")}
        </Button>
        <p className="text-xs text-muted-foreground">{t("labelBatches.sheet.testPageHint")}</p>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      </div>
      <p className="rounded-lg border bg-muted/40 p-3 text-xs">{t("labelBatches.sheet.scaleHint")}</p>
    </div>
  )
}
