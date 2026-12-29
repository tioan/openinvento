import { useEffect, useState } from "react"
import { EyeIcon, EyeOffIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { getMediaUrl } from "@/utils/api/base"
import { inventoryApi, type EntryPhoto } from "@/utils/api/inventory"
import { announceEntryPhotos, onEntryPhotosChange } from "@/utils/entry-photos"

import { salesErrorMessage } from "./api"

/** Which further photos of an article buyers see. Every change is saved at once. */
export default function OfferPhotos({ entryUuid }: { entryUuid: string }) {
  const { t } = useTranslation()
  // Without this, a photo can only be taken off the public pages.
  const canPublish = useCan("publish")
  const [photos, setPhotos] = useState<EntryPhoto[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<{ reason: unknown; key: string } | null>(null)

  useEffect(() => {
    let latest = 0
    const load = () => {
      const request = ++latest
      inventoryApi.listEntryPhotos(entryUuid).then((loaded) => {
        if (request !== latest) return
        setPhotos(loaded)
        setError(null)
      }).catch((reason: unknown) => {
        if (request === latest) setError({ reason, key: "sales.errors.load" })
      })
    }
    load()
    const stop = onEntryPhotosChange(entryUuid, load)
    return () => { latest = -1; stop() }
  }, [entryUuid])

  async function change(save: () => Promise<EntryPhoto[]>) {
    setBusy(true)
    setError(null)
    try {
      const saved = new Map((await save()).map((photo) => [photo.uuid, photo]))
      setPhotos((current) => current.map((photo) => saved.get(photo.uuid) ?? photo))
      // For every place that shows the choice. Here it also replaces a request from before the change.
      announceEntryPhotos(entryUuid)
    } catch (reason) {
      setError({ reason, key: "sales.errors.save" })
    } finally {
      setBusy(false)
    }
  }

  const message = error && <p role="alert" className="text-destructive">{salesErrorMessage(error.reason, t, error.key)}</p>
  const visible = photos.filter((photo) => photo.is_public).length
  if (photos.length === 0 || (visible === 0 && !canPublish)) return message
  const setAll = (isPublic: boolean) => void change(() => inventoryApi.changeEntryPhotos(entryUuid, { is_public: isPublic }))
  return (
    <div className="grid gap-2 border-t pt-3" role="group" aria-labelledby={`sales-photos-${entryUuid}`}>
      <h3 id={`sales-photos-${entryUuid}`} className="font-medium">{t("sales.photos.title")}</h3>
      <p className="text-muted-foreground">{t("sales.photos.hint")}</p>
      <p role="status">{t("sales.photos.visible", { visible, count: photos.length })}</p>
      <div className="flex flex-wrap items-center gap-2">
        {canPublish && <Button type="button" variant="outline" size="sm" disabled={busy || visible === photos.length} onClick={() => setAll(true)}>{t("sales.photos.showAll")}</Button>}
        <Button type="button" variant="outline" size="sm" disabled={busy || visible === 0} onClick={() => setAll(false)}>{t("sales.photos.hideAll")}</Button>
      </div>
      <ul className="flex flex-wrap gap-2">
        {photos.map((photo, index) => (canPublish || photo.is_public) && (
          <li key={photo.uuid}>
            <button
              type="button" aria-pressed={photo.is_public} aria-disabled={busy} aria-label={t("sales.photos.toggle", { number: index + 1 })}
              className={`relative block size-20 overflow-hidden rounded-lg border-2 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none ${photo.is_public ? "border-primary" : "border-transparent"}`}
              onClick={() => { if (!busy) void change(async () => [await inventoryApi.changeEntryPhoto(entryUuid, photo.uuid, { is_public: !photo.is_public })]) }}
            >
              <img src={getMediaUrl(photo.image_small) ?? undefined} alt="" loading="lazy" className={`size-full object-cover ${photo.is_public ? "" : "opacity-40"}`} />
              <span className="absolute right-1 bottom-1 rounded-full bg-black/60 p-1 text-white">{photo.is_public ? <EyeIcon className="size-3.5" /> : <EyeOffIcon className="size-3.5" />}</span>
            </button>
          </li>
        ))}
      </ul>
      {message}
    </div>
  )
}
