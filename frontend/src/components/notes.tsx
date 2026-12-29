import { useEffect, useId, useRef, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { InfoIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { MarkdownContent } from "@/components/ui/markdown-content"
import { MarkdownEditor } from "@/components/ui/markdown-editor"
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
  // Off in a dialog, as upstream's dialogs have it: its button would stand next to the one that saves.
  preview?: boolean
  className?: string
}

/**
 * The field for a note, with the same label everywhere and a hint that says who reads it. A note is Markdown: the
 * field is the editor with its preview, and a locked one shows the text as its readers see it.
 */
export function NoteField({ kind, value, onChange, disabled = false, locked = false, placeholder, preview = true, className }: NoteFieldProps) {
  const { t } = useTranslation()
  const id = useId()
  const label = t(`notes.${kind}`)
  return (
    // A group: it takes the hint as its description, and turns off the editor with its button while saving.
    <fieldset disabled={disabled} aria-describedby={`${id}-hint`} className={cn("grid min-w-0 gap-1.5", className)}>
      <p>{label}</p>
      {locked ? value && (
        <div className="font-normal wrap-anywhere text-muted-foreground"><MarkdownContent source={value} /></div>
      ) : (
        <div className="font-normal">
          <MarkdownEditor label={label} rows={3} maxLength={MAX_LENGTH} value={value} onChange={onChange} placeholder={placeholder} initiallyEditing showApplyButton={preview} />
        </div>
      )}
      <p id={`${id}-hint`} className="font-normal text-muted-foreground">{t(locked ? "notes.visitorsLocked" : `notes.${kind}Hint`)}</p>
    </fieldset>
  )
}

type NoteLinesProps = {
  // Markdown.
  text: string
  // In lists and cards: the first three lines, and a button for the rest.
  clamp: boolean
  className?: string
  // What stands over the text.
  label: ReactNode
}

/**
 * The text of a note, rendered. Dialogs and the page of an entry show all of it; a list or card (`clamp`) shows the
 * height of three lines, and "Show more" when that cuts the note.
 */
function NoteLines({ text, clamp, className, label }: NoteLinesProps) {
  const { t } = useTranslation()
  const id = useId()
  const frame = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [cut, setCut] = useState(false)

  // Whether three lines hold the note depends on the width and on what the text renders to (which arrives after
  // the first paint), so the rendered text is measured whenever its size changes. An open note isn't measured:
  // its button has to stay.
  useEffect(() => {
    const outer = frame.current
    const inner = content.current
    if (!clamp || open || !outer || !inner) return
    const observer = new ResizeObserver(() => setCut(inner.offsetHeight > outer.clientHeight + 1))
    observer.observe(inner)
    return () => observer.disconnect()
  }, [clamp, open])

  if (!clamp) return <div className={cn("grid gap-1 wrap-anywhere", className)}>{label}<MarkdownContent source={text} /></div>
  return (
    <div className={cn("grid gap-1", className)}>
      {label}
      {/* Three lines of the rendered text. The last line of a cut one fades out, since the cut may go through it. */}
      <div
        id={id} ref={frame}
        className={cn("wrap-anywhere", !open && "max-h-[4.5rem] overflow-hidden", !open && cut && "[mask-image:linear-gradient(to_bottom,black_calc(100%-1.5rem),transparent)]")}
      >
        <div ref={content}><MarkdownContent source={text} /></div>
      </div>
      {(cut || open) && (
        // Rows that open or select something on a click must not get this one.
        <Button
          type="button" variant="link" className="h-auto justify-self-start p-0 text-[length:inherit]" aria-expanded={open} aria-controls={id}
          onClick={(event) => {
            event.stopPropagation()
            setOpen(!open)
            // A closed note is much shorter, and the page stays where it was: bring the note back into the window.
            if (open) requestAnimationFrame(() => frame.current?.scrollIntoView({ block: "nearest" }))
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
  return <NoteLines text={text} clamp={clamp} className={className} label={<p className="font-medium">{t(`notes.${kind}`)}:</p>} />
}

/** What a visitor of a public page should know about an entry, kit or offer. Nothing without a text. */
export function VisitorNote({ text, clamp = false, className }: { text: string; clamp?: boolean; className?: string }) {
  const { t } = useTranslation()
  if (!text) return null
  return (
    <div className={cn("flex gap-1.5 font-normal", className)}>
      {/* In the middle of the first line of the rendered text. */}
      <InfoIcon className="mt-1 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
      <NoteLines text={text} clamp={clamp} className="min-w-0" label={<span className="sr-only">{t("notes.note")}:</span>} />
    </div>
  )
}
