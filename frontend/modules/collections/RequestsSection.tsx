import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, MailIcon, Trash2Icon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Textarea } from "@/components/ui/textarea"

import { collectionErrorMessage, collectionsApi, type CollectionDetail, type LoanRequest } from "./api"
import { formatDays } from "./dates"

type RequestsSectionProps = {
  collection: CollectionDetail
  // Loads the collection again, whose number of open requests has changed.
  onDecided: () => Promise<unknown>
}

type Decision = { request: LoanRequest; accept: boolean }

const FINISHED: LoanRequest["state"][] = ["declined", "returned", "cancelled", "expired"]

/** The loan requests of visitors with their contact data, for the people who decide on them. */
export default function RequestsSection({ collection, onDecided }: RequestsSectionProps) {
  const { t, i18n } = useTranslation()
  const [requests, setRequests] = useState<LoanRequest[] | null>(null)
  const [loadError, setLoadError] = useState<unknown>(null)
  const [attempt, setAttempt] = useState(0)
  const [decision, setDecision] = useState<Decision | null>(null)
  const [answer, setAnswer] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const { uuid } = collection

  useEffect(() => {
    let active = true
    collectionsApi.requests(uuid)
      .then((loaded) => { if (active) setRequests(loaded) })
      .catch((err: unknown) => { if (active) setLoadError(err) })
    return () => { active = false }
  }, [uuid, attempt])

  const reload = () => { setLoadError(null); setAttempt((count) => count + 1) }

  function ask(request: LoanRequest, accept: boolean) {
    setError("")
    setAnswer("")
    setDecision({ request, accept })
  }

  async function decide() {
    if (!decision) return
    setBusy(true)
    setError("")
    try {
      const { request, accept } = decision
      await (accept ? collectionsApi.acceptRequest : collectionsApi.declineRequest)(uuid, request.uuid, answer.trim())
      setDecision(null)
      await onDecided()
    } catch (err) {
      setError(collectionErrorMessage(err, t, "collections.errors.decide"))
    } finally {
      setBusy(false)
      // Also after an error: someone else may have answered, or the days are taken now.
      reload()
    }
  }

  async function remove(request: LoanRequest) {
    if (!window.confirm(t("collections.requests.removeConfirm", { name: request.name }))) return
    setBusy(true)
    setError("")
    try {
      await collectionsApi.removeRequest(uuid, request.uuid)
    } catch (err) {
      setError(collectionErrorMessage(err, t, "collections.errors.removeRequest"))
    } finally {
      setBusy(false)
      reload()
    }
  }

  /** Opens the user's own mail program with a prepared answer; OpenInvento sends nothing. */
  function mailLink(request: LoanRequest) {
    const values = { entry: request.entry_name, name: request.name, days: formatDays(i18n.language, request.starts_on, request.ends_on) }
    const outcome = request.state === "accepted" || request.state === "lent" ? "accepted" : request.state === "declined" ? "declined" : null
    const body = [
      t("collections.requests.mail.greeting", values),
      outcome && t(`collections.requests.mail.${outcome}`, values),
      request.answer,
    ].filter(Boolean).join("\n\n").replaceAll("\n", "\r\n")
    const subject = t("collections.requests.mail.subject", values)
    return `mailto:${encodeURIComponent(request.email).replace("%40", "@")}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`
  }

  if (loadError !== null) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{collectionErrorMessage(loadError, t, "collections.errors.requests")}</p>
        <Button type="button" variant="outline" onClick={reload}>{t("collections.retry")}</Button>
      </div>
    )
  }
  if (!requests || (requests.length === 0 && !(collection.is_public && collection.request_settings.requests_enabled))) return null

  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">{t("collections.requests.title")}</h2>
      {error && !decision && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}
      {requests.length === 0 ? (
        <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("collections.requests.none")}</div>
      ) : (
        <ul className="overflow-hidden rounded-xl border">
          {requests.map((request) => (
            <li key={request.uuid} className="grid gap-3 border-b p-4 text-sm last:border-b-0">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <p className="text-base font-medium break-words">{request.entry_name}{request.quantity > 1 ? ` × ${request.quantity}` : ""}</p>
                <p className={request.state === "open" ? "font-medium text-primary" : "text-muted-foreground"}>{t(`collections.requests.state.${request.state}`)}</p>
              </div>
              <div className="grid gap-1">
                <p>{formatDays(i18n.language, request.starts_on, request.ends_on)}</p>
                {request.state === "open" && (request.free_pieces === null ? (
                  <p className="text-amber-700 dark:text-amber-400">{t("collections.errors.collection_request_not_bookable")}</p>
                ) : request.free_pieces >= request.quantity ? (
                  <p className="text-emerald-700 dark:text-emerald-400">{t("collections.requests.free")}</p>
                ) : (
                  <p className="text-amber-700 dark:text-amber-400">{t("collections.requests.notFree", { available: request.free_pieces })}</p>
                ))}
              </div>
              <div className="grid gap-1 break-words">
                <p>{request.name} · {request.email}{request.contact && ` · ${request.contact}`}</p>
                {request.message && <p className="whitespace-pre-line text-muted-foreground">{request.message}</p>}
                {request.answer && <p className="whitespace-pre-line"><span className="text-muted-foreground">{t("collections.requests.yourAnswer")}</span> {request.answer}</p>}
              </div>
              <div className="flex flex-wrap gap-2">
                {request.state === "open" && (
                  <>
                    <Button type="button" size="sm" disabled={busy || !request.can_accept || (request.free_pieces ?? 0) < request.quantity} onClick={() => ask(request, true)}><CheckIcon />{t("collections.requests.accept")}</Button>
                    <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => ask(request, false)}><XIcon />{t("collections.requests.decline")}</Button>
                  </>
                )}
                <Button variant="ghost" size="sm" nativeButton={false} render={<a href={mailLink(request)} title={t("collections.requests.replyHint")} />}><MailIcon />{t("collections.requests.reply")}</Button>
                {FINISHED.includes(request.state) && (
                  <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => void remove(request)}><Trash2Icon />{t("collections.requests.remove")}</Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      <Dialog open={decision !== null} onOpenChange={(open) => { if (!open) setDecision(null) }}>
        {decision && (
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t(decision.accept ? "collections.requests.acceptTitle" : "collections.requests.declineTitle", { name: decision.request.name })}</DialogTitle>
              <DialogDescription>{t(decision.accept ? "collections.requests.acceptHint" : "collections.requests.declineHint")}</DialogDescription>
            </DialogHeader>
            <label className="grid gap-1.5 text-sm">
              {t("collections.requests.answerLabel")}
              <Textarea value={answer} maxLength={1000} placeholder={t(decision.accept ? "collections.requests.acceptPlaceholder" : "collections.requests.declinePlaceholder")} onChange={(event) => setAnswer(event.target.value)} />
            </label>
            {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setDecision(null)}>{t("collections.cancel")}</Button>
              <Button type="button" disabled={busy} onClick={() => void decide()}>{t(decision.accept ? "collections.requests.accept" : "collections.requests.decline")}</Button>
            </DialogFooter>
          </DialogContent>
        )}
      </Dialog>
    </section>
  )
}
