import { useTranslation } from "react-i18next"

import type { ScanActionResult } from "@/slots/slot-manager"
import type { CodeLookupMatch } from "@/utils/api/inventory"
import { isUnanswered } from "@/utils/scan-actions"

import { announceLoans, loanErrorMessage, loansApi, quantityName, type EntryLoan, type EntryLoans, type Reservation } from "./api"
import { formatDays, today } from "./dates"
import { addPhotos } from "./return-notes"
import { useChecklist } from "./use-checklist"

export type LendValues = { dueAt: string; notes: string }

export type AskValues = { startsOn: string; endsOn: string; message: string }

export const isLendable = (entry: CodeLookupMatch) => entry.type === "article" || entry.type === "box"

/** The loans the user may return: their own, and with a role that may edit also those of others. */
export const returnable = ({ loans }: EntryLoans) => loans.filter((loan) => loan.can_change)

/** The reservations the user can pick up today, or hand out to the member who asked for it. */
export const waiting = ({ reservations }: EntryLoans, inventory: string) =>
  reservations.filter((reservation) => reservation.can_lend && reservation.starts_on <= today(inventory))

/**
 * Lends out and returns a scanned entry. Each step first asks what is on the checklists, in the dialog that has to be
 * rendered. The result is null if the person cancelled that; an error is thrown, errorMessage() has the text for it.
 */
export function useEntryLoans(entry: CodeLookupMatch) {
  const { t, i18n } = useTranslation()
  const { withChecklist, dialog } = useChecklist(true)
  const formatDay = (day: string) => formatDays(i18n.language, day.slice(0, 10), day.slice(0, 10))
  const lentText = (quantity: number, dueAt: string | null) =>
    t(dueAt ? "loans.scan.lentUntil" : "loans.scan.lent", { name: quantityName({ entry_name: entry.name, quantity }), date: dueAt ? formatDay(dueAt) : "" })

  async function lend({ dueAt, notes }: LendValues, quantity: number): Promise<ScanActionResult | null> {
    const loan = await withChecklist("lend", { entry: entry.uuid }, "loans.errors.create", (checklist) => loansApi.create({
      entry: entry.uuid, quantity, due_at: dueAt ? new Date(dueAt).toISOString() : null, notes, checklist, only_free: true,
    }))
    if (!loan) return null
    announceLoans(entry.uuid)
    return {
      text: lentText(quantity, dueAt),
      undo: async () => {
        // Once it is back, deleting it would also delete the note and the photos of the return.
        const { loans } = await loansApi.ofEntry(entry.uuid)
        if (!loans.some(({ id }) => id === loan.id)) throw new Error(t("loans.scan.returnedMeanwhile"))
        await loansApi.delete(loan.id)
        announceLoans(entry.uuid)
      },
    }
  }

  /** Can't be undone: deleting the loan would delete the reservation too. */
  async function pickUp({ id }: Reservation): Promise<ScanActionResult | null> {
    const loan = await withChecklist("lend", { entry: entry.uuid }, "loans.errors.lend", (checklist) => loansApi.lendReservation(id, checklist))
    if (!loan) return null
    announceLoans(entry.uuid)
    return { text: lentText(loan.quantity, loan.due_at) }
  }

  /** Asks whoever decides. Withdrawing it is the way to undo it. */
  async function ask({ startsOn, endsOn, message }: AskValues, quantity: number): Promise<ScanActionResult> {
    const { id } = await loansApi.ask({
      inventory: entry.inventory.uuid, items: [{ entry: entry.uuid, quantity }], kits: [],
      starts_on: startsOn, ends_on: endsOn, message, needs_everything: false,
    })
    announceLoans(entry.uuid)
    return {
      text: t("loans.scan.asked", { name: quantityName({ entry_name: entry.name, quantity }), days: formatDays(i18n.language, startsOn, endsOn) }),
      undo: async () => {
        await loansApi.removeRequest(id)
        announceLoans(entry.uuid)
      },
    }
  }

  async function giveBack({ id, quantity }: EntryLoan, withNote: boolean): Promise<ScanActionResult | null> {
    const result = await withChecklist("return", { entry: entry.uuid }, "loans.errors.return", async (answers, notes) =>
      addPhotos([await loansApi.return(id, answers, notes)], notes), withNote)
    if (!result) return null
    announceLoans(entry.uuid)
    const text = t("loans.scan.returned", { name: quantityName({ entry_name: entry.name, quantity }) })
    return { text: result.failed ? `${text}. ${t("loans.errors.photos")}` : text }
  }

  const errorMessage = (reason: unknown, fallbackKey: string) => isUnanswered(reason)
    ? t("scanActions.errors.noAnswer")
    : loanErrorMessage(t, i18n.language, reason, fallbackKey)

  return { lend, pickUp, ask, giveBack, errorMessage, formatDay, dialog }
}
