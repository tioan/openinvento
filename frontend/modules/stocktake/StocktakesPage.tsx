import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { SettingsIcon } from "lucide-react"

import { buttonVariants } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { cn } from "@/lib/utils"

import { stocktakeApi, stocktakeErrorMessage, type Stocktake } from "./api"
import Progress from "./Progress"
import StartForm from "./StartForm"

/** The page that the inventory settings add for the settings from module.json. Only Admins can open it. */
const SETTINGS_PATH = "/app/inventory-settings/module-stocktake"

/** The stocktakes of the selected inventory, the running ones first, and a form to start one. */
export default function StocktakesPage() {
  const { t } = useTranslation()
  const { selectedInventoryUuid: inventory } = useSelectedInventory()
  const isAdmin = useCan("admin", inventory)
  return (
    <BaseScreen
      title={t("modules.stocktake.name")}
      description={t("stocktake.pageDescription")}
      actions={isAdmin ? <Link to={SETTINGS_PATH} className={cn(buttonVariants({ variant: "outline" }))}><SettingsIcon />{t("stocktake.toSettings")}</Link> : undefined}
    >
      {/* New for each inventory, so that nothing of one shows under another. */}
      {inventory && (
        <div key={inventory} className="grid w-full gap-8">
          <StocktakeList inventory={inventory} />
          <Start inventory={inventory} />
        </div>
      )}
    </BaseScreen>
  )
}

/** The form to start one, for those who may. */
function Start({ inventory }: { inventory: string }) {
  const [allowed, setAllowed] = useState(false)

  useEffect(() => {
    let active = true
    // Without an answer there is no form. The list says if the server can't be reached.
    stocktakeApi.canStart(inventory).then((canStart) => { if (active) setAllowed(canStart) }).catch(() => undefined)
    return () => { active = false }
  }, [inventory])

  return allowed ? <StartForm inventory={inventory} /> : null
}

function StocktakeList({ inventory }: { inventory: string }) {
  const { t, i18n } = useTranslation()
  const [stocktakes, setStocktakes] = useState<Stocktake[] | null>(null)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    let active = true
    stocktakeApi.list(inventory)
      .then((loaded) => { if (active) setStocktakes(loaded) })
      .catch((reason: unknown) => { if (active) setError(reason) })
    return () => { active = false }
  }, [inventory])

  if (error !== null) return <p role="alert" className="text-sm text-destructive">{stocktakeErrorMessage(t, error)}</p>
  if (!stocktakes) return <p className="text-sm text-muted-foreground">{t("stocktake.loading")}</p>
  if (stocktakes.length === 0) return <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("stocktake.empty")}</p>

  const day = (value: string) => new Date(value).toLocaleDateString(i18n.language, { dateStyle: "medium" })
  return (
    <ul className="grid gap-3" aria-label={t("modules.stocktake.name")}>
      {stocktakes.map((stocktake) => (
        <li key={stocktake.uuid}>
          <Link to={`/app/stocktake/${stocktake.uuid}`} className="grid gap-2 rounded-xl border bg-card p-4 transition-colors hover:border-primary/50">
            <span className="flex flex-wrap items-baseline justify-between gap-x-4">
              <span className="font-medium wrap-anywhere">{stocktake.name}</span>
              <span className="text-sm text-muted-foreground">
                {stocktake.finished_at ? t("stocktake.finishedOn", { date: day(stocktake.finished_at) }) : t("stocktake.runningSince", { date: day(stocktake.started_at) })}
              </span>
            </span>
            <Progress found={stocktake.counts.found} expected={stocktake.counts.expected} />
          </Link>
        </li>
      ))}
    </ul>
  )
}
