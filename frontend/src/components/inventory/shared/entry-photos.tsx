import { useEffect, useId, useState, type MouseEvent } from "react"
import { flushSync } from "react-dom"
import { ArrowLeft, ArrowRight, ImagePlus, Images, Star, Trash2 } from "lucide-react"
import { useTranslation } from "react-i18next"

import { askConfirm } from "@/components/confirm/confirm"
import { PhotoViewer } from "@/components/inventory/shared/photo-viewer"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { useDroppedFiles, usePastedFiles } from "@/hooks/use-incoming-files"
import { getMediaUrl, getSmallPhotoUrl } from "@/utils/api/base"
import { inventoryApi, type EntryPhoto } from "@/utils/api/inventory"
import { compressArticleImage } from "@/utils/article-image"
import { announceEntryPhotos } from "@/utils/entry-photos"

type EntryPhotosProps = {
  entry: string
  name: string
  /**
   * The main photo, for pages that show and change it only here. The first photo that is added becomes the main one.
   * Leave it out if the page has a field of its own for it.
   */
  main?: string | null
  onMainChange: (image: string | null) => void
}

/** The photos of an entry: add, sort and remove them, and choose the main one. Every change is saved at once. */
export function EntryPhotos({ entry, name, main, onMainChange }: EntryPhotosProps) {
  const { t } = useTranslation()
  const canEdit = useCan("edit")
  const inputId = useId()
  const [photos, setPhotos] = useState<EntryPhoto[] | null>(null)
  const [progress, setProgress] = useState<{ number: number; count: number } | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)
  const [openIndex, setOpenIndex] = useState<number | null>(null)
  const busy = saving || progress !== null
  const withMain = main !== undefined
  // The main photo comes first in the viewer if this section shows it.
  const offset = main ? 1 : 0

  useEffect(() => {
    let active = true
    inventoryApi.listEntryPhotos(entry)
      .then((loaded) => { if (active) setPhotos(loaded) })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : String(reason)) })
    return () => { active = false }
  }, [entry, attempt])

  async function add(files: File[]) {
    if (!canEdit || busy || photos === null || files.length === 0) return
    let needsMain = main === null
    setError("")
    const failed: string[] = []
    let reason = ""
    for (const [index, file] of files.entries()) {
      setProgress({ number: index + 1, count: files.length })
      try {
        const added = await inventoryApi.uploadEntryPhoto(entry, await compressArticleImage(file))
        setPhotos((current) => [...(current ?? []), added])
        if (needsMain) {
          const changed = await inventoryApi.makeMainPhoto(entry, added.uuid)
          needsMain = false
          setPhotos(changed.photos)
          onMainChange(changed.image)
        }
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

  /** Asks before a photo is deleted. The text says which one. */
  const confirmRemove = (text: string) => askConfirm({
    title: t("articles.page.photos.removeQuestion.title"),
    text,
    action: t("actions.remove"),
    destructive: true,
  })

  async function remove(photo: EntryPhoto, number: number) {
    if (!photos || busy || !await confirmRemove(t("articles.page.photos.removeQuestion.text", { number }))) return
    void change(photos.filter(({ uuid }) => uuid !== photo.uuid), () => inventoryApi.removeEntryPhoto(entry, photo.uuid))
  }

  async function makeMain(photo: EntryPhoto, number: number) {
    if (busy) return
    if (!photo.is_public && !await askConfirm({
      title: t("articles.page.photos.mainQuestion.title"),
      text: t("articles.page.photos.mainQuestion.text", { number }),
      action: t("articles.page.photos.mainQuestion.action"),
    })) return
    setSaving(true)
    setError("")
    try {
      const changed = await inventoryApi.makeMainPhoto(entry, photo.uuid)
      setPhotos(changed.photos)
      onMainChange(changed.image)
      announceEntryPhotos(entry)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("articles.page.photos.changeError"))
    } finally {
      setSaving(false)
    }
  }

  async function removeMain() {
    if (busy || !await confirmRemove(t("articles.page.photos.removeQuestion.textMain"))) return
    setSaving(true)
    setError("")
    try {
      await inventoryApi.removeMainPhoto(entry)
      onMainChange(null)
      announceEntryPhotos(entry)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("articles.page.photos.changeError"))
    } finally {
      setSaving(false)
    }
  }

  const { dragging, props: dropProps } = useDroppedFiles((files) => void add(files), !canEdit || busy || photos === null)
  usePastedFiles((files, target) => {
    // Pictures that are pasted into the attachments belong there, for example the photo of a receipt.
    if (!target?.closest("[data-entry-attachments]")) void add(files.filter((file) => file.type.startsWith("image/")))
  })

  // Without anything to see or to add, there is no use in a card.
  if (!canEdit && !error && (photos?.length ?? 0) + offset === 0) return null

  return (
    <section {...dropProps} data-dragging={dragging || undefined} className="grid gap-4 rounded-xl border bg-muted/15 p-4 data-dragging:border-primary data-dragging:bg-primary/5 sm:p-5" aria-labelledby={`${inputId}-heading`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={`${inputId}-heading`} className="flex items-center gap-2 text-sm font-semibold"><Images className="size-4" />{t(withMain ? "articles.page.photos.titleAll" : "articles.page.photos.title")}</h2>
        {canEdit && <><input id={inputId} type="file" accept="image/jpeg,image/png" multiple onChange={(event) => { const files = Array.from(event.target.files ?? []); event.target.value = ""; void add(files) }} className="peer sr-only" disabled={busy || photos === null} />
        <label htmlFor={inputId} className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-lg bg-secondary px-3 text-sm font-medium text-secondary-foreground peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50 peer-disabled:opacity-50 hover:bg-secondary/80">
          <ImagePlus className="size-4" />{t("articles.page.photos.add")}
        </label></>}
      </div>
      {canEdit && <p className="text-sm text-muted-foreground">{t(withMain ? "articles.page.photos.hintAll" : "articles.page.photos.hint")}<span className="hidden pointer-fine:inline"> {t("articles.page.photos.dropHint")}</span></p>}
      <p role="status" className="text-sm empty:hidden">{progress && t("articles.page.photos.adding", progress)}</p>
      {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm break-words text-destructive">{error}</p>}
      {error && photos === null && (
        <Button type="button" variant="outline" className="justify-self-start" onClick={() => { setError(""); setAttempt((count) => count + 1) }}>{t("articles.page.photos.retry")}</Button>
      )}
      {photos && photos.length + offset > 0 && (
        <ol className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
          {main && (
            <li className="overflow-hidden rounded-lg border-2 border-primary bg-background">
              <button type="button" className="block aspect-square w-full focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset" onClick={() => setOpenIndex(0)} aria-label={t("articles.page.photos.openMain")}>
                <img src={getSmallPhotoUrl(main) ?? undefined} alt="" loading="lazy" className="size-full object-cover" />
              </button>
              <div className="flex items-center justify-between gap-1 p-1 pl-2">
                <span className="truncate text-xs font-medium">{t("articles.page.photos.main")}</span>
                {canEdit && <Button type="button" variant="ghost" size="icon-sm" aria-disabled={busy} className="hover:text-destructive" onClick={() => void removeMain()} aria-label={t("articles.page.photos.removeMain")}><Trash2 /></Button>}
              </div>
            </li>
          )}
          {photos.map((photo, index) => {
            const number = index + 1 + offset
            return (
              <li key={photo.uuid} className="overflow-hidden rounded-lg border bg-background">
                <button type="button" className="block aspect-square w-full focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset" onClick={() => setOpenIndex(index + offset)} aria-label={t("articles.page.photos.open", { number })}>
                  <img src={getMediaUrl(photo.image_small) ?? undefined} alt="" loading="lazy" className="size-full object-cover" />
                </button>
                {canEdit && <div className="flex items-center justify-between p-1">
                  <Button type="button" variant="ghost" size="icon-sm" aria-disabled={busy || index === 0} className="aria-disabled:opacity-40" onClick={(event) => move(event, index, -1)} aria-label={t("articles.page.photos.moveForward", { number })}><ArrowLeft /></Button>
                  <Button type="button" variant="ghost" size="icon-sm" aria-disabled={busy || index === photos.length - 1} className="aria-disabled:opacity-40" onClick={(event) => move(event, index, 1)} aria-label={t("articles.page.photos.moveBack", { number })}><ArrowRight /></Button>
                  <Button type="button" variant="ghost" size="icon-sm" aria-disabled={busy} onClick={() => void makeMain(photo, number)} aria-label={t("articles.page.photos.makeMain", { number })} title={t("articles.page.photos.makeMain", { number })}><Star /></Button>
                  <Button type="button" variant="ghost" size="icon-sm" aria-disabled={busy} className="hover:text-destructive" onClick={() => void remove(photo, number)} aria-label={t("articles.page.photos.remove", { number })}><Trash2 /></Button>
                </div>}
              </li>
            )
          })}
        </ol>
      )}
      <PhotoViewer
        photos={[...(main ? [main] : []), ...(photos ?? []).map((photo) => photo.image)].map((image, index) => ({ src: getMediaUrl(image) ?? "", alt: t("articles.page.photos.alt", { name, number: index + 1 }) }))}
        index={openIndex}
        onIndexChange={setOpenIndex}
      />
    </section>
  )
}
