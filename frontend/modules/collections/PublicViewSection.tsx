import { useState } from "react"
import { useTranslation } from "react-i18next"

import Choice from "@/components/choice"
import FilterSettings from "@/components/filtered-list/FilterSettings"
import PublicLink from "@/components/public-link/PublicLink"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Switch } from "@/components/ui/switch"
import { useCan } from "@/hooks/use-can"

import { collectionsApi, publicCollectionUrl, type Collection, type CollectionDetail, type ViewMode } from "./api"
import RequestSettingsFields from "./RequestSettingsFields"

const VIEW_MODES: readonly ViewMode[] = ["cards", "table"]

type PublicViewSectionProps = {
  collection: CollectionDetail
  // All collections of the inventory.
  collections: Collection[]
  busy: boolean
  run: (action: () => Promise<CollectionDetail | void>, fallbackKey: string) => Promise<boolean>
}

/** The public view of a collection: the owner switches it, the other members see the link while it works. */
export default function PublicViewSection({ collection, collections, busy, run }: PublicViewSectionProps) {
  const { t } = useTranslation()
  const [confirming, setConfirming] = useState(false)
  const isOwner = collection.permissions.is_owner
  // Without this, the owner can only switch things off.
  const canPublish = useCan("publish", collection.inventory)
  // The start view shows nothing more, so editing is enough.
  const canEdit = useCan("edit", collection.inventory)
  const link = collection.is_public && collection.public_token ? publicCollectionUrl(collection.public_token) : null
  const above = collections.find((candidate) => candidate.uuid === collection.parent)

  // Then visitors can find out until when an entry is taken.
  const showsTakenDays = collection.request_settings.requests_enabled && collection.request_settings.period_info !== "none"

  if (!(isOwner && canPublish) && !link) return null

  function toggle(checked: boolean) {
    if (checked) setConfirming(true)
    else void run(() => collectionsApi.unpublish(collection.uuid), "collections.errors.public")
  }

  async function publish() {
    setConfirming(false)
    await run(() => collectionsApi.publish(collection.uuid), "collections.errors.public")
  }

  async function replaceLink() {
    await run(() => collectionsApi.newPublicLink(collection.uuid), "collections.errors.public")
  }

  const switchId = `collection-public-${collection.uuid}`
  const identicalId = `collection-identical-${collection.uuid}`

  return (
    <section className="grid gap-4 rounded-xl border bg-muted/15 p-5 text-sm">
      <h2 className="font-semibold">{t("collections.public.title")}</h2>
      {isOwner ? (
        <div className="flex items-start justify-between gap-4">
          <label htmlFor={switchId}>
            <span className="block font-medium">{t("collections.public.enable")}</span>
            <span className="block text-muted-foreground">{t("collections.public.enableHint")}</span>
          </label>
          <Switch id={switchId} checked={collection.is_public} disabled={busy} onCheckedChange={toggle} />
        </div>
      ) : (
        <p className="text-muted-foreground">{t("collections.public.memberHint")}</p>
      )}
      <p className="text-muted-foreground">{t(`collections.public.${showsTakenDays ? "loanHintDays" : "loanHint"}`)}</p>
      {collection.request_settings.can_show_offers && <p className="text-muted-foreground">{t("collections.offers.nameHint")}</p>}
      {link && <PublicLink link={link} busy={busy} onReplace={isOwner && canPublish ? () => void replaceLink() : undefined} />}
      {isOwner && canEdit && collection.is_public && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <span className="block font-medium">{t("collections.public.startView")}</span>
            <span className="block text-muted-foreground">{t("collections.public.startViewHint")}</span>
          </div>
          <Choice
            size="sm" label={t("collections.public.startView")} options={VIEW_MODES} value={collection.start_view} textOf={(view) => t(`collections.public.${view}`)} disabledOf={() => busy}
            onChange={(view) => { if (view !== collection.start_view) void run(() => collectionsApi.updateStartView(collection.uuid, view), "collections.errors.public") }}
          />
        </div>
      )}
      {isOwner && canEdit && collection.is_public && (
        <div className="flex items-start justify-between gap-4">
          <label htmlFor={identicalId}>
            <span id={`${identicalId}-title`} className="block font-medium">{t("collections.public.identical")}</span>
            <span id={`${identicalId}-hint`} className="block text-muted-foreground">{t("collections.public.identicalHint")}</span>
          </label>
          <Switch
            // The hint names the manufacturer, which is not the name of this switch.
            aria-labelledby={`${identicalId}-title`} aria-describedby={`${identicalId}-hint`}
            // It shows more, so switching it on is publishing.
            id={identicalId} checked={collection.group_identical} disabled={busy || (!collection.group_identical && !canPublish)}
            onCheckedChange={(checked) => void run(() => collectionsApi.setGroupIdentical(collection.uuid, checked), "collections.errors.public")}
          />
        </div>
      )}
      {isOwner && collection.is_public && <RequestSettingsFields collection={collection} canPublish={canPublish} busy={busy} run={run} />}
      {canPublish && collection.is_public && collection.filter_settings && (
        <div className="border-t pt-4">
          <FilterSettings
            settings={collection.filter_settings} choices={collection.filter_settings.choices} hint={t("collections.filters.hint")}
            manufacturerHint={t("collections.filters.manufacturerHint", { count: collection.filter_settings.choices.manufacturers })}
            busy={busy} onSave={(changes) => void run(() => collectionsApi.updateFilters(collection.uuid, changes), "collections.errors.filters")}
          />
        </div>
      )}
      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("collections.public.confirmTitle")}</DialogTitle>
            <DialogDescription>{t("collections.public.confirmText")}</DialogDescription>
          </DialogHeader>
          <p className="text-muted-foreground">{t(`collections.public.${showsTakenDays ? "loanHintDays" : "loanHint"}`)}</p>
          {collection.request_settings.can_show_offers && <p className="text-muted-foreground">{t("collections.offers.nameHint")}</p>}
          {collection.kits.some((kit) => !kit.hidden) && <p className="text-muted-foreground">{t("collections.kits.publicHint")}</p>}
          {collection.group_identical && <p className="text-muted-foreground">{t("collections.public.identicalHint")}</p>}
          {collection.edit_mode === "shared" && (
            <p className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3">
              {t("collections.public.sharedWarning")}{collection.rule_tags.length > 0 && ` ${t("collections.public.ruleShared")}`}
            </p>
          )}
          {above?.is_public && <p>{t("collections.public.aboveHint", { name: above.name })}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setConfirming(false)}>{t("collections.cancel")}</Button>
            <Button type="button" onClick={() => void publish()}>{t("collections.public.confirm")}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
