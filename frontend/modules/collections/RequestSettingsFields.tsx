import { useTranslation } from "react-i18next"

import { Switch } from "@/components/ui/switch"

import { collectionsApi, PERIOD_INFOS, RETENTION_DAYS, type CollectionDetail, type PeriodInfo, type RequestSettings } from "./api"

const selectClass = "h-9 max-w-full justify-self-start rounded-md border border-input bg-transparent px-3 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-50"

type RequestSettingsFieldsProps = {
  collection: CollectionDetail
  // Otherwise visitors can only be shown less.
  canPublish: boolean
  busy: boolean
  run: (action: () => Promise<CollectionDetail | void>, fallbackKey: string) => Promise<boolean>
}

/** The owner's settings for what visitors see of offers, and for their loan requests. */
export default function RequestSettingsFields({ collection, canPublish, busy, run }: RequestSettingsFieldsProps) {
  const { t } = useTranslation()
  const settings = collection.request_settings
  const id = `collection-requests-${collection.uuid}`
  const offersId = `collection-offers-${collection.uuid}`

  function change(changes: Partial<RequestSettings>) {
    void run(() => collectionsApi.updateRequestSettings(collection.uuid, changes), "collections.errors.requestSettings")
  }

  return (
    <div className="grid gap-4 border-t pt-4">
      {settings.can_show_offers && (canPublish || settings.show_offers) && (
        <div className="flex items-start justify-between gap-4">
          <label htmlFor={offersId}>
            <span className="block font-medium">{t("collections.offers.show")}</span>
            <span className="block text-muted-foreground">{t("collections.offers.showHint")}</span>
          </label>
          <Switch id={offersId} checked={settings.show_offers} disabled={busy} onCheckedChange={(checked) => change({ show_offers: checked })} />
        </div>
      )}
      {(canPublish || settings.requests_enabled) && (
        <div className="flex items-start justify-between gap-4">
          <label htmlFor={id}>
            <span className="block font-medium">{t("collections.requests.enable")}</span>
            <span className="block text-muted-foreground">{t(settings.can_lend ? "collections.requests.enableHint" : "collections.requests.needsLoans")}</span>
          </label>
          <Switch id={id} checked={settings.requests_enabled} disabled={busy || (!settings.can_lend && !settings.requests_enabled)} onCheckedChange={(checked) => change({ requests_enabled: checked })} />
        </div>
      )}
      {settings.requests_enabled && (
        <>
          <div className="flex items-start justify-between gap-4">
            <label htmlFor={`${id}-members`}>
              <span className="block font-medium">{t("visitorRequests.membersDecide")}</span>
              <span className="block text-muted-foreground">{t("visitorRequests.membersDecideHint")}</span>
            </label>
            <Switch id={`${id}-members`} checked={settings.members_decide} disabled={busy} onCheckedChange={(checked) => change({ members_decide: checked })} />
          </div>
          <label className="grid gap-1.5">
            <span className="font-medium">{t("collections.requests.periodInfo")}</span>
            <select className={selectClass} value={settings.period_info} disabled={busy} onChange={(event) => change({ period_info: event.target.value as PeriodInfo })}>
              {PERIOD_INFOS.filter((value) => canPublish || value === "none" || value === settings.period_info).map((value) => <option key={value} value={value}>{t(`collections.requests.period.${value}`)}</option>)}
            </select>
            <span className="text-muted-foreground">{t(`collections.requests.periodHint.${settings.period_info}`)}</span>
          </label>
          <label className="grid gap-1.5">
            <span className="font-medium">{t("visitorRequests.retention")}</span>
            <select
              className={selectClass}
              value={settings.request_retention_days} disabled={busy}
              onChange={(event) => change({ request_retention_days: Number(event.target.value) })}
            >
              {RETENTION_DAYS.map((count) => <option key={count} value={count}>{t("visitorRequests.days", { count })}</option>)}
            </select>
            <span className="text-muted-foreground">{t("collections.requests.retentionHint")}</span>
          </label>
        </>
      )}
    </div>
  )
}
