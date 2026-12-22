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

  return (
    <>
      <div className="grid grid-cols-3 gap-3 sm:grid-cols-5">
        {images.map((image, index) => (
          <div key={image.id} className="relative aspect-square overflow-hidden rounded-lg border bg-background">
            <button type="button" className="size-full" onClick={() => setSelectedIndex(index)} aria-label={t("photoViewer.open", { name: image.original_name })}>
              <img src={image.url} alt={image.original_name} className="size-full object-cover" />
            </button>
            <button type="button" className="absolute right-1 top-1 rounded-md bg-black/60 p-1 text-white hover:bg-destructive" onClick={() => onRemove(image)} aria-label={t("articles.page.attachments.remove", { name: image.original_name })}>
              <X className="size-3.5" />
            </button>
          </div>
        ))}
      </div>
      <PhotoViewer photos={images.map((image) => ({ src: image.url, alt: image.original_name }))} index={selectedIndex} onIndexChange={setSelectedIndex} />
    </>
  )
}
