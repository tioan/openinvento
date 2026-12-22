import { useId, useState, type FormEvent, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, CopyIcon, PlusIcon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"

import { collectionErrorMessage, collectionsApi, publicRequestUrl, refusedItems, type BusyPeriod, type PublicRequestInfo } from "./api"
import BusyCalendar from "./BusyCalendar"
import { addDays, today } from "./dates"
import RememberRequest from "./RememberRequest"
import { hasOwnPeriods, MAX_ITEMS, overlaps, withoutEntry, type Days, type DraftLine, type RequestDraft } from "./request-draft"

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
  const names = (chosen: DraftLine[]) => new Intl.ListFormat(i18n.language).format(chosen.map((line) => line.entry.name))

  const update = (change: Partial<RequestDraft>) => onChange({ ...draft, ...change })
  const updateLine = (id: string, change: Partial<DraftLine>) =>
    update({ lines: lines.map((line) => line.entry.id === id ? { ...line, ...change } : line) })

  function setSamePeriod(samePeriod: boolean) {
    // Start from the common days instead of empty fields.
    const { startsOn, endsOn } = draft
    update({ samePeriod, lines: samePeriod ? lines : lines.map((line) => line.startsOn || line.endsOn ? line : { ...line, startsOn, endsOn }) })
  }

  function close() {
    if (isSingle || window.confirm(t("collections.requests.discardConfirm"))) onClose()
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const homepage = String(new FormData(event.currentTarget).get("homepage") ?? "")
    setBusy(true)
    setError("")
    try {
      const created = await collectionsApi.askToBorrow(token, {
        items: lines.map((line) => ({
          ...(line.entry.items ? { kit: line.entry.id } : { entry: line.entry.id }), quantity: Number(line.quantity), starts_on: daysOf(line).startsOn, ends_on: daysOf(line).endsOn,
        })),
        needs_everything: draft.needsEverything && !isSingle,
        name: draft.name.trim(),
        email: draft.email.trim(),
        contact: draft.contact.trim(),
        message: draft.message.trim(),
        homepage,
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
      aria-label={isSingle ? undefined : t("collections.requests.quantityOf", { name: line.entry.name })}
      onChange={(event) => updateLine(line.entry.id, { quantity: event.target.value })}
    />
  )

  return (
    // A click next to the dialog must not throw away the form. The link is shown only once, so only "Done" closes it,
    // and nothing does while it is on its way.
    <Dialog open disablePointerDismissal onOpenChange={(open) => { if (!open && !requestToken && !busy) close() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto" showCloseButton={false}>
        {requestToken ? <RequestSent token={requestToken} onClose={onClose} /> : (
          <>
            <DialogHeader>
              <DialogTitle>{isSingle ? t("collections.requests.askFor", { name: lines[0].entry.name }) : t("collections.requests.askForSeveral", { count: lines.length })}</DialogTitle>
              <DialogDescription>{t("collections.requests.formHint")}</DialogDescription>
            </DialogHeader>
            <form className="grid gap-4 text-sm" onSubmit={submit}>
              {!isSingle && (
                <ul className="divide-y rounded-lg border" aria-label={t("collections.requests.items")}>
                  {lines.map((line) => (
                    <li key={line.entry.id} className="grid gap-3 p-3">
                      <div className="flex items-center gap-2">
                        <span className="min-w-0 flex-1 font-medium break-words">{line.entry.name}</span>
                        {quantityField(line)}
                        <Button type="button" variant="ghost" size="icon" aria-label={t("collections.requests.removeItem", { name: line.entry.name })} onClick={() => onChange(withoutEntry(draft, line.entry.id))}>
                          <XIcon />
                        </Button>
                      </div>
                      {ownPeriods && (
                        <PeriodFields
                          name={line.entry.name} days={line} isTaken={taken.includes(line)}
                          periods={busyPeriods[line.entry.id]} folded onChange={(days) => updateLine(line.entry.id, days)}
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
                  onChange={update}
                />
              )}
              {isSingle && lines[0].entry.can_choose_quantity && (
                <label className="grid gap-1.5">
                  {t("collections.requests.quantity")}
                  {quantityField(lines[0])}
                </label>
              )}
              {!isSingle && (
                <SwitchField checked={draft.needsEverything} onChange={(needsEverything) => update({ needsEverything })} label={t("collections.requests.needsEverything")}>
                  {t("collections.requests.needsEverythingHint")}
                </SwitchField>
              )}
              <label className="grid gap-1.5">
                {t("collections.requests.name")}
                <Input name="name" required maxLength={100} autoComplete="name" value={draft.name} onChange={(event) => update({ name: event.target.value })} />
              </label>
              <label className="grid gap-1.5">
                {t("collections.requests.email")}
                <Input type="email" name="email" required maxLength={254} autoComplete="email" value={draft.email} onChange={(event) => update({ email: event.target.value })} />
              </label>
              <label className="grid gap-1.5">
                {t("collections.requests.contact")}
                <Input name="contact" maxLength={200} value={draft.contact} onChange={(event) => update({ contact: event.target.value })} />
              </label>
              <label className="grid gap-1.5">
                {t("collections.requests.message")}
                <Textarea name="message" maxLength={1000} value={draft.message} onChange={(event) => update({ message: event.target.value })} />
              </label>
              {/* Only bots see and fill in this field. */}
              <input type="text" name="homepage" tabIndex={-1} autoComplete="off" aria-hidden="true" className="hidden" />
              <p className="text-muted-foreground">
                {t(info.members_decide ? "collections.requests.privacyMembers" : "collections.requests.privacyOwner")}{" "}
                {t("collections.requests.privacyRetention", { count: info.retention_days })}
              </p>
              {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-destructive" role="alert">{error}</p>}
              <DialogFooter>
                <Button type="button" variant="outline" disabled={busy} onClick={close}>{t("collections.cancel")}</Button>
                <Button type="submit" disabled={busy || taken.length > 0}>{t("collections.requests.send")}</Button>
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
  // Whether the calendar has to be opened first.
  folded?: boolean
  onChange: (days: Days) => void
}

/** The first and last day, with the days on which nothing is free if the owner shows them. */
function PeriodFields({ name, days: { startsOn, endsOn }, isTaken, takenNames, periods, folded = false, onChange }: PeriodFieldsProps) {
  const { t } = useTranslation()
  const label = (text: string) => name ? `${text}: ${name}` : undefined
  const calendar = periods && <BusyCalendar periods={periods} startsOn={startsOn} endsOn={endsOn} />
  return (
    <>
      <div className={name ? "grid grid-cols-1 gap-3 min-[360px]:grid-cols-2" : "grid gap-4 sm:grid-cols-2"}>
        <label className="grid min-w-0 gap-1.5">
          {t("collections.requests.firstDay")}
          <Input
            type="date" required value={startsOn} min={today()} max={addDays(today(), MAX_DAYS_AHEAD)} aria-label={label(t("collections.requests.firstDay"))}
            onChange={(event) => {
              const first = event.target.value
              onChange({ startsOn: first, endsOn: endsOn && endsOn < first ? first : endsOn })
            }}
          />
        </label>
        <label className="grid min-w-0 gap-1.5">
          {t("collections.requests.lastDay")}
          <Input
            type="date" required value={endsOn} min={startsOn || today()} max={startsOn ? addDays(startsOn, MAX_DAYS - 1) : undefined} aria-label={label(t("collections.requests.lastDay"))}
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

function SwitchField({ checked, onChange, label, children }: { checked: boolean; onChange: (checked: boolean) => void; label: string; children?: ReactNode }) {
  const id = useId()
  return (
    <div className="flex items-start justify-between gap-4">
      <label htmlFor={id}>
        <span className="block font-medium">{label}</span>
        {children && <span className="block text-muted-foreground">{children}</span>}
      </label>
      <Switch id={id} checked={checked} onCheckedChange={onChange} />
    </div>
  )
}

function RequestSent({ token, onClose }: { token: string; onClose: () => void }) {
  const { t } = useTranslation()
  const link = publicRequestUrl(token)
  const [copied, setCopied] = useState(false)

  async function copy() {
    try {
      // Not available without https; the link can still be selected by hand.
      await navigator.clipboard.writeText(link)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t("collections.requests.sent")}</DialogTitle>
        <DialogDescription>{t("collections.requests.sentHint")}</DialogDescription>
      </DialogHeader>
      <div className="flex gap-2">
        <Input readOnly value={link} aria-label={t("collections.requests.link")} onFocus={(event) => event.target.select()} />
        <Button type="button" variant="outline" size="icon" title={t("collections.public.copy")} aria-label={t("collections.public.copy")} onClick={() => void copy()}>
          {copied ? <CheckIcon /> : <CopyIcon />}
        </Button>
      </div>
      <p role="status" className="sr-only">{copied ? t("collections.public.copied") : ""}</p>
      <a href={link} target="_blank" rel="noreferrer" className="justify-self-start text-sm text-primary underline-offset-4 hover:underline">{t("collections.requests.openLink")}</a>
      <RememberRequest token={token} />
      <DialogFooter>
        <Button type="button" onClick={onClose}>{t("collections.requests.done")}</Button>
      </DialogFooter>
    </>
  )
}
