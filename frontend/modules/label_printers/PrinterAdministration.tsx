import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Plus } from "lucide-react"

import { Button } from "@/components/ui/button"

import { labelPrintersApi, requestErrorText, type Administration, type PrinterSetup } from "./api"
import { NotRunning } from "./fields"
import PrinterCard from "./PrinterCard"
import PrinterForm from "./PrinterForm"

/** Setting up printers, for instance administrators. */
export default function PrinterAdministration({ selectedInventory }: { selectedInventory: string | null }) {
  const { t } = useTranslation()
  const [data, setData] = useState<Administration | null>(null)
  const [error, setError] = useState("")
  const [adding, setAdding] = useState(false)

  useEffect(() => {
    let active = true
    labelPrintersApi.administration()
      .then((loaded) => { if (active) setData(loaded) })
      .catch((reason: unknown) => { if (active) setError(requestErrorText(t, reason)) })
    return () => { active = false }
  }, [t])

  const setPrinters = (change: (printers: PrinterSetup[]) => PrinterSetup[]) =>
    setData((current) => current && { ...current, printers: change(current.printers) })

  return (
    <section className="grid gap-3" aria-labelledby="printer-setup">
      <div>
        <h2 id="printer-setup" className="text-lg font-semibold">{t("labelPrinters.setup.title")}</h2>
        <p className="text-sm text-muted-foreground">{t("labelPrinters.setup.description")}</p>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {data && <>
        <NotRunning running={data.running} />
        {data.printers.length > 0 && (
          <ul className="grid gap-3">
            {data.printers.map((printer) => (
              <PrinterCard
                key={printer.uuid}
                printer={printer}
                administration={data}
                onChange={(changed) => setPrinters((printers) => printers.map((other) => other.uuid === changed.uuid ? changed : other))}
                onDelete={() => setPrinters((printers) => printers.filter(({ uuid }) => uuid !== printer.uuid))}
              />
            ))}
          </ul>
        )}
        {adding ? (
          <div className="rounded-xl border bg-card p-4">
            <PrinterForm
              administration={data}
              selectedInventory={selectedInventory}
              onSave={async (values) => {
                const created = await labelPrintersApi.create(values)
                setPrinters((printers) => [...printers, created])
                setAdding(false)
              }}
              onClose={() => setAdding(false)}
            />
          </div>
        ) : (
          <Button variant="outline" className="justify-self-start" onClick={() => setAdding(true)}><Plus /> {t("labelPrinters.setup.add")}</Button>
        )}
      </>}
    </section>
  )
}
