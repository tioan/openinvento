import { useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"

import { labelPrintersApi, problemText, requestErrorText, type Administration, type Look, type PrinterSetup } from "./api"
import JobState from "./JobState"
import PrinterForm from "./PrinterForm"
import { usePrintJob } from "./use-print-job"

export default function PrinterCard({ printer, administration, onChange, onDelete }: {
  printer: PrinterSetup
  administration: Administration
  onChange: (printer: PrinterSetup) => void
  onDelete: () => void
}) {
  const { t, i18n } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [look, setLook] = useState<Look | null>(null)
  const test = usePrintJob()

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError("")
    try {
      await action()
    } catch (reason) {
      setError(requestErrorText(t, reason))
    } finally {
      setBusy(false)
    }
  }

  const width = administration.media.find(({ id }) => id === printer.media)?.width_mm
  const names = administration.inventories.filter(({ uuid }) => printer.inventories.includes(uuid)).map(({ name }) => name)

  if (editing) {
    return (
      <li className="rounded-xl border bg-card p-4" data-testid="printer">
        <PrinterForm
          printer={printer}
          administration={administration}
          onSave={async (values) => {
            onChange(await labelPrintersApi.update(printer.uuid, values))
            setLook(null)
            setEditing(false)
          }}
          onClose={() => setEditing(false)}
        />
      </li>
    )
  }

  return (
    <li className="grid gap-3 rounded-xl border bg-card p-4" data-testid="printer">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h3 className="font-medium wrap-anywhere">{t("labelPrinters.printerWithTape", { name: printer.name, width })}</h3>
          <p className="text-sm text-muted-foreground wrap-anywhere">{printer.host}</p>
          <p className="text-sm text-muted-foreground wrap-anywhere">{names.join(", ") || t("labelPrinters.setup.noInventory")}</p>
        </div>
        <Switch
          aria-label={t("labelPrinters.setup.enable", { name: printer.name })}
          checked={printer.enabled}
          disabled={busy}
          onCheckedChange={(enabled) => void run(async () => onChange(await labelPrintersApi.update(printer.uuid, { enabled })))}
        />
      </div>
      {printer.last_success_at && (
        <p className="text-sm text-muted-foreground">
          {t("labelPrinters.setup.lastSuccess", { date: new Date(printer.last_success_at).toLocaleString(i18n.language, { dateStyle: "medium", timeStyle: "short" }) })}
        </p>
      )}
      <div role="status" className="grid gap-1 text-sm empty:hidden">
        {look && <p className={look.error ? "text-destructive" : ""}>
          {look.error ? problemText(t, look.error) : look.width_mm ? t("labelPrinters.setup.ready", { width: look.width_mm }) : t("labelPrinters.setup.reachable")}
        </p>}
        {(look ? look.reachable && look.tells_state === false : printer.tells_state === false) && (
          <p className="text-muted-foreground">{t("labelPrinters.setup.noState")}</p>
        )}
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" disabled={busy} onClick={() => void run(async () => { setLook(null); setLook(await labelPrintersApi.look(printer.uuid)) })}>
          {t("labelPrinters.setup.look")}
        </Button>
        <Button size="sm" variant="outline" disabled={busy || test.busy} onClick={() => void test.start(["test", printer.uuid], (uuid) => labelPrintersApi.test(uuid, printer.uuid))}>
          {t("labelPrinters.setup.test")}
        </Button>
        <Button size="sm" variant="outline" disabled={busy} onClick={() => setEditing(true)}>{t("labelPrinters.setup.edit")}</Button>
        <Button size="sm" variant="outline" disabled={busy} onClick={() => setDeleting(true)}>{t("labelPrinters.setup.delete")}</Button>
      </div>
      <JobState job={test.job} error={test.error} onCancel={() => void test.cancel()} />
      {deleting && (
        <div role="alertdialog" aria-label={t("labelPrinters.setup.deleteQuestion", { name: printer.name })} className="grid gap-3 rounded-lg border border-destructive/40 p-3">
          <p className="text-sm">{t("labelPrinters.setup.deleteQuestion", { name: printer.name })}</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="destructive" disabled={busy} onClick={() => void run(async () => { await labelPrintersApi.remove(printer.uuid); onDelete() })}>
              {t("labelPrinters.setup.delete")}
            </Button>
            <Button size="sm" variant="outline" onClick={() => setDeleting(false)}>{t("labelPrinters.close")}</Button>
          </div>
        </div>
      )}
    </li>
  )
}
