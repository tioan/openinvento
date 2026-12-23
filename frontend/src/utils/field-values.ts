import type { ArticleFieldValue, CategoryField } from "@/utils/api/inventory"

/** What the inputs of CategoryFields hold for a field, or nothing if it has neither an input nor a value. */
export function readFieldValue(form: HTMLFormElement, field: CategoryField, previous?: ArticleFieldValue): ArticleFieldValue[] {
  const data = new FormData(form)
  const valueControl = form.elements.namedItem(`custom_${field.key}`)
  const notifyControl = form.elements.namedItem(`notify_date_${field.key}`)
  if (!valueControl && !previous) return []

  const rawValue = data.get(`custom_${field.key}`)?.toString()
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
      ? data.get(`notify_date_${field.key}`) === "true"
      : previous?.notify_on_date ?? false

  return [{ field: field.uuid, key: field.key, value, notify_on_date: notifyOnDate }]
}
