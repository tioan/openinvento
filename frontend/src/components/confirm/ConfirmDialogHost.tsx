import { useRef, useState, useSyncExternalStore } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import { answerQuestion, currentQuestion, subscribeToQuestions } from "./confirm"

/**
 * The confirm dialog of the app: shows what `askConfirm` asks, one question at a time. It is on the page once
 * (main.tsx), so a question can come from any page, from inside another dialog and from code outside React.
 */
export default function ConfirmDialogHost() {
  const { t } = useTranslation()
  const pending = useSyncExternalStore(subscribeToQuestions, currentQuestion)
  // The texts stay while the dialog fades out after the answer.
  const [shown, setShown] = useState(pending)
  if (pending && pending !== shown) setShown(pending)
  const cancelButton = useRef<HTMLButtonElement>(null)

  const answer = (confirmed: boolean) => { if (pending) answerQuestion(pending.id, confirmed) }
  const question = (pending ?? shown)?.question
  const paragraphs = question?.text === undefined ? [] : [question.text].flat()

  return (
    // Escape and a click beside the dialog cancel.
    <Dialog open={pending !== null} onOpenChange={(open) => { if (!open) answer(false) }}>
      {question && (
        // A press on Enter must not go ahead by accident: the focus starts on "Cancel", for every question anew.
        <DialogContent key={(pending ?? shown)?.id} role="alertdialog" showCloseButton={false} initialFocus={cancelButton}>
          <DialogHeader>
            <DialogTitle className="leading-snug wrap-anywhere">{question.title}</DialogTitle>
            {/* Without a text the title is all there is to read out. */}
            {paragraphs.length === 0 && !question.items?.length && !question.note
              ? <DialogDescription className="sr-only">{question.title}</DialogDescription>
              : (
                <DialogDescription render={<div />} className="grid gap-2 wrap-anywhere">
                  {paragraphs.map((paragraph, index) => <p key={index}>{paragraph}</p>)}
                  {question.items && question.items.length > 0 && (
                    <ul className="grid list-disc gap-1 pl-5">
                      {question.items.map((item, index) => <li key={index}>{item}</li>)}
                    </ul>
                  )}
                  {question.note && <p>{question.note}</p>}
                </DialogDescription>
              )}
          </DialogHeader>
          <DialogFooter>
            <Button ref={cancelButton} type="button" variant="outline" onClick={() => answer(false)}>{question.cancel ?? t("actions.cancel")}</Button>
            <Button type="button" variant={question.destructive ? "destructive" : "default"} onClick={() => answer(true)}>{question.action}</Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  )
}
