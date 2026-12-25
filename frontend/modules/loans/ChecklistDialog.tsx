import { useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, MessageSquarePlusIcon, TriangleAlertIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

import type { ApplicableChecklist, ChecklistAnswer, ChecklistKind } from "./api"
import ProblemList from "./ProblemList"
import { answersOf, questionsOf, type Draft, type Question } from "./checklists"
import { EMPTY_DRAFT, type ReturnDraft, type ReturnNote } from "./return-notes"
import ReturnNoteFields from "./ReturnNoteFields"

const groupKey = (group: ApplicableChecklist) => `${group.loan ?? group.entry}`

type ChecklistDialogProps = {
  kind: ChecklistKind
  groups: ApplicableChecklist[]
  busy: boolean
  error: string | null
  focusTitle: boolean
  onSubmit: (answers: ChecklistAnswer[], notes: ReturnNote[]) => void
  onCancel: () => void
}

/**
 * Asks what is on the checklists before something is lent out or returned, and warns of open problems. A return can
 * have a note and photos too. On a phone it fills the screen.
 */
export default function ChecklistDialog({ kind, groups, busy, error, focusTitle, onSubmit, onCancel }: ChecklistDialogProps) {
  const { t } = useTranslation()
  const titleRef = useRef<HTMLHeadingElement>(null)
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const [notes, setNotes] = useState<Record<string, ReturnDraft>>({})
  const [openNotes, setOpenNotes] = useState<string[]>([])
  // How many of the notes are reading pictures right now.
  const [readingCount, setReadingCount] = useState(0)
  const [showMissing, setShowMissing] = useState(false)
  const questions = questionsOf(groups)
  const isMissing = ({ key, item }: Question) => item.required && (drafts[key]?.state ?? "open") === "open"
  const openCount = questions.filter((question) => (drafts[question.key]?.state ?? "open") === "open").length

  function update(key: string, change: Partial<Draft>) {
    setDrafts((current) => ({ ...current, [key]: { ...(current[key] ?? { state: "open", note: "" }), ...change } }))
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const missing = questions.findIndex(isMissing)
    if (missing >= 0) {
      setShowMissing(true)
      event.currentTarget.querySelectorAll<HTMLElement>("[data-question]")[missing]?.querySelector<HTMLElement>("input, button")?.focus()
      return
    }
    onSubmit(answersOf(questions, drafts), groups.flatMap((group) => {
      const draft = notes[groupKey(group)] ?? EMPTY_DRAFT
      const note = draft.note.trim()
      return note || draft.photos.length > 0 ? [{ entry: group.entry, loan: group.loan, note, photos: draft.photos }] : []
    }))
  }

  const texts = questions.length > 0
    ? { title: `loans.checklists.dialog.${kind}.title`, description: `loans.checklists.dialog.${kind}.description` }
    : kind === "return"
      ? { title: "loans.returnNote.dialog", description: "loans.returnNote.optional" }
      : { title: "loans.problems.title", description: "loans.problems.lendAnyway" }
  // With nothing else to ask, the fields are what the dialog was opened for.
  const showNote = (group: ApplicableChecklist) => (questions.length === 0 && groups.length === 1) || openNotes.includes(groupKey(group))

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onCancel() }}>
      <DialogContent showCloseButton={false} initialFocus={focusTitle ? titleRef : undefined} className="flex max-h-[85dvh] flex-col max-sm:inset-0 max-sm:h-dvh max-sm:max-h-none max-sm:max-w-none max-sm:translate-0 max-sm:rounded-none sm:max-w-lg">
        <DialogHeader>
          <DialogTitle ref={titleRef} tabIndex={-1} className="outline-none">{t(texts.title)}</DialogTitle>
          <DialogDescription>{t(texts.description)}</DialogDescription>
        </DialogHeader>
        <form className="flex min-h-0 flex-1 flex-col gap-4" onSubmit={handleSubmit}>
          {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-destructive" role="alert">{error}</p>}
          <div className="-mx-4 min-h-0 flex-1 overflow-y-auto px-4">
            {groups.map((group) => (
              <section key={groupKey(group)} className="mb-4 last:mb-0">
                <h3 className="mb-1 font-medium break-words">{group.entry_name}</h3>
                {group.problems.length > 0 && (
                  <div className="mb-2 grid gap-1">
                    {questions.length > 0 && <p>{t("loans.problems.before")}</p>}
                    <ProblemList problems={group.problems} />
                  </div>
                )}
                {group.items.length > 0 && <ul className="divide-y rounded-lg border">
                  {questions.filter((question) => question.group === group).map((question) => (
                    <QuestionRow
                      key={question.key}
                      kind={kind}
                      question={question}
                      draft={drafts[question.key]}
                      missing={showMissing && isMissing(question)}
                      onChange={(change) => update(question.key, change)}
                    />
                  ))}
                </ul>}
                {kind === "return" && (showNote(group) ? (
                  <div className="mt-2">
                    <ReturnNoteFields
                      name={group.entry_name}
                      draft={notes[groupKey(group)] ?? EMPTY_DRAFT}
                      disabled={busy}
                      onChange={(draft) => setNotes((current) => ({ ...current, [groupKey(group)]: draft }))}
                      onReading={(reading) => setReadingCount((count) => count + (reading ? 1 : -1))}
                    />
                  </div>
                ) : (
                  <Button type="button" variant="ghost" className="mt-1 min-h-11" aria-label={t("loans.returnNote.addFor", { name: group.entry_name })} onClick={() => setOpenNotes((current) => [...current, groupKey(group)])}>
                    <MessageSquarePlusIcon />{t("loans.returnNote.add")}
                  </Button>
                ))}
              </section>
            ))}
          </div>
          <DialogFooter className="max-sm:rounded-none">
            {openCount > 0 && <p className="mr-auto self-center text-muted-foreground" role="status">{t("loans.checklists.dialog.open", { count: openCount })}</p>}
            <Button type="button" variant="outline" className="max-sm:min-h-11" disabled={busy} onClick={onCancel}>{t("actions.cancel")}</Button>
            <Button type="submit" className="max-sm:min-h-11" disabled={busy || readingCount > 0}>{t(busy ? "loans.saving" : `loans.checklists.dialog.${kind}.confirm`)}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

type QuestionRowProps = {
  kind: ChecklistKind
  question: Question
  draft: Draft | undefined
  missing: boolean
  onChange: (change: Partial<Draft>) => void
}

function QuestionRow({ kind, question: { item }, draft, missing, onChange }: QuestionRowProps) {
  const { t } = useTranslation()
  const [noteOpened, setNoteOpened] = useState(false)
  const showNote = noteOpened || draft?.state === "problem"

  return (
    <li data-question className="grid gap-1 px-3 py-1">
      <div className="flex items-center gap-2">
        {kind === "lend" ? (
          <label className="flex min-h-11 min-w-0 flex-1 cursor-pointer items-center gap-3">
            <input
              type="checkbox"
              className="size-5 shrink-0"
              checked={draft?.state === "done"}
              aria-invalid={missing}
              onChange={(event) => onChange({ state: event.target.checked ? "done" : "open" })}
            />
            <QuestionText text={item.text} required={item.required} missing={missing} />
          </label>
        ) : (
          <div role="group" aria-label={item.text} className="flex min-h-11 min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1">
            <div className="min-w-32 flex-1"><QuestionText text={item.text} required={item.required} missing={missing} /></div>
            <div className="flex gap-1">
              {(["done", "problem"] as const).map((state) => (
                <Button
                  key={state}
                  type="button"
                  className="min-h-11"
                  variant={draft?.state !== state ? "outline" : state === "problem" ? "destructive" : "default"}
                  aria-pressed={draft?.state === state}
                  onClick={() => onChange({ state: draft?.state === state ? "open" : state })}
                >
                  {state === "problem" ? <TriangleAlertIcon /> : <CheckIcon />}
                  {t(`loans.checklists.states.return.${state}`)}
                </Button>
              ))}
            </div>
          </div>
        )}
        {!showNote && (
          <Button type="button" variant="ghost" size="icon" className="size-11 shrink-0" aria-label={t("loans.checklists.dialog.addNote", { text: item.text })} onClick={() => setNoteOpened(true)}>
            <MessageSquarePlusIcon />
          </Button>
        )}
      </div>
      {showNote && (
        <Input
          className="mb-2"
          autoFocus
          maxLength={500}
          value={draft?.note ?? ""}
          placeholder={t(draft?.state === "problem" ? "loans.checklists.dialog.problemNote" : "loans.checklists.dialog.note")}
          aria-label={t("loans.checklists.dialog.noteFor", { text: item.text })}
          onChange={(event) => onChange({ note: event.target.value })}
        />
      )}
    </li>
  )
}

function QuestionText({ text, required, missing }: { text: string; required: boolean; missing: boolean }) {
  const { t } = useTranslation()
  return (
    <span className="min-w-0 break-words">
      {text}
      {required && (
        <span className={missing ? "block text-xs font-medium text-destructive" : "block text-xs text-muted-foreground"}>
          {t(missing ? "loans.checklists.dialog.missing" : "loans.checklists.required")}
        </span>
      )}
    </span>
  )
}
