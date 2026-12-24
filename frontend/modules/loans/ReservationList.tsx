import { useState } from "react"
import { useTranslation } from "react-i18next"
import { CalendarClockIcon, HandCoinsIcon, PackageIcon, XIcon } from "lucide-react"

import { Avatar } from "@/components/avatar"
import { Button } from "@/components/ui/button"

import { loanErrorMessage, loansApi, partialBooking, quantityName, type ChecklistAnswer, type Loan, type MissingItem, type Reservation } from "./api"
import { formatDays, today } from "./dates"
import MissingItemsDialog from "./MissingItemsDialog"
import { SelectBox, SelectionBar } from "./Selection"
import { useChecklist } from "./use-checklist"
import { useSelection } from "./use-selection"

// What isn't free, what can be lent out without it, and what was already answered for the checklists.
type PartialBooking = { missing: MissingItem[]; rest: Reservation[]; answers: ChecklistAnswer[] }

type ReservationListProps = {
  reservations: Reservation[]
  onError: (message: string | null) => void
  // Loads the page's lists again after a reservation was cancelled or lent out.
  onChange: () => Promise<void>
}

/** The open reservations of the inventory; the user's own ones can be cancelled, due ones lent out. */
export default function ReservationList({ reservations, onError, onChange }: ReservationListProps) {
  const { t, i18n } = useTranslation()
  const [busy, setBusy] = useState(false)
  // Set while the user is asked whether to lend out only what is there.
  const [partial, setPartial] = useState<PartialBooking | null>(null)
  const selection = useSelection(reservations.filter((reservation) => reservation.can_change))
  const { withChecklist, dialog } = useChecklist()
  const isDue = (reservation: Reservation) => reservation.starts_on <= today()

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

  // One row for each reservation, and one for all of a kit in the place of the first one.
  const rows = new Map<string, Reservation[]>()
  for (const reservation of reservations) {
    const key = reservation.kit_loan === null ? `${reservation.id}` : `kit-${reservation.kit_loan}`
    rows.set(key, [...(rows.get(key) ?? []), reservation])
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
  async function lend(chosen: Reservation[], answers?: ChecklistAnswer[]) {
    setPartial(null)
    const result = answers
      ? await lendAll(chosen, answers)
      : await withChecklist("lend", { entry: chosen.map(({ entry }) => entry) }, "loans.errors.lend", (checklist) => lendAll(chosen, checklist))
    if (!result) return
    if ("missing" in result) setPartial(result)
    else selection.clear()
  }

  async function cancel(chosen: Reservation[]) {
    await (chosen.length === 1 ? loansApi.cancelReservation(chosen[0].id) : loansApi.cancelReservations(chosen.map(({ id }) => id)))
    selection.clear()
  }

  if (reservations.length === 0) {
    return <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("loans.reservations.empty")}</div>
  }

  return (
    <>
      <div className="overflow-hidden rounded-xl border">
        {[...rows].map(([key, group]) => {
          const [reservation] = group
          const name = reservation.kit_name ?? quantityName(reservation)
          const RowIcon = reservation.kit_loan === null ? CalendarClockIcon : PackageIcon
          const who = reservation.is_own
            ? t("loans.reservations.byYou")
            : reservation.reserved_by_name
              ? t("loans.reservations.byName", { name: reservation.reserved_by_name })
              : t("loans.reservations.bySomeone")
          return (
            <div key={key} className="flex flex-wrap items-center justify-between gap-4 border-b p-4 last:border-b-0">
              <div className="flex min-w-0 items-center gap-3">
                {selection.enabled && reservation.can_change
                  ? <SelectBox name={reservation.kit_name ?? reservation.entry_name} checked={group.every((item) => selection.selected.includes(item))} disabled={busy} onChange={(checked) => selection.toggle(group.map(({ id }) => id), checked)} />
                  : <RowIcon className="size-4 shrink-0 text-muted-foreground" />}
                <div className="min-w-0">
                  <p className="truncate font-medium">{name}</p>
                  {reservation.kit_loan !== null && <p className="text-sm break-words text-muted-foreground">{new Intl.ListFormat(i18n.language).format(group.map(quantityName))}</p>}
                  <p className="text-sm text-muted-foreground">{formatDays(i18n.language, reservation.starts_on, reservation.ends_on)} · {!reservation.is_own && reservation.reserved_by_name && <><Avatar name={reservation.reserved_by_name} image={reservation.reserved_by_image} className="size-5 align-middle" /> </>}{who}</p>
                  {reservation.notes && <p className="text-sm break-words text-muted-foreground">{t("loans.notesLabel")}: {reservation.notes}</p>}
                </div>
              </div>
              {reservation.can_change && (
                <div className="flex flex-wrap gap-2">
                  {isDue(reservation) && (
                    <Button type="button" size="sm" disabled={busy} onClick={() => void run(() => lend(group), "loans.errors.lend")}>
                      <HandCoinsIcon />{t("loans.reservations.lend")}
                    </Button>
                  )}
                  <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void run(() => cancel(group), "loans.errors.cancel")}>
                    <XIcon />{t("loans.reservations.cancel")}
                  </Button>
                </div>
              )}
            </div>
          )
        })}
      </div>
      <SelectionBar count={selection.selected.length} disabled={busy} onClear={selection.clear}>
        {selection.selected.every(isDue) && (
          <Button type="button" size="sm" disabled={busy} onClick={() => void run(() => lend(selection.selected), "loans.errors.lend")}>
            <HandCoinsIcon />{t("loans.selection.lendSelected")}
          </Button>
        )}
        <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void run(() => cancel(selection.selected), "loans.errors.cancel")}>
          <XIcon />{t("loans.selection.cancelSelected")}
        </Button>
      </SelectionBar>
      {partial && (
        <MissingItemsDialog missing={partial.missing} rest={partial.rest} busy={busy} onBookRest={() => void run(() => lend(partial.rest, partial.answers), "loans.errors.lend")} onCancel={() => setPartial(null)} />
      )}
      {dialog}
    </>
  )
}
