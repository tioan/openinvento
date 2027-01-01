import { useState } from "react"
import { ImagesIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { photoUrl } from "@/components/filtered-list/photo-url"
import { PhotoViewer } from "@/components/inventory/shared/photo-viewer"

import { publicPageApi, type PublicEntry, type PublicScan } from "./api"

/** The first photo of the entry. A click shows all public ones as tiles, or a single one in full size. */
export default function PublicPagePhotos({ scan, entry }: { scan: PublicScan; entry: PublicEntry }) {
  const { t } = useTranslation()
  const [openIndex, setOpenIndex] = useState<number | null>(null)
  const [overviewOpen, setOverviewOpen] = useState(false)
  const alt = entry.name ?? t("publicpage.view.photo")
  const photos = [
    ...(entry.has_photo ? [publicPageApi.photoPath(scan)] : []),
    ...entry.photos.map((photo) => publicPageApi.furtherPhotoPath(scan, photo)),
  ].map((path) => ({ src: photoUrl(path), small: photoUrl(path, { small: true }), alt }))
  if (photos.length === 0) return null
  return (
    <>
      <button
        type="button" aria-label={t("publicpage.view.openPhotos", { count: photos.length })}
        className="relative mx-auto block cursor-zoom-in overflow-hidden rounded-xl border focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
        onClick={() => { if (photos.length > 1) setOverviewOpen(true); else setOpenIndex(0) }}
      >
        <img src={photos[0].src} alt={alt} className="max-h-64 object-contain" />
        {photos.length > 1 && (
          <span aria-hidden="true" className="absolute right-2 bottom-2 flex items-center gap-1 rounded-full bg-black/60 px-2 py-0.5 text-xs font-medium text-white">
            <ImagesIcon className="size-3.5" />{photos.length}
          </span>
        )}
      </button>
      <PhotoViewer
        photos={photos} index={openIndex} onIndexChange={setOpenIndex}
        overview={overviewOpen ? { title: alt, onClose: () => setOverviewOpen(false) } : undefined}
      />
    </>
  )
}
