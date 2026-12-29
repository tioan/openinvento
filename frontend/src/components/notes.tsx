import { useEffect, useId, useRef, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { InfoIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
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

type NoteLinesProps = {
  // Whatever changes the height of the lines.
  text: string
  // In lists and cards: the first three lines, and a button for the rest.
  clamp: boolean
  className?: string
  children: ReactNode
}

/**
 * The lines of a note. Dialogs and the page of an entry show all of them; a list or card (`clamp`) shows three, and
 * "Show more" when that cuts the note.
 */
function NoteLines({ text, clamp, className, children }: NoteLinesProps) {
  const { t } = useTranslation()
  const id = useId()
  const lines = useRef<HTMLParagraphElement>(null)
  const [open, setOpen] = useState(false)
  const [cut, setCut] = useState(false)

  // Whether three lines hold the note depends on the width, so it is measured, also when the width or the text
  // changes. An open note isn't measured: its button has to stay.
  useEffect(() => {
    const element = lines.current
    if (!clamp || open || !element) return
    const observer = new ResizeObserver(() => setCut(element.scrollHeight > element.clientHeight + 1))
    observer.observe(element)
    return () => observer.disconnect()
  }, [clamp, open, text])

  if (!clamp) return <p className={cn("wrap-anywhere whitespace-pre-line", className)}>{children}</p>
  return (
    <div className={className}>
      <p id={id} ref={lines} className={cn("wrap-anywhere whitespace-pre-line", !open && "line-clamp-3")}>{children}</p>
      {(cut || open) && (
        // Rows that open or select something on a click must not get this one.
        <Button
          type="button" variant="link" className="h-auto p-0 text-[length:inherit]" aria-expanded={open} aria-controls={id}
          onClick={(event) => {
            event.stopPropagation()
            setOpen(!open)
            // A closed note is much shorter, and the page stays where it was: bring the note back into the window.
            if (open) requestAnimationFrame(() => lines.current?.scrollIntoView({ block: "nearest" }))
          }}
        >
          {t(open ? "notes.showLess" : "notes.showMore")}
        </Button>
      )}
    </div>
  )
}

type NoteTextProps = {
  kind: NoteKind
  text: string
  // For lists and cards, where a long note would push everything else away.
  clamp?: boolean
  className?: string
}

/** A note with its label, where it is only read. Nothing without a text. */
export function NoteText({ kind, text, clamp = false, className }: NoteTextProps) {
  const { t } = useTranslation()
  if (!text) return null
  return (
    <NoteLines text={text} clamp={clamp} className={className}>
      <span className="font-medium">{t(`notes.${kind}`)}:</span> {text}
    </NoteLines>
  )
}

/** What a visitor of a public page should know about an entry, kit or offer. Nothing without a text. */
export function VisitorNote({ text, clamp = false, className }: { text: string; clamp?: boolean; className?: string }) {
  const { t } = useTranslation()
  if (!text) return null
  return (
    <div className={cn("flex gap-1.5 font-normal", className)}>
      <InfoIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
      <NoteLines text={text} clamp={clamp} className="min-w-0">
        <span className="sr-only">{t("notes.note")}: </span>{text}
      </NoteLines>
    </div>
  )
}
