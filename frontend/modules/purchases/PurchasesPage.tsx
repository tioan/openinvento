import { useState } from "react"
import { useTranslation } from "react-i18next"
import { Link, useSearchParams } from "react-router"
import { PlusIcon, SettingsIcon } from "lucide-react"

import Choice from "@/components/choice"
import { Button, buttonVariants } from "@/components/ui/button"
import { useAddressChoice } from "@/hooks/use-address-choice"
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

/** What the page can show, in the order of its buttons. The list is the start and has no name in the address. */
const VIEWS = ["list", "value", "disposals", "report", "export", "changes"] as const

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
  // Without a company and without a change there is nothing recorded to show.
  const withChanges = access?.kind === "commercial" || access?.has_changes === true
  const views = VIEWS.filter((name) => name !== "changes" || withChanges)
  // The value can be that of another inventory. Every other view is about the one shown here.
  const [view, openView] = useAddressChoice("view", views, "list", ["inventory"])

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

  return (
    <div className="grid gap-4 text-sm">
      {access.can_take_over && <p className="rounded-lg border p-3">{t("purchases.settings.ownerGone")} {settings}</p>}
      <Choice label={t("purchases.views.label")} options={views} value={view} textOf={(name) => t(`purchases.views.${name}`)} onChange={(next) => { if (next !== view) openView(next) }} />

      {view === "list" && (
        <>
          {undone && (
            <p role="status" className="rounded-lg border p-3">
              {t("purchases.undone")}
              {undone.length > 0 && <> {t("purchases.articlesStay")} {undone.map((line, index) => (
                <span key={line.id}>{index > 0 && ", "}<Link to={`/app/articles/${line.entry}`} className="text-primary hover:underline">{line.entry_name}</Link></span>
              ))}</>}
            </p>
          )}
          {access.can_record && <Button type="button" className="justify-self-start" onClick={() => setRecording(true)}><PlusIcon />{t("purchases.record")}</Button>}
          <PurchaseList inventory={inventory} onOpen={open} onShops={setShops} />
          {recording && (
            <RecordDialog
              inventory={inventory} currency={access.currency ?? ""} kind={access.kind}
              onClose={(purchase) => { setRecording(false); if (purchase) open(purchase.uuid) }}
            />
          )}
        </>
      )}
      {view === "value" && <ValueOverview inventory={inventory} />}
      {view === "disposals" && <DisposalList inventory={inventory} currency={access.currency ?? ""} canRecord={access.can_record} />}
      {view === "report" && <ReportForm inventory={inventory} />}
      {view === "export" && <ExportForm inventory={inventory} withCancelled={withChanges} />}
      {view === "changes" && (
        <section className="grid gap-4" aria-labelledby="purchase-view-changes">
          <h2 id="purchase-view-changes" className="sr-only">{t("purchases.changes.title")}</h2>
          <p className="text-muted-foreground">{t("purchases.changes.hint")}</p>
          <ChangeList inventory={inventory} />
        </section>
      )}
    </div>
  )
}
