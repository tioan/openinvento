import { useTranslation } from "react-i18next"

import { FullscreenImagePreview } from "@/components/inventory/articles/fullscreen-image-preview"
import { MarkdownContent } from "@/components/ui/markdown-content"
import { getMediaUrl } from "@/utils/api/base"

import type { LoanPhoto } from "./api"

/** What was noted when something came back, if anything. */
export default function ReturnNoteView({ name, note, photos }: { name: string; note: string; photos: LoanPhoto[] }) {
  const { t } = useTranslation()
  if (!note && photos.length === 0) return null

  return (
    <div className="grid gap-1 text-sm text-muted-foreground">
      {note && (
        <div className="grid gap-1 wrap-anywhere">
          <p>{t("loans.returnNote.label")}:</p>
          <MarkdownContent source={note} />
        </div>
      )}
      {photos.length > 0 && (
        <div className="flex flex-wrap gap-2 py-1">
          {photos.map((photo) => (
            <FullscreenImagePreview
              key={photo.id}
              imageSrc={getMediaUrl(photo.url) ?? ""}
              alt={t("loans.returnNote.photoOf", { name })}
              className="size-14 overflow-hidden rounded-lg border bg-background focus-visible:ring-3 focus-visible:ring-ring/50"
            />
          ))}
        </div>
      )}
    </div>
  )
}
