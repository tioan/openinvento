import { useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, HandCoinsIcon, Trash2Icon, XIcon } from "lucide-react"

import { Avatar } from "@/components/avatar"
import DecisionDialog from "@/components/visitor-requests/DecisionDialog"
import { canAccept, nameWithQuantity, requestState, type NotFree, type RequestTexts } from "@/components/visitor-requests/decisions"
import FreeHint from "@/components/visitor-requests/FreeHint"
import { Button } from "@/components/ui/button"

import { loanErrorMessage, loansApi, notFreeOf, type RequestState, type Reservation, type ReservationRequest } from "./api"
import { formatDays, today } from "./dates"
import { canPickUp, useLendReservations } from "./use-lend-reservations"

type RequestListProps = {
  requests: ReservationRequest[]
  // Shows what is answered already only on demand.
  foldAnswered?: boolean
  // Those of the inventory, to lend out what was accepted.
  reservations: Reservation[]
  onError: (message: string | null) => void
  // Loads the page's lists again after something was changed.
  onChange: () => Promise<void>
}

const TEXTS: RequestTexts = {
  prefix: "loans.requests",
  answerLabel: "loans.requests.answerLabel",
  notBookable: "loans.errors.codes.loan_request_not_bookable",
}

const FINISHED: RequestState[] = ["declined", "returned", "cancelled", "expired"]

/** What members without the right to lend ask for: their own requests, or those of others to decide on. */
export default function RequestList({ requests, foldAnswered = false, reservations, onError, onChange }: RequestListProps) {
  const { t, i18n } = useTranslation()
  const [decision, setDecision] = useState<{ request: ReservationRequest; accept: boolean } | null>(null)
  const { busy, run, lend, dialogs } = useLendReservations({ onError, onChange })

  async function decide({ id, items, inventory }: ReservationRequest, accept: boolean, chosen: number[], answer: string, handOut: boolean): Promise<NotFree[]> {
    onError(null)
    try {
      if (!accept) {
        await loansApi.declineRequest(id, answer)
        return []
      }
      const accepted = await loansApi.acceptRequest(id, chosen, answer)
      // After this dialog, because lending asks what is on the checklists in one of its own.
      if (handOut) void handOutNow(inventory, accepted)
      return []
    } catch (reason) {
      const notFree = notFreeOf(reason, chosen.flatMap((chosenId) => items.filter((item) => item.id === chosenId)))
      if (notFree.length === 0) throw reason
      return notFree
    } finally {
      // Also after an error: somebody else may have answered, or the days are taken now.
      void onChange()
    }
  }

  async function handOutNow(inventory: string, { items }: ReservationRequest) {
    const ids = items.flatMap((item) => item.reservations)
    let made: Reservation[]
    try {
      made = (await loansApi.listReservations(inventory)).filter((reservation) => ids.includes(reservation.id) && canPickUp(reservation))
    } catch {
      onError(t("loans.errors.lend"))
      return
    }
    if (made.length > 0) await lend(made)
  }

  function remove(request: ReservationRequest) {
    if (request.state === "open" && !window.confirm(t("loans.requests.withdrawConfirm"))) return
    void run(() => loansApi.removeRequest(request.id), "loans.errors.removeRequest")
  }

  const waiting = foldAnswered ? requests.filter((request) => request.state === "open") : requests
  const answered = requests.filter((request) => !waiting.includes(request))

  function rows(shown: ReservationRequest[]) {
    return (
      <ul className="overflow-hidden rounded-xl border">
        {shown.map((request) => {
          const single = request.items.length === 1 ? request.items[0] : null
          const state = requestState(request)
          const booked = request.is_own ? reservations.filter(({ id }) => request.items.some((item) => item.reservations.includes(id))) : []
          const ready = booked.filter(canPickUp)
          return (
            <li key={request.id} className="grid gap-3 border-b p-4 text-sm last:border-b-0">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <p className="min-w-0 text-base font-medium break-words">{single ? nameWithQuantity(single) : t("visitorRequests.itemCount", { count: request.items.length })}</p>
                <p className={state === "open" ? "font-medium text-primary" : "text-muted-foreground"}>{t(`loans.requests.state.${state}`)}</p>
              </div>
              <div className="grid gap-1 break-words">
                <p>
                  {formatDays(i18n.language, request.starts_on, request.ends_on)}
                  {!request.is_own && <> · <Avatar name={request.requested_by_name} image={request.requested_by_image} className="size-5 align-middle" /> {t("loans.requests.byName", { name: request.requested_by_name })}</>}
                </p>
                {single && request.can_decide && <FreeHint item={single} texts={TEXTS} />}
              </div>
              {!single && (
                <ul className="divide-y rounded-lg border">
                  {request.items.map((item) => (
                    <li key={item.id} className="grid gap-1 p-3">
                      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                        <p className="min-w-0 font-medium break-words">{nameWithQuantity(item)}</p>
                        {request.state !== "open" && <p className="text-muted-foreground">{t(`loans.requests.state.${item.state}`)}</p>}
                      </div>
                      {request.can_decide && <FreeHint item={item} texts={TEXTS} />}
                    </li>
                  ))}
                </ul>
              )}
              {request.needs_everything && request.state === "open" && <p className="font-medium">{t(request.can_decide ? "visitorRequests.needsEverythingNote" : "visitorRequests.page.needsEverything")}</p>}
              {request.message && <p className="break-words whitespace-pre-line text-muted-foreground">{request.message}</p>}
              {request.answer && <p className="break-words whitespace-pre-line"><span className="text-muted-foreground">{t("visitorRequests.yourAnswer")}</span> {request.answer}</p>}
              {booked.some((reservation) => !reservation.lendable) && <p className="text-amber-700 dark:text-amber-400">{t("loans.lendable.notLendable")}</p>}
              {booked.length > 0 && !booked.some((reservation) => reservation.can_lend || !reservation.lendable) && <p className="text-muted-foreground">{t("loans.requests.editorHandsOut")}</p>}
              <div className="flex flex-wrap gap-2 empty:hidden">
                {request.can_decide && (
                  <>
                    <Button type="button" size="sm" disabled={busy || !canAccept(request.items, request.needs_everything)} onClick={() => setDecision({ request, accept: true })}><CheckIcon />{t("visitorRequests.accept")}</Button>
                    <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => setDecision({ request, accept: false })}><XIcon />{t("visitorRequests.decline")}</Button>
                  </>
                )}
                {ready.length > 0 && (
                  <Button type="button" size="sm" disabled={busy} onClick={() => void lend(ready)}><HandCoinsIcon />{t("loans.reservations.lend")}</Button>
                )}
                {request.is_own && request.state === "open" && (
                  <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => remove(request)}><XIcon />{t("visitorRequests.withdraw")}</Button>
                )}
                {request.is_own && FINISHED.includes(request.state) && (
                  <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => remove(request)}><Trash2Icon />{t("visitorRequests.forget")}</Button>
                )}
              </div>
            </li>
          )
        })}
      </ul>
    )
  }

  return (
    <>
      {waiting.length > 0 && rows(waiting)}
      {answered.length > 0 && (
        <details>
          <summary className="min-h-8 cursor-pointer text-sm text-muted-foreground">{t("loans.requests.answered", { count: answered.length })}</summary>
          <div className="pt-3">{rows(answered)}</div>
        </details>
      )}
      {decision && (
        <DecisionDialog
          name={decision.request.requested_by_name}
          items={decision.request.items}
          needsEverything={decision.request.needs_everything}
          accept={decision.accept}
          texts={TEXTS}
          handOutLabel={!decision.request.is_own && decision.request.starts_on <= today() ? t("loans.requests.acceptAndHandOut") : undefined}
          onDecide={(chosen, answer, handOut) => decide(decision.request, decision.accept, chosen, answer, handOut)}
          errorMessage={(reason) => loanErrorMessage(t, i18n.language, reason, "loans.errors.decide")}
          onClose={() => setDecision(null)}
        />
      )}
      {dialogs}
    </>
  )
}
