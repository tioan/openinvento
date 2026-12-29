import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { PlusIcon, XIcon } from "lucide-react"

import { VisitorNote } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { contactInput } from "@/components/visitor-requests/contact"
import ContactFields from "@/components/visitor-requests/ContactFields"
import { confirmDiscard } from "@/components/visitor-requests/discard"
import RequestSent from "@/components/visitor-requests/RequestSent"
import SwitchField from "@/components/visitor-requests/SwitchField"

import { collectionErrorMessage, collectionsApi, publicRequestUrl, refusedItems, type BusyPeriod, type PublicRequestInfo } from "./api"
import BusyCalendar from "./BusyCalendar"
import { addDays } from "./dates"
import { loanRequestStore } from "./loan-request-store"
import { hasOwnPeriods, MAX_ITEMS, overlaps, withoutEntry, type Days, type DraftLine, type RequestDraft } from "./request-draft"
import { labelled } from "./request-items"

// The limits of the backend, see loan_requests.py.
const MAX_DAYS = 90
const MAX_DAYS_AHEAD = 365

type LoanRequestDialogProps = {
  // Of the collection's public link.
  token: string
  // With at least one entry.
  draft: RequestDraft
  // By the entry's id; empty unless the owner shows them.
  busyPeriods: Record<string, BusyPeriod[]>
  info: PublicRequestInfo
  canChooseMore: boolean
  onChange: (draft: RequestDraft) => void
  // Back to the page; the draft stays.
  onChooseMore: () => void
  // Drops the draft.
  onClose: () => void
}

/** A visitor asks to borrow one or more entries, and then gets the private link to the answer. */
export default function LoanRequestDialog({ token, draft, busyPeriods, info, canChooseMore, onChange, onChooseMore, onClose }: LoanRequestDialogProps) {
  const { t, i18n } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  // Of the request, once it is sent.
  const [requestToken, setRequestToken] = useState<string | null>(null)

  const { lines } = draft
  const isSingle = lines.length === 1
  const ownPeriods = hasOwnPeriods(draft)
  const daysOf = (line: DraftLine): Days => ownPeriods ? line : draft
  const taken = lines.filter((line) => overlaps(busyPeriods[line.entry.id], daysOf(line)))
  // For all of them together, a day is taken as soon as one of them isn't free.
  const loadedPeriods = lines.flatMap((line) => busyPeriods[line.entry.id] ?? [])
  const names = (chosen: DraftLine[]) => new Intl.ListFormat(i18n.language).format(chosen.map((line) => labelled(line.entry)))

  const update = (change: Partial<RequestDraft>) => onChange({ ...draft, ...change })
  const updateLine = (id: string, change: Partial<DraftLine>) =>
    update({ lines: lines.map((line) => line.entry.id === id ? { ...line, ...change } : line) })

  function setSamePeriod(samePeriod: boolean) {
    // Start from the common days instead of empty fields.
    const { startsOn, endsOn } = draft
    update({ samePeriod, lines: samePeriod ? lines : lines.map((line) => line.startsOn || line.endsOn ? line : { ...line, startsOn, endsOn }) })
  }

  async function close() {
    if (await confirmDiscard(t, draft)) onClose()
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const contact = contactInput(event.currentTarget, draft)
    setBusy(true)
    setError("")
    try {
      const created = await collectionsApi.askToBorrow(token, {
        items: lines.map((line) => ({
          ...(line.entry.items ? { kit: line.entry.id } : { entry: line.entry.id }), quantity: Number(line.quantity), starts_on: daysOf(line).startsOn, ends_on: daysOf(line).endsOn,
        })),
        needs_everything: draft.needsEverything && !isSingle,
        ...contact,
      })
      setRequestToken(created.token)
    } catch (err) {
      const refused = refusedItems(err).flatMap(({ index }) => lines[index] ?? [])
      const message = collectionErrorMessage(err, t, "collections.errors.request")
      setError(refused.length > 0 && !isSingle ? t("collections.requests.refused", { items: names(refused), reason: message }) : message)
    } finally {
      setBusy(false)
    }
  }

  const quantityField = (line: DraftLine) => line.entry.can_choose_quantity && (
    <Input
      type="number" required min={1} max={9999} value={line.quantity} className={isSingle ? undefined : "w-20"}
      aria-label={isSingle ? undefined : t("collections.requests.quantityOf", { name: labelled(line.entry) })}
      onChange={(event) => updateLine(line.entry.id, { quantity: event.target.value })}
    />
  )

  return (
    // A click next to the dialog must not throw away the form. The link is shown only once, so only "Done" closes it,
    // and nothing does while it is on its way.
    <Dialog open disablePointerDismissal onOpenChange={(open) => { if (!open && !requestToken && !busy) void close() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto" showCloseButton={false}>
        {requestToken ? <RequestSent link={publicRequestUrl(requestToken)} token={requestToken} store={loanRequestStore} onClose={onClose} /> : (
          <>
            <DialogHeader>
              <DialogTitle>{isSingle ? t("collections.requests.askFor", { name: labelled(lines[0].entry) }) : t("collections.requests.askForSeveral", { count: lines.length })}</DialogTitle>
              <DialogDescription>{t("collections.requests.formHint")}</DialogDescription>
            </DialogHeader>
            <form className="grid gap-4 text-sm" onSubmit={submit}>
              {isSingle && <VisitorNote text={lines[0].entry.note} />}
              {!isSingle && (
                <ul className="divide-y rounded-lg border" aria-label={t("visitorRequests.items")}>
                  {lines.map((line) => (
                    <li key={line.entry.id} className="grid gap-3 p-3">
                      <div className="flex items-center gap-2">
                        <span className="min-w-0 flex-1 font-medium break-words">{labelled(line.entry)}</span>
                        {quantityField(line)}
                        <Button type="button" variant="ghost" size="icon" aria-label={t("visitorRequests.removeItem", { name: labelled(line.entry) })} onClick={() => onChange(withoutEntry(draft, line.entry.id))}>
                          <XIcon />
                        </Button>
                      </div>
                      <VisitorNote text={line.entry.note} />
                      {ownPeriods && (
                        <PeriodFields
                          name={labelled(line.entry)} days={line} isTaken={taken.includes(line)}
                          periods={busyPeriods[line.entry.id]} today={info.today} folded onChange={(days) => updateLine(line.entry.id, days)}
                        />
                      )}
                    </li>
                  ))}
                </ul>
              )}
              {canChooseMore && lines.length < MAX_ITEMS && (
                <Button type="button" variant="outline" className="justify-self-start" onClick={onChooseMore}><PlusIcon />{t("collections.requests.chooseMore")}</Button>
              )}
              {!isSingle && <SwitchField checked={draft.samePeriod} onChange={setSamePeriod} label={t("collections.requests.samePeriod")} />}
              {!ownPeriods && (
                <PeriodFields
                  days={draft} isTaken={taken.length > 0} takenNames={isSingle ? undefined : names(taken)}
                  periods={info.period_info === "calendar" && lines.every((line) => line.entry.id in busyPeriods) ? loadedPeriods : undefined}
                  today={info.today} onChange={update}
                />
              )}
              {isSingle && lines[0].entry.can_choose_quantity && (
                <label className="grid gap-1.5">
                  {t("collections.requests.quantity")}
                  {quantityField(lines[0])}
                </label>
              )}
              {!isSingle && (
                <SwitchField checked={draft.needsEverything} onChange={(needsEverything) => update({ needsEverything })} label={t("visitorRequests.needsEverything")}>
                  {t("visitorRequests.needsEverythingHint")}
                </SwitchField>
              )}
              <ContactFields value={draft} onChange={update} />
              <p className="text-muted-foreground">
                {t(info.members_decide ? "collections.requests.privacyMembers" : "collections.requests.privacyOwner")}{" "}
                {t("collections.requests.privacyRetention", { count: info.retention_days })}
              </p>
              {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-destructive" role="alert">{error}</p>}
              <DialogFooter>
                <Button type="button" variant="outline" disabled={busy} onClick={() => void close()}>{t("collections.cancel")}</Button>
                <Button type="submit" disabled={busy || taken.length > 0}>{t("visitorRequests.send")}</Button>
              </DialogFooter>
            </form>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

type PeriodFieldsProps = {
  // Of the entry, if the days are only for this one.
  name?: string
  days: Days
  isTaken: boolean
  // Which entries aren't free, if the days are for several.
  takenNames?: string
  // Shown in a calendar, if there are any.
  periods?: BusyPeriod[]
  today: string
  // Whether the calendar has to be opened first.
  folded?: boolean
  onChange: (days: Days) => void
}

/** The first and last day, with the days on which nothing is free if the owner shows them. */
function PeriodFields({ name, days: { startsOn, endsOn }, isTaken, takenNames, periods, today, folded = false, onChange }: PeriodFieldsProps) {
  const { t } = useTranslation()
  const label = (text: string) => name ? `${text}: ${name}` : undefined
  const calendar = periods && <BusyCalendar periods={periods} startsOn={startsOn} endsOn={endsOn} today={today} />
  return (
    <>
      <div className={name ? "grid grid-cols-1 gap-3 min-[360px]:grid-cols-2" : "grid gap-4 sm:grid-cols-2"}>
        <label className="grid min-w-0 gap-1.5">
          {t("collections.requests.firstDay")}
          <Input
            type="date" required value={startsOn} min={today} max={addDays(today, MAX_DAYS_AHEAD)} aria-label={label(t("collections.requests.firstDay"))}
            onChange={(event) => {
              const first = event.target.value
              onChange({ startsOn: first, endsOn: endsOn && endsOn < first ? first : endsOn })
            }}
          />
        </label>
        <label className="grid min-w-0 gap-1.5">
          {t("collections.requests.lastDay")}
          <Input
            type="date" required value={endsOn} min={startsOn || today} max={startsOn ? addDays(startsOn, MAX_DAYS - 1) : undefined} aria-label={label(t("collections.requests.lastDay"))}
            onChange={(event) => onChange({ startsOn, endsOn: event.target.value })}
          />
        </label>
      </div>
      {isTaken && (
        <p className="text-amber-700 dark:text-amber-400" role="status">
          {takenNames && `${takenNames}: `}{t("collections.requests.daysTaken")}
        </p>
      )}
      {calendar && folded ? (
        <details>
          <summary className="cursor-pointer text-muted-foreground">{t("collections.requests.showCalendar")}</summary>
          <div className="pt-2">{calendar}</div>
        </details>
      ) : calendar}
    </>
  )
}
