import { useTranslation } from "react-i18next"
import { InfoIcon } from "lucide-react"

import { cn } from "@/lib/utils"

/** What a visitor should know about borrowing an entry or kit. Nothing without a text. */
export default function VisitorNote({ text, className }: { text: string; className?: string }) {
  const { t } = useTranslation()
  if (!text) return null
  return (
    <p className={cn("flex gap-1.5 font-normal", className)}>
      <InfoIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
      <span className="min-w-0 wrap-anywhere whitespace-pre-line"><span className="sr-only">{t("notes.note")}: </span>{text}</span>
    </p>
  )
}
