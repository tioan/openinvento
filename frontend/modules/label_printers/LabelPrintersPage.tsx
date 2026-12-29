import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { SettingsIcon } from "lucide-react"

import { buttonVariants } from "@/components/ui/button"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { cn } from "@/lib/utils"

import JobList from "./JobList"
import { SETTINGS_PATH } from "./settings"

/** The last print jobs of the selected inventory. The printers are set up in the inventory settings. */
export default function LabelPrintersPage() {
  const { t } = useTranslation()
  const { selectedInventoryUuid: inventory } = useSelectedInventory()
  return (
    <BaseScreen
      title={t("modules.label_printers.name")}
      description={t("labelPrinters.pageDescription")}
      actions={inventory ? <Link to={SETTINGS_PATH} className={cn(buttonVariants({ variant: "outline" }))}><SettingsIcon />{t("labelPrinters.toSettings")}</Link> : undefined}
    >
      <div className="grid w-full gap-10">
        {inventory && <JobList key={inventory} inventory={inventory} />}
      </div>
    </BaseScreen>
  )
}
