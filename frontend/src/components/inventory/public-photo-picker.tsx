import { useEffect, useRef, useState } from "react"
import { EyeIcon, EyeOffIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { getMediaUrl } from "@/utils/api/base"
import { inventoryApi, type EntryPhoto } from "@/utils/api/inventory"
import { onEntryPhotosChange } from "@/utils/entry-photos"

/** Which further photos of an article its public pages show. Every change is saved at once. */
export function PublicPhotoPicker({ entryUuid }: { entryUuid: string }) {
  const { t } = useTranslation()
  const [photos, setPhotos] = useState<EntryPhoto[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  const reload = useRef(() => {})

  useEffect(() => {
    let latest = 0
    const load = () => {
      const request = ++latest
      inventoryApi.listEntryPhotos(entryUuid).then((loaded) => {
        if (request !== latest) return
        setPhotos(loaded)
        setError("")
      }).catch((reason: unknown) => {
        if (request === latest) setError(reason instanceof Error ? reason.message : String(reason))
      })
    }
    reload.current = load
    load()
    const stop = onEntryPhotosChange(entryUuid, load)
    return () => { latest = -1; reload.current = () => {}; stop() }
  }, [entryUuid])

  async function change(save: () => Promise<EntryPhoto[]>) {
    setBusy(true)
    setError("")
    try {
      const saved = new Map((await save()).map((photo) => [photo.uuid, photo]))
      setPhotos((current) => current.map((photo) => saved.get(photo.uuid) ?? photo))
      // Replaces a request that is still running, whose answer may be from before the change.
      reload.current()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason))
    } finally {
      setBusy(false)
    }
  }

  const message = error ? <p role="alert" className="text-destructive">{error}</p> : null
  if (photos.length === 0) return message
  const visible = photos.filter((photo) => photo.is_public).length
  const setAll = (isPublic: boolean) => void change(() => inventoryApi.changeEntryPhotos(entryUuid, { is_public: isPublic }))
  return (
    <div className="grid gap-2 border-t pt-3 text-sm" role="group" aria-labelledby={`public-photos-${entryUuid}`}>
      <h3 id={`public-photos-${entryUuid}`} className="font-medium">{t("publicPhotos.title")}</h3>
      <p className="text-muted-foreground">{t("publicPhotos.hint")}</p>
      <p role="status">{t("publicPhotos.visible", { visible, count: photos.length })}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" size="sm" disabled={busy || visible === photos.length} onClick={() => setAll(true)}>{t("publicPhotos.showAll")}</Button>
        <Button type="button" variant="outline" size="sm" disabled={busy || visible === 0} onClick={() => setAll(false)}>{t("publicPhotos.hideAll")}</Button>
      </div>
      <ul className="flex flex-wrap gap-2">
        {photos.map((photo, index) => (
          <li key={photo.uuid}>
            <button
              type="button" aria-pressed={photo.is_public} aria-disabled={busy} aria-label={t("publicPhotos.toggle", { number: index + 1 })}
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
