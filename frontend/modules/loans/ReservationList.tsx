import { useTranslation } from "react-i18next"
import { CalendarClockIcon, HandCoinsIcon, PackageIcon, XIcon } from "lucide-react"

import { Avatar } from "@/components/avatar"
import { Button } from "@/components/ui/button"

import { loansApi, quantityName, type Reservation } from "./api"
import { formatDays } from "./dates"
import { SelectBox, SelectionBar } from "./Selection"
import { canPickUp, useLendReservations } from "./use-lend-reservations"
import { useSelection } from "./use-selection"

type ReservationListProps = {
  reservations: Reservation[]
  onError: (message: string | null) => void
  // Loads the page's lists again after a reservation was cancelled or lent out.
  onChange: () => Promise<void>
}

/** The open reservations of the inventory. The server says which ones the user can cancel, and which ones pick up. */
export default function ReservationList({ reservations, onError, onChange }: ReservationListProps) {
  const { t, i18n } = useTranslation()
  // One that comes from a request can be handed out by people who may not cancel it.
  const selection = useSelection(reservations.filter((reservation) => reservation.can_change || canPickUp(reservation)))
  const { busy, run, lend, dialogs } = useLendReservations({ onError, onChange, onLent: selection.clear })

  // One row for each reservation, and one for all of a kit in the place of the first one.
  const rows = new Map<string, Reservation[]>()
  for (const reservation of reservations) {
    const key = reservation.kit_loan === null ? `${reservation.id}` : `kit-${reservation.kit_loan}`
    rows.set(key, [...(rows.get(key) ?? []), reservation])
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
          // A kit is lent out as a whole.
          const lendable = group.every((item) => item.lendable)
          const who = reservation.is_own
            ? t("loans.reservations.byYou")
            : reservation.reserved_by_name
              ? t("loans.reservations.byName", { name: reservation.reserved_by_name })
              : t("loans.reservations.bySomeone")
          return (
            <div key={key} className="flex flex-wrap items-center justify-between gap-4 border-b p-4 last:border-b-0">
              <div className="flex min-w-0 items-center gap-3">
                {selection.enabled && (reservation.can_change || canPickUp(reservation))
                  ? <SelectBox name={reservation.kit_name ?? reservation.entry_name} checked={group.every((item) => selection.selected.includes(item))} disabled={busy} onChange={(checked) => selection.toggle(group.map(({ id }) => id), checked)} />
                  : <RowIcon className="size-4 shrink-0 text-muted-foreground" />}
                <div className="min-w-0">
                  <p className="truncate font-medium">{name}</p>
                  {reservation.kit_loan !== null && <p className="text-sm break-words text-muted-foreground">{new Intl.ListFormat(i18n.language).format(group.map(quantityName))}</p>}
                  <p className="text-sm text-muted-foreground">{formatDays(i18n.language, reservation.starts_on, reservation.ends_on)} · {!reservation.is_own && reservation.reserved_by_name && <><Avatar name={reservation.reserved_by_name} image={reservation.reserved_by_image} className="size-5 align-middle" /> </>}{who}</p>
                  {reservation.notes && <p className="text-sm break-words text-muted-foreground">{t("loans.notesLabel")}: {reservation.notes}</p>}
                  {!lendable && <p className="text-sm text-amber-700 dark:text-amber-400">{t("loans.lendable.notLendable")}</p>}
                </div>
              </div>
              {(reservation.can_change || (lendable && canPickUp(reservation))) && (
                <div className="flex flex-wrap gap-2">
                  {lendable && canPickUp(reservation) && (
                    <Button type="button" size="sm" className="h-auto min-h-8 whitespace-normal" disabled={busy} onClick={() => void lend(group)}>
                      <HandCoinsIcon />{reservation.hands_out ? t("loans.requests.handOut", { name: reservation.reserved_by_name }) : t("loans.reservations.lend")}
                    </Button>
                  )}
                  {reservation.can_change && (
                    <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void run(() => cancel(group), "loans.errors.cancel")}>
                      <XIcon />{t("loans.reservations.cancel")}
                    </Button>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </div>
      <SelectionBar count={selection.selected.length} disabled={busy} onClear={selection.clear}>
        {selection.selected.every(canPickUp) && (
          <Button type="button" size="sm" disabled={busy} onClick={() => void lend(selection.selected)}>
            <HandCoinsIcon />{t("loans.selection.lendSelected")}
          </Button>
        )}
        {selection.selected.every((reservation) => reservation.can_change) && (
          <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void run(() => cancel(selection.selected), "loans.errors.cancel")}>
            <XIcon />{t("loans.selection.cancelSelected")}
          </Button>
        )}
      </SelectionBar>
      {dialogs}
    </>
  )
}
