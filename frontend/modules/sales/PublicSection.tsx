import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { Avatar } from "@/components/avatar"
import FilterSettings from "@/components/filtered-list/FilterSettings"
import PublicLink from "@/components/public-link/PublicLink"
import TakeOverButton from "@/components/public-link/TakeOverButton"
import { askConfirm } from "@/components/confirm/confirm"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Switch } from "@/components/ui/switch"
import { MarkdownEditor } from "@/components/ui/markdown-editor"
import SwitchField from "@/components/visitor-requests/SwitchField"
import { useCan } from "@/hooks/use-can"
import { inventoryApi, type InventoryUser } from "@/utils/api/inventory"

import { publicSalesUrl, salesApi, type ListedKit, type ListedOffer, type SalesSettings, type ViewTotals } from "./api"
import CollectionLink from "./CollectionLink"
import { hasPublicSection } from "./sections"
import { selectClass } from "./styles"
import ViewCount from "./ViewCount"

// The choices of the backend, see RequestRetention.
const RETENTION_DAYS = [7, 30, 90]

type Props = {
  inventory: string
  loaded: { settings: SalesSettings; offers: ListedOffer[]; kits: ListedKit[]; views: ViewTotals }
  busy: boolean
  // Do something and load everything again.
  run: (action: () => Promise<unknown>) => void
}

/** The public page of an inventory's offers: its owner manages it, the other members see the link while it works. */
export default function PublicSection({ inventory, loaded, busy, run }: Props) {
  const { t } = useTranslation()
  const { settings } = loaded
  const { is_owner: isOwner, can_manage: canManage, can_take_over: canTakeOver } = settings.permissions
  // Without this, visitors can only be shown less.
  const canPublish = useCan("publish", inventory)
  const [confirming, setConfirming] = useState(false)
  const [description, setDescription] = useState(settings.description)
  const [members, setMembers] = useState<InventoryUser[] | null>(null)
  const [newOwner, setNewOwner] = useState("")
  const ownerUuid = settings.owner?.uuid

  useEffect(() => {
    if (!isOwner) return
    let active = true
    // Without them the page can't be passed on, everything else still works.
    inventoryApi.getMembership(inventory).then((membership) => {
      if (active) setMembers(membership.members.filter((member) => member.uuid !== ownerUuid))
    }).catch(() => undefined)
    return () => { active = false }
  }, [inventory, isOwner, ownerUuid])

  if (!hasPublicSection(settings, canPublish)) return null

  const kits = loaded.kits.filter((kit) => kit.offer && kit.offer.pieces_for_sale > 0)
  const visible = [
    ...kits.map((kit) => kit.name),
    ...loaded.offers.filter((offer) => offer.pieces_for_sale > 0 && (!offer.only_in_kits || offer.kits.some(({ id }) => kits.some((kit) => kit.id === id)))).map((offer) => offer.entry_name),
  ]

  const hasViews = [loaded.views.page, ...Object.values(loaded.views.offers), ...Object.values(loaded.views.kits)].some(({ year }) => year.views > 0)

  const change = (changes: Parameters<typeof salesApi.changeSettings>[1]) => run(() => salesApi.changeSettings(inventory, changes))

  async function deleteViews() {
    if (!await askConfirm({
      title: t("sales.views.deleteQuestion.title"),
      text: t("sales.views.deleteQuestion.text"),
      action: t("sales.views.delete"),
      destructive: true,
    })) return
    run(() => salesApi.deleteViews(inventory))
  }

  async function transfer() {
    const member = members?.find((candidate) => candidate.uuid === newOwner)
    if (!member) return
    const hints = [settings.is_public && t("sales.public.transferPublic"), settings.requests_enabled && t("sales.requests.transferHint")]
    if (!await askConfirm({
      title: t("sales.public.transferQuestion.title"),
      text: [t("sales.public.transferQuestion.text", { name: member.name || member.username }), ...hints.filter((hint) => hint !== false)],
      action: t("sales.public.transferButton"),
      destructive: true,
    })) return
    setNewOwner("")
    run(() => salesApi.transfer(inventory, member.uuid))
  }

  return (
    <section className="grid gap-4 rounded-xl border bg-muted/15 p-4 sm:p-5" aria-labelledby="sales-public">
      <h2 id="sales-public" className="text-base font-semibold">{t("sales.public.title")}</h2>
      {canManage && (canPublish || settings.is_public) ? (
        <div className="flex items-start justify-between gap-4">
          <label htmlFor="sales-public-enable">
            <span className="block font-medium">{t("sales.public.enable")}</span>
            <span className="block text-muted-foreground">{t("sales.public.enableHint")}{!isOwner && ` ${t("sales.public.firstHint")}`}</span>
          </label>
          <Switch id="sales-public-enable" checked={settings.is_public} disabled={busy} onCheckedChange={(checked) => { if (checked) setConfirming(true); else run(() => salesApi.unpublish(inventory)) }} />
        </div>
      ) : settings.is_public && <p className="text-muted-foreground">{t("sales.public.memberHint")}</p>}
      {settings.is_public && settings.public_token && (
        <PublicLink link={publicSalesUrl(settings.public_token)} busy={busy} onReplace={isOwner && canPublish ? () => run(() => salesApi.newLink(inventory)) : undefined} />
      )}
      {settings.is_public && settings.public_token && settings.collections.length > 0 && (
        <CollectionLink token={settings.public_token} collections={settings.collections} />
      )}
      {isOwner && (
        <>
          {canPublish && (
            <form className="grid gap-2" onSubmit={(event) => { event.preventDefault(); run(() => salesApi.changeSettings(inventory, { description: description.trim() })) }}>
              <div className="grid gap-1.5 font-medium">
                <p>{t("sales.public.description")}</p>
                {/* The group turns the editor and its button off while something is saved. */}
                <fieldset disabled={busy} className="min-w-0 font-normal">
                  <MarkdownEditor label={t("sales.public.description")} maxLength={1000} value={description} onChange={setDescription} placeholder={t("sales.public.descriptionPlaceholder")} />
                </fieldset>
              </div>
              <Button type="submit" variant="outline" className="justify-self-start" disabled={busy || description.trim() === settings.description}>{t("sales.public.saveDescription")}</Button>
            </form>
          )}
          {canPublish && settings.filter_choices && (
            <FilterSettings
              settings={settings} choices={settings.filter_choices} hint={t("sales.filters.hint")}
              manufacturerHint={t("sales.filters.manufacturerHint", { count: settings.filter_choices.manufacturers })} busy={busy} onSave={change}
            />
          )}
          <div className="flex items-start justify-between gap-4">
            <label htmlFor="sales-members-offer">
              <span className="block font-medium">{t("sales.public.membersOffer")}</span>
              <span className="block text-muted-foreground">{t("sales.public.membersOfferHint")}</span>
            </label>
            <Switch id="sales-members-offer" checked={settings.members_offer} disabled={busy} onCheckedChange={(checked) => run(() => salesApi.changeSettings(inventory, { members_offer: checked }))} />
          </div>
          {(canPublish || settings.requests_enabled) && (
            <SwitchField
              label={t("sales.requests.enable")} checked={settings.requests_enabled}
              disabled={busy || (!settings.requests_enabled && !(settings.is_public && settings.currency))}
              onChange={(checked) => change({ requests_enabled: checked })}
            >
              {t(settings.requests_enabled || (settings.is_public && settings.currency) ? "sales.requests.enableHint" : "sales.requests.needsPublic")}
            </SwitchField>
          )}
          {settings.requests_enabled && (
            <>
              <SwitchField label={t("visitorRequests.membersDecide")} checked={settings.members_decide} disabled={busy} onChange={(checked) => change({ members_decide: checked })}>
                {t("visitorRequests.membersDecideHint")}
              </SwitchField>
              <label className="grid gap-1.5">
                <span className="font-medium">{t("visitorRequests.retention")}</span>
                <select className={`${selectClass} max-w-sm`} value={settings.request_retention_days} disabled={busy} onChange={(event) => change({ request_retention_days: Number(event.target.value) })}>
                  {RETENTION_DAYS.map((count) => <option key={count} value={count}>{t("visitorRequests.days", { count })}</option>)}
                </select>
                <span className="text-muted-foreground">{t("sales.requests.retentionHint")}</span>
              </label>
            </>
          )}
          <SwitchField label={t("sales.views.enable")} checked={settings.count_views} disabled={busy} onChange={(checked) => change({ count_views: checked })}>
            {t("sales.views.enableHint")}
          </SwitchField>
          <div className="grid gap-1.5">
            <label htmlFor="sales-new-owner" className="font-medium">{t("sales.public.transfer")}</label>
            <div className="flex flex-wrap gap-2">
              <select id="sales-new-owner" className={`${selectClass} max-w-sm flex-1 basis-48`} value={newOwner} disabled={busy || !members?.length} onChange={(event) => setNewOwner(event.target.value)}>
                <option value="">{t(members?.length === 0 ? "sales.public.noOtherMembers" : "sales.public.pickMember")}</option>
                {members?.map((member) => <option key={member.uuid} value={member.uuid}>{member.name || member.username}</option>)}
              </select>
              <Button type="button" variant="outline" disabled={busy || !newOwner} onClick={() => void transfer()}>{t("sales.public.transferButton")}</Button>
            </div>
          </div>
        </>
      )}
      {(settings.count_views || hasViews) && (
        <div className="grid justify-items-start gap-1">
          <h3 className="font-medium">{t("sales.views.title")}</h3>
          <ViewCount numbers={loaded.views.page} />
          <ViewCount numbers={loaded.views.page} period="year" />
          <p className="text-muted-foreground">{t("sales.views.hint")}</p>
          {isOwner && canPublish && hasViews && (
            <Button type="button" variant="destructive" className="mt-1" disabled={busy} onClick={() => void deleteViews()}>{t("sales.views.delete")}</Button>
          )}
        </div>
      )}
      {!isOwner && settings.owner && <p><Avatar name={settings.owner.name} image={settings.owner.image} className="size-6 align-middle" /> {t("sales.public.ownedBy", { name: settings.owner.name })}</p>}
      {canTakeOver && (
        <>
          <p>{t("sales.public.noOwner")}</p>
          <TakeOverButton
            hasPublicLink={settings.has_public_link} busy={busy}
            onTakeOver={async (keepLink) => { run(() => salesApi.takeOver(inventory, keepLink)); return true }}
          />
        </>
      )}
      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("sales.public.confirmTitle")}</DialogTitle>
            <DialogDescription>{t(visible.length > 0 ? "sales.public.confirmText" : "sales.public.confirmNothing")}</DialogDescription>
          </DialogHeader>
          {visible.length > 0 && (
            <ul className="max-h-48 list-disc overflow-y-auto pl-5">
              {visible.map((name, index) => <li key={index} className="break-words">{name}</li>)}
            </ul>
          )}
          {kits.length > 0 && <p className="text-muted-foreground">{t("sales.public.confirmKits")}</p>}
          <p className="text-muted-foreground">{t("sales.public.confirmStock")}</p>
          {!isOwner && <p className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3">{t("sales.public.confirmOwner")}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setConfirming(false)}>{t("sales.cancel")}</Button>
            <Button type="button" onClick={() => { setConfirming(false); run(() => salesApi.publish(inventory)) }}>{t("sales.public.confirm")}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
