import { useTranslation } from "react-i18next"

import { MarkdownContent } from "@/components/ui/markdown-content"

/** The notes of a loan or reservation in a list, rendered as the list of loans shows them. Nothing without a text. */
export default function LoanNotes({ notes }: { notes: string }) {
  const { t } = useTranslation()
  if (!notes) return null
  return (
    <div className="grid gap-1 text-sm wrap-anywhere text-muted-foreground">
      <p>{t("loans.notesLabel")}:</p>
      <MarkdownContent source={notes} />
    </div>
  )
}
