import { useState } from "react"
import { useTranslation } from "react-i18next"
import { Link, useSearchParams } from "react-router"
import { PlusIcon, SettingsIcon } from "lucide-react"

import { Button, buttonVariants } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { cn } from "@/lib/utils"

import { purchasesErrorMessage, type PurchaseLine } from "./api"
import ChangeList from "./ChangeList"
import DisposalList from "./DisposalList"
import ExportForm from "./ExportForm"
import NotedArticles from "./NotedArticles"
import PurchaseDetails from "./PurchaseDetails"
import PurchaseList from "./PurchaseList"
import RecordDialog from "./RecordDialog"
import ReportForm from "./ReportForm"
import SetUpForm from "./SetUpForm"
import { errorClass } from "./styles"
import { useAccess } from "./useAccess"
import ValueOverview from "./ValueOverview"

/** The part of the inventory settings for purchases. Every member can open it: it says what they may do. */
const SETTINGS_PATH = "/app/inventory-settings/purchases"

/** What was bought for the selected inventory, for those who may see it. */
export default function PurchasesPage() {
  const { t } = useTranslation()
  const { selectedInventoryUuid } = useSelectedInventory()
  const [parameters] = useSearchParams()
  const [note, inventory, entry] = ["note", "inventory", "entry"].map((name) => parameters.get(name))
  // The way back from a note leads to the value of the same inventory.
  const shown = (parameters.get("view") === "value" && inventory) || selectedInventoryUuid
  // The settings are those of the selected inventory. A note or a value can be from another one.
  const ofSelected = Boolean(selectedInventoryUuid) && (note && inventory ? inventory : shown) === selectedInventoryUuid
  return (
    <BaseScreen
      title={t("modules.purchases.name")}
      description={t("purchases.limits")}
      actions={ofSelected ? <Link to={SETTINGS_PATH} className={cn(buttonVariants({ variant: "outline" }))}><SettingsIcon />{t("purchases.settings.button")}</Link> : undefined}
    >
      {/* New state per inventory, so one inventory's purchases never show under another. */}
      {note && inventory
        // Linked from a total, which can be on the page of an entry in another inventory.
        ? <NotedArticles key={`${note} ${inventory} ${entry}`} note={note} inventory={inventory} entry={entry} />
        : shown && <InventoryPurchases key={shown} inventory={shown} />}
    </BaseScreen>
  )
}

function InventoryPurchases({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const { access, setAccess, error } = useAccess(inventory)
  const isAdmin = useCan("admin", inventory)
  const [parameters, setParameters] = useSearchParams()
  const [recording, setRecording] = useState(false)
  const [shops, setShops] = useState<string[]>([])
  // The articles an undone purchase had created, null if none was undone.
  const [undone, setUndone] = useState<PurchaseLine[] | null>(null)
  const opened = parameters.get("purchase")

  if (!access) {
    return error !== null
      ? <p role="alert" className={errorClass}>{purchasesErrorMessage(error, t, "purchases.errors.load")}</p>
      : <p className="text-sm text-muted-foreground">{t("purchases.loading")}</p>
  }
  if (!access.set_up) {
    return isAdmin
      ? <SetUpForm inventory={inventory} onDone={setAccess} />
      : <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("purchases.setUp.byAdmin")}</p>
  }

  const settings = <Link to={SETTINGS_PATH} className="text-primary hover:underline">{t("purchases.toSettings")}</Link>
  if (!access.can_see) {
    return <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("purchases.noAccess")}{access.can_name_owner && <> {settings}</>}</p>
  }

  const open = (purchase: string) => { setUndone(null); setParameters({ purchase }) }
  const close = () => setParameters({})
  if (opened) {
    return (
      <PurchaseDetails
        key={opened} uuid={opened} canRecord={access.can_record} shops={shops} onBack={close}
        onUndone={(created) => { setUndone(created); close() }}
      />
    )
  }

  if (parameters.get("view") === "value") return <ValueOverview inventory={inventory} />
  if (parameters.get("view") === "disposals") return <DisposalList inventory={inventory} currency={access.currency ?? ""} canRecord={access.can_record} />
  if (parameters.get("view") === "report") return <ReportForm inventory={inventory} />

  if (parameters.get("view") === "export") return <ExportForm inventory={inventory} withCancelled={access.kind === "commercial" || access.has_changes === true} />
  if (parameters.get("view") === "changes") {
    return (
      <div className="grid gap-4 text-sm">
        <Link to="/app/purchases" className="justify-self-start text-primary hover:underline">{t("purchases.backToList")}</Link>
        <h2 className="text-lg font-semibold">{t("purchases.changes.title")}</h2>
        <p className="text-muted-foreground">{t("purchases.changes.hint")}</p>
        <ChangeList inventory={inventory} />
      </div>
    )
  }

  return (
    <div className="grid gap-4 text-sm">
      {access.can_take_over && <p className="rounded-lg border p-3">{t("purchases.settings.ownerGone")} {settings}</p>}
      {undone && (
        <p role="status" className="rounded-lg border p-3">
          {t("purchases.undone")}
          {undone.length > 0 && <> {t("purchases.articlesStay")} {undone.map((line, index) => (
            <span key={line.id}>{index > 0 && ", "}<Link to={`/app/articles/${line.entry}`} className="text-primary hover:underline">{line.entry_name}</Link></span>
          ))}</>}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {access.can_record && <Button type="button" onClick={() => setRecording(true)}><PlusIcon />{t("purchases.record")}</Button>}
        <Link to="/app/purchases?view=value" className="text-primary hover:underline">{t("purchases.value.toOverview")}</Link>
        <Link to="/app/purchases?view=disposals" className="text-primary hover:underline">{t("purchases.disposals.title")}</Link>
        <Link to="/app/purchases?view=report" className="text-primary hover:underline">{t("purchases.report.title")}</Link>
        <Link to="/app/purchases?view=export" className="text-primary hover:underline">{t("purchases.export.title")}</Link>
        {(access.kind === "commercial" || access.has_changes) && <Link to="/app/purchases?view=changes" className="text-primary hover:underline">{t("purchases.changes.title")}</Link>}
      </div>
      <PurchaseList inventory={inventory} onOpen={open} onShops={setShops} />
      {recording && (
        <RecordDialog
          inventory={inventory} currency={access.currency ?? ""} kind={access.kind}
          onClose={(purchase) => { setRecording(false); if (purchase) open(purchase.uuid) }}
        />
      )}
    </div>
  )
}
