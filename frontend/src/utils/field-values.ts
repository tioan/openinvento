import type { TFunction } from "i18next"

import type { ArticleFieldValue, CategoryField } from "@/utils/api/inventory"

// Not the key of the field: a field of the category and a global one can have the same.

/** The name of the input that holds the value of a field. */
export const fieldInputName = (field: CategoryField) => `custom_${field.uuid}`

/** The name of the switch for the reminder of a date field. */
export const reminderInputName = (field: CategoryField) => `notify_date_${field.uuid}`

/** What the inputs of CategoryFields hold for a field, or nothing if it has neither an input nor a value. */
export function readFieldValue(form: HTMLFormElement, field: CategoryField, previous?: ArticleFieldValue): ArticleFieldValue[] {
  const data = new FormData(form)
  const valueControl = form.elements.namedItem(fieldInputName(field))
  const notifyControl = form.elements.namedItem(reminderInputName(field))
  if (!valueControl && !previous) return []

  const rawValue = data.get(fieldInputName(field))?.toString()
  const value = !valueControl
    ? previous?.value ?? null
    : field.field_type === "boolean"
      ? rawValue === "true"
      : field.field_type === "number"
        ? rawValue ? Number(rawValue) : null
        : rawValue ?? ""
  const notifyOnDate = field.field_type !== "date"
    ? false
    : notifyControl
      ? data.get(reminderInputName(field)) === "true"
      : previous?.notify_on_date ?? false

  return [{ field: field.uuid, key: field.key, value, notify_on_date: notifyOnDate }]
}

/** Whether the inputs hold something else than what is stored. Without a stored value, an empty one is a change too. */
export function isFieldValueChanged(value: ArticleFieldValue, stored?: ArticleFieldValue) {
  // As the inputs show it: a number can be stored as a text, and a switch without a value is off.
  const shown = ({ value }: ArticleFieldValue) => value === null || value === false ? "" : String(value)
  return !stored || shown(value) !== shown(stored) || value.notify_on_date !== stored.notify_on_date
}

/** The value of a field as it is shown where it can't be changed. Empty without a value. */
export function fieldValueText(value: unknown, t: TFunction, language: string) {
  if (value === null || value === undefined) return ""
  if (typeof value === "boolean") return t(value ? "search.more.yes" : "search.more.no")
  // A date field has a day without a time, which must not move to another day in another time zone.
  if (/^\d{4}-\d{2}-\d{2}$/.test(String(value))) return new Date(`${String(value)}T00:00`).toLocaleDateString(language)
  return typeof value === "number" ? value.toLocaleString(language) : String(value)
}
