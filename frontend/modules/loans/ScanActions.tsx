import { useEffect, useEffectEvent, useRef, useState } from "react"
import { HandCoinsIcon, MessageCircleQuestionIcon, RotateCcwIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Avatar } from "@/components/avatar"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import type { KeptModuleAction, ScanActionProps, ScanActionResult } from "@/slots/slot-manager"

import { loansApi, onLoansChanged, type EntryLoans } from "./api"
import { formatDays, today } from "./dates"
import ScanAskDialog from "./ScanAskDialog"
import ScanLendDialog from "./ScanLendDialog"
import ScanReturnDialog from "./ScanReturnDialog"
import { isLendable, returnable, useEntryLoans, waiting, type LendValues } from "./use-entry-loans"

type KeptValues = { action: "lend"; values: LendValues } | { action: "return" }

/** Lends out and returns an entry whose label was scanned. */
export default function ScanActions(props: ScanActionProps) {
  if (props.repeat) return <RepeatedAction {...props} repeat={props.repeat} />
  return isLendable(props.entry) ? <LoanButtons key={props.entry.uuid} {...props} /> : null
}

function LoanButtons({ entry, busy, keep, onDone }: ScanActionProps) {
  const { t, i18n } = useTranslation()
  const { formatDay } = useEntryLoans(entry)
  const canBorrow = useCan("borrow", entry.inventory.uuid)
  const [state, setState] = useState<EntryLoans | null>(null)
  const [failed, setFailed] = useState(false)
  const [open, setOpen] = useState<"lend" | "ask" | "return" | null>(null)

  useEffect(() => {
    let latest = 0
    const load = () => {
      const thisLoad = ++latest
      loansApi.ofEntry(entry.uuid)
        .then((loaded) => { if (thisLoad === latest) { setState(loaded); setFailed(false) } })
        .catch(() => { if (thisLoad === latest) { setState(null); setFailed(true) } })
    }
    load()
    const stop = onLoansChanged(entry.uuid, load)
    return () => { latest = -1; stop() }
  }, [entry.uuid])

  function finish(result: ScanActionResult, kept?: Omit<KeptModuleAction, "module" | "values"> & { values: KeptValues }) {
    setOpen(null)
    onDone({ ...result, ...(keep && kept && { kept: { module: "loans", ...kept } }) })
  }

  function describe({ free, loans, lendable }: EntryLoans) {
    if (loans.length === 0) {
      if (!lendable) return t("loans.lendable.notLendable")
      return free > 0 ? t("loans.scan.status.free", { amount: free }) : t("loans.scan.status.notFree")
    }
    const [loan] = loans
    const lent = loans.length > 1
      ? [t("loans.scan.status.lent", { amount: loans.reduce((sum, { quantity }) => sum + quantity, 0) })]
      : [
        loan.is_own ? t("loans.scan.status.byYou")
          : loan.lent_by_name ? t("loans.scan.status.byName", { name: loan.lent_by_name })
          : t("loans.scan.status.bySomeone"),
        loan.due_at && t(loan.due_at.slice(0, 10) < today(entry.inventory.uuid) ? "loans.scan.status.overdue" : "loans.scan.status.until", { date: formatDay(loan.due_at) }),
      ]
    const rest = !lendable ? t("loans.lendable.notLendable") : free > 0 && t("loans.scan.status.free", { amount: free })
    return [...lent, rest].filter(Boolean).join(" · ")
  }

  // The one whose name is in the status.
  const shownLoan = !failed && state?.loans.length === 1 && !state.loans[0].is_own && state.loans[0].lent_by_name ? state.loans[0] : null
  const canReturn = state !== null && returnable(state).length > 0
  const canLend = state !== null && state.lendable && (state.free > 0 || waiting(state, entry.inventory.uuid).length > 0)
  // Whoever may not lend asks for it, and picks up what was accepted.
  const mustAsk = useCan("read", entry.inventory.uuid) && !canBorrow
  const canPickUp = mustAsk && state !== null && waiting(state, entry.inventory.uuid).length > 0
  const buttons = [canBorrow || canPickUp, mustAsk && state?.can_ask, canBorrow || canReturn].filter(Boolean).length
  return (
    <div className="grid gap-2" role="group" aria-label={t("loans.title")}>
      <div className={buttons > 1 ? "grid grid-cols-2 gap-2" : "grid"}>
        {/* Always both, so none moves away under a finger once the loans are known. */}
        {canBorrow && <Button type="button" className="h-11" variant="outline" disabled={busy || !canLend} onClick={() => setOpen("lend")}>
          <HandCoinsIcon /> {t("loans.scan.lend")}
        </Button>}
        {canPickUp && <Button type="button" className="h-11" variant="outline" disabled={busy} onClick={() => setOpen("lend")}>
          <HandCoinsIcon /> {t("loans.scan.pickUpTitle")}
        </Button>}
        {mustAsk && state?.can_ask && <Button type="button" className="h-auto min-h-11 whitespace-normal" variant="outline" disabled={busy} onClick={() => setOpen("ask")}>
          <MessageCircleQuestionIcon /> {t("loans.requests.ask")}
        </Button>}
        {/* Whoever can only read may still give back what they have. */}
        {(canBorrow || canReturn) && <Button type="button" className="h-11" variant="outline" disabled={busy || !canReturn} onClick={() => setOpen("return")}>
          <RotateCcwIcon /> {t("loans.scan.return")}
        </Button>}
      </div>
      <p role="status" className={failed ? "text-center text-xs text-destructive" : "text-center text-xs wrap-anywhere text-muted-foreground"}>
        {shownLoan && <><Avatar name={shownLoan.lent_by_name} image={shownLoan.lent_by_image} className="size-5 align-middle" /> </>}
        {failed ? t("loans.errors.load") : state ? describe(state) : t("loans.loading")}
      </p>
      {state?.requests.map((request) => (
        <p key={`${request.id}-${request.kit_name}`} className="text-center text-xs wrap-anywhere text-muted-foreground">
          {!request.is_own && <><Avatar name={request.requested_by_name} image={request.requested_by_image} className="size-5 align-middle" /> </>}
          {t(request.is_own ? "loans.scan.youAsked" : "loans.scan.memberAsks", { name: request.requested_by_name, days: formatDays(i18n.language, request.starts_on, request.ends_on) })}
        </p>
      ))}
      {state && open === "ask" && <ScanAskDialog entry={entry} onDone={(result) => finish(result)} onClose={() => setOpen(null)} />}
      {state && open === "lend" && (
        <ScanLendDialog
          entry={entry}
          state={state}
          series={keep}
          onlyPickUp={!canBorrow}
          onDone={(result, values) => finish(result, values && {
            label: t(values.dueAt ? "loans.scan.kept.lendUntil" : "loans.scan.kept.lend", { date: values.dueAt ? formatDay(values.dueAt) : "" }),
            values: { action: "lend", values },
          })}
          onClose={() => setOpen(null)}
        />
      )}
      {state && open === "return" && (
        <ScanReturnDialog
          entry={entry}
          state={state}
          onDone={(result) => finish(result, { label: t("loans.scan.kept.return"), values: { action: "return" } })}
          onClose={() => setOpen(null)}
        />
      )}
    </div>
  )
}

/** Does the kept action with the next entry, one piece at a time. Only asks if it isn't clear what to do. */
function RepeatedAction({ entry, onDone, repeat }: ScanActionProps & { repeat: NonNullable<ScanActionProps["repeat"]> }) {
  const { t } = useTranslation()
  const { lend, giveBack, errorMessage, dialog } = useEntryLoans(entry)
  const [question, setQuestion] = useState<EntryLoans | null>(null)
  const started = useRef(false)
  const kept = repeat.values as KeptValues

  const start = useEffectEvent(async () => {
    if (!isLendable(entry)) return repeat.onStop("unsuitable")
    try {
      const state = await loansApi.ofEntry(entry.uuid)
      let result: ScanActionResult | null
      if (kept.action === "lend") {
        // Lending it next to the reservation would take the pieces twice.
        if (waiting(state, entry.inventory.uuid).length > 0) return setQuestion(state)
        result = await lend(kept.values, 1)
      } else {
        const loans = returnable(state)
        if (loans.length === 0) return repeat.onStop({ error: t("loans.scan.nothingToReturn") })
        // One scan is one piece, and the server only takes back whole loans.
        if (loans.length > 1 || loans[0].quantity > 1) return setQuestion(state)
        result = await giveBack(loans[0], false)
      }
      if (result) onDone(result)
      else repeat.onStop("cancelled")
    } catch (reason) {
      repeat.onStop({ error: errorMessage(reason, kept.action === "lend" ? "loans.errors.create" : "loans.errors.return") })
    }
  })

  useEffect(() => {
    // In development, effects run twice. It must not be lent out twice.
    if (started.current) return
    started.current = true
    void start()
  }, [])

  const stop = () => repeat.onStop("cancelled")
  if (!question) return dialog
  return kept.action === "lend"
    ? <ScanLendDialog entry={entry} state={question} series values={kept.values} onDone={(result) => onDone(result)} onClose={stop} />
    : <ScanReturnDialog entry={entry} state={question} onDone={onDone} onClose={stop} />
}
