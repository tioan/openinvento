import { useState, type ReactNode } from "react"
import { ImagesIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import CardPhoto from "@/components/card-photo"
import { PhotoViewer } from "@/components/inventory/shared/photo-viewer"

import { photoUrl } from "./photo-url"

type CardPhotosProps = {
  // Of the article or kit.
  name: string
  // The article itself, or the ones of a kit that are on the page. The photos are addresses for photoUrl().
  articles: { name: string; photos: string[] }[]
  // Whether the browser may keep the photos.
  keep?: boolean
  onOpen?: () => void
  // The shape of the card's photo.
  aspect?: string
  // Without any photo.
  placeholder: ReactNode
}

/** The photo of an article on its card, or one of each article of a kit. A click shows all of them as tiles, or a single one in full size. */
export default function CardPhotos({ name, articles, keep = false, onOpen, aspect = "aspect-[4/3]", placeholder }: CardPhotosProps) {
  const { t } = useTranslation()
  const [openIndex, setOpenIndex] = useState<number | null>(null)
  const [overviewOpen, setOverviewOpen] = useState(false)
  const photos = articles.flatMap((article) => article.photos.map((path) => ({ src: photoUrl(path, { keep }), small: photoUrl(path, { small: true, keep }), alt: article.name })))
  const shown = articles.flatMap((article) => article.photos.slice(0, 1)).slice(0, 4)
  if (shown.length === 0) return placeholder
  return (
    <>
      <button
        type="button" aria-label={t("filteredList.openPhotos", { name, count: photos.length })}
        className="relative block w-full cursor-zoom-in focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset"
        onClick={() => { if (photos.length > 1) setOverviewOpen(true); else setOpenIndex(0); onOpen?.() }}
      >
        <span className={`grid ${aspect} w-full gap-px ${shown.length > 1 ? "grid-cols-2" : ""}`}>
          {shown.map((path) => <CardPhoto key={path} src={photoUrl(path, { small: true, keep })} className="size-full min-h-0 min-w-0 object-cover" />)}
        </span>
        {photos.length > shown.length && (
          <span aria-hidden="true" className="absolute right-2 bottom-2 flex items-center gap-1 rounded-full bg-black/60 px-2 py-0.5 text-xs font-medium text-white">
            <ImagesIcon className="size-3.5" />{photos.length}
          </span>
        )}
      </button>
      <PhotoViewer
        photos={photos} index={openIndex} onIndexChange={setOpenIndex}
        overview={overviewOpen ? { title: name, onClose: () => setOverviewOpen(false) } : undefined}
      />
    </>
  )
}
