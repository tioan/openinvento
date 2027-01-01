import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { PublicPhotoPicker } from "@/components/inventory/shared/public-photo-picker"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { MarkdownEditor } from "@/components/ui/markdown-editor"
import { useCan } from "@/hooks/use-can"
import type { SlotProps } from "@/slots/slot-manager"
import { ApiError } from "@/utils/api/base"

import { publicPageApi, type PublicPageSettings } from "./api"

const DEFAULT_SETTINGS: PublicPageSettings = { show_name: true, show_photo: false, allow_contact: true, note: "" }

/** Owner settings for the public contact page of one entry, shown in the entry-details slot. */
export default function PublicPageCard({ entryUuid, entryType }: SlotProps["entry-details"]) {
  // Entry pages stay mounted when navigating to another entry; a new card keeps one entry's state off the next.
  return <EntryPublicPageCard key={entryUuid} entryUuid={entryUuid} isArticle={entryType === "article"} />
}

function EntryPublicPageCard({ entryUuid, isArticle }: { entryUuid: string; isArticle: boolean }) {
  const { t } = useTranslation()
  const canEdit = useCan("edit")
  // Without this, the page and what it shows can only be switched off.
  const canPublish = useCan("publish")
  const [loaded, setLoaded] = useState(false)
  // null: no public page for this entry.
  const [settings, setSettings] = useState<PublicPageSettings | null>(null)
  const [note, setNote] = useState("")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        const current = await publicPageApi.get(entryUuid).catch((err: unknown) => {
          if (err instanceof ApiError && err.status === 404) return null
          throw err
        })
        if (!active) return
        setSettings(current)
        setNote(current?.note ?? "")
        setLoaded(true)
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : String(err))
      }
    })()
    return () => {
      active = false
    }
  }, [entryUuid])

  async function save(next: PublicPageSettings | null) {
    setSaving(true)
    setError("")
    try {
      if (next) {
        // Leaves the note draft alone, so toggling a checkbox keeps unsaved text.
        setSettings(await publicPageApi.save(entryUuid, next))
      } else {
        await publicPageApi.remove(entryUuid)
        setSettings(null)
        setNote("")
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setSaving(false)
    }
  }

  // Without the current settings the controls stay hidden; the switch would look off and overwrite them.
  if (!loaded) return error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null

  if (!canEdit || (!settings && !canPublish)) return null

  return (
    <section className="grid gap-4 rounded-xl border bg-muted/15 p-4 sm:p-5" aria-labelledby={`publicpage-${entryUuid}`}>
      <h2 id={`publicpage-${entryUuid}`} className="text-sm font-semibold">{t("publicpage.card.title")}</h2>
      <div className="flex items-start justify-between gap-4 text-sm">
        <label htmlFor={`publicpage-enable-${entryUuid}`}>
          <span className="block font-medium">{t("publicpage.card.enable")}</span>
          <span className="block text-muted-foreground">{t("publicpage.card.enableHint")}</span>
        </label>
        <Switch id={`publicpage-enable-${entryUuid}`} checked={settings !== null} disabled={saving} onCheckedChange={(checked: boolean) => void save(checked ? DEFAULT_SETTINGS : null)} />
      </div>
      {settings && (
        <>
          {(canPublish || settings.show_name) && (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={settings.show_name} disabled={saving} onChange={(event) => void save({ ...settings, show_name: event.target.checked })} />
              {t("publicpage.card.showName")}
            </label>
          )}
          {(canPublish || settings.show_photo) && (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={settings.show_photo} disabled={saving} onChange={(event) => void save({ ...settings, show_photo: event.target.checked })} />
              {t("publicpage.card.showPhoto")}
            </label>
          )}
          {isArticle && settings.show_photo && <PublicPhotoPicker entryUuid={entryUuid} />}
          {(canPublish || settings.allow_contact) && (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={settings.allow_contact} disabled={saving} onChange={(event) => void save({ ...settings, allow_contact: event.target.checked })} />
              {t("publicpage.card.allowContact")}
            </label>
          )}
          {canPublish && (
            <>
              <div className="grid gap-1.5 text-sm font-medium">
                <p>{t("publicpage.card.note")}</p>
                <MarkdownEditor
                  label={t("publicpage.card.note")}
                  maxLength={500}
                  value={note}
                  onChange={setNote}
                  placeholder={t("publicpage.card.notePlaceholder")}
                />
              </div>
              <Button type="button" variant="outline" className="justify-self-start" disabled={saving || note === settings.note} onClick={() => void save({ ...settings, note })}>
                {t("publicpage.card.saveNote")}
              </Button>
            </>
          )}
        </>
      )}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </section>
  )
}
