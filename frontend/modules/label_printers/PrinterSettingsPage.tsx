import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import type { SettingPageProps } from "@/slots/slot-manager"
import { getCurrentSession } from "@/utils/api/auth"

import { labelPrintersApi, requestErrorText, type Printers } from "./api"
import { NotRunning } from "./fields"
import PrinterAdministration from "./PrinterAdministration"

/** The part of the inventory settings for label printers: instance administrators set them up, the others see which there are. */
export default function PrinterSettingsPage({ inventoryUuid }: SettingPageProps) {
  const { t } = useTranslation()
  // Null until the session is known, so the list of the others doesn't show up first.
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null)
  useEffect(() => {
    let active = true
    // Only decides what is shown. The server checks every request itself.
    getCurrentSession()
      .then((session) => { if (active) setIsAdmin(Boolean(session?.user?.is_superuser)) })
      .catch(() => { if (active) setIsAdmin(false) })
    return () => { active = false }
  }, [])
  if (isAdmin === null) return <p className="text-sm text-muted-foreground">{t("labelPrinters.loading")}</p>
  return isAdmin
    ? <PrinterAdministration selectedInventory={inventoryUuid} />
    : <InventoryPrinters key={inventoryUuid} inventory={inventoryUuid} />
}

/** The printers that print for one inventory, to read. */
function InventoryPrinters({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const [loaded, setLoaded] = useState<Printers | null>(null)
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    labelPrintersApi.printers(inventory)
      .then((printers) => { if (active) setLoaded(printers) })
      .catch((reason: unknown) => { if (active) setError(requestErrorText(t, reason)) })
    return () => { active = false }
  }, [inventory, t])

  return (
    <section className="grid gap-3 text-sm">
      <p>{t("labelPrinters.setup.byAdministrators")}</p>
      {error && <p role="alert" className="text-destructive">{error}</p>}
      {!loaded && !error && <p className="text-muted-foreground">{t("labelPrinters.loading")}</p>}
      {loaded && <>
        <NotRunning running={loaded.running} />
        {loaded.printers.length === 0 ? (
          <p className="rounded-xl border border-dashed p-8 text-center text-muted-foreground">{t("labelPrinters.setup.noneHere")}</p>
        ) : (
          <ul className="grid gap-3">
            {loaded.printers.map((printer) => (
              <li key={printer.uuid} className="rounded-xl border bg-card p-4 font-medium wrap-anywhere">{t("labelPrinters.printerWithTape", { name: printer.name, width: printer.width_mm })}</li>
            ))}
          </ul>
        )}
      </>}
    </section>
  )
}
