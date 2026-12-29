import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { getCurrentSession } from "@/utils/api/auth"

import JobList from "./JobList"
import PrinterAdministration from "./PrinterAdministration"

/** The last print jobs of the selected inventory, and for instance administrators the printers. */
export default function LabelPrintersPage() {
  const { t } = useTranslation()
  const { selectedInventoryUuid: inventory } = useSelectedInventory()
  const [isAdmin, setIsAdmin] = useState(false)
  useEffect(() => {
    let active = true
    // Only decides what is shown. The server checks every request itself.
    getCurrentSession()
      .then((session) => { if (active) setIsAdmin(Boolean(session?.user?.is_superuser)) })
      .catch(() => undefined)
    return () => { active = false }
  }, [])
  return (
    <BaseScreen title={t("modules.label_printers.name")} description={t("labelPrinters.pageDescription")}>
      <div className="grid w-full gap-10">
        {inventory && <JobList key={inventory} inventory={inventory} />}
        {isAdmin && <PrinterAdministration selectedInventory={inventory} />}
      </div>
    </BaseScreen>
  )
}
