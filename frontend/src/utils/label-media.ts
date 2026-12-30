import type { TFunction } from "i18next"

import type { LabelMedia } from "@/utils/api/inventory"

// Product names, the same in every language.
const SYSTEMS: Record<string, string> = { tze: "TZe", dk: "Brother DK", niimbot: "Niimbot" }

/** Labels with a fixed size have a length. Tape is cut after the content. */
export const hasFixedSize = (media: LabelMedia): media is LabelMedia & { length_mm: number } => media.length_mm != null

/** The name of a tape or a label size, as the code page and the printers of the server list it. */
export function labelMediaName(t: TFunction, media: LabelMedia) {
  if (!hasFixedSize(media)) return media.name ?? t("manageCodes.labelMediaName", { width: media.width_mm, dpi: media.dpi })
  return t("manageCodes.labelMediaNameFixed", { system: SYSTEMS[media.system] ?? media.system, width: media.width_mm, length: media.length_mm, dpi: media.dpi })
}

/** The side of a label that the preview shows top to bottom, in mm: the tape width, or the short side of a label. */
export const labelHeightMm = (media: LabelMedia) => (hasFixedSize(media) ? Math.min(media.width_mm, media.length_mm) : media.width_mm)
