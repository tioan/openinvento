import { useId, useState, type ChangeEvent } from "react"
import { useTranslation } from "react-i18next"
import { ImagePlusIcon, XIcon } from "lucide-react"

import { buttonVariants } from "@/components/ui/button"
import { MarkdownEditor } from "@/components/ui/markdown-editor"
import { cn } from "@/lib/utils"
import { getMediaUrl } from "@/utils/api/base"

import type { LoanPhoto } from "./api"
import { MAX_PHOTOS, readPhotos, type ReturnDraft } from "./return-notes"

type ReturnNoteFieldsProps = {
  // What came back, for the names of the fields.
  name: string
  draft: ReturnDraft
  disabled: boolean
  onChange: (draft: ReturnDraft) => void
  // Pictures are read before they are part of the draft. Nothing may be sent meanwhile, or they would be lost.
  onReading: (reading: boolean) => void
  // Photos that are already stored.
  stored?: LoanPhoto[]
  onRemoveStored?: (photo: LoanPhoto) => void
}

/** A note and photos of how something came back. */
export default function ReturnNoteFields({ name, draft, disabled, onChange, onReading, stored = [], onRemoveStored }: ReturnNoteFieldsProps) {
  const { t } = useTranslation()
  const id = useId()
  const [reading, setReading] = useState(false)
  const [failed, setFailed] = useState(false)
  const free = MAX_PHOTOS - stored.length - draft.photos.length

  async function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = [...(event.target.files ?? [])].slice(0, free)
    // Choosing the same picture again has to be a change too.
    event.target.value = ""
    if (files.length === 0) return
    setReading(true)
    onReading(true)
    setFailed(false)
    try {
      onChange({ ...draft, photos: [...draft.photos, ...await readPhotos(files)] })
    } catch {
      setFailed(true)
    } finally {
      setReading(false)
      onReading(false)
    }
  }

  return (
    <div className="grid gap-2 text-sm">
      {/* Always in a dialog, so without the button for the preview. The group turns the field off. */}
      <fieldset disabled={disabled || reading} className="min-w-0">
        <MarkdownEditor
          label={t("loans.returnNote.noteFor", { name })}
          rows={3}
          maxLength={2000}
          value={draft.note}
          onChange={(note) => onChange({ ...draft, note })}
          placeholder={t("loans.returnNote.placeholder")}
          initiallyEditing
          showApplyButton={false}
        />
      </fieldset>
      <div className="flex flex-wrap items-center gap-2">
        {stored.map((photo) => (
          <Thumbnail key={photo.id} src={getMediaUrl(photo.url) ?? ""} name={name} disabled={disabled} onRemove={() => onRemoveStored?.(photo)} />
        ))}
        {draft.photos.map((photo) => (
          <Thumbnail
            key={photo.url}
            src={photo.url}
            name={name}
            disabled={disabled || reading}
            // The picture stays on the page without its address.
            onLoad={() => URL.revokeObjectURL(photo.url)}
            onRemove={() => onChange({ ...draft, photos: draft.photos.filter((other) => other !== photo) })}
          />
        ))}
        {free > 0 && (
          <>
            <input id={id} type="file" accept="image/jpeg,image/png" multiple disabled={disabled || reading} className="peer sr-only!" onChange={(event) => void handleFiles(event)} />
            <label htmlFor={id} className={cn(buttonVariants({ variant: "outline" }), "min-h-11 cursor-pointer peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50 peer-disabled:pointer-events-none peer-disabled:opacity-50")}>
              <ImagePlusIcon />{t("loans.returnNote.addPhotos")}
            </label>
          </>
        )}
      </div>
      {failed && <p className="text-destructive" role="alert">{t("loans.returnNote.unreadable")}</p>}
      <p className="text-xs text-muted-foreground">{t("loans.returnNote.hint", { count: MAX_PHOTOS })}</p>
    </div>
  )
}

type ThumbnailProps = { src: string; name: string; disabled: boolean; onLoad?: () => void; onRemove: () => void }

function Thumbnail({ src, name, disabled, onLoad, onRemove }: ThumbnailProps) {
  const { t } = useTranslation()
  return (
    <div className="relative size-20 overflow-hidden rounded-lg border bg-background">
      <img src={src} alt={t("loans.returnNote.photoOf", { name })} className="size-full object-cover" onLoad={onLoad} />
      <button type="button" disabled={disabled} className="absolute top-0 right-0 grid size-8 place-items-center rounded-bl-lg bg-black/60 text-white hover:bg-destructive disabled:opacity-50" aria-label={t("loans.returnNote.removePhoto", { name })} onClick={onRemove}>
        <XIcon className="size-4" />
      </button>
    </div>
  )
}
