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
