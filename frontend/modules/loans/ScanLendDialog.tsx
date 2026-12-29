import { useRef, useState, type FormEvent } from "react"
import { HandCoinsIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { NoteText } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import type { ScanActionResult } from "@/slots/slot-manager"
import type { CodeLookupMatch } from "@/utils/api/inventory"

import { quantityName, type EntryLoans } from "./api"
import { today } from "./dates"
import { useEntryLoans, waiting, type LendValues } from "./use-entry-loans"

type ScanLendDialogProps = {
  entry: CodeLookupMatch
  state: EntryLoans
  /** Several entries are lent out the same way, one piece of each. */
  series: boolean
  /** Whoever may not lend only picks up what was accepted. */
  onlyPickUp?: boolean
  /** What is kept already. A change here is only for this entry. */
  values?: LendValues
  /** Without values, a reservation was picked up. */
  onDone: (result: ScanActionResult, values?: LendValues) => void
  onClose: () => void
}

/** Lends out a scanned entry, or picks up what is reserved of it. */
export default function ScanLendDialog({ entry, state, series, onlyPickUp = false, values, onDone, onClose }: ScanLendDialogProps) {
  const { t } = useTranslation()
  const { lend, pickUp, errorMessage, formatDay, dialog } = useEntryLoans(entry)
  const titleRef = useRef<HTMLHeadingElement>(null)
  const [amount, setAmount] = useState("1")
  const [dueAt, setDueAt] = useState(values?.dueAt ?? "")
  const [notes, setNotes] = useState(values?.notes ?? "")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const reserved = waiting(state, entry.inventory.uuid)
  const next = state.reservations.map((reservation) => reservation.starts_on).filter((day) => day > today(entry.inventory.uuid)).sort().at(0)

  async function run(action: () => Promise<ScanActionResult | null>, fallbackKey: string, used?: LendValues) {
    setBusy(true)
    setError("")
    try {
      const result = await action()
      if (result) onDone(result, used)
    } catch (reason) {
      setError(errorMessage(reason, fallbackKey))
    } finally {
      setBusy(false)
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const used = { dueAt, notes: notes.trim() }
    void run(() => lend(used, series ? 1 : Number(amount)), "loans.errors.create", used)
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      {/* The title gets the focus: a barcode scanner types into what has it, and its Enter would submit. */}
      <DialogContent showCloseButton={false} initialFocus={titleRef} className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <DialogHeader>
          <DialogTitle ref={titleRef} tabIndex={-1} className="outline-none">{t(onlyPickUp ? "loans.scan.pickUpTitle" : "loans.scan.lend")}</DialogTitle>
          <DialogDescription className="wrap-anywhere">
            {[entry.name, t("loans.scan.status.free", { amount: state.free }), next && t("loans.scan.reservedFrom", { date: formatDay(next) })].filter(Boolean).join(" · ")}
          </DialogDescription>
        </DialogHeader>
        {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 wrap-anywhere text-destructive">{error}</p>}
        <NoteText kind="visitors" text={state.notes.public_note} />
        <NoteText kind="internal" text={state.notes.internal_note} />
        {reserved.map((reservation) => (
          <Button key={reservation.id} type="button" className="h-auto min-h-11 py-2 whitespace-normal" disabled={busy} onClick={() => void run(() => pickUp(reservation), "loans.errors.lend")}>
            <HandCoinsIcon />
            {t(reservation.hands_out ? "loans.scan.handOut" : "loans.scan.pickUp", { name: quantityName(reservation), date: formatDay(reservation.ends_on), member: reservation.reserved_by_name })}
          </Button>
        ))}
        {/* Without anything free, the server would refuse it. */}
        {state.free > 0 && !onlyPickUp ? (
          <form className="grid gap-4" onSubmit={handleSubmit}>
            {reserved.length > 0 && <p className="text-muted-foreground">{t("loans.scan.withoutReservation")}</p>}
            {!series && entry.type === "article" && state.free > 1 && (
              <label className="grid gap-1.5">
                {t("scanActions.amount")}
                <Input name="quantity" className="h-11" type="number" inputMode="numeric" min={1} max={state.free} required disabled={busy} value={amount} onChange={(event) => setAmount(event.target.value)} />
              </label>
            )}
            <label className="grid gap-1.5">
              {t("loans.dueDate")}
              <Input name="due" className="h-11" type="date" min={today(entry.inventory.uuid)} disabled={busy} value={dueAt} onChange={(event) => setDueAt(event.target.value)} />
            </label>
            <label className="grid gap-1.5">
              {t("loans.notes")}
              <Input name="notes" className="h-11" disabled={busy} value={notes} onChange={(event) => setNotes(event.target.value)} />
            </label>
            {series && !values && <p className="text-muted-foreground">{t("loans.scan.seriesHint")}</p>}
            <DialogFooter>
              <Button type="button" variant="outline" className="min-h-11" disabled={busy} onClick={onClose}>{t("actions.cancel")}</Button>
              <Button type="submit" variant={reserved.length > 0 ? "outline" : "default"} className="min-h-11" disabled={busy}>{t(busy ? "loans.saving" : "loans.scan.lend")}</Button>
            </DialogFooter>
          </form>
        ) : (
          <DialogFooter>
            <Button type="button" variant="outline" className="min-h-11" disabled={busy} onClick={onClose}>{t("actions.cancel")}</Button>
          </DialogFooter>
        )}
        {/* Inside, because a click next to a dialog closes it. */}
        {dialog}
      </DialogContent>
    </Dialog>
  )
}
