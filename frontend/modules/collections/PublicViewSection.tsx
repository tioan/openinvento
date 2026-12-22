import { useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, CopyIcon, ExternalLinkIcon, RefreshCwIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"

import { collectionsApi, publicCollectionUrl, type CollectionDetail } from "./api"
import RequestSettingsFields from "./RequestSettingsFields"

type PublicViewSectionProps = {
  collection: CollectionDetail
  busy: boolean
  run: (action: () => Promise<CollectionDetail | void>, fallbackKey: string) => Promise<boolean>
}

/** The public view of a collection: the owner switches it, the other members see the link while it works. */
export default function PublicViewSection({ collection, busy, run }: PublicViewSectionProps) {
  const { t } = useTranslation()
  const [confirming, setConfirming] = useState(false)
  const [copiedLink, setCopiedLink] = useState<string | null>(null)
  const isOwner = collection.permissions.is_owner
  const link = collection.is_public && collection.public_token ? publicCollectionUrl(collection.public_token) : null
  const copied = link !== null && copiedLink === link

  // Then visitors can find out until when an entry is taken.
  const showsTakenDays = collection.request_settings.requests_enabled && collection.request_settings.period_info !== "none"

  if (!isOwner && !link) return null

  function toggle(checked: boolean) {
    if (checked) setConfirming(true)
    else void run(() => collectionsApi.unpublish(collection.uuid), "collections.errors.public")
  }

  async function publish() {
    setConfirming(false)
    await run(() => collectionsApi.publish(collection.uuid), "collections.errors.public")
  }

  async function replaceLink() {
    if (!window.confirm(t("collections.public.newLinkConfirm"))) return
    await run(() => collectionsApi.newPublicLink(collection.uuid), "collections.errors.public")
  }

  async function copy(text: string) {
    try {
      // Not available without https; the link can still be selected by hand.
      await navigator.clipboard.writeText(text)
      setCopiedLink(text)
    } catch {
      setCopiedLink(null)
    }
  }

  const switchId = `collection-public-${collection.uuid}`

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
      {link && (
        <div className="grid gap-2">
          <div className="flex gap-2">
            <Input readOnly value={link} aria-label={t("collections.public.link")} onFocus={(event) => event.target.select()} />
            <Button type="button" variant="outline" size="icon" title={t("collections.public.copy")} aria-label={t("collections.public.copy")} onClick={() => void copy(link)}>
              {copied ? <CheckIcon /> : <CopyIcon />}
            </Button>
          </div>
          <p role="status" className="sr-only">{copied ? t("collections.public.copied") : ""}</p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <a href={link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-primary underline-offset-4 hover:underline">
              <ExternalLinkIcon className="size-4" />{t("collections.public.open")}
            </a>
            {isOwner && (
              <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => void replaceLink()}><RefreshCwIcon />{t("collections.public.newLink")}</Button>
            )}
          </div>
        </div>
      )}
      {isOwner && collection.is_public && <RequestSettingsFields collection={collection} busy={busy} run={run} />}
      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("collections.public.confirmTitle")}</DialogTitle>
            <DialogDescription>{t("collections.public.confirmText")}</DialogDescription>
          </DialogHeader>
          <p className="text-muted-foreground">{t(`collections.public.${showsTakenDays ? "loanHintDays" : "loanHint"}`)}</p>
          {collection.kits.some((kit) => !kit.hidden) && <p className="text-muted-foreground">{t("collections.kits.publicHint")}</p>}
          {collection.edit_mode === "shared" && (
            <p className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3">{t("collections.public.sharedWarning")}</p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setConfirming(false)}>{t("collections.cancel")}</Button>
            <Button type="button" onClick={() => void publish()}>{t("collections.public.confirm")}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
