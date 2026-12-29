import { useId } from "react"
import { useTranslation } from "react-i18next"
import { InfoIcon } from "lucide-react"

import { Textarea } from "@/components/ui/textarea"
import { cn } from "@/lib/utils"

/** Who a note about a thing is for: the visitors of public pages, or the members of the inventory only. */
export type NoteKind = "visitors" | "internal"

// The limit of the backend for every note.
const MAX_LENGTH = 1000

type NoteFieldProps = {
  kind: NoteKind
  value: string
  onChange: (value: string) => void
  disabled?: boolean
  // The user may read it, but their role doesn't let them change what visitors see.
  locked?: boolean
  placeholder?: string
  className?: string
}

/** The field for a note, with the same label everywhere and a hint that says who reads it. */
export function NoteField({ kind, value, onChange, disabled = false, locked = false, placeholder, className }: NoteFieldProps) {
  const { t } = useTranslation()
  const id = useId()
  return (
    <div className={cn("grid gap-1.5", className)}>
      <label htmlFor={id}>{t(`notes.${kind}`)}</label>
      {/* The hint describes the field, so that the label alone is its name. */}
      <Textarea id={id} aria-describedby={`${id}-hint`} maxLength={MAX_LENGTH} value={value} disabled={disabled || locked} placeholder={locked ? undefined : placeholder} onChange={(event) => onChange(event.target.value)} />
      <p id={`${id}-hint`} className="font-normal text-muted-foreground">{t(locked ? "notes.visitorsLocked" : `notes.${kind}Hint`)}</p>
    </div>
  )
}

/** A note with its label, where it is only read. Nothing without a text. */
export function NoteText({ kind, text, className }: { kind: NoteKind; text: string; className?: string }) {
  const { t } = useTranslation()
  if (!text) return null
  return (
    <p className={cn("wrap-anywhere whitespace-pre-line", className)}>
      <span className="font-medium">{t(`notes.${kind}`)}:</span> {text}
    </p>
  )
}

/** What a visitor of a public page should know about an entry, kit or offer. Nothing without a text. */
export function VisitorNote({ text, className }: { text: string; className?: string }) {
  const { t } = useTranslation()
  if (!text) return null
  return (
    <p className={cn("flex gap-1.5 font-normal", className)}>
      <InfoIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
      <span className="min-w-0 wrap-anywhere whitespace-pre-line"><span className="sr-only">{t("notes.note")}: </span>{text}</span>
    </p>
  )
}
