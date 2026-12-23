import { X } from "lucide-react"
import { useState } from "react"
import { useTranslation } from "react-i18next"
import type { ArticleAttachment } from "@/utils/api/inventory"
import { PhotoViewer } from "@/components/inventory/photo-viewer"

type ArticleImageGalleryProps = {
  images: ArticleAttachment[]
  onRemove: (image: ArticleAttachment) => void
}

export function ArticleImageGallery({ images, onRemove }: ArticleImageGalleryProps) {
  const { t } = useTranslation()
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null)

  if (images.length === 0) return null

  // Images usually have no name, because the names of files say little and can be personal.
  const label = (index: number) => images[index].name || t("articles.page.attachments.imageNumber", { number: index + 1 })

  return (
    <>
      <div className="grid grid-cols-3 gap-3 sm:grid-cols-5">
        {images.map((image, index) => (
          <div key={image.id} className="relative aspect-square overflow-hidden rounded-lg border bg-background">
            <button type="button" className="size-full" onClick={() => setSelectedIndex(index)} aria-label={t("photoViewer.open", { name: label(index) })}>
              <img src={image.url} alt={label(index)} className="size-full object-cover" />
            </button>
            <button type="button" className="absolute right-1 top-1 rounded-md bg-black/60 p-1 text-white hover:bg-destructive" onClick={() => onRemove(image)} aria-label={t("articles.page.attachments.remove", { name: label(index) })}>
              <X className="size-3.5" />
            </button>
          </div>
        ))}
      </div>
      <PhotoViewer photos={images.map((image, index) => ({ src: image.url, alt: label(index) }))} index={selectedIndex} onIndexChange={setSelectedIndex} />
    </>
  )
}
