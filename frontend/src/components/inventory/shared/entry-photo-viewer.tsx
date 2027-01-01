import { useEffect, useState } from "react"

import { PhotoViewer } from "@/components/inventory/shared/photo-viewer"
import { getMediaUrl, getSmallPhotoUrl } from "@/utils/api/base"
import { inventoryApi, type EntryPhoto } from "@/utils/api/inventory"

type Props = { entry: string; name: string; image: string; onClose: () => void }

/** All photos of an article from a list: the only one in full size, several as tiles first. */
export function EntryPhotoViewer({ entry, name, image, onClose }: Props) {
  const [further, setFurther] = useState<EntryPhoto[] | null>(null)
  const [index, setIndex] = useState<number | null>(null)

  useEffect(() => {
    let active = true
    // Without the further ones, there is still the first photo to show.
    inventoryApi.listEntryPhotos(entry).then(
      (photos) => { if (active) setFurther(photos) },
      () => { if (active) setFurther([]) },
    )
    return () => { active = false }
  }, [entry])

  if (!further) return null
  const photos = [
    { src: getMediaUrl(image) ?? "", small: getSmallPhotoUrl(image) ?? undefined, alt: name },
    ...further.map((photo) => ({ src: getMediaUrl(photo.image) ?? "", small: getMediaUrl(photo.image_small) ?? undefined, alt: name })),
  ]
  if (photos.length === 1) return <PhotoViewer photos={photos} index={0} onIndexChange={(next) => { if (next === null) onClose() }} />
  return <PhotoViewer photos={photos} index={index} onIndexChange={setIndex} overview={{ title: name, onClose }} />
}
