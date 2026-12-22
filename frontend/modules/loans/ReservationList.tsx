import { useState } from "react"
import { useTranslation } from "react-i18next"
import { CalendarClockIcon, HandCoinsIcon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"

import { loanErrorMessage, loansApi, missingItems, type MissingItem, type Reservation } from "./api"
import { formatDays, today } from "./dates"
import MissingItemsDialog from "./MissingItemsDialog"
import { SelectBox, SelectionBar } from "./Selection"
import { useSelection } from "./use-selection"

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
  const [partial, setPartial] = useState<{ missing: MissingItem[]; rest: Reservation[] } | null>(null)
  const selection = useSelection(reservations.filter((reservation) => reservation.can_change))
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

  async function lendSelected(chosen: Reservation[]) {
    try {
      await loansApi.lendReservations(chosen.map((reservation) => reservation.id))
    } catch (reason) {
      const missing = missingItems(reason)
      const rest = chosen.filter((_, index) => !missing.some((item) => item.index === index))
      if (missing.length > 0 && rest.length > 0) {
        setPartial({ missing, rest })
        return
      }
      setPartial(null)
      throw reason
    }
    setPartial(null)
    selection.clear()
  }

  async function cancelSelected() {
    await loansApi.cancelReservations(selection.selected.map((reservation) => reservation.id))
    selection.clear()
  }

  if (reservations.length === 0) {
    return <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("loans.reservations.empty")}</div>
  }

  return (
    <>
      <div className="overflow-hidden rounded-xl border">
        {reservations.map((reservation) => {
          const who = reservation.is_own
            ? t("loans.reservations.byYou")
            : reservation.reserved_by_name
              ? t("loans.reservations.byName", { name: reservation.reserved_by_name })
              : t("loans.reservations.bySomeone")
          return (
            <div key={reservation.id} className="flex flex-wrap items-center justify-between gap-4 border-b p-4 last:border-b-0">
              <div className="flex min-w-0 items-center gap-3">
                {selection.enabled && reservation.can_change
                  ? <SelectBox name={reservation.entry_name} checked={selection.selected.includes(reservation)} disabled={busy} onChange={(checked) => selection.toggle(reservation.id, checked)} />
                  : <CalendarClockIcon className="size-4 shrink-0 text-muted-foreground" />}
                <div className="min-w-0">
                  <p className="truncate font-medium">{reservation.entry_name}{reservation.quantity > 1 ? ` × ${reservation.quantity}` : ""}</p>
                  <p className="text-sm text-muted-foreground">{formatDays(i18n.language, reservation.starts_on, reservation.ends_on)} · {who}</p>
                  {reservation.notes && <p className="text-sm break-words text-muted-foreground">{t("loans.notesLabel")}: {reservation.notes}</p>}
                </div>
              </div>
              {reservation.can_change && (
                <div className="flex flex-wrap gap-2">
                  {isDue(reservation) && (
                    <Button type="button" size="sm" disabled={busy} onClick={() => void run(() => loansApi.lendReservation(reservation.id), "loans.errors.lend")}>
                      <HandCoinsIcon />{t("loans.reservations.lend")}
                    </Button>
                  )}
                  <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void run(() => loansApi.cancelReservation(reservation.id), "loans.errors.cancel")}>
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
          <Button type="button" size="sm" disabled={busy} onClick={() => void run(() => lendSelected(selection.selected), "loans.errors.lend")}>
            <HandCoinsIcon />{t("loans.selection.lendSelected")}
          </Button>
        )}
        <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void run(cancelSelected, "loans.errors.cancel")}>
          <XIcon />{t("loans.selection.cancelSelected")}
        </Button>
      </SelectionBar>
      {partial && (
        <MissingItemsDialog missing={partial.missing} rest={partial.rest} busy={busy} onBookRest={() => void run(() => lendSelected(partial.rest), "loans.errors.lend")} onCancel={() => setPartial(null)} />
      )}
    </>
  )
}
