import { useEffect, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, CopyIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"

import { collectionErrorMessage, collectionsApi, publicRequestUrl, type BusyPeriod, type PublicCollectionEntry, type PublicRequestInfo } from "./api"
import BusyCalendar from "./BusyCalendar"
import { addDays, today } from "./dates"
import RememberRequest from "./RememberRequest"

// The limits of the backend, see loan_requests.py.
const MAX_DAYS = 90
const MAX_DAYS_AHEAD = 365

type LoanRequestDialogProps = {
  // Of the collection's public link.
  token: string
  entry: PublicCollectionEntry
  info: PublicRequestInfo
  onClose: () => void
}

/** A visitor asks to borrow an entry, and then gets the private link to the answer. */
export default function LoanRequestDialog({ token, entry, info, onClose }: LoanRequestDialogProps) {
  const { t } = useTranslation()
  const [startsOn, setStartsOn] = useState("")
  const [endsOn, setEndsOn] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  // Of the request, once it is sent.
  const [requestToken, setRequestToken] = useState<string | null>(null)

  const [busyPeriods, setBusyPeriods] = useState<BusyPeriod[] | null>(null)
  const showsCalendar = info.period_info === "calendar"

  useEffect(() => {
    if (!showsCalendar) return
    let active = true
    // Without the calendar the form still works: sending checks the days as well.
    collectionsApi.busyPeriods(token, entry.id).then((loaded) => { if (active) setBusyPeriods(loaded) }).catch(() => undefined)
    return () => { active = false }
  }, [showsCalendar, token, entry.id])

  const isTaken = Boolean(startsOn && endsOn && busyPeriods?.some((period) => period.starts_on <= endsOn && period.ends_on >= startsOn))

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const text = (name: string) => String(data.get(name) ?? "").trim()
    setBusy(true)
    setError("")
    try {
      const created = await collectionsApi.askToBorrow(token, entry.id, {
        quantity: Number(data.get("quantity") ?? 1),
        starts_on: startsOn,
        ends_on: endsOn,
        name: text("name"),
        email: text("email"),
        contact: text("contact"),
        message: text("message"),
        homepage: text("homepage"),
      })
      setRequestToken(created.token)
    } catch (err) {
      setError(collectionErrorMessage(err, t, "collections.errors.request"))
    } finally {
      setBusy(false)
    }
  }

  return (
    // A click next to the dialog must not throw away the form. The link is shown only once, so only "Done" closes it,
    // and nothing does while it is on its way.
    <Dialog open disablePointerDismissal onOpenChange={(open) => { if (!open && !requestToken && !busy) onClose() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto" showCloseButton={false}>
        {requestToken ? <RequestSent token={requestToken} onClose={onClose} /> : (
          <>
            <DialogHeader>
              <DialogTitle>{t("collections.requests.askFor", { name: entry.name })}</DialogTitle>
              <DialogDescription>{t("collections.requests.formHint")}</DialogDescription>
            </DialogHeader>
            <form className="grid gap-4 text-sm" onSubmit={submit}>
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="grid gap-1.5">
                  {t("collections.requests.firstDay")}
                  <Input
                    type="date" required value={startsOn} min={today()} max={addDays(today(), MAX_DAYS_AHEAD)}
                    onChange={(event) => {
                      setStartsOn(event.target.value)
                      if (endsOn && endsOn < event.target.value) setEndsOn(event.target.value)
                    }}
                  />
                </label>
                <label className="grid gap-1.5">
                  {t("collections.requests.lastDay")}
                  <Input
                    type="date" required value={endsOn} min={startsOn || today()} max={startsOn ? addDays(startsOn, MAX_DAYS - 1) : undefined}
                    onChange={(event) => setEndsOn(event.target.value)}
                  />
                </label>
              </div>
              {isTaken && <p className="text-amber-700 dark:text-amber-400" role="status">{t("collections.requests.daysTaken")}</p>}
              {busyPeriods && <BusyCalendar periods={busyPeriods} startsOn={startsOn} endsOn={endsOn} />}
              {entry.can_choose_quantity && (
                <label className="grid gap-1.5">
                  {t("collections.requests.quantity")}
                  <Input type="number" name="quantity" required min={1} max={9999} defaultValue={1} />
                </label>
              )}
              <label className="grid gap-1.5">
                {t("collections.requests.name")}
                <Input name="name" required maxLength={100} autoComplete="name" />
              </label>
              <label className="grid gap-1.5">
                {t("collections.requests.email")}
                <Input type="email" name="email" required maxLength={254} autoComplete="email" />
              </label>
              <label className="grid gap-1.5">
                {t("collections.requests.contact")}
                <Input name="contact" maxLength={200} />
              </label>
              <label className="grid gap-1.5">
                {t("collections.requests.message")}
                <Textarea name="message" maxLength={1000} />
              </label>
              {/* Only bots see and fill in this field. */}
              <input type="text" name="homepage" tabIndex={-1} autoComplete="off" aria-hidden="true" className="hidden" />
              <p className="text-muted-foreground">
                {t(info.members_decide ? "collections.requests.privacyMembers" : "collections.requests.privacyOwner")}{" "}
                {t("collections.requests.privacyRetention", { count: info.retention_days })}
              </p>
              {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-destructive" role="alert">{error}</p>}
              <DialogFooter>
                <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("collections.cancel")}</Button>
                <Button type="submit" disabled={busy || isTaken}>{t("collections.requests.send")}</Button>
              </DialogFooter>
            </form>
          </>
        )}
      </DialogContent>
    </Dialog>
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
