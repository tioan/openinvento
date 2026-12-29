import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import CopyLink from "@/components/public-link/CopyLink"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import { loansApi } from "./api"

/** The user's secret iCal link for one inventory: create, replace and revoke it. */
export default function CalendarFeedDialog({ inventory, onClose }: { inventory: string; onClose: () => void }) {
  const { t, i18n } = useTranslation()
  // Undefined until the server answered, null without a link.
  const [createdAt, setCreatedAt] = useState<string | null | undefined>(undefined)
  const [link, setLink] = useState("")
  const [saving, setSaving] = useState(false)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    loansApi.getFeed(inventory)
      .then((feed) => { if (active) setCreatedAt(feed.created_at) })
      .catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [inventory])

  async function run(action: () => Promise<void>) {
    setSaving(true)
    setFailed(false)
    try {
      await action()
    } catch {
      setFailed(true)
    } finally {
      setSaving(false)
    }
  }

  const create = () => run(async () => {
    setLink(await loansApi.createFeed(inventory))
    setCreatedAt(new Date().toISOString())
  })
  const revoke = () => run(async () => {
    await loansApi.revokeFeed(inventory)
    setLink("")
    setCreatedAt(null)
  })

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose() }}>
      <DialogContent showCloseButton={false} className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("loans.feed.title")}</DialogTitle>
          <DialogDescription>{t("loans.feed.description")}</DialogDescription>
        </DialogHeader>
        {failed && <p className="text-sm text-destructive" role="alert">{t("loans.errors.feed")}</p>}
        {link && (
          <div className="grid gap-1.5 text-sm">
            <CopyLink link={link} label={t("loans.feed.link")} />
            <p className="text-muted-foreground">{t("loans.feed.once")}</p>
          </div>
        )}
        {createdAt && !link && (
          <p className="text-sm text-muted-foreground">{t("loans.feed.active", { date: new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" }).format(new Date(createdAt)) })}</p>
        )}
        {createdAt !== undefined && (
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant={createdAt ? "outline" : "default"} disabled={saving} onClick={() => void create()}>
              {t(createdAt ? "loans.feed.replace" : "loans.feed.create")}
            </Button>
            {createdAt && <Button type="button" variant="destructive" disabled={saving} onClick={() => void revoke()}>{t("loans.feed.revoke")}</Button>}
          </div>
        )}
        <DialogFooter showCloseButton />
      </DialogContent>
    </Dialog>
  )
}
