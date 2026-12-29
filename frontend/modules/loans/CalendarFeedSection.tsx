import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { CalendarSyncIcon } from "lucide-react"

import CopyLink from "@/components/public-link/CopyLink"
import { Button } from "@/components/ui/button"

import { loansApi } from "./api"

/** The user's secret iCal link for one inventory: create, replace and revoke it. */
export default function CalendarFeedSection({ inventory }: { inventory: string }) {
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
    <section className="flex flex-col gap-4 rounded-xl border bg-card p-5">
      <div className="flex items-start gap-3">
        <CalendarSyncIcon className="mt-0.5 size-5 shrink-0 text-primary" />
        <div>
          <h2 className="font-semibold">{t("loans.feed.title")}</h2>
          <p className="text-sm text-muted-foreground">{t("loans.feed.description")}</p>
        </div>
      </div>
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
    </section>
  )
}
