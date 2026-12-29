import { useState } from "react"
import { useTranslation } from "react-i18next"

import { NoteText } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Textarea } from "@/components/ui/textarea"

import { isNotAvailable, refusedItems, salesApi, salesErrorMessage, type PurchaseRequest, type PurchaseRequestItem } from "./api"
import { canHold, itemName, itemPrice, listNames } from "./purchase-items"

type Props = {
  request: PurchaseRequest
  accept: boolean
  // What the members wrote down about the offer of an item, or "".
  internalNoteOf: (item: PurchaseRequestItem) => string
  onDecided: () => void
  // Nothing was changed, but what the page shows may be old.
  onFailed: () => void
  onClose: () => void
}

/** Accept a request or parts of it, or decline it, with an answer for the buyer. */
export default function DecideDialog({ request, accept, internalNoteOf, onDecided, onFailed, onClose }: Props) {
  const { t, i18n } = useTranslation()
  const items = request.items.filter((item) => item.state === "open")
  // The ids of the items to accept.
  const [chosen, setChosen] = useState(() => items.filter(canHold).map((item) => item.id))
  // Of the chosen ones, those that turned out to be gone, with the pieces left. Nothing is held yet.
  const [missing, setMissing] = useState<{ item: PurchaseRequestItem; available: number }[]>([])
  const [answer, setAnswer] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const choosesItems = accept && items.length > 1 && !request.needs_everything

  async function decide(ids: number[]) {
    setBusy(true)
    setError("")
    setMissing([])
    setChosen(ids)
    try {
      await (accept ? salesApi.acceptRequest(request.uuid, ids, answer.trim()) : salesApi.declineRequest(request.uuid, answer.trim()))
      onDecided()
    } catch (err) {
      if (isNotAvailable(err)) {
        setMissing(refusedItems(err).flatMap(({ index, available = 0 }) => items.filter((item) => item.id === ids[index]).map((item) => ({ item, available }))))
      } else {
        setError(salesErrorMessage(err, t, "sales.errors.decide"))
      }
      setBusy(false)
      onFailed()
    }
  }

  if (missing.length > 0) {
    const rest = items.filter((item) => chosen.includes(item.id) && !missing.some((found) => found.item.id === item.id))
    const canAcceptRest = rest.length > 0 && !request.needs_everything
    return (
      <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
        <DialogContent showCloseButton={false} className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{t("sales.requests.missing.title")}</DialogTitle>
            <DialogDescription>{t("sales.requests.missing.description")}</DialogDescription>
          </DialogHeader>
          <ul className="grid gap-1 rounded-lg border p-3">
            {missing.map(({ item, available }) => (
              <li key={item.id} className="break-words">
                <span className="font-medium">{itemName(item)}</span>
                {available > 0 && <span className="text-muted-foreground"> ({t("sales.requests.missing.some", { available })})</span>}
              </li>
            ))}
          </ul>
          {request.needs_everything
            ? <p>{t("sales.requests.missing.needsEverything")}</p>
            : canAcceptRest && <p className="break-words">{t("sales.requests.missing.rest", { items: listNames(i18n.language, rest.map(itemName)) })}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("sales.cancel")}</Button>
            {canAcceptRest && <Button type="button" disabled={busy} onClick={() => void decide(rest.map((item) => item.id))}>{t("sales.requests.missing.acceptRest")}</Button>}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    )
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t(accept ? "visitorRequests.acceptTitle" : "visitorRequests.declineTitle", { name: request.name })}</DialogTitle>
          {accept && <DialogDescription>{t(choosesItems ? "sales.requests.acceptHintItems" : "sales.requests.acceptHint")}</DialogDescription>}
        </DialogHeader>
        {choosesItems && (
          <ul className="divide-y rounded-lg border text-sm" aria-label={t("visitorRequests.items")}>
            {items.map((item) => (
              <li key={item.id}>
                <label className="flex min-h-11 items-center gap-3 px-3 py-2">
                  <input
                    type="checkbox" className="size-5 shrink-0" checked={chosen.includes(item.id)} disabled={busy || !canHold(item)}
                    // In the order of the request: the first ones get the last pieces.
                    onChange={(event) => setChosen(items.map(({ id }) => id).filter((id) => id === item.id ? event.target.checked : chosen.includes(id)))}
                  />
                  <span className="grid min-w-0 gap-0.5">
                    <span className="font-medium break-words">{itemName(item)}</span>
                    <span className="text-muted-foreground">{itemPrice(item, t, i18n.language)}</span>
                    {!canHold(item) && <span className="text-amber-700 dark:text-amber-400">{item.available === null ? t("sales.requests.notOffered") : t("sales.requests.notAvailable", { available: item.available })}</span>}
                  </span>
                </label>
                {/* Not in the label: it would be read out as part of the name of the checkbox. */}
                <NoteText kind="internal" className="pr-3 pb-2 pl-11 text-muted-foreground" text={internalNoteOf(item)} />
              </li>
            ))}
          </ul>
        )}
        {!choosesItems && items.filter(internalNoteOf).map((item) => (
          // Without the list, the notes of several items need the name of theirs.
          <div key={item.id} className="grid gap-0.5 text-sm">
            {items.length > 1 && <p className="font-medium break-words">{itemName(item)}</p>}
            <NoteText kind="internal" text={internalNoteOf(item)} />
          </div>
        ))}
        <label className="grid gap-1.5 text-sm">
          {t("visitorRequests.answerLabel")}
          <Textarea value={answer} maxLength={1000} placeholder={t(accept ? "sales.requests.acceptPlaceholder" : "sales.requests.declinePlaceholder")} onChange={(event) => setAnswer(event.target.value)} />
        </label>
        {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}
        <DialogFooter>
          <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("sales.cancel")}</Button>
          <Button type="button" disabled={busy || (accept && chosen.length === 0)} onClick={() => void decide(chosen)}>{t(accept ? "visitorRequests.accept" : "visitorRequests.decline")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
