import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { ArchiveIcon, CalendarDaysIcon, PackageIcon, HandCoinsIcon, ListChecksIcon, RotateCcwIcon } from "lucide-react"

import { Button, buttonVariants } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { inventoryApi, type Article, type Box } from "@/utils/api/inventory"
import { loanErrorMessage, loansApi, type Loan, type Problem, type Reservation } from "./api"
import { today } from "./dates"
import KitLoanGroup from "./KitLoanGroup"
import LoanChecks from "./LoanChecks"
import LoanItemSelector from "./LoanItemSelector"
import LoanSettingsSection from "./LoanSettingsSection"
import ProblemList from "./ProblemList"
import ReservationList from "./ReservationList"
import { useChecklist } from "./use-checklist"

export default function LoansPage() {
  const { selectedInventoryUuid } = useSelectedInventory()
  // A new page per inventory, so the form never offers the entries of another one.
  return <InventoryLoans key={selectedInventoryUuid ?? ""} inventory={selectedInventoryUuid} />
}

function InventoryLoans({ inventory }: { inventory: string | null }) {
  const { t, i18n } = useTranslation()
  const [mode, setMode] = useState<"lend" | "reserve">("lend")
  const [reservations, setReservations] = useState<Reservation[]>([])
  const [problems, setProblems] = useState<Problem[]>([])
  const [startsOn, setStartsOn] = useState("")
  const [endsOn, setEndsOn] = useState("")
  const [articles, setArticles] = useState<Article[]>([])
  const [boxes, setBoxes] = useState<Box[]>([])
  const [loans, setLoans] = useState<Loan[]>([])
  const [itemId, setItemId] = useState("")
  const [quantity, setQuantity] = useState(1)
  const [dueAt, setDueAt] = useState("")
  const [notes, setNotes] = useState("")
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [returningId, setReturningId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { withChecklist, dialog } = useChecklist()
  const busy = saving || returningId !== null

  const selectedArticle = articles.find((article) => `article:${article.uuid}` === itemId)
  const selectedBox = boxes.find((box) => `box:${box.uuid}` === itemId)
  const selectedKind = selectedArticle ? "article" : selectedBox ? "box" : null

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
      Promise.all([inventoryApi.listArticles(), inventoryApi.listBoxes()]),
      inventory ? loansApi.listReservations(inventory) : [],
      inventory ? loansApi.listProblems({ inventory }) : [],
    ]).then(([loanResult, inventoryResult, reservationResult, problemResult]) => {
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
      setError(nextError)
      setLoading(false)
    })
  }, [t, inventory])

  useEffect(() => { void load() }, [load])

  // The message is at the top, the button that caused it may be far down the list.
  const errorRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => { if (error) errorRef.current?.scrollIntoView({ block: "center" }) }, [error])

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedKind) return
    setSaving(true)
    setError(null)
    try {
      const item = {
        entry: selectedArticle?.uuid ?? selectedBox?.uuid ?? "",
        quantity: selectedKind === "article" ? quantity : 1,
        notes,
      }
      if (mode === "reserve") {
        await loansApi.reserve({ ...item, starts_on: startsOn, ends_on: endsOn })
        if (inventory) setReservations(await loansApi.listReservations(inventory))
      } else {
        const due_at = dueAt ? new Date(dueAt).toISOString() : null
        const loan = await withChecklist("lend", { entry: item.entry }, "loans.errors.create", (checklist) => loansApi.create({ ...item, due_at, checklist }))
        if (!loan) return
        setLoans((current) => [loan, ...current])
      }
      setDueAt("")
      setStartsOn("")
      setEndsOn("")
      setNotes("")
      setQuantity(1)
    } catch (reason) {
      setError(loanErrorMessage(t, i18n.language, reason, mode === "reserve" ? "loans.errors.reserve" : "loans.errors.create"))
    } finally {
      setSaving(false)
    }
  }

  async function handleReturn({ id, entry }: Loan) {
    setReturningId(id)
    setError(null)
    try {
      const updated = await withChecklist("return", { entry }, "loans.errors.return", (checklist) => loansApi.return(id, checklist))
      if (!updated) return
      setLoans((current) => current.map((loan) => loan.id === id ? updated : loan))
      if (updated.checks.some((check) => check.state === "problem")) await load()
    } catch {
      setError(t("loans.errors.return"))
    } finally {
      setReturningId(null)
    }
  }

  async function handleReturnKit({ id, kit_loan }: Loan) {
    if (kit_loan === null) return
    setReturningId(id)
    setError(null)
    try {
      const returned = await withChecklist("return", { kit_loan }, "loans.errors.return", (checklist) => loansApi.returnKit(kit_loan, checklist))
      if (!returned) return
      setLoans((current) => current.map((loan) => returned.find((other) => other.id === loan.id) ?? loan))
      if (returned.some((loan) => loan.checks.some((check) => check.state === "problem"))) await load()
    } catch {
      setError(t("loans.errors.return"))
    } finally {
      setReturningId(null)
    }
  }

  function formatDate(value: string | null) {
    return value
      ? new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" }).format(new Date(value))
      : t("loans.noDueDate")
  }

  return (
    <BaseScreen title={t("loans.title")} actions={
      <div className="flex flex-wrap gap-2">
        <Link to="/app/loans/kits" className={buttonVariants({ variant: "outline" })}><PackageIcon />{t("loans.kits.title")}</Link>
        <Link to="/app/loans/checklists" className={buttonVariants({ variant: "outline" })}><ListChecksIcon />{t("loans.checklists.title")}</Link>
        <Link to="/app/loans/calendar" className={buttonVariants({ variant: "outline" })}><CalendarDaysIcon />{t("loans.calendar.title")}</Link>
      </div>
    }>
      <div className="mx-auto flex w-full flex-col gap-8">
        {error && <p ref={errorRef} className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}
        <section className="rounded-xl border bg-card p-5">
          <div className="mb-5 flex items-center gap-3">
            <HandCoinsIcon className="size-5 text-primary" />
            <div>
              <h2 className="font-semibold">{t(mode === "reserve" ? "loans.newReservation" : "loans.newLoan")}</h2>
              <p className="text-sm text-muted-foreground">{t("loans.description")}</p>
            </div>
          </div>
          <div className="mb-4 flex gap-2" role="group" aria-label={t("loans.mode.label")}>
            {(["lend", "reserve"] as const).map((value) => (
              <Button key={value} type="button" variant={mode === value ? "default" : "outline"} aria-pressed={mode === value} onClick={() => setMode(value)}>
                {t(`loans.mode.${value}`)}
              </Button>
            ))}
          </div>
          <form className="grid gap-4 sm:grid-cols-2" onSubmit={handleCreate}>
            <LoanItemSelector articles={articles} boxes={boxes} value={itemId} onValueChange={setItemId} />
            {selectedKind === "article" && (
              <label className="grid gap-1.5 text-sm">
                {t("loans.quantity")}
                <Input type="number" min={1} value={quantity} onChange={(event) => setQuantity(Math.max(1, Number(event.target.value)))} required />
              </label>
            )}
            {mode === "reserve" ? (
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
            <label className="grid gap-1.5 text-sm sm:col-span-2">
              {t("loans.notes")}
              <Input value={notes} onChange={(event) => setNotes(event.target.value)} />
            </label>
            <div className="sm:col-span-2">
              <Button type="submit" className="px-4 py-3" disabled={busy || !selectedKind}>
                {saving ? t("loans.saving") : t(mode === "reserve" ? "loans.reservations.create" : "loans.create")}
              </Button>
            </div>
          </form>
        </section>

        {problems.length > 0 && (
          <section className="flex flex-col gap-3">
            <h2 className="text-lg font-semibold">{t("loans.problems.title")}</h2>
            <ProblemList problems={problems} showEntry onResolved={() => void load()} />
          </section>
        )}

        {inventory && (
          <section className="flex flex-col gap-3">
            <h2 className="text-lg font-semibold">{t("loans.reservations.title")}</h2>
            {loading
              ? <p className="text-sm text-muted-foreground">{t("loans.loading")}</p>
              : <ReservationList reservations={reservations} onError={setError} onChange={load} />}
            <LoanSettingsSection inventory={inventory} onError={setError} />
          </section>
        )}

        <section className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold">{t("loans.history")}</h2>
          {loading ? <p className="text-sm text-muted-foreground">{t("loans.loading")}</p> : loans.length === 0 ? (
            <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("loans.empty")}</div>
          ) : (
            <div className="overflow-hidden rounded-xl border">
              {loans.map((loan, index) => {
                if (loan.kit_loan !== null) {
                  // The whole kit is shown in the place of its first loan.
                  const kitLoans = loans.filter((other) => other.kit_loan === loan.kit_loan)
                  return loans.findIndex((other) => other.kit_loan === loan.kit_loan) === index
                    ? <KitLoanGroup key={`kit-${loan.kit_loan}`} loans={kitLoans} busy={busy} onReturn={(item) => void handleReturn(item)} onReturnAll={() => void handleReturnKit(loan)} />
                    : null
                }
                const itemLabel = loan.entry_name || itemNames.get(`${loan.entry_type}:${loan.entry}`) || t("loans.unknownItem")
                return (
                  <div key={loan.id} className="flex flex-wrap items-center justify-between gap-4 border-b p-4 last:border-b-0">
                    <div className="flex min-w-0 items-center gap-3">
                      <ArchiveIcon className="size-4 shrink-0 text-muted-foreground" />
                      <div className="min-w-0">
                        <p className="truncate font-medium">{itemLabel}{loan.entry_type === "article" && loan.quantity > 1 ? ` × ${loan.quantity}` : ""}</p>
                        <p className="text-sm text-muted-foreground">{t("loans.due")}: {formatDate(loan.due_at)}</p>
                        {loan.notes && <p className="text-sm text-muted-foreground">{t("loans.notesLabel")}: {loan.notes}</p>}
                        <LoanChecks checks={loan.checks} />
                      </div>
                    </div>
                    {loan.returned_at ? (
                      <span className="text-sm text-muted-foreground">{t("loans.returned", { date: formatDate(loan.returned_at) })}</span>
                    ) : (
                      <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void handleReturn(loan)}>
                        <RotateCcwIcon />{returningId === loan.id ? t("loans.returning") : t("loans.markReturned")}
                      </Button>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </section>
      </div>
      {dialog}
    </BaseScreen>
  )
}
