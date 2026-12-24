import { useState } from "react"
import { useTranslation } from "react-i18next"

import { loanErrorMessage, loansApi, partialBooking, type ChecklistAnswer, type Loan, type MissingItem, type Reservation } from "./api"
import { today } from "./dates"
import MissingItemsDialog from "./MissingItemsDialog"
import { useChecklist } from "./use-checklist"

// What isn't free, what can be lent out without it, and what was already answered for the checklists.
type PartialBooking = { missing: MissingItem[]; rest: Reservation[]; answers: ChecklistAnswer[] }

type Options = {
  onError: (message: string | null) => void
  // Loads the page's lists again after something was changed.
  onChange: () => Promise<void>
  onLent?: () => void
}

/** Whether the user can turn the reservation into a loan today. */
export const canPickUp = (reservation: Reservation) => reservation.can_lend && reservation.starts_on <= today()

/** Lends out reservations after asking what is on the checklists. The dialogs have to be rendered by the caller. */
export function useLendReservations({ onError, onChange, onLent }: Options) {
  const { t, i18n } = useTranslation()
  const [busy, setBusy] = useState(false)
  // Set while the user is asked whether to lend out only what is there.
  const [partial, setPartial] = useState<PartialBooking | null>(null)
  const { withChecklist, dialog } = useChecklist()

  async function run(action: () => Promise<unknown>, fallbackKey: string) {
    setBusy(true)
    onError(null)
    try {
      await action()
      await onChange()
    } catch (reason) {
      onError(loanErrorMessage(t, i18n.language, reason, fallbackKey))
    } finally {
      setBusy(false)
    }
  }

  /** Lends out everything, or nothing: then the result says what could be lent out without the missing items. */
  async function lendAll(chosen: Reservation[], answers: ChecklistAnswer[]): Promise<Loan[] | PartialBooking> {
    try {
      return chosen.length === 1
        ? [await loansApi.lendReservation(chosen[0].id, answers)]
        : await loansApi.lendReservations(chosen.map(({ id }) => id), answers)
    } catch (reason) {
      const remaining = partialBooking(reason, chosen)
      if (!remaining) throw reason
      return { ...remaining, answers: answers.filter(({ entry }) => remaining.rest.some((item) => item.entry === entry)) }
    }
  }

  /** The answers are given if the checklists were already answered. */
  async function lendChosen(chosen: Reservation[], answers?: ChecklistAnswer[]) {
    setPartial(null)
    const result = answers
      ? await lendAll(chosen, answers)
      : await withChecklist("lend", { entry: chosen.map(({ entry }) => entry) }, "loans.errors.lend", (checklist) => lendAll(chosen, checklist))
    if (!result) return
    if ("missing" in result) setPartial(result)
    else onLent?.()
  }

  const lend = (chosen: Reservation[], answers?: ChecklistAnswer[]) => run(() => lendChosen(chosen, answers), "loans.errors.lend")

  const dialogs = (
    <>
      {partial && (
        <MissingItemsDialog missing={partial.missing} rest={partial.rest} busy={busy} onBookRest={() => void lend(partial.rest, partial.answers)} onCancel={() => setPartial(null)} />
      )}
      {dialog}
    </>
  )

  return { busy, run, lend, dialogs }
}
