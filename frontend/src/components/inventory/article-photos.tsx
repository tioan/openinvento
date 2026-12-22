import { useEffect, useId, useState, type ChangeEvent, type MouseEvent } from "react"
import { flushSync } from "react-dom"
import { ArrowLeft, ArrowRight, ImagePlus, Images, Trash2 } from "lucide-react"
import { useTranslation } from "react-i18next"

import { PhotoViewer } from "@/components/inventory/photo-viewer"
import { Button } from "@/components/ui/button"
import { getMediaUrl } from "@/utils/api/base"
import { inventoryApi, type EntryPhoto } from "@/utils/api/inventory"
import { compressArticleImage } from "@/utils/article-image"
import { announceEntryPhotos } from "@/utils/entry-photos"

/** The further photos of an article: add, sort and remove them. Every change is saved at once. */
export function ArticlePhotos({ entry, name }: { entry: string; name: string }) {
  const { t } = useTranslation()
  const inputId = useId()
  const [photos, setPhotos] = useState<EntryPhoto[] | null>(null)
  const [progress, setProgress] = useState<{ number: number; count: number } | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)
  const [openIndex, setOpenIndex] = useState<number | null>(null)
  const busy = saving || progress !== null

  useEffect(() => {
    let active = true
    inventoryApi.listEntryPhotos(entry)
      .then((loaded) => { if (active) setPhotos(loaded) })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : String(reason)) })
    return () => { active = false }
  }, [entry, attempt])

  async function add(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? [])
    event.target.value = ""
    setError("")
    const failed: string[] = []
    let reason = ""
    for (const [index, file] of files.entries()) {
      setProgress({ number: index + 1, count: files.length })
      try {
        const added = await inventoryApi.uploadEntryPhoto(entry, await compressArticleImage(file))
        setPhotos((current) => [...(current ?? []), added])
      } catch (failure) {
        failed.push(file.name)
        reason = failure instanceof Error ? failure.message : t("articles.page.photos.addError")
      }
    }
    setProgress(null)
    if (failed.length > 0) setError(`${failed.join(", ")}: ${reason}`)
    announceEntryPhotos(entry)
  }

  async function change(next: EntryPhoto[], save: () => Promise<unknown>) {
    const previous = photos
    setPhotos(next)
    setSaving(true)
    setError("")
    try {
      await save()
      announceEntryPhotos(entry)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("articles.page.photos.changeError"))
      // Somebody else may have changed the photos meanwhile.
      setPhotos(await inventoryApi.listEntryPhotos(entry).catch(() => previous))
    } finally {
      setSaving(false)
    }
  }

  function move(event: MouseEvent<HTMLButtonElement>, index: number, step: number) {
    if (!photos || busy || !photos[index + step]) return
    const button = event.currentTarget
    const next = [...photos]
    next.splice(index + step, 0, ...next.splice(index, 1))
    flushSync(() => { void change(next, () => inventoryApi.changeEntryPhotos(entry, { order: next.map(({ uuid }) => uuid) })) })
    // The button moved together with its photo, which can take the focus away from it.
    button.focus()
  }

  function remove(photo: EntryPhoto) {
    if (!photos || busy || !window.confirm(t("articles.page.photos.confirmRemove"))) return
    void change(photos.filter(({ uuid }) => uuid !== photo.uuid), () => inventoryApi.removeEntryPhoto(entry, photo.uuid))
  }

  return (
    <section className="mt-8 grid gap-4 rounded-xl border bg-muted/15 p-4 sm:p-5" aria-labelledby={`${inputId}-heading`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={`${inputId}-heading`} className="flex items-center gap-2 text-sm font-semibold"><Images className="size-4" />{t("articles.page.photos.title")}</h2>
        <input id={inputId} type="file" accept="image/jpeg,image/png" multiple onChange={(event) => void add(event)} className="peer sr-only" disabled={busy || photos === null} />
        <label htmlFor={inputId} className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-lg bg-secondary px-3 text-sm font-medium text-secondary-foreground peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50 peer-disabled:opacity-50 hover:bg-secondary/80">
          <ImagePlus className="size-4" />{t("articles.page.photos.add")}
        </label>
      </div>
      <p className="text-sm text-muted-foreground">{t("articles.page.photos.hint")}</p>
      <p role="status" className="text-sm empty:hidden">{progress && t("articles.page.photos.adding", progress)}</p>
      {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm break-words text-destructive">{error}</p>}
      {error && photos === null && (
        <Button type="button" variant="outline" className="justify-self-start" onClick={() => { setError(""); setAttempt((count) => count + 1) }}>{t("articles.page.photos.retry")}</Button>
      )}
      {photos && photos.length > 0 && (
        <ol className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
          {photos.map((photo, index) => {
            const number = index + 1
            return (
              <li key={photo.uuid} className="overflow-hidden rounded-lg border bg-background">
                <button type="button" className="block aspect-square w-full focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset" onClick={() => setOpenIndex(index)} aria-label={t("articles.page.photos.open", { number })}>
                  <img src={getMediaUrl(photo.image_small) ?? undefined} alt="" loading="lazy" className="size-full object-cover" />
                </button>
                <div className="flex items-center justify-between p-1">
                  <Button type="button" variant="ghost" size="icon-sm" aria-disabled={busy || index === 0} className="aria-disabled:opacity-40" onClick={(event) => move(event, index, -1)} aria-label={t("articles.page.photos.moveForward", { number })}><ArrowLeft /></Button>
                  <Button type="button" variant="ghost" size="icon-sm" aria-disabled={busy || number === photos.length} className="aria-disabled:opacity-40" onClick={(event) => move(event, index, 1)} aria-label={t("articles.page.photos.moveBack", { number })}><ArrowRight /></Button>
                  <Button type="button" variant="ghost" size="icon-sm" aria-disabled={busy} className="hover:text-destructive" onClick={() => remove(photo)} aria-label={t("articles.page.photos.remove", { number })}><Trash2 /></Button>
                </div>
              </li>
            )
          })}
        </ol>
      )}
      <PhotoViewer
        photos={(photos ?? []).map((photo, index) => ({ src: getMediaUrl(photo.image) ?? "", alt: t("articles.page.photos.alt", { name, number: index + 1 }) }))}
        index={openIndex}
        onIndexChange={setOpenIndex}
      />
    </section>
  )
}
