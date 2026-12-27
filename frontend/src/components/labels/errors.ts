import type { TFunction } from "i18next"

import { ApiError } from "@/utils/api/base"
import { isUnanswered } from "@/utils/scan-actions"

/** Why labels couldn't be created or printed. */
export function labelErrorMessage(t: TFunction, reason: unknown) {
  if (isUnanswered(reason)) return t("labelBatches.errors.noAnswer")
  const payload = reason instanceof ApiError ? reason.payload as { code?: string } | null : null
  switch (payload?.code) {
    case "label_not_printable":
      return t("labelBatches.errors.notPrintable")
    case "invalid_parameter":
      return t("manageCodes.errors.invalid_parameter")
    case "not_found":
      return t("labelBatches.errors.gone")
  }
  return reason instanceof Error ? reason.message : t("labelBatches.errors.failed")
}
