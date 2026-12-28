import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, MailIcon, Trash2Icon, XIcon } from "lucide-react"

import ItemPlace from "@/components/ItemPlace"
import { Button } from "@/components/ui/button"
import DecisionDialog from "@/components/visitor-requests/DecisionDialog"
import { canAccept, requestState, type NotFree, type RequestTexts } from "@/components/visitor-requests/decisions"
import FreeHint from "@/components/visitor-requests/FreeHint"
import { mailLink } from "@/components/visitor-requests/mail"

import { collectionErrorMessage, collectionsApi, isNotAvailable, refusedItems, type CollectionDetail, type LoanRequest, type LoanRequestItem } from "./api"
import { itemDays, itemName, labelled } from "./request-items"

type RequestsSectionProps = {
  collection: CollectionDetail
  // Loads the collection again, whose number of open requests has changed.
  onDecided: () => Promise<unknown>
}

const TEXTS: RequestTexts = {
  prefix: "collections.requests",
  answerLabel: "visitorRequests.answerLabel",
  notBookable: "collections.errors.collection_request_not_bookable",
}

const FINISHED: LoanRequest["state"][] = ["declined", "returned", "cancelled", "expired"]

/** The loan requests of visitors with their contact data, for the people who decide on them. */
export default function RequestsSection({ collection, onDecided }: RequestsSectionProps) {
  const { t, i18n } = useTranslation()
  const [requests, setRequests] = useState<LoanRequest[] | null>(null)
  const [loadError, setLoadError] = useState<unknown>(null)
  const [attempt, setAttempt] = useState(0)
  const [decision, setDecision] = useState<{ request: LoanRequest; accept: boolean } | null>(null)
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
    setDecision({ request, accept })
  }

  async function decide(request: LoanRequest, accept: boolean, chosen: number[], answer: string): Promise<NotFree[]> {
    try {
      await (accept
        ? collectionsApi.acceptRequest(uuid, request.uuid, chosen, answer)
        : collectionsApi.declineRequest(uuid, request.uuid, answer))
      await onDecided()
      return []
    } catch (err) {
      const missing = isNotAvailable(err) ? refusedItems(err).map(({ index, available = 0 }) => ({ index, available })) : []
      if (missing.length === 0) throw err
      return missing
    } finally {
      // Also after an error: someone else may have answered, or the days are taken now.
      reload()
    }
  }

  async function remove(request: LoanRequest) {
    if (!window.confirm(t("visitorRequests.removeConfirm", { name: request.name }))) return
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

  function replyLink({ items, name, email, answer: sent }: LoanRequest) {
    const isSingle = items.length === 1
    const values = { entry: isSingle ? items[0].entry_name : t("visitorRequests.itemCount", { count: items.length }), name }
    const outcome = (key: "accepted" | "declined", states: LoanRequestItem["state"][]) => {
      const found = items.filter((item) => states.includes(item.state))
      if (found.length === 0) return ""
      return isSingle
        ? t(`collections.requests.mail.${key}`, { ...values, days: itemDays(i18n.language, items[0]) })
        : [t(`collections.requests.mail.${key}Items`), ...found.map((item) => `- ${itemName(item)} (${itemDays(i18n.language, item)})`)].join("\n")
    }
    return mailLink(email, t("visitorRequests.mail.subject", values), [
      t("visitorRequests.mail.greeting", values), outcome("accepted", ["accepted", "lent"]), outcome("declined", ["declined"]), sent,
    ])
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
      {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}
      {requests.length === 0 ? (
        <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("collections.requests.none")}</div>
      ) : (
        <ul className="overflow-hidden rounded-xl border">
          {requests.map((request) => (
            <li key={request.uuid} className="grid gap-3 border-b p-4 text-sm last:border-b-0">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <p className="min-w-0 text-base font-medium break-words">
                  {request.items.length === 1
                    ? <>{itemName(request.items[0])} <ItemPlace identifier={request.items[0].identifier} path={request.items[0].location} /></>
                    : t("visitorRequests.itemCount", { count: request.items.length })}
                </p>
                <p className={request.state === "open" ? "font-medium text-primary" : "text-muted-foreground"}>{t(`collections.requests.state.${requestState(request)}`)}</p>
              </div>
              {request.items.length === 1 ? (
                <div className="grid gap-1">
                  <p>{itemDays(i18n.language, request.items[0])}</p>
                  <FreeHint item={request.items[0]} texts={TEXTS} />
                </div>
              ) : (
                <ul className="divide-y rounded-lg border">
                  {request.items.map((item) => (
                    <li key={item.id} className="grid gap-1 p-3">
                      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                        <p className="min-w-0 font-medium break-words">{itemName(item)} <ItemPlace identifier={item.identifier} path={item.location} /></p>
                        {request.state !== "open" && <p className="text-muted-foreground">{t(`collections.requests.state.${item.state}`)}</p>}
                      </div>
                      <p>{itemDays(i18n.language, item)}</p>
                      <FreeHint item={item} texts={TEXTS} />
                    </li>
                  ))}
                </ul>
              )}
              {request.needs_everything && <p className="font-medium">{t("visitorRequests.needsEverythingNote")}</p>}
              <div className="grid gap-1 break-words">
                <p>{request.name} · {request.email}{request.contact && ` · ${request.contact}`}</p>
                {request.message && <p className="whitespace-pre-line text-muted-foreground">{request.message}</p>}
                {request.answer && <p className="whitespace-pre-line"><span className="text-muted-foreground">{t("visitorRequests.yourAnswer")}</span> {request.answer}</p>}
              </div>
              <div className="flex flex-wrap gap-2">
                {request.state === "open" && (
                  <>
                    <Button type="button" size="sm" disabled={busy || !canAccept(request.items, request.needs_everything)} onClick={() => ask(request, true)}><CheckIcon />{t("visitorRequests.accept")}</Button>
                    <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => ask(request, false)}><XIcon />{t("visitorRequests.decline")}</Button>
                  </>
                )}
                <Button variant="ghost" size="sm" nativeButton={false} render={<a href={replyLink(request)} title={t("visitorRequests.replyHint")} />}><MailIcon />{t("visitorRequests.reply")}</Button>
                {FINISHED.includes(request.state) && (
                  <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => void remove(request)}><Trash2Icon />{t("visitorRequests.remove")}</Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {decision && (
        <DecisionDialog
          name={decision.request.name}
          // The identifier is part of the name, so that the sentences which only list names keep identical ones apart.
          items={decision.request.items.map((item) => ({
            ...item, name: labelled({ name: item.entry_name, identifier: item.identifier }), days: itemDays(i18n.language, item),
            place: <ItemPlace path={item.location} />,
          }))}
          needsEverything={decision.request.needs_everything}
          accept={decision.accept}
          texts={TEXTS}
          onDecide={(chosen, answer) => decide(decision.request, decision.accept, chosen, answer)}
          errorMessage={(reason) => collectionErrorMessage(reason, t, "collections.errors.decide")}
          onClose={() => setDecision(null)}
        />
      )}
    </section>
  )
}
