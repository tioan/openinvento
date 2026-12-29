import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { ArchiveIcon, CalendarDaysIcon, PackageIcon, HandCoinsIcon, ListChecksIcon, MessageSquarePlusIcon, RotateCcwIcon, SettingsIcon } from "lucide-react"

import Choice from "@/components/choice"
import { Button, buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { Input } from "@/components/ui/input"
import { MarkdownContent } from "@/components/ui/markdown-content"
import { MarkdownEditor } from "@/components/ui/markdown-editor"
import { Textarea } from "@/components/ui/textarea"
import SwitchField from "@/components/visitor-requests/SwitchField"
import { useAddressChoice } from "@/hooks/use-address-choice"
import { useCan } from "@/hooks/use-can"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { inventoryApi, type Article, type Box } from "@/utils/api/inventory"
import { loanErrorMessage, loansApi, partialBooking, severalPayload, type ChecklistAnswer, type ChecklistTarget, type ItemLine, type Kit, type LendingNotes, type Loan, type MissingItem, type Problem, type Reservation, type ReservationRequest } from "./api"
import { formatDueDate, today } from "./dates"
import ItemLines from "./ItemLines"
import KitLoanGroup from "./KitLoanGroup"
import LoanChecks from "./LoanChecks"
import MissingItemsDialog from "./MissingItemsDialog"
import ProblemList from "./ProblemList"
import RequestList from "./RequestList"
import ReservationList from "./ReservationList"
import { addPhotos, type ReturnNote } from "./return-notes"
import ReturnNoteDialog from "./ReturnNoteDialog"
import ReturnNoteView from "./ReturnNoteView"
import { SelectBox, SelectionBar } from "./Selection"
import { SETTINGS_PATH } from "./settings"
import { useChecklist } from "./use-checklist"
import { useSelection } from "./use-selection"

// How many items and kits the backend takes in one step, see serializers.py.
const MAX_LINES = 20

const isKit = (line: ItemLine) => line.entry_type === "kit"

/** The lists below the form, in the order of their buttons. The own loans are the start and have no name in the address. */
const LISTS = ["loans", "own-requests", "requests", "problems", "reservations"] as const
type LoanList = (typeof LISTS)[number]
const LIST_TITLES: Record<LoanList, string> = {
  loans: "loans.history", "own-requests": "loans.requests.own", requests: "loans.requests.title", problems: "loans.problems.title", reservations: "loans.reservations.title",
}
const MODES = ["lend", "reserve"] as const
// The list that shows what the form has just booked.
const LIST_OF_MODE = { lend: "loans", reserve: "reservations", ask: "own-requests" } as const

/** How many rows a list has: all loans or reservations of a kit share one. */
const rowCount = (items: { id: number; kit_loan: number | null }[]) => new Set(items.map((item) => item.kit_loan === null ? `one-${item.id}` : `kit-${item.kit_loan}`)).size
const isWaiting = (request: ReservationRequest) => request.state === "open"

// What isn't free, what can be booked without it, and what was already answered for the checklists.
type PartialBooking = { missing: MissingItem[]; rest: ItemLine[]; answers: ChecklistAnswer[] }

export default function LoansPage() {
  const { selectedInventoryUuid } = useSelectedInventory()
  // A new page per inventory, so the form never offers the entries of another one.
  return <InventoryLoans key={selectedInventoryUuid ?? ""} inventory={selectedInventoryUuid} />
}

function InventoryLoans({ inventory }: { inventory: string | null }) {
  const { t, i18n } = useTranslation()
  const canBorrow = useCan("borrow", inventory)
  const canEdit = useCan("edit", inventory)
  const isAdmin = useCan("admin", inventory)
  // Whoever may not lend asks somebody who decides, if the inventory allows it.
  const mustAsk = useCan("read", inventory) && !canBorrow
  const [canAsk, setCanAsk] = useState(false)
  const [chosenMode, setMode] = useState<(typeof MODES)[number]>("lend")
  const mode = canBorrow ? chosenMode : "ask"
  const [requests, setRequests] = useState<ReservationRequest[]>([])
  const [message, setMessage] = useState("")
  const [needsEverything, setNeedsEverything] = useState(false)
  const [reservations, setReservations] = useState<Reservation[]>([])
  const [problems, setProblems] = useState<Problem[]>([])
  const [startsOn, setStartsOn] = useState("")
  const [endsOn, setEndsOn] = useState("")
  const [articles, setArticles] = useState<Article[]>([])
  const [boxes, setBoxes] = useState<Box[]>([])
  const [kits, setKits] = useState<Kit[]>([])
  // What to know about borrowing an entry, by its uuid.
  const [lendingNotes, setLendingNotes] = useState(new Map<string, LendingNotes>())
  const [loans, setLoans] = useState<Loan[]>([])
  const [lines, setLines] = useState<ItemLine[]>([])
  // Set while the user is asked whether to go on without the items that aren't free.
  const [partial, setPartial] = useState<PartialBooking | null>(null)
  const [dueAt, setDueAt] = useState("")
  const [notes, setNotes] = useState("")
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [returningId, setReturningId] = useState<number | null>(null)
  const [returningSelected, setReturningSelected] = useState(false)
  // The returned loan whose note and photos are being changed.
  const [notedId, setNotedId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { withChecklist, dialog } = useChecklist()
  const openLoans = loans.filter((loan) => loan.returned_at === null)
  const selection = useSelection(openLoans)
  const ownRequests = requests.filter((request) => request.is_own)
  const otherRequests = requests.filter((request) => !request.is_own)
  const noted = loans.find((loan) => loan.id === notedId)
  const busy = saving || returningId !== null || returningSelected
  // What is still open in each list, as the number on its button.
  const openRows: Record<LoanList, number> = {
    loans: rowCount(openLoans), "own-requests": ownRequests.filter(isWaiting).length, requests: otherRequests.filter(isWaiting).length,
    problems: problems.length, reservations: rowCount(reservations),
  }
  const filled: Record<LoanList, boolean> = {
    loans: true, "own-requests": ownRequests.length > 0, requests: otherRequests.length > 0, problems: problems.length > 0, reservations: reservations.length > 0,
  }
  // A list with nothing in it is not offered. The own loans always are: they are where the page starts.
  const lists = LISTS.filter((name) => filled[name])
  const [list, openList] = useAddressChoice("view", lists, "loans")

  const itemNames = useMemo(() => new Map([
    ...articles.map((article) => [`article:${article.uuid}`, article.name] as const),
    ...boxes.map((box) => [`box:${box.uuid}`, box.name] as const),
  ]), [articles, boxes])

  // State is set only when the requests settle, never synchronously in the effect. The page starts in the
  // loading state, and later reloads keep showing the current list until the new one arrives.
  const latestLoad = useRef(0)
  const load = useCallback(() => {
    const thisLoad = ++latestLoad.current
    return Promise.allSettled([
      loansApi.list(),
      Promise.all([
        inventoryApi.listArticles(), inventoryApi.listBoxes(), inventory ? loansApi.listKits(inventory) : [],
        // Without the notes, everything can still be lent out.
        inventory ? loansApi.listNotes(inventory).catch(() => []) : [],
      ]),
      inventory ? loansApi.listReservations(inventory) : [],
      inventory ? loansApi.listProblems({ inventory }) : [],
      inventory ? loansApi.listRequests(inventory) : [],
    ]).then(([loanResult, inventoryResult, reservationResult, problemResult, requestResult]) => {
      // A newer load has started, for example after the next problem was resolved.
      if (thisLoad !== latestLoad.current) return
      let nextError: string | null = null
      if (loanResult.status === "fulfilled") {
        setLoans(loanResult.value)
      } else {
        nextError = t("loans.errors.load")
      }
      if (inventoryResult.status === "fulfilled") {
        setArticles(inventoryResult.value[0])
        setBoxes(inventoryResult.value[1])
        setKits(inventoryResult.value[2])
        setLendingNotes(new Map(inventoryResult.value[3].map((note) => [note.entry, note])))
      } else if (loanResult.status === "fulfilled") {
        nextError = t("loans.errors.inventoryLoad")
      }
      if (reservationResult.status === "fulfilled") {
        setReservations(reservationResult.value)
      } else {
        nextError ??= t("loans.errors.loadReservations")
      }
      if (problemResult.status === "fulfilled") {
        setProblems(problemResult.value)
      } else {
        nextError ??= t("loans.errors.problemLoad")
      }
      if (requestResult.status === "fulfilled") {
        setRequests(requestResult.value)
      } else {
        nextError ??= t("loans.errors.loadRequests")
      }
      setError(nextError)
      setLoading(false)
    })
  }, [t, inventory])

  useEffect(() => { void load() }, [load])

  useEffect(() => {
    if (!inventory || !mustAsk) return
    let active = true
    // Without the settings, the form stays hidden. The rest of the page works without it.
    loansApi.getSettings(inventory).then((settings) => { if (active) setCanAsk(settings.members_can_ask) }).catch(() => undefined)
    return () => { active = false }
  }, [inventory, mustAsk])

  // The message is at the top, the button that caused it may be far down the list.
  const errorRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => { if (error) errorRef.current?.scrollIntoView({ block: "center" }) }, [error])

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (lines.length > 0) void book(lines)
  }

  /** Lends out, reserves or asks for everything, or nothing: then the result says what could be booked without the missing items. */
  async function bookAll(chosen: ItemLine[], answers: ChecklistAnswer[]): Promise<Loan[] | Reservation[] | ReservationRequest[] | PartialBooking> {
    const payload = severalPayload(chosen)
    // A single item keeps its own call: that one also lends out what is only taken by other loans.
    const single = chosen.length === 1 ? payload.items.at(0) : undefined
    const everything = needsEverything && chosen.length > 1
    try {
      if (mode === "ask") {
        if (!inventory) return []
        return [await loansApi.ask({ ...payload, inventory, starts_on: startsOn, ends_on: endsOn, message: message.trim(), needs_everything: everything })]
      }
      if (mode === "reserve") {
        const common = { starts_on: startsOn, ends_on: endsOn, notes }
        return single ? [await loansApi.reserve({ ...single, ...common })] : await loansApi.reserveSeveral({ ...payload, ...common })
      }
      const common = { due_at: dueAt ? new Date(dueAt).toISOString() : null, notes, checklist: answers }
      const created = single ? [await loansApi.create({ ...single, ...common })] : await loansApi.lendSeveral({ ...payload, ...common })
      setLoans((current) => [...created, ...current])
      return created
    } catch (reason) {
      const remaining = partialBooking(reason, chosen.filter((line) => !isKit(line)), chosen.filter(isKit))
      if (!remaining || (mode === "ask" && everything)) throw reason
      const parts = kits.filter((kit) => remaining.rest.some((line) => isKit(line) && line.entry === String(kit.id))).flatMap((kit) => kit.items)
      return { ...remaining, answers: answers.filter(({ entry }) => [...remaining.rest, ...parts].some((item) => item.entry === entry)) }
    }
  }

  /** The answers are given if the checklists were already answered. */
  async function book(chosen: ItemLine[], answers?: ChecklistAnswer[]) {
    setSaving(true)
    setError(null)
    try {
      const payload = severalPayload(chosen)
      const target = { entry: payload.items.map((item) => item.entry), kit: payload.kits }
      const result = mode !== "lend" || answers
        ? await bookAll(chosen, answers ?? [])
        : await withChecklist("lend", target, "loans.errors.create", (checklist) => bookAll(chosen, checklist))
      if (!result) return
      if ("missing" in result) {
        setPartial(result)
        return
      }
      if (mode === "reserve" && inventory) setReservations(await loansApi.listReservations(inventory))
      if (mode === "ask" && inventory) setRequests(await loansApi.listRequests(inventory))
      setPartial(null)
      setLines([])
      setDueAt("")
      setStartsOn("")
      setEndsOn("")
      setNotes("")
      setMessage("")
      setNeedsEverything(false)
      openList(LIST_OF_MODE[mode])
    } catch (reason) {
      setPartial(null)
      setError(loanErrorMessage(t, i18n.language, reason, { lend: "loans.errors.create", reserve: "loans.errors.reserve", ask: "loans.errors.ask" }[mode]))
    } finally {
      setSaving(false)
    }
  }

  /** Returns something and shows the result. False if the user cancelled or it failed. */
  async function returnLoans(target: ChecklistTarget, withNote: boolean, send: (answers: ChecklistAnswer[], notes: ReturnNote[]) => Promise<Loan[]>) {
    setError(null)
    try {
      const result = await withChecklist("return", target, "loans.errors.return", async (answers, notes) => addPhotos(await send(answers, notes), notes), withNote)
      if (!result) return false
      setLoans((current) => current.map((loan) => result.loans.find((other) => other.id === loan.id) ?? loan))
      if (result.loans.some((loan) => loan.checks.some((check) => check.state === "problem"))) await load()
      if (result.failed) setError(t("loans.errors.photos"))
      return true
    } catch {
      setError(t("loans.errors.return"))
      return false
    }
  }

  async function handleReturn({ id, entry }: Loan, withNote: boolean) {
    setReturningId(id)
    await returnLoans({ entry }, withNote, async (answers, notes) => [await loansApi.return(id, answers, notes)])
    setReturningId(null)
  }

  async function handleReturnKit({ id, kit_loan }: Loan, withNote: boolean) {
    if (kit_loan === null) return
    setReturningId(id)
    await returnLoans({ kit_loan }, withNote, (answers, notes) => loansApi.returnKit(kit_loan, answers, notes))
    setReturningId(null)
  }

  async function handleReturnSelected(withNote: boolean) {
    setReturningSelected(true)
    const ids = selection.selected.map((loan) => loan.id)
    if (await returnLoans({ loan: ids }, withNote, (answers, notes) => loansApi.returnSeveral(ids, answers, notes))) selection.clear()
    setReturningSelected(false)
  }

  function formatDate(value: string | null) {
    return value
      ? new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" }).format(new Date(value))
      : t("loans.noDueDate")
  }

  return (
    <BaseScreen title={t("loans.title")} actions={
      <div className="flex flex-wrap gap-2">
        {isAdmin && <Link to={SETTINGS_PATH} className={cn(buttonVariants({ variant: "outline" }))}><SettingsIcon />{t("loans.toSettings")}</Link>}
        <Link to="/app/loans/kits" className={cn(buttonVariants({ variant: "outline" }))}><PackageIcon />{t("loans.kits.title")}</Link>
        {isAdmin && <Link to="/app/loans/checklists" className={cn(buttonVariants({ variant: "outline" }))}><ListChecksIcon />{t("loans.checklists.title")}</Link>}
        <Link to="/app/loans/calendar" className={cn(buttonVariants({ variant: "outline" }))}><CalendarDaysIcon />{t("loans.calendar.title")}</Link>
      </div>
    }>
      <div className="mx-auto flex w-full flex-col gap-8">
        {error && <p ref={errorRef} className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}
        {(canBorrow || (mustAsk && canAsk)) && (
          <section className="rounded-xl border bg-card p-5">
            <div className="mb-5 flex items-center gap-3">
              <HandCoinsIcon className="size-5 shrink-0 text-primary" />
              <div>
                <h2 className="font-semibold">{t({ lend: "loans.newLoan", reserve: "loans.newReservation", ask: "loans.requests.ask" }[mode])}</h2>
                <p className="text-sm text-muted-foreground">{t(mode === "ask" ? "loans.requests.formHint" : "loans.description")}</p>
              </div>
            </div>
            {mode !== "ask" && (
              <Choice className="mb-4" label={t("loans.mode.label")} options={MODES} value={chosenMode} textOf={(value) => t(`loans.mode.${value}`)} onChange={setMode} />
            )}
            <form className="grid gap-4 sm:grid-cols-2" onSubmit={handleSubmit}>
              <div className="sm:col-span-2">
                <ItemLines lines={lines} articles={articles} boxes={boxes} kits={kits} notes={lendingNotes} limit={MAX_LINES} onChange={setLines} />
              </div>
              {mode !== "lend" ? (
                <>
                  <label className="grid gap-1.5 text-sm sm:col-start-1">
                    {t("loans.reservations.startsOn")}
                    <Input type="date" min={today()} value={startsOn} onChange={(event) => setStartsOn(event.target.value)} required />
                  </label>
                  <label className="grid gap-1.5 text-sm">
                    {t("loans.reservations.endsOn")}
                    <Input type="date" min={startsOn || today()} value={endsOn} onChange={(event) => setEndsOn(event.target.value)} required />
                  </label>
                </>
              ) : (
                <label className="grid gap-1.5 text-sm">
                  {t("loans.dueDate")}
                  <Input type="date" value={dueAt} onChange={(event) => setDueAt(event.target.value)} />
                </label>
              )}
              {mode === "ask" ? (
                <>
                  <label className="grid gap-1.5 text-sm sm:col-span-2">
                    {t("visitorRequests.message")}
                    <Textarea value={message} maxLength={1000} onChange={(event) => setMessage(event.target.value)} />
                  </label>
                  {lines.length > 1 && (
                    <div className="text-sm sm:col-span-2">
                      <SwitchField checked={needsEverything} onChange={setNeedsEverything} label={t("visitorRequests.needsEverything")}>{t("visitorRequests.needsEverythingHint")}</SwitchField>
                    </div>
                  )}
                </>
              ) : (
                <div className="grid gap-1.5 text-sm sm:col-span-2">
                  <p className="font-medium">{t("loans.notes")}</p>
                  <MarkdownEditor
                    label={t("loans.notes")}
                    rows={3}
                    value={notes}
                    onChange={setNotes}
                    initiallyEditing
                  />
                </div>
              )}
              <div className="sm:col-span-2">
                <Button type="submit" className="px-4 py-3" disabled={busy || lines.length === 0}>
                  {saving ? t("loans.saving") : t({ lend: "loans.create", reserve: "loans.reservations.create", ask: "visitorRequests.send" }[mode])}
                </Button>
              </div>
            </form>
          </section>
        )}

        {loading ? <p className="text-sm text-muted-foreground">{t("loans.loading")}</p> : (
          <div className="grid gap-4">
            <Choice label={t("loans.lists.label")} options={lists} value={list} textOf={(name) => t(LIST_TITLES[name])} countOf={(name) => openRows[name]} onChange={openList} />

            {list === "loans" && (
              <section className="flex flex-col gap-3" aria-labelledby="loans-list">
                <h2 id="loans-list" className="sr-only">{t("loans.history")}</h2>
                {loans.length === 0 ? (
                  <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("loans.empty")}</div>
                ) : (
                  <div className="overflow-hidden rounded-xl border">
                    {loans.map((loan, index) => {
                      if (loan.kit_loan !== null) {
                        // The whole kit is shown in the place of its first loan.
                        const kitLoans = loans.filter((other) => other.kit_loan === loan.kit_loan)
                        return loans.findIndex((other) => other.kit_loan === loan.kit_loan) === index
                          ? <KitLoanGroup key={`kit-${loan.kit_loan}`} loans={kitLoans} selection={selection} busy={busy} onReturn={(item, withNote) => void handleReturn(item, withNote)} onReturnAll={(withNote) => void handleReturnKit(loan, withNote)} onEditNote={(item) => setNotedId(item.id)} />
                          : null
                      }
                      const itemLabel = loan.entry_name || itemNames.get(`${loan.entry_type}:${loan.entry}`) || t("loans.unknownItem")
                      return (
                        <div key={loan.id} className="flex flex-wrap items-center justify-between gap-4 border-b p-4 last:border-b-0">
                          <div className="flex min-w-0 items-center gap-3">
                            {selection.enabled && !loan.returned_at
                              ? <SelectBox name={itemLabel} checked={selection.selected.includes(loan)} disabled={busy} onChange={(checked) => selection.toggle([loan.id], checked)} />
                              : <ArchiveIcon className="size-4 shrink-0 text-muted-foreground" />}
                            <div className="min-w-0">
                              <p className="truncate font-medium">{itemLabel}{loan.entry_type === "article" && loan.quantity > 1 ? ` × ${loan.quantity}` : ""}</p>
                              <p className="text-sm text-muted-foreground">{t("loans.due")}: {loan.due_at ? formatDueDate(i18n.language, loan.due_at) : t("loans.noDueDate")}</p>
                              {loan.notes && (
                                <div className="mt-1 grid gap-1 text-sm text-muted-foreground">
                                  <p>{t("loans.notesLabel")}:</p>
                                  <MarkdownContent source={loan.notes} />
                                </div>
                              )}
                              <LoanChecks checks={loan.checks} />
                              <ReturnNoteView name={itemLabel} note={loan.return_note} photos={loan.photos} />
                            </div>
                          </div>
                          {loan.returned_at ? (
                            <div className="flex items-center gap-2">
                              <span className="text-sm text-muted-foreground">{t("loans.returned", { date: formatDate(loan.returned_at) })}</span>
                              <Button type="button" variant="ghost" size="icon" disabled={busy} aria-label={t("loans.returnNote.editFor", { name: itemLabel })} title={t("loans.returnNote.edit")} onClick={() => setNotedId(loan.id)}>
                                <MessageSquarePlusIcon />
                              </Button>
                            </div>
                          ) : (
                            <div className="flex flex-wrap gap-2">
                              <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void handleReturn(loan, false)}>
                                <RotateCcwIcon />{returningId === loan.id ? t("loans.returning") : t("loans.markReturned")}
                              </Button>
                              <Button type="button" variant="ghost" size="sm" disabled={busy} aria-label={t("loans.returnNote.returnWith", { name: itemLabel })} onClick={() => void handleReturn(loan, true)}>
                                <MessageSquarePlusIcon />{t("loans.returnNote.withNote")}
                              </Button>
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>
                )}
                <SelectionBar count={selection.selected.length} disabled={busy} onClear={selection.clear}>
                  <Button type="button" size="sm" disabled={busy} onClick={() => void handleReturnSelected(false)}>
                    <RotateCcwIcon />{t(returningSelected ? "loans.returning" : "loans.selection.returnSelected")}
                  </Button>
                  <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void handleReturnSelected(true)}>
                    <MessageSquarePlusIcon />{t("loans.returnNote.withNote")}
                  </Button>
                </SelectionBar>
              </section>
            )}

            {list === "own-requests" && (
              <section className="flex flex-col gap-3" aria-labelledby="loans-own-requests">
                <h2 id="loans-own-requests" className="sr-only">{t("loans.requests.own")}</h2>
                <RequestList requests={ownRequests} reservations={reservations} onError={setError} onChange={load} />
              </section>
            )}

            {list === "requests" && (
              <section className="flex flex-col gap-3" aria-labelledby="loans-requests">
                <h2 id="loans-requests" className="sr-only">{t("loans.requests.title")}</h2>
                <RequestList requests={otherRequests} foldAnswered reservations={reservations} onError={setError} onChange={load} />
              </section>
            )}

            {list === "problems" && (
              <section className="flex flex-col gap-3" aria-labelledby="loans-problems">
                <h2 id="loans-problems" className="sr-only">{t("loans.problems.title")}</h2>
                <ProblemList problems={problems} showEntry onResolved={canEdit ? () => void load() : undefined} />
              </section>
            )}

            {list === "reservations" && (
              <section className="flex flex-col gap-3" aria-labelledby="loans-reservations">
                <h2 id="loans-reservations" className="sr-only">{t("loans.reservations.title")}</h2>
                <ReservationList reservations={reservations} onError={setError} onChange={load} />
              </section>
            )}
          </div>
        )}
      </div>
      {dialog}
      {noted && (
        <ReturnNoteDialog
          key={noted.id}
          loan={noted}
          onChange={(changed) => setLoans((current) => current.map((loan) => loan.id === changed.id ? changed : loan))}
          // Problems of this return show its note and photos too.
          onClose={() => { setNotedId(null); if (problems.some((problem) => problem.loan === noted.id)) void load() }}
        />
      )}
      {partial && (
        <MissingItemsDialog missing={partial.missing} rest={partial.rest} busy={saving} asking={mode === "ask"} onBookRest={() => void book(partial.rest, partial.answers)} onCancel={() => setPartial(null)} />
      )}
    </BaseScreen>
  )
}
