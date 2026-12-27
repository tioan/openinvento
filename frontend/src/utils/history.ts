import type { TFunction } from "i18next"

import type { HistoryAuthor, HistoryChange } from "@/utils/api/history"
import { formatLabelCode } from "@/utils/label-code"

/** Who it was, and how if it wasn't in the app: "Anna · API key ha-sync". */
export function authorText(author: HistoryAuthor, t: TFunction) {
  const person = author.user
    ? author.user_deleted ? t("history.deletedAccountNamed", { name: author.user }) : author.user
    : t(author.user_deleted ? "history.deletedAccount" : "history.nobody")
  if (author.source === "app" || author.source === "other") return person
  return `${person} · ${t(`history.sources.${author.source}`)}${author.source_name ? ` ${author.source_name}` : ""}`
}

function valueText(value: unknown, t: TFunction, language: string): string {
  if (value === null || value === undefined || value === "" || (Array.isArray(value) && value.length === 0)) return "–"
  if (typeof value === "boolean") return t(value ? "history.yes" : "history.no")
  if (typeof value === "number") return value.toLocaleString(language)
  if (Array.isArray(value)) return value.join(", ")
  if (typeof value === "string") {
    // A date field. Without a time, it would be read as UTC and could show the day before.
    return /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T00:00`).toLocaleDateString(language) : value
  }
  return JSON.stringify(value)
}

/** What members can tell an attachment by: "Drill (Manual, PDF)", or without a name "Manual, PDF". */
function attachmentText({ label, kind, type }: HistoryChange, t: TFunction) {
  const about = `${t(`articles.page.attachments.kinds.${kind}`)}, ${type === "link" ? t("history.link") : type?.toUpperCase()}`
  return label ? `${label} (${about})` : about
}

export function changeText(change: HistoryChange, t: TFunction, language: string): string {
  const { field, before, after } = change
  if (field === "inventory") return t(after === null ? "history.leftInventory" : "history.cameFromInventory")
  if (field === "parent") {
    if (before === null) return t("history.movedTo", { after })
    if (after === null) return t("history.movedOut", { before })
    return t("history.moved", { before, after })
  }
  if (field === "image") return t(before && after ? "history.photoReplaced" : after ? "history.photoAdded" : "history.photoRemoved")
  if (field === "photo") return t(after ? "history.furtherPhotosAdded" : "history.furtherPhotosRemoved", { count: change.count })
  if (field === "photo_public") return t(after ? "history.furtherPhotosShown" : "history.furtherPhotosHidden", { count: change.count })
  if (field === "attachment") return t(after ? "history.attachmentAdded" : "history.attachmentRemoved", { attachment: attachmentText(change, t) })
  if (field === "attachment_name") {
    // Without both names, all that is known is that there was a new one.
    if (before === null || after === null) return t("history.attachmentRenamed", { attachment: attachmentText(change, t) })
    return t("history.attachmentRenamedFrom", { before: valueText(before, t, language), after: valueText(after, t, language) })
  }
  if (field === "attachment_kind") {
    const kind = (value: unknown) => t(`articles.page.attachments.kinds.${String(value)}`)
    return t(change.label ? "history.attachmentKindOf" : "history.attachmentKind", { name: change.label, before: kind(before), after: kind(after) })
  }
  if (field === "piece") return t(after ? "history.pieceRecorded" : "history.pieceDeleted", { piece: change.label })
  if (field === "piece_in_stock") return t(after ? "history.pieceBack" : "history.pieceGone", { piece: change.label })
  if (field === "piece_serial_number" || field === "piece_note") {
    return t(field === "piece_note" ? "history.pieceNote" : "history.pieceSerialNumber", {
      piece: change.label, before: valueText(before, t, language), after: valueText(after, t, language),
    })
  }
  if (field === "label_code") {
    const code = (value: unknown) => typeof value === "string" ? formatLabelCode(value) : "–"
    return t("history.changed", { field: t("history.fields.label_code"), before: code(before), after: code(after) })
  }
  if (field === "reminder") return t(after ? "history.reminderOn" : "history.reminderOff", { field: change.label })
  return t("history.changed", {
    field: field === "field_value" ? change.label : t(`history.fields.${field}`, { defaultValue: field }),
    before: valueText(before, t, language),
    after: valueText(after, t, language),
  })
}
