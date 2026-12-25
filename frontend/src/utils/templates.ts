import type { TFunction } from "i18next"

import { getErrorCode } from "@/utils/api/base"
import type { CategoryField, EntryTemplate } from "@/utils/api/inventory"
import { SERIAL_NUMBER_KEY } from "@/utils/pieces"

/** Whether a template can have a value for a field. A barcode or a serial number belongs to one piece. */
export const canPreset = (field: CategoryField) => field.field_type !== "barcode" && field.key !== SERIAL_NUMBER_KEY

/** Why a template wasn't saved. */
export function templateError(reason: unknown, t: TFunction) {
  if (getErrorCode(reason) === "template_name_taken") return t("templates.errors.nameTaken")
  return reason instanceof Error ? reason.message : t("templates.errors.save")
}

/** What of a template no dialog shows that only asks for a name, as a list to read. Empty if there is nothing. */
export function templateExtras(template: EntryTemplate, t: TFunction, language: string) {
  // A switch that is off tells nobody anything.
  const fields = template.field_values.filter(({ value }) => value !== false).length
  const extras = [
    template.description && t("templates.extras.description"),
    template.category && t("templates.extras.category"),
    fields > 0 && t("templates.extras.fields", { count: fields }),
    template.tag_details.length > 0 && t("templates.extras.tags", { count: template.tag_details.length }),
    template.image && t("templates.extras.photo"),
  ].filter((extra) => typeof extra === "string" && extra !== "") as string[]
  return new Intl.ListFormat(language, { type: "unit", style: "long" }).format(extras)
}
