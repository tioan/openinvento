import { useState } from "react"
import { useTranslation } from "react-i18next"
import { CalendarClockIcon, HandCoinsIcon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"

import { loanErrorMessage, loansApi, type Reservation } from "./api"
import { formatDays, today } from "./dates"
import { useChecklist } from "./use-checklist"

type ReservationListProps = {
  reservations: Reservation[]
  onError: (message: string | null) => void
  // Loads the page's lists again after a reservation was cancelled or lent out.
  onChange: () => Promise<void>
}

/** The open reservations of the inventory; the user's own ones can be cancelled, due ones lent out. */
export default function ReservationList({ reservations, onError, onChange }: ReservationListProps) {
  const { t, i18n } = useTranslation()
  const [busyId, setBusyId] = useState<number | null>(null)
  const { withChecklist, dialog } = useChecklist()

  async function run(id: number, action: () => Promise<unknown>, fallbackKey: string) {
    setBusyId(id)
    onError(null)
    try {
      await action()
      await onChange()
    } catch (reason) {
      onError(loanErrorMessage(t, i18n.language, reason, fallbackKey))
    } finally {
      setBusyId(null)
    }
  }

  const lend = ({ id, entry }: Reservation) => withChecklist("lend", { entry }, "loans.errors.lend", (checklist) => loansApi.lendReservation(id, checklist))

  if (reservations.length === 0) {
    return <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("loans.reservations.empty")}</div>
  }

  return (
    <div className="overflow-hidden rounded-xl border">
      {reservations.map((reservation) => {
        const isDue = reservation.starts_on <= today()
        const who = reservation.is_own
          ? t("loans.reservations.byYou")
          : reservation.reserved_by_name
            ? t("loans.reservations.byName", { name: reservation.reserved_by_name })
            : t("loans.reservations.bySomeone")
        return (
          <div key={reservation.id} className="flex flex-wrap items-center justify-between gap-4 border-b p-4 last:border-b-0">
            <div className="flex min-w-0 items-center gap-3">
              <CalendarClockIcon className="size-4 shrink-0 text-muted-foreground" />
              <div className="min-w-0">
                <p className="truncate font-medium">{reservation.entry_name}{reservation.quantity > 1 ? ` × ${reservation.quantity}` : ""}</p>
                <p className="text-sm text-muted-foreground">{formatDays(i18n.language, reservation.starts_on, reservation.ends_on)} · {who}</p>
                {reservation.notes && <p className="text-sm break-words text-muted-foreground">{t("loans.notesLabel")}: {reservation.notes}</p>}
              </div>
            </div>
            {reservation.can_change && (
              <div className="flex flex-wrap gap-2">
                {isDue && (
                  <Button type="button" size="sm" disabled={busyId !== null} onClick={() => void run(reservation.id, () => lend(reservation), "loans.errors.lend")}>
                    <HandCoinsIcon />{t("loans.reservations.lend")}
                  </Button>
                )}
                <Button type="button" variant="outline" size="sm" disabled={busyId !== null} onClick={() => void run(reservation.id, () => loansApi.cancelReservation(reservation.id), "loans.errors.cancel")}>
                  <XIcon />{t("loans.reservations.cancel")}
                </Button>
              </div>
            )}
          </div>
        )
      })}
      {dialog}
    </div>
  )
}
