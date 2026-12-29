import { useTranslation } from "react-i18next"

import type { ArticleFieldValue, CategoryField } from "@/utils/api/inventory"
import { fieldValueText } from "@/utils/field-values"
import { getFieldLabel } from "@/utils/i18n-labels"
import { cn } from "cn"

type FieldFactsProps = { fields: CategoryField[]; values?: ArticleFieldValue[]; className?: string }

/** The values of CategoryFields as text. Fields without a value are left out, and without any it shows nothing. */
export function FieldFacts({ fields, values = [], className }: FieldFactsProps) {
  const { t, i18n } = useTranslation()
  const facts = fields
    .map((field) => ({ field, text: fieldValueText(values.find((value) => value.field === field.uuid)?.value, t, i18n.language) }))
    .filter(({ text }) => text !== "")
  if (facts.length === 0) return null
  return (
    <dl className={cn("grid gap-4 sm:grid-cols-2", className)}>
      {facts.map(({ field, text }) => (
        <div key={field.uuid} className="grid gap-1 text-sm">
          <dt className="text-muted-foreground">{getFieldLabel(field)}</dt>
          <dd className="wrap-anywhere">{text}</dd>
        </div>
      ))}
    </dl>
  )
}
