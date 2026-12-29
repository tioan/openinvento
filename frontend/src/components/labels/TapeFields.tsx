import { useId } from "react"
import { useTranslation } from "react-i18next"

import type { LabelLayout, LabelMedia } from "@/utils/api/inventory"
import { hasFixedSize, labelMediaName } from "@/utils/label-media"

/** The tape and the layout of labels that belong to nothing yet, so there is no entry for a preview. */
export default function TapeFields({ options, media, layout, chooseMedia, onMediaChange, onLayoutChange }: {
  options: LabelMedia[]
  media: LabelMedia
  layout: LabelLayout
  /** False while a printer decides on the tape. */
  chooseMedia: boolean
  onMediaChange: (id: string) => void
  onLayoutChange: (layout: LabelLayout) => void
}) {
  const { t } = useTranslation()
  const name = useId()
  return (
    <>
      {chooseMedia && (
        <label className="grid gap-1.5 text-sm font-medium">
          {t("manageCodes.labelMediaTape")}
          <select className="h-9 w-full min-w-0 rounded-lg border bg-background px-2" value={media.id} onChange={(event) => onMediaChange(event.target.value)}>
            {/* Only tape for now: labels in advance on labels with a fixed size weren't tried yet. */}
            {options.filter((option) => !hasFixedSize(option)).map((option) => <option key={option.id} value={option.id}>{labelMediaName(t, option)}</option>)}
          </select>
        </label>
      )}
      <fieldset className="grid min-w-0 gap-2">
        <legend className="mb-1.5 text-sm font-medium">{t("manageCodes.labelLayout")}</legend>
        {media.layouts.map((value) => (
          <label key={value} className={`flex cursor-pointer items-start gap-2 rounded-lg border p-3 transition-colors hover:bg-muted/50 ${layout === value ? "border-primary ring-1 ring-primary" : ""}`}>
            <input type="radio" name={name} className="mt-1" checked={layout === value} onChange={() => onLayoutChange(value)} />
            <span className="min-w-0">
              <span className="block text-sm font-medium">{t(`manageCodes.labelLayouts.${value}.name`)}</span>
              <span className="block text-xs text-muted-foreground">{t(`manageCodes.labelLayouts.${value}.description`)}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <p className="text-xs text-muted-foreground">{t("manageCodes.labelHint", { width: media.width_mm, dpi: media.dpi })}</p>
    </>
  )
}
