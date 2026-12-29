import { useCallback } from "react"
import { useTranslation } from "react-i18next"

import { Avatar } from "@/components/avatar"
import { askConfirm } from "@/components/confirm/confirm"
import { useCan } from "@/hooks/use-can"
import type { SettingPageProps } from "@/slots/slot-manager"

import { salesApi, salesErrorMessage } from "./api"
import CurrencySelect from "./CurrencySelect"
import PublicSection from "./PublicSection"
import { hasPublicSection } from "./sections"
import { useSalesData } from "./useSalesData"

async function loadAll(inventory: string) {
  // The offers and kits are named before the page is made public.
  const [settings, offers, kits, views] = await Promise.all([
    salesApi.settings(inventory), salesApi.offers(inventory), salesApi.kits(inventory), salesApi.views(inventory),
  ])
  return { settings, offers, kits, views }
}

/** The part of the inventory settings for sales: the public page and the currency. */
export default function SalesSettingsPage({ inventoryUuid }: SettingPageProps) {
  // Nothing loaded or typed for one inventory shows up under another.
  return <InventorySettings key={inventoryUuid} inventory={inventoryUuid} />
}

function InventorySettings({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const canPublish = useCan("publish", inventory)
  const load = useCallback(() => loadAll(inventory), [inventory])
  const { loaded, loadError, error, busy, run } = useSalesData(load)

  if (!loaded) {
    return loadError !== null
      ? <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">{salesErrorMessage(loadError, t, "sales.errors.load")}</p>
      : <p className="text-sm text-muted-foreground">{t("sales.loading")}</p>
  }

  const { settings } = loaded
  const { currency, permissions, owner } = settings

  async function changeCurrency(next: string) {
    if (currency && !await askConfirm({
      title: t("sales.currencyQuestion.title"),
      text: t("sales.currencyQuestion.text", { from: currency, to: next }),
      action: t("sales.currencyQuestion.action"),
    })) return
    void run(() => salesApi.changeSettings(inventory, { currency: next }), "sales.errors.save")
  }

  return (
    <div className="flex w-full flex-col gap-8 text-sm">
      {error && <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-destructive">{error}</p>}

      <PublicSection key={settings.description} inventory={inventory} loaded={loaded} busy={busy} run={(action) => void run(action, "sales.errors.public")} />

      {permissions.can_manage && (
        <section className="grid max-w-sm gap-1.5">
          <label htmlFor="sales-currency" className="font-medium">{t("sales.currency")}</label>
          <CurrencySelect id="sales-currency" value={currency} disabled={busy} onChange={(next) => void changeCurrency(next)} />
          <p className="text-muted-foreground">{t("sales.currencyHint")}</p>
        </section>
      )}

      {!permissions.can_manage && !hasPublicSection(settings, canPublish) && (
        <div className="grid gap-2">
          <p>{t("sales.settings.nothing")}</p>
          {owner && <p><Avatar name={owner.name} image={owner.image} className="size-6 align-middle" /> {t("sales.public.ownedBy", { name: owner.name })}</p>}
        </div>
      )}
    </div>
  )
}
