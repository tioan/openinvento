import { useRef, useState } from "react"
import { useTranslation } from "react-i18next"

import { ApiError } from "@/utils/api/base"

import { loanErrorMessage, loansApi, type ApplicableChecklist, type ChecklistAnswer, type ChecklistKind, type ChecklistTarget } from "./api"
import ChecklistDialog from "./ChecklistDialog"
import type { ReturnNote } from "./return-notes"

type Pending = {
  kind: ChecklistKind
  target: ChecklistTarget
  groups: ApplicableChecklist[]
  // Sends the answers and finishes withChecklist().
  submit: (answers: ChecklistAnswer[], notes: ReturnNote[]) => Promise<void>
  cancel: () => void
}

const OUTDATED = ["checklist_changed", "checklist_incomplete"]

function isOutdated(reason: unknown) {
  return reason instanceof ApiError && OUTDATED.includes((reason.payload as { code?: string } | null)?.code ?? "")
}

/**
 * Runs an action after asking what is on the checklists for it. The dialog has to be rendered by the caller.
 * Without a checklist the action runs at once, unless a return has to ask for a note, because includeAll is set or
 * the inventory wants it. Only what has a note or photos is in notes. The result is null if the user cancelled.
 * With focusTitle, the title gets the focus: a barcode scanner types into what has it, and its Enter would submit.
 */
export function useChecklist(focusTitle = false) {
  const { t, i18n } = useTranslation()
  const [pending, setPending] = useState<Pending | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const running = useRef(false)

  // There is only one dialog. A second action while the first one isn't finished counts as cancelled.
  async function withChecklist<T>(...args: Parameters<typeof ask<T>>): Promise<T | null> {
    if (running.current) return null
    running.current = true
    try {
      return await ask(...args)
    } finally {
      running.current = false
    }
  }

  async function ask<T>(
    kind: ChecklistKind, target: ChecklistTarget, fallbackKey: string,
    action: (answers: ChecklistAnswer[], notes: ReturnNote[]) => Promise<T>, includeAll = false,
  ): Promise<T | null> {
    const groups = await loansApi.applicableChecklists(kind, target, includeAll)
    if (groups.length === 0) return action([], [])
    setError(null)
    return new Promise<T | null>((resolve) => {
      setPending({
        kind,
        target,
        groups,
        cancel: () => {
          setPending(null)
          resolve(null)
        },
        // An error keeps the dialog open, so nothing that was answered gets lost.
        submit: async (answers, notes) => {
          setBusy(true)
          setError(null)
          try {
            const result = await action(answers, notes)
            setPending(null)
            resolve(result)
          } catch (reason) {
            setError(loanErrorMessage(t, i18n.language, reason, fallbackKey))
            if (isOutdated(reason)) {
              // All of them, so a note stays even where the list is gone now.
              const current = await loansApi.applicableChecklists(kind, target, true).catch(() => null)
              if (current) setPending((dialog) => dialog && { ...dialog, groups: current })
            }
          } finally {
            setBusy(false)
          }
        },
      })
    })
  }

  const dialog = pending && (
    <ChecklistDialog focusTitle={focusTitle} kind={pending.kind} groups={pending.groups} busy={busy} error={error} onSubmit={(answers, notes) => void pending.submit(answers, notes)} onCancel={pending.cancel} />
  )
  return { withChecklist, dialog }
}
