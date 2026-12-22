import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, MailIcon, Trash2Icon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Textarea } from "@/components/ui/textarea"

import { collectionErrorMessage, collectionsApi, isNotAvailable, refusedItems, type CollectionDetail, type LoanRequest, type LoanRequestItem } from "./api"
import { itemDays, itemName, itemNames, requestState } from "./request-items"

type RequestsSectionProps = {
  collection: CollectionDetail
  // Loads the collection again, whose number of open requests has changed.
  onDecided: () => Promise<unknown>
}

type Decision = {
  request: LoanRequest
  accept: boolean
  // The ids of the items to accept.
  chosen: number[]
  // Of the chosen ones, those that turned out not to be free, with the pieces left. Nothing is booked yet.
  missing: { item: LoanRequestItem; available: number }[]
}

const isFree = (item: LoanRequestItem) => item.can_accept && (item.free_pieces ?? 0) >= item.quantity

/** Whether anything of the request can be accepted now, or all of it if the visitor needs everything. */
const canAccept = ({ items, needs_everything }: LoanRequest) => needs_everything ? items.every(isFree) : items.some(isFree)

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
    setDecision({ request, accept, chosen: request.items.filter(isFree).map((item) => item.id), missing: [] })
  }

  function choose(id: number, checked: boolean) {
    // In the order of the request: the first ones get the last pieces.
    if (decision) setDecision({ ...decision, chosen: decision.request.items.map((item) => item.id).filter((other) => other === id ? checked : decision.chosen.includes(other)) })
  }

  async function decide({ request, accept, chosen }: Decision) {
    setBusy(true)
    setError("")
    try {
      await (accept
        ? collectionsApi.acceptRequest(uuid, request.uuid, chosen, answer.trim())
        : collectionsApi.declineRequest(uuid, request.uuid, answer.trim()))
      setDecision(null)
      await onDecided()
    } catch (err) {
      const missing = isNotAvailable(err)
        ? refusedItems(err).flatMap(({ index, available = 0 }) => request.items.filter((item) => item.id === chosen[index]).map((item) => ({ item, available })))
        : []
      if (missing.length > 0) {
        setDecision({ request, accept, chosen, missing })
        return
      }
      setDecision({ request, accept, chosen, missing: [] })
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
  function mailLink({ items, name, email, answer: sent }: LoanRequest) {
    const isSingle = items.length === 1
    const values = { entry: isSingle ? items[0].entry_name : t("collections.requests.itemCount", { count: items.length }), name }
    const outcome = (key: "accepted" | "declined", states: LoanRequestItem["state"][]) => {
      const found = items.filter((item) => states.includes(item.state))
      if (found.length === 0) return ""
      return isSingle
        ? t(`collections.requests.mail.${key}`, { ...values, days: itemDays(i18n.language, items[0]) })
        : [t(`collections.requests.mail.${key}Items`), ...found.map((item) => `- ${itemName(item)} (${itemDays(i18n.language, item)})`)].join("\n")
    }
    const body = [
      t("collections.requests.mail.greeting", values), outcome("accepted", ["accepted", "lent"]), outcome("declined", ["declined"]), sent,
    ].filter(Boolean).join("\n\n").replaceAll("\n", "\r\n")
    const subject = t("collections.requests.mail.subject", values)
    return `mailto:${encodeURIComponent(email).replace("%40", "@")}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`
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
                <p className="text-base font-medium break-words">
                  {request.items.length === 1 ? itemName(request.items[0]) : t("collections.requests.itemCount", { count: request.items.length })}
                </p>
                <p className={request.state === "open" ? "font-medium text-primary" : "text-muted-foreground"}>{t(`collections.requests.state.${requestState(request)}`)}</p>
              </div>
              {request.items.length === 1 ? (
                <div className="grid gap-1">
                  <p>{itemDays(i18n.language, request.items[0])}</p>
                  <FreeHint item={request.items[0]} />
                </div>
              ) : (
                <ul className="divide-y rounded-lg border">
                  {request.items.map((item) => (
                    <li key={item.id} className="grid gap-1 p-3">
                      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                        <p className="font-medium break-words">{itemName(item)}</p>
                        {request.state !== "open" && <p className="text-muted-foreground">{t(`collections.requests.state.${item.state}`)}</p>}
                      </div>
                      <p>{itemDays(i18n.language, item)}</p>
                      <FreeHint item={item} />
                    </li>
                  ))}
                </ul>
              )}
              {request.needs_everything && <p className="font-medium">{t("collections.requests.needsEverythingNote")}</p>}
              <div className="grid gap-1 break-words">
                <p>{request.name} · {request.email}{request.contact && ` · ${request.contact}`}</p>
                {request.message && <p className="whitespace-pre-line text-muted-foreground">{request.message}</p>}
                {request.answer && <p className="whitespace-pre-line"><span className="text-muted-foreground">{t("collections.requests.yourAnswer")}</span> {request.answer}</p>}
              </div>
              <div className="flex flex-wrap gap-2">
                {request.state === "open" && (
                  <>
                    <Button type="button" size="sm" disabled={busy || !canAccept(request)} onClick={() => ask(request, true)}><CheckIcon />{t("collections.requests.accept")}</Button>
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
        {decision && (decision.missing.length > 0 ? (
          <MissingDialog decision={decision} busy={busy} onDecide={(rest) => void decide(rest)} onCancel={() => setDecision(null)} />
        ) : (
          <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
            <DialogHeader>
              <DialogTitle>{t(decision.accept ? "collections.requests.acceptTitle" : "collections.requests.declineTitle", { name: decision.request.name })}</DialogTitle>
              <DialogDescription>{t(!decision.accept ? "collections.requests.declineHint" : choosesItems(decision) ? "collections.requests.acceptHintItems" : decision.request.items.length > 1 ? "collections.requests.acceptHintSeveral" : "collections.requests.acceptHint")}</DialogDescription>
            </DialogHeader>
            {choosesItems(decision) && (
              <ul className="divide-y rounded-lg border text-sm" aria-label={t("collections.requests.items")}>
                {decision.request.items.map((item) => (
                  <li key={item.id}>
                    <label className="flex min-h-11 items-center gap-3 px-3 py-2">
                      <input type="checkbox" className="size-5 shrink-0" checked={decision.chosen.includes(item.id)} disabled={busy || !item.can_accept} onChange={(event) => choose(item.id, event.target.checked)} />
                      <span className="grid min-w-0 gap-0.5">
                        <span className="font-medium break-words">{itemName(item)}</span>
                        <span className="text-muted-foreground">{itemDays(i18n.language, item)}</span>
                        {!isFree(item) && <FreeHint item={item} />}
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
            <label className="grid gap-1.5 text-sm">
              {t("collections.requests.answerLabel")}
              <Textarea value={answer} maxLength={1000} placeholder={t(decision.accept ? "collections.requests.acceptPlaceholder" : "collections.requests.declinePlaceholder")} onChange={(event) => setAnswer(event.target.value)} />
            </label>
            {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setDecision(null)}>{t("collections.cancel")}</Button>
              <Button type="button" disabled={busy || (decision.accept && decision.chosen.length === 0)} onClick={() => void decide(decision)}>{t(decision.accept ? "collections.requests.accept" : "collections.requests.decline")}</Button>
            </DialogFooter>
          </DialogContent>
        ))}
      </Dialog>
    </section>
  )
}

/** Whether the people who decide pick what to accept. */
const choosesItems = ({ request, accept }: Decision) => accept && request.items.length > 1 && !request.needs_everything

/** Whether an item of an open request is free. */
function FreeHint({ item }: { item: LoanRequestItem }) {
  const { t } = useTranslation()
  if (item.state === "expired") return <p className="text-muted-foreground">{t("collections.requests.state.expired")}</p>
  if (item.state !== "open") return null
  if (isFree(item)) return <p className="text-emerald-700 dark:text-emerald-400">{t("collections.requests.free")}</p>
  return (
    <p className="text-amber-700 dark:text-amber-400">
      {item.can_accept ? t("collections.requests.notFree", { available: item.free_pieces ?? 0 }) : t("collections.errors.collection_request_not_bookable")}
    </p>
  )
}

type MissingDialogProps = { decision: Decision; busy: boolean; onDecide: (rest: Decision) => void; onCancel: () => void }

/** Some of the chosen items aren't free any more, and nothing is booked yet: accept the others, or cancel. */
function MissingDialog({ decision, busy, onDecide, onCancel }: MissingDialogProps) {
  const { t, i18n } = useTranslation()
  const { request, chosen, missing } = decision
  const rest = request.items.filter((item) => chosen.includes(item.id) && !missing.some((found) => found.item === item))
  const canAcceptRest = rest.length > 0 && !request.needs_everything
  return (
    <DialogContent showCloseButton={false} className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
      <DialogHeader>
        <DialogTitle>{t("collections.requests.missing.title")}</DialogTitle>
        <DialogDescription>{t("collections.requests.missing.description")}</DialogDescription>
      </DialogHeader>
      <ul className="grid gap-1 rounded-lg border p-3">
        {missing.map(({ item, available }) => (
          <li key={item.id} className="break-words">
            <span className="font-medium">{itemName(item)}</span>
            {available > 0 && <span className="text-muted-foreground"> ({t("collections.requests.missing.some", { available })})</span>}
          </li>
        ))}
      </ul>
      {request.needs_everything
        ? <p>{t("collections.requests.missing.needsEverything")}</p>
        : canAcceptRest && <p className="break-words">{t("collections.requests.missing.rest", { items: itemNames(i18n.language, rest) })}</p>}
      <DialogFooter>
        <Button type="button" variant="outline" disabled={busy} onClick={onCancel}>{t("collections.cancel")}</Button>
        {canAcceptRest && (
          <Button type="button" disabled={busy} onClick={() => onDecide({ ...decision, chosen: rest.map((item) => item.id), missing: [] })}>{t("collections.requests.missing.acceptRest")}</Button>
        )}
      </DialogFooter>
    </DialogContent>
  )
}
