import { useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { NoteText } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import type { ScanActionResult } from "@/slots/slot-manager"
import type { CodeLookupMatch } from "@/utils/api/inventory"

import type { LendingNotes } from "./api"
import { today } from "./dates"
import { useEntryLoans } from "./use-entry-loans"

type ScanAskDialogProps = {
  entry: CodeLookupMatch
  // What to know about borrowing it.
  notes: LendingNotes
  onDone: (result: ScanActionResult) => void
  onClose: () => void
}

/** Asks whoever decides for a scanned entry. For several things at once, there is the loans page. */
export default function ScanAskDialog({ entry, notes, onDone, onClose }: ScanAskDialogProps) {
  const { t } = useTranslation()
  const { ask, errorMessage } = useEntryLoans(entry)
  const titleRef = useRef<HTMLHeadingElement>(null)
  const [amount, setAmount] = useState("1")
  const [startsOn, setStartsOn] = useState(() => today(entry.inventory.uuid))
  const [endsOn, setEndsOn] = useState("")
  const [message, setMessage] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError("")
    try {
      onDone(await ask({ startsOn, endsOn, message: message.trim() }, Number(amount)))
    } catch (reason) {
      setError(errorMessage(reason, "loans.errors.ask"))
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      {/* The title gets the focus: a barcode scanner types into what has it, and its Enter would submit. */}
      <DialogContent showCloseButton={false} initialFocus={titleRef} className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <DialogHeader>
          <DialogTitle ref={titleRef} tabIndex={-1} className="outline-none">{t("loans.requests.ask")}</DialogTitle>
          <DialogDescription className="wrap-anywhere">{entry.name}</DialogDescription>
        </DialogHeader>
        {error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 wrap-anywhere text-destructive">{error}</p>}
        <NoteText kind="visitors" text={notes.public_note} />
        <NoteText kind="internal" text={notes.internal_note} />
        <form className="grid gap-4" onSubmit={(event) => void handleSubmit(event)}>
          <p className="text-muted-foreground">{t("loans.requests.formHint")}</p>
          {entry.type === "article" && (
            <label className="grid gap-1.5">
              {t("scanActions.amount")}
              <Input name="quantity" className="h-11" type="number" inputMode="numeric" min={1} required disabled={busy} value={amount} onChange={(event) => setAmount(event.target.value)} />
            </label>
          )}
          <label className="grid gap-1.5">
            {t("loans.reservations.startsOn")}
            <Input name="starts" className="h-11" type="date" min={today(entry.inventory.uuid)} required disabled={busy} value={startsOn} onChange={(event) => setStartsOn(event.target.value)} />
          </label>
          <label className="grid gap-1.5">
            {t("loans.reservations.endsOn")}
            <Input name="ends" className="h-11" type="date" min={startsOn || today(entry.inventory.uuid)} required disabled={busy} value={endsOn} onChange={(event) => setEndsOn(event.target.value)} />
          </label>
          <label className="grid gap-1.5">
            {t("visitorRequests.message")}
            <Textarea name="message" maxLength={1000} disabled={busy} value={message} onChange={(event) => setMessage(event.target.value)} />
          </label>
          <DialogFooter>
            <Button type="button" variant="outline" className="min-h-11" disabled={busy} onClick={onClose}>{t("actions.cancel")}</Button>
            <Button type="submit" className="min-h-11" disabled={busy}>{t(busy ? "loans.saving" : "visitorRequests.send")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
