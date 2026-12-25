import { useTranslation } from "react-i18next"

import type { Printer } from "./api"

export const selectClass = "h-9 w-full min-w-0 rounded-lg border bg-background px-2"
const MAX_COPIES = 5

export function PrinterField({ printers, value, withoutPrinter, onChange }: {
  printers: Printer[]
  value: string
  /** The text of the choice to use no printer. Without it, there is none. */
  withoutPrinter?: string
  onChange: (value: string) => void
}) {
  const { t } = useTranslation()
  return (
    <label className="grid gap-1.5 text-sm font-medium">
      {t("labelPrinters.printer")}
      <select className={selectClass} value={value} onChange={(event) => onChange(event.target.value)}>
        {printers.map((printer) => (
          <option key={printer.uuid} value={printer.uuid}>{t("labelPrinters.printerWithTape", { name: printer.name, width: printer.width_mm })}</option>
        ))}
        {withoutPrinter && <option value="">{withoutPrinter}</option>}
      </select>
    </label>
  )
}

export function CopiesField({ value, onChange }: { value: number; onChange: (value: number) => void }) {
  const { t } = useTranslation()
  return (
    <label className="grid gap-1.5 text-sm font-medium">
      {t("labelPrinters.copies")}
      <select className={selectClass} value={value} onChange={(event) => onChange(Number(event.target.value))}>
        {Array.from({ length: MAX_COPIES }, (_, index) => <option key={index} value={index + 1}>{index + 1}</option>)}
      </select>
    </label>
  )
}

export function NotRunning({ running }: { running: boolean | null }) {
  const { t } = useTranslation()
  if (running !== false) return null
  return <p role="alert" className="text-sm text-destructive">{t("labelPrinters.errors.printing_not_running")}</p>
}
